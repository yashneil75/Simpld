/* The browser panel the AI can drive: one browser per chat.
 *
 * Each chat's page lives in a <webview> in the renderer's Browser panel, in a
 * session of its own (persist:simpld-chat-<chat id>): its cookies and sign-ins
 * are shared with no other chat, nor with the app or the person's other
 * browsers. Its history is saved here (browser-history/<chat id>.json in the
 * app's data folder) and restored when the chat's browser opens again.
 *
 * The backend's browser tools reach a chat's browser through a small HTTP
 * endpoint on 127.0.0.1 that only the backend knows the token for
 * (SIMPLD_BROWSER_URL / SIMPLD_BROWSER_TOKEN). Each action is done here, in the
 * main process, on the webview's webContents: page reading runs in an isolated
 * JavaScript world the page's own scripts cannot touch, and clicks and typing
 * are real input events.
 */

const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { randomBytes, timingSafeEqual } = require('node:crypto');
const { app, ipcMain, session } = require('electron');

const PARTITION_PREFIX = 'persist:simpld-chat-';
const PARTITION = /^persist:simpld-chat-(\d{1,12})$/;
const ISOLATED_WORLD = 1027;
const SNAPSHOT_CHARS = 12000;
// 720p in either orientation, as backend/images.py sizes pictures.
const LONG_SIDE = 1280;
const SHORT_SIDE = 720;
const ATTACH_TIMEOUT = 15000;
const LOAD_TIMEOUT = 20000;
const HISTORY_ENTRIES = 50;   // most history entries kept per chat
// A sign-in's session cookie lasts this long, like a browser that reopens its tabs.
const SESSION_COOKIE_SECONDS = 30 * 24 * 60 * 60;

const guests = new Map();     // chat id -> its webview's webContents
const restoring = new Map();  // chat id -> history to restore into its attaching webview
let waiters = [];             // { chat, resolve } waiting for a chat's webview to attach
let windowGetter = () => null;

const chatId = (value) => (Number.isSafeInteger(Number(value)) && Number(value) > 0 ? String(Number(value)) : null);
const historyDir = () => path.join(app.getPath('userData'), 'browser-history');
const historyFile = (chat) => path.join(historyDir(), `${chat}.json`);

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

function saveHistory(chat, contents) {
  const history = contents.navigationHistory;
  const entries = history.getAllEntries()
    .map(({ url, title }) => ({ url, title }))
    .filter((entry) => entry.url && entry.url !== 'about:blank' && allowedUrl(entry.url));
  if (!entries.length) return;
  const active = contents.getURL();
  const kept = entries.slice(-HISTORY_ENTRIES);
  const index = Math.max(0, kept.findLastIndex((entry) => entry.url === active));
  fs.mkdirSync(historyDir(), { recursive: true });
  fs.writeFileSync(historyFile(chat), JSON.stringify({ index, entries: kept }));
  // Cookies reach disk on a timer; write them now, so a crash keeps the sign-ins too.
  contents.session.cookies.flushStore().catch(() => {});
}

// A chat's saved history, or null.
function savedHistory(chat) {
  let saved;
  try {
    saved = JSON.parse(fs.readFileSync(historyFile(chat), 'utf8'));
  } catch {
    return null;
  }
  const entries = (saved?.entries || []).filter((entry) => typeof entry?.url === 'string' && allowedUrl(entry.url));
  if (!entries.length) return null;
  return { index: Math.min(Math.max(0, saved.index | 0), entries.length - 1), entries };
}

/* Put a chat's saved history back in its new webview, on the page it was on.
 * Electron restores history only into a webview that has loaded nothing, so
 * such a webview attaches without its blank first page (see watchWindow). */
async function restoreHistory(chat, contents, saved) {
  const { index, entries } = saved;
  try {
    await contents.navigationHistory.restore({ index, entries });
  } catch (error) {
    // No history to go back through, but the chat's page is back.
    console.warn(`Simpld browser: chat ${chat}'s history was not restored:`, error.message);
    await contents.loadURL(entries[index].url).catch(() => {});
  }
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

/* Called for the main window: keep every webview locked down, and remember each
 * chat's one when it attaches. */
function watchWindow(win) {
  const contents = win.webContents;
  contents.on('will-attach-webview', (event, webPreferences, params) => {
    // The renderer may only ever create chat browsers, each in its chat's session.
    delete webPreferences.preload;
    webPreferences.nodeIntegration = false;
    webPreferences.nodeIntegrationInSubFrames = false;
    webPreferences.contextIsolation = true;
    webPreferences.sandbox = true;
    webPreferences.webSecurity = true;
    if (!PARTITION.test(params.partition || '') || (params.src && !allowedUrl(params.src))) {
      event.preventDefault();
      return;
    }
    webPreferences.partition = params.partition;
    // A chat with pages to come back to starts with none, so they can be restored.
    const chat = PARTITION.exec(params.partition)[1];
    const saved = savedHistory(chat);
    restoring.delete(chat);
    if (saved) {
      restoring.set(chat, saved);
      delete params.src;
    }
  });
  contents.on('did-attach-webview', (_event, attached) => {
    const chat = chatOf(attached);
    if (!chat) {
      attached.close?.();
      return;
    }
    guests.set(chat, attached);
    keepSessionCookies(attached.session);
    // Links that open a new window open in the panel instead.
    attached.setWindowOpenHandler(({ url }) => {
      if (allowedUrl(url)) attached.loadURL(url).catch(() => {});
      return { action: 'deny' };
    });
    attached.on('will-navigate', (event, url) => { if (!allowedUrl(url)) event.preventDefault(); });
    let timer;
    const save = () => {
      clearTimeout(timer);
      timer = setTimeout(() => { if (!attached.isDestroyed()) { try { saveHistory(chat, attached); } catch { /* best effort */ } } }, 300);
    };
    attached.on('did-navigate', save);
    attached.on('did-navigate-in-page', save);
    attached.on('page-title-updated', save);
    attached.once('destroyed', () => { if (guests.get(chat) === attached) guests.delete(chat); });
    // Hand the webview to any browser tool waiting for it once it has a page:
    // the chat's own pages, restored, or its blank first page.
    const ready = () => {
      const waiting = waiters.filter((waiter) => waiter.chat === chat);
      waiters = waiters.filter((waiter) => waiter.chat !== chat);
      waiting.forEach((waiter) => waiter.resolve(attached));
    };
    const saved = restoring.get(chat);
    restoring.delete(chat);
    if (saved) restoreHistory(chat, attached, saved).catch(() => {}).finally(ready);
    else attached.once('dom-ready', ready);
  });
}

// A chat's webview, asking the window to open it first if it isn't there yet.
async function page(conversation) {
  const chat = chatId(conversation);
  if (!chat) throw new Error('The browser belongs to a chat: send a message first.');
  const existing = guests.get(chat);
  if (existing && !existing.isDestroyed() && !waiters.some((waiter) => waiter.chat === chat)) return existing;
  const win = windowGetter();
  if (!win || win.isDestroyed()) throw new Error('The Simpld window is closed.');
  const attached = new Promise((resolve, reject) => {
    const waiter = { chat, resolve: (contents) => { clearTimeout(timer); resolve(contents); } };
    const timer = setTimeout(() => {
      waiters = waiters.filter((item) => item !== waiter);
      reject(new Error('The browser panel did not open.'));
    }, ATTACH_TIMEOUT);
    waiters.push(waiter);
  });
  win.webContents.send('browser:open', Number(chat));
  return attached;
}

// Forget a deleted chat's browser: its sign-ins, cache and history.
async function forget(chat) {
  fs.rmSync(historyFile(chat), { force: true });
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
ipcMain.handle('browser:prune', (_event, live) => {
  if (!Array.isArray(live)) return;
  const keep = new Set(live.map(chatId).filter(Boolean));
  for (const file of fs.existsSync(historyDir()) ? fs.readdirSync(historyDir()) : []) {
    const chat = /^(\d+)\.json$/.exec(file)?.[1];
    if (chat && !keep.has(chat)) fs.rmSync(path.join(historyDir(), file), { force: true });
  }
  const partitions = path.join(app.getPath('userData'), 'Partitions');
  for (const folder of fs.existsSync(partitions) ? fs.readdirSync(partitions) : []) {
    const chat = /^simpld-chat-(\d+)$/.exec(folder)?.[1];
    if (chat && !keep.has(chat) && !guests.has(chat)) {
      fs.rm(path.join(partitions, folder), { recursive: true, force: true }, () => {});
    }
  }
});

const run = (contents, code) => contents.executeJavaScriptInIsolatedWorld(ISOLATED_WORLD, [{ code }]);

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Wait for a navigation the last action started, if any, to finish.
async function settle(contents, ms = 600) {
  await sleep(ms);
  if (!contents.isLoading()) return;
  await Promise.race([
    new Promise((resolve) => contents.once('did-stop-loading', resolve)),
    sleep(LOAD_TIMEOUT),
  ]);
  await sleep(200);
}

/* Reads the page as text: headings, text, and every control with a ref
 * ("e12") that browser_click and browser_type take. Runs in the isolated world. */
const SNAPSHOT = `(() => {
  const MAX = ${SNAPSHOT_CHARS};
  for (const el of document.querySelectorAll('[data-simpld-ref]')) el.removeAttribute('data-simpld-ref');
  const ROLES = new Set(['button', 'link', 'checkbox', 'radio', 'tab', 'menuitem', 'option', 'switch',
    'combobox', 'textbox', 'searchbox', 'slider', 'menuitemcheckbox', 'menuitemradio', 'treeitem']);
  const SKIP = new Set(['script', 'style', 'noscript', 'template', 'svg', 'canvas', 'iframe', 'head']);
  const lines = [];
  let size = 0, next = 0, cut = false, prefix = '';
  const clean = (text, limit) => String(text || '').replace(/\\s+/g, ' ').trim().slice(0, limit);
  const emit = (line) => {
    if (cut) return;
    line = prefix + line;
    prefix = '';
    if (size + line.length > MAX) { cut = true; return; }
    lines.push(line); size += line.length + 1;
  };
  const hidden = (el) => {
    const style = getComputedStyle(el);
    return style.display === 'none' || style.visibility === 'hidden' || el.hidden || el.getAttribute('aria-hidden') === 'true';
  };
  const boxed = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const kind = (el) => {
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role');
    if (role && ROLES.has(role)) return role;
    if (tag === 'a' && el.hasAttribute('href')) return 'link';
    if (tag === 'button' || tag === 'summary') return 'button';
    if (tag === 'select') return 'select';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      const type = (el.type || 'text').toLowerCase();
      if (type === 'hidden') return null;
      if (['button', 'submit', 'reset', 'image'].includes(type)) return 'button';
      if (type === 'checkbox' || type === 'radio') return type;
      return 'textbox';
    }
    if (el.isContentEditable && el.hasAttribute('contenteditable')) return 'textbox';
    return null;
  };
  const field = (el) => ['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName);
  const name = (el) => clean(el.getAttribute('aria-label') || el.getAttribute('title')
    || (field(el) ? el.labels?.[0]?.innerText : el.innerText)
    || el.getAttribute('placeholder') || el.querySelector?.('img[alt]')?.getAttribute('alt')
    || el.getAttribute('alt') || el.getAttribute('name')
    || (el.tagName === 'INPUT' && ['submit', 'button'].includes(el.type) ? el.value : '')
    || (el.tagName === 'A' ? el.getAttribute('href') : ''), 100);
  const walk = (el) => {
    if (cut || !(el instanceof Element)) return;
    const tag = el.tagName.toLowerCase();
    if (SKIP.has(tag) || hidden(el)) return;
    const control = kind(el);
    if (control) {
      if (!boxed(el)) return;
      const ref = 'e' + (++next);
      el.setAttribute('data-simpld-ref', ref);
      let extra = '';
      if (control === 'textbox' || control === 'select' || control === 'combobox') {
        const value = control === 'select' ? el.options[el.selectedIndex]?.text : (el.value ?? el.innerText);
        if (value) extra += ' value="' + clean(value, 80) + '"';
        if (el.getAttribute('placeholder')) extra += ' placeholder="' + clean(el.getAttribute('placeholder'), 60) + '"';
      }
      if ((control === 'checkbox' || control === 'radio') && el.checked) extra += ' checked';
      if (el.disabled) extra += ' disabled';
      emit('[' + ref + '] ' + control + ' "' + name(el) + '"' + extra);
      return;
    }
    if (/^h[1-6]$/.test(tag)) {
      // A heading that holds a link or button (a search result's title) keeps its refs.
      if (!el.querySelector('a[href], button, [role="link"], [role="button"]')) {
        const text = clean(el.innerText, 200);
        if (text) emit('#'.repeat(+tag[1]) + ' ' + text);
        return;
      }
      prefix = '#'.repeat(+tag[1]) + ' ';
    }
    if (tag === 'img') { const alt = clean(el.getAttribute('alt'), 100); if (alt && boxed(el)) emit('image "' + alt + '"'); return; }
    for (const child of el.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) {
        const text = clean(child.textContent, 400);
        if (text) emit(text);
      } else {
        walk(child);
      }
    }
  };
  walk(document.body || document.documentElement);
  prefix = '';
  return {
    url: location.href, title: document.title, page: lines.join('\\n'), truncated: cut,
    scroll: { y: Math.round(scrollY), height: document.documentElement.scrollHeight, viewport: innerHeight },
  };
})()`;

async function snapshot(contents) {
  const result = await run(contents, SNAPSHOT);
  const { scroll } = result;
  delete result.scroll;
  if (scroll.height > scroll.viewport) {
    result.position = `Scrolled ${scroll.y}px of ${Math.max(0, scroll.height - scroll.viewport)}px`;
  }
  if (result.truncated) result.note = 'The page text was cut short. Scroll or use browser_screenshot to see more.';
  else delete result.truncated;
  return result;
}

// The middle of the element with this ref, scrolled into view, in page pixels.
async function locate(contents, ref) {
  if (!/^e\d{1,6}$/.test(ref)) throw new Error('ref must look like e12, from the latest page text.');
  const box = await run(contents, `(() => {
    const el = document.querySelector('[data-simpld-ref="${ref}"]');
    if (!el) return null;
    el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
    const r = el.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height };
  })()`);
  if (!box) throw new Error(`No element ${ref} on the page now. Read the page again (browser_snapshot) for current refs.`);
  if (!box.w || !box.h) throw new Error(`Element ${ref} is not visible.`);
  return { x: Math.round(box.x), y: Math.round(box.y) };
}

/* Real input events can go astray: while the Simpld window is in the background
 * (the person is in another app) a page may never receive them. So each action
 * watches for its event to arrive (a listener in the isolated world, which sees
 * the page's DOM events) and, when it doesn't, does the same through the DOM. */
const element = (ref) => `document.querySelector('[data-simpld-ref="${ref}"]')`;

async function watch(contents, ref, type, test = 'true') {
  await run(contents, `(() => {
    const el = ${element(ref)};
    window.__simpldSeen = false;
    const listener = (event) => {
      if (event.isTrusted && (!el || el.contains(event.target) || event.target === document.activeElement) && (${test})) {
        window.__simpldSeen = true;
      }
    };
    document.addEventListener('${type}', listener, { capture: true, once: false });
    window.__simpldStop = () => document.removeEventListener('${type}', listener, { capture: true });
  })()`);
}

async function arrived(contents) {
  await sleep(60);
  return run(contents, '(() => { const seen = window.__simpldSeen; window.__simpldStop?.(); return seen; })()');
}

async function click(contents, ref) {
  const { x, y } = await locate(contents, ref);
  contents.focus();
  await watch(contents, ref, 'click');
  contents.sendInputEvent({ type: 'mouseMove', x, y });
  contents.sendInputEvent({ type: 'mouseDown', x, y, button: 'left', clickCount: 1 });
  contents.sendInputEvent({ type: 'mouseUp', x, y, button: 'left', clickCount: 1 });
  if (!(await arrived(contents))) await run(contents, `${element(ref)}?.click()`);
}

async function typeInto(contents, ref, text) {
  await click(contents, ref);
  // Replace what the field holds, as a person selecting it all and typing would.
  await run(contents, `(() => {
    const el = ${element(ref)};
    if (!el) return;
    el.focus();
    if (typeof el.select === 'function') el.select();
    else if (el.isContentEditable) document.getSelection().selectAllChildren(el);
  })()`);
  contents.insertText(text);
  await sleep(60);
  // If the text never arrived, set it the way a page's own scripts expect a
  // person's typing to (the native setter, then input and change events).
  await run(contents, `(() => {
    const el = ${element(ref)};
    const text = ${JSON.stringify(text)};
    if (!el) return;
    if (el.isContentEditable) {
      if (el.innerText !== text) { el.innerText = text; el.dispatchEvent(new InputEvent('input', { bubbles: true })); }
      return;
    }
    if (el.value === text) return;
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, text);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  })()`);
}

async function pressEnter(contents, ref) {
  // In a form, Enter sends the form: do that directly, as the browser would.
  const submitted = await run(contents, `(() => {
    const el = ${element(ref)};
    if (!el?.form || el.tagName === 'TEXTAREA') return false;
    el.form.requestSubmit();
    return true;
  })()`);
  if (submitted) return;
  await watch(contents, ref, 'keydown', "event.key === 'Enter'");
  contents.sendInputEvent({ type: 'keyDown', keyCode: 'Enter' });
  contents.sendInputEvent({ type: 'char', keyCode: '\r' });
  contents.sendInputEvent({ type: 'keyUp', keyCode: 'Enter' });
  if (await arrived(contents)) return;
  // Enter never reached the page: send the field's form, or a key event the page can see.
  await run(contents, `(() => {
    const el = ${element(ref)};
    if (!el) return;
    if (el.form) { el.form.requestSubmit(); return; }
    for (const type of ['keydown', 'keypress', 'keyup']) {
      el.dispatchEvent(new KeyboardEvent(type, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
    }
  })()`);
}

async function screenshot(contents) {
  // A page Chromium isn't painting never yields a frame: give up rather than hold the queue.
  let image = await Promise.race([
    contents.capturePage(undefined, { stayHidden: true }),
    sleep(10_000).then(() => { throw new Error('The browser could not take a screenshot just now. Try browser_snapshot instead.'); }),
  ]);
  const { width, height } = image.getSize();
  const scale = Math.min(1, LONG_SIDE / Math.max(width, height), SHORT_SIDE / Math.min(width, height));
  if (scale < 1) image = image.resize({ width: Math.round(width * scale), height: Math.round(height * scale), quality: 'good' });
  if (image.isEmpty()) throw new Error('The browser panel has nothing to show yet.');
  return `data:image/jpeg;base64,${image.toJPEG(85).toString('base64')}`;
}

async function perform(action, args, conversation) {
  const contents = await page(conversation);
  switch (action) {
    case 'navigate': {
      const url = String(args.url || '').trim();
      if (url === 'back' || url === 'forward') {
        const history = contents.navigationHistory;
        if (url === 'back' ? !history.canGoBack() : !history.canGoForward()) throw new Error(`There is no page to go ${url} to.`);
        if (url === 'back') history.goBack(); else history.goForward();
        await settle(contents);
        break;
      }
      if (!allowedUrl(url)) throw new Error('Give a full http:// or https:// address, or "back".');
      try {
        await Promise.race([contents.loadURL(url), sleep(LOAD_TIMEOUT)]);
      } catch (error) {
        // A redirect aborts the first load; anything else is a real failure.
        if (error.code !== 'ERR_ABORTED') throw new Error(`The page did not load: ${error.code || error.message}`);
      }
      await settle(contents, 300);
      break;
    }
    case 'snapshot':
      break;
    case 'click':
      await click(contents, String(args.ref || ''));
      await settle(contents);
      break;
    case 'type': {
      const ref = String(args.ref || '');
      await typeInto(contents, ref, String(args.text ?? ''));
      if (args.submit) await pressEnter(contents, ref);
      await settle(contents, args.submit ? 800 : 200);
      break;
    }
    case 'scroll': {
      const direction = String(args.direction || 'down');
      const amounts = { down: [0, 0.8], up: [0, -0.8], right: [0.8, 0], left: [-0.8, 0] };
      if (!amounts[direction]) throw new Error('direction must be up, down, left or right.');
      const [dx, dy] = amounts[direction];
      await run(contents, `window.scrollBy(${dx} * innerWidth, ${dy} * innerHeight)`);
      await sleep(250);
      break;
    }
    case 'screenshot': {
      const image = await screenshot(contents);
      return { url: contents.getURL(), title: contents.getTitle(), images: [image] };
    }
    default:
      throw new Error(`Unknown browser action: ${action}`);
  }
  return snapshot(contents);
}

function readBody(request) {
  return new Promise((resolve, reject) => {
    let body = '';
    request.setEncoding('utf8');
    request.on('data', (chunk) => {
      body += chunk;
      if (body.length > 1_000_000) { reject(new Error('Request too large.')); request.destroy(); }
    });
    request.on('end', () => resolve(body));
    request.on('error', reject);
  });
}

/* Start the endpoint the backend's browser tools call. Resolves to the env vars
 * to hand the backend. */
function startBrowserControl(getWindow) {
  windowGetter = getWindow;
  const token = randomBytes(32).toString('hex');
  const expected = Buffer.from(`Bearer ${token}`);
  // One action at a time: two agents' clicks must not interleave.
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
    const job = queue.then(() => perform(payload.action, payload.arguments || {}, payload.conversation));
    queue = job.catch(() => {});
    try {
      reply(200, await job);
    } catch (error) {
      reply(200, { error: error.message || String(error) });
    }
  });
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => {
      resolve({ SIMPLD_BROWSER_URL: `http://127.0.0.1:${server.address().port}`, SIMPLD_BROWSER_TOKEN: token });
    });
  });
}

module.exports = { startBrowserControl, watchWindow };
