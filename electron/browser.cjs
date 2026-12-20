/* The browser panel the AI can drive: one browser per chat, with tabs.
 *
 * Each chat's tabs are <webview>s in the renderer's Browser panel, all in a
 * session of the chat's own (persist:simpld-chat-<chat id>): their cookies and
 * sign-ins are shared with no other chat, nor with the app or the person's other
 * browsers. The tabs and their history are saved here (browser-history/<chat
 * id>.json in the app's data folder) and restored when the chat's browser opens.
 *
 * The AI drives them with chrome-devtools-mcp (Google's Puppeteer-based browser
 * tools), which the backend runs. It connects to cdp-bridge.cjs: a DevTools
 * endpoint on 127.0.0.1 whose pages are only the tabs of the chat that is using
 * the browser. Before each tool call the backend tells this process which chat
 * that is (POST /action {action: "focus"}), so the tools always act on the
 * browser of the chat they are called in. Both need a token only the backend has.
 */

const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { randomBytes, timingSafeEqual } = require('node:crypto');
const { app, ipcMain, session } = require('electron');
const { WebSocketServer } = require('ws');
const { createBridge } = require('./cdp-bridge.cjs');

const PARTITION_PREFIX = 'persist:simpld-chat-';
const PARTITION = /^persist:simpld-chat-(\d{1,12})$/;
const TAB_ID = /^t[a-z0-9]{1,24}$/;
const ATTACH_TIMEOUT = 15000;
const HISTORY_ENTRIES = 50;   // most history entries kept per tab
const MAX_TABS = 20;          // per chat
// A sign-in's session cookie lasts this long, like a browser that reopens its tabs.
const SESSION_COOKIE_SECONDS = 30 * 24 * 60 * 60;

const tabs = new Map();       // chat id -> Map(tab id -> webContents)
let waiters = [];             // { chat, tab, resolve } waiting for a tab to attach
const startUrls = new Map();  // tab id -> the page a tab the AI opened starts on
let attaching = null;         // { chat, tab } between will-attach-webview and did-attach-webview
let windowGetter = () => null;
let bridge = null;
let focused = null;           // the chat whose tabs the bridge shows

const chatId = (value) => (Number.isSafeInteger(Number(value)) && Number(value) > 0 ? String(Number(value)) : null);
const historyDir = () => path.join(app.getPath('userData'), 'browser-history');
const historyFile = (chat) => path.join(historyDir(), `${chat}.json`);
const newTabId = () => `t${randomBytes(6).toString('hex')}`;
const tabsOf = (chat) => {
  if (!tabs.has(chat)) tabs.set(chat, new Map());
  return tabs.get(chat);
};
const live = (chat) => [...tabsOf(chat).values()].filter((contents) => !contents.isDestroyed());

function allowedUrl(raw) {
  try {
    const url = new URL(raw);
    return ['http:', 'https:'].includes(url.protocol) || raw === 'about:blank';
  } catch {
    return false;
  }
}

// The chat a webview belongs to, from its session's folder (Partitions/simpld-chat-<id>).
function chatOf(contents) {
  const folder = path.basename(contents.session.storagePath || '');
  const match = PARTITION.exec(`persist:${folder}`);
  return match ? match[1] : null;
}

function window() {
  const win = windowGetter();
  if (!win || win.isDestroyed()) throw new Error('The Simpld window is closed.');
  return win;
}

// ---------------------------------------------------------------- saved tabs

function historyOf(contents) {
  const entries = contents.navigationHistory.getAllEntries()
    .map(({ url, title }) => ({ url, title }))
    .filter((entry) => entry.url && entry.url !== 'about:blank' && allowedUrl(entry.url));
  if (!entries.length) return null;
  const active = contents.getURL();
  const kept = entries.slice(-HISTORY_ENTRIES);
  return { index: Math.max(0, kept.findLastIndex((entry) => entry.url === active)), entries: kept };
}

// The chat's saved tabs: { active, tabs: [{ id, index, entries }] }. Older files held one page's history.
function savedTabs(chat) {
  let saved;
  try {
    saved = JSON.parse(fs.readFileSync(historyFile(chat), 'utf8'));
  } catch {
    return { active: null, tabs: [] };
  }
  const list = Array.isArray(saved?.tabs) ? saved.tabs : saved?.entries ? [{ id: 't0', ...saved }] : [];
  const clean = list.slice(0, MAX_TABS).map((tab) => {
    const entries = (Array.isArray(tab?.entries) ? tab.entries : []).filter((entry) => typeof entry?.url === 'string' && allowedUrl(entry.url));
    if (!TAB_ID.test(String(tab?.id)) || !entries.length) return null;
    return { id: tab.id, index: Math.min(Math.max(0, tab.index | 0), entries.length - 1), entries };
  }).filter(Boolean);
  return { active: clean.some((tab) => tab.id === saved.active) ? saved.active : clean[0]?.id ?? null, tabs: clean };
}

// Write every open tab's history; tabs on a blank page are left out.
function saveTabs(chat, active) {
  const list = [];
  for (const [id, contents] of tabsOf(chat)) {
    if (contents.isDestroyed()) continue;
    const history = historyOf(contents);
    if (history) list.push({ id, ...history });
  }
  fs.mkdirSync(historyDir(), { recursive: true });
  if (!list.length) {
    fs.rmSync(historyFile(chat), { force: true });
    return;
  }
  const previous = savedTabs(chat).active;
  fs.writeFileSync(historyFile(chat), JSON.stringify({ active: active ?? previous, tabs: list }));
}

const saveTimers = new Map();
function saveSoon(chat, active) {
  clearTimeout(saveTimers.get(chat));
  saveTimers.set(chat, setTimeout(() => {
    try { saveTabs(chat, active); } catch { /* best effort */ }
    // Cookies reach disk on a timer; write them now, so a crash keeps the sign-ins too.
    live(chat)[0]?.session.cookies.flushStore().catch(() => {});
  }, 300));
}

/* Chromium drops session cookies (no expiry) when the app closes, and with them
 * most sign-ins. A chat's browser comes back where it was, so its sign-ins
 * should too: give each session cookie an expiry. It stays in Chromium's own
 * (encrypted) cookie store. */
const keeping = new WeakSet();
function keepSessionCookies(partition) {
  if (keeping.has(partition)) return;
  keeping.add(partition);
  partition.cookies.on('changed', (_event, cookie, _cause, removed) => {
    if (removed || !cookie.session) return;
    const host = (cookie.domain || '').replace(/^\./, '');
    if (!host) return;
    const kept = {
      url: `${cookie.secure ? 'https' : 'http'}://${host}${cookie.path || '/'}`,
      name: cookie.name, value: cookie.value, path: cookie.path, secure: cookie.secure,
      httpOnly: cookie.httpOnly, expirationDate: Math.floor(Date.now() / 1000) + SESSION_COOKIE_SECONDS,
    };
    if (!cookie.hostOnly) kept.domain = cookie.domain;
    if (cookie.sameSite && cookie.sameSite !== 'unspecified') kept.sameSite = cookie.sameSite;
    partition.cookies.set(kept).catch(() => {});
  });
}

// ---------------------------------------------------------------- the window's webviews

/* Called for the main window: keep every webview locked down to a chat's session.
 *
 * The renderer starts each tab's webview on about:blank#simpld-tab=<tab id>. That
 * names the tab here, and is replaced with the page it should start on: the one the
 * AI opened it with, a blank page, or none at all for a tab with saved pages, since
 * Electron restores history only into a webview that has loaded nothing. Electron
 * emits did-attach-webview right after will-attach-webview for the same webview,
 * so the tab is registered with its webContents there. */
function watchWindow(win) {
  win.webContents.on('will-attach-webview', (event, webPreferences, params) => {
    // The renderer may only ever create chat browsers, each in its chat's session.
    delete webPreferences.preload;
    webPreferences.nodeIntegration = false;
    webPreferences.nodeIntegrationInSubFrames = false;
    webPreferences.contextIsolation = true;
    webPreferences.sandbox = true;
    webPreferences.webSecurity = true;
    // The AI works in tabs out of sight (the panel hidden, a tab behind another):
    // throttled timers would stall pages and the tools waiting on them.
    webPreferences.backgroundThrottling = false;
    attaching = null;
    const chat = PARTITION.exec(params.partition || '')?.[1];
    const tab = /^about:blank#simpld-tab=(t[a-z0-9]{1,24})$/.exec(params.src || '')?.[1];
    if (!chat || !tab) {
      event.preventDefault();
      return;
    }
    webPreferences.partition = params.partition;
    const start = startUrls.get(tab);
    startUrls.delete(tab);
    if (!start && savedTabs(chat).tabs.some((item) => item.id === tab)) delete params.src;
    else params.src = start || 'about:blank';
    attaching = { chat, tab };
  });
  win.webContents.on('did-attach-webview', (_event, attached) => {
    const where = attaching;
    attaching = null;
    if (!where || chatOf(attached) !== where.chat) {
      attached.close?.();
      return;
    }
    register(where.chat, where.tab, attached).catch((error) => console.warn('Simpld browser: a tab did not open:', error.message));
  });
}

// Resolves once a new tab has loaded its first page (or failed to, or 5 seconds passed).
function firstLoad(contents) {
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      for (const name of ['did-finish-load', 'did-fail-load', 'destroyed']) contents.removeListener(name, done);
      resolve();
    };
    const timer = setTimeout(done, 5000);
    for (const name of ['did-finish-load', 'did-fail-load', 'destroyed']) contents.once(name, done);
  });
}

// A chat's tab has attached: it is ours from then on.
async function register(chat, tab, contents) {
  const list = tabsOf(chat);
  if (list.get(tab) === contents) return;
  if (list.size >= MAX_TABS && !list.has(tab)) { contents.close?.(); return; }
  list.set(tab, contents);
  keepSessionCookies(contents.session);
  // Links that open a new window open in a new tab of this chat's browser.
  contents.setWindowOpenHandler(({ url }) => {
    if (allowedUrl(url)) openTab(chat, url, false).catch(() => {});
    return { action: 'deny' };
  });
  contents.on('will-navigate', (navigation, url) => { if (!allowedUrl(url)) navigation.preventDefault(); });
  for (const name of ['did-navigate', 'did-navigate-in-page', 'page-title-updated']) contents.on(name, () => saveSoon(chat));
  contents.once('destroyed', () => {
    if (list.get(tab) === contents) list.delete(tab);
    bridge?.remove(contents);
  });
  // A tab that comes back from a saved chat gets its pages back.
  const saved = savedTabs(chat).tabs.find((item) => item.id === tab);
  if (saved && !contents.getURL() && !contents.isLoading()) {
    try {
      await contents.navigationHistory.restore({ index: saved.index, entries: saved.entries });
    } catch (error) {
      console.warn(`Simpld browser: a tab of chat ${chat} was not restored:`, error.message);
      await contents.loadURL(saved.entries[saved.index].url).catch(() => {});
    }
  }
  // A tab is a page to the browser tools once its first page has committed.
  if (!contents.getURL()) await firstLoad(contents);
  if (contents.isDestroyed()) return;
  if (focused === chat) await bridge?.add(contents).catch(() => {});
  const ready = waiters.filter((waiter) => waiter.chat === chat && (!waiter.tab || waiter.tab === tab));
  waiters = waiters.filter((waiter) => !ready.includes(waiter));
  ready.forEach((waiter) => waiter.resolve(contents));
}

// The tabs a chat's browser opens with: its saved ones, or none (the panel makes a blank one).
ipcMain.handle('browser:tabs', (_event, conversation) => {
  const chat = chatId(conversation);
  if (!chat) return { active: null, tabs: [] };
  const { active, tabs: list } = savedTabs(chat);
  return { active, tabs: list.map(({ id, index, entries }) => ({ id, title: entries[index].title || '', url: entries[index].url })) };
});

// The person closed a tab, or switched to one: keep the saved tabs in step.
ipcMain.handle('browser:tab-closed', (_event, conversation, tab) => {
  const chat = chatId(conversation);
  if (chat && TAB_ID.test(String(tab))) { tabsOf(chat).delete(tab); saveSoon(chat); }
});
ipcMain.handle('browser:tab-selected', (_event, conversation, tab) => {
  const chat = chatId(conversation);
  if (chat && TAB_ID.test(String(tab))) saveSoon(chat, tab);
});

function waitFor(chat, tab) {
  return new Promise((resolve, reject) => {
    const waiter = { chat, tab, resolve: (contents) => { clearTimeout(timer); resolve(contents); } };
    const timer = setTimeout(() => {
      waiters = waiters.filter((item) => item !== waiter);
      reject(new Error('The browser panel did not open.'));
    }, ATTACH_TIMEOUT);
    waiters.push(waiter);
  });
}

// Open a new tab in a chat's browser; resolves to its webContents once it attached.
async function openTab(chat, url, background) {
  if (!allowedUrl(url)) throw new Error('Only http:// and https:// pages can be opened.');
  if (live(chat).length >= MAX_TABS) throw new Error(`A chat's browser holds at most ${MAX_TABS} tabs. Close one first.`);
  const tab = newTabId();
  const attached = waitFor(chat, tab);
  if (url !== 'about:blank') startUrls.set(tab, url);
  window().webContents.send('browser:new-tab', Number(chat), tab, url, background);
  return attached;
}

function tabOf(contents) {
  for (const [chat, list] of tabs) for (const [tab, item] of list) if (item === contents) return { chat, tab };
  return null;
}

async function closeTab(contents) {
  const where = tabOf(contents);
  if (!where) throw new Error('That tab is gone.');
  if (live(where.chat).length <= 1) throw new Error('The last tab can’t be closed.');
  window().webContents.send('browser:close-tab', Number(where.chat), where.tab);
}

async function activateTab(contents) {
  const where = tabOf(contents);
  if (where) window().webContents.send('browser:select-tab', Number(where.chat), where.tab);
}

// A chat's tabs, asking the window to open its browser first if it isn't there yet.
async function chatTabs(conversation) {
  const chat = chatId(conversation);
  if (!chat) throw new Error('The browser belongs to a chat: send a message first.');
  if (live(chat).length) return { chat, list: live(chat) };
  const attached = waitFor(chat, null);
  window().webContents.send('browser:open', Number(chat));
  await attached;
  return { chat, list: live(chat) };
}

// Show the browser tools this chat's tabs, and only those.
async function focus(conversation) {
  const { chat, list } = await chatTabs(conversation);
  focused = chat;
  await bridge.show(list);
  return { tabs: list.length };
}

// ---------------------------------------------------------------- forgetting chats

// Forget a deleted chat's browser: its sign-ins, cache, tabs and history.
async function forget(chat) {
  fs.rmSync(historyFile(chat), { force: true });
  tabs.delete(chat);
  const partition = session.fromPartition(`${PARTITION_PREFIX}${chat}`);
  await partition.clearStorageData();
  await partition.clearCache();
}

ipcMain.handle('browser:forget', (_event, conversation) => {
  const chat = chatId(conversation);
  return chat ? forget(chat).catch(console.error) : undefined;
});

// At start: drop the browsers of chats that no longer exist (deleted with
// their project, say). Their session folders are not in use yet, so they go whole.
ipcMain.handle('browser:prune', (_event, alive) => {
  if (!Array.isArray(alive)) return;
  const keep = new Set(alive.map(chatId).filter(Boolean));
  for (const file of fs.existsSync(historyDir()) ? fs.readdirSync(historyDir()) : []) {
    const chat = /^(\d+)\.json$/.exec(file)?.[1];
    if (chat && !keep.has(chat)) fs.rmSync(path.join(historyDir(), file), { force: true });
  }
  const partitions = path.join(app.getPath('userData'), 'Partitions');
  for (const folder of fs.existsSync(partitions) ? fs.readdirSync(partitions) : []) {
    const chat = /^simpld-chat-(\d+)$/.exec(folder)?.[1];
    if (chat && !keep.has(chat) && !live(chat).length) {
      fs.rm(path.join(partitions, folder), { recursive: true, force: true }, () => {});
    }
  }
});

// ---------------------------------------------------------------- the backend's endpoint

function readBody(request) {
  return new Promise((resolve, reject) => {
    let body = '';
    request.setEncoding('utf8');
    request.on('data', (chunk) => {
      body += chunk;
      if (body.length > 100_000) { reject(new Error('Request too large.')); request.destroy(); }
    });
    request.on('end', () => resolve(body));
    request.on('error', reject);
  });
}

/* Start the endpoint the backend uses: POST /action to point the browser tools
 * at a chat, and the DevTools WebSocket for chrome-devtools-mcp. Resolves to the
 * env vars to hand the backend. */
function startBrowserControl(getWindow) {
  windowGetter = getWindow;
  const token = randomBytes(32).toString('hex');
  const expected = Buffer.from(`Bearer ${token}`);
  bridge = createBridge({
    WebSocketServer,
    openTab: (url, background) => {
      if (!focused) throw new Error('No chat is using the browser.');
      return openTab(focused, url, background);
    },
    closeTab,
    activateTab,
  });
  // One focus change at a time.
  let queue = Promise.resolve();
  const server = http.createServer(async (request, response) => {
    const reply = (status, body) => {
      response.writeHead(status, { 'Content-Type': 'application/json' });
      response.end(JSON.stringify(body));
    };
    const supplied = Buffer.from(request.headers.authorization || '');
    if (supplied.length !== expected.length || !timingSafeEqual(supplied, expected)) return reply(401, { error: 'Unauthorized.' });
    if (request.method !== 'POST' || request.url !== '/action') return reply(404, { error: 'Not found.' });
    let payload;
    try {
      payload = JSON.parse(await readBody(request));
    } catch {
      return reply(400, { error: 'Invalid JSON.' });
    }
    if (payload?.action !== 'focus') return reply(400, { error: 'Unknown action.' });
    const job = queue.then(() => focus(payload.conversation));
    queue = job.catch(() => {});
    try {
      reply(200, await job);
    } catch (error) {
      reply(200, { error: error.message || String(error) });
    }
  });
  bridge.attachTo(server);
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      resolve({
        SIMPLD_BROWSER_URL: `http://127.0.0.1:${port}`,
        SIMPLD_BROWSER_TOKEN: token,
        SIMPLD_BROWSER_CDP: `ws://127.0.0.1:${port}${bridge.path}`,
        SIMPLD_BROWSER_CDP_TOKEN: bridge.token,
      });
    });
  });
}

module.exports = { startBrowserControl, watchWindow };
