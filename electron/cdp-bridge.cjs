'use strict';
/* A Chrome DevTools Protocol "browser" whose pages are only the browser panel's
 * tabs of one chat, driven through Electron's webContents.debugger.
 *
 * chrome-devtools-mcp (Puppeteer) connects to it as it would to Chrome, over a
 * WebSocket on 127.0.0.1 that needs a secret token. No remote-debugging port is
 * opened, so nothing else in the app (its own window, other chats' pages) can be
 * reached through it.
 *
 * Browser-level Target and Browser commands are answered here. Everything sent
 * to a page's session goes to that page's debugger, and the child sessions
 * (iframes, workers) the page's own auto-attach creates pass straight through.
 * Which chat's tabs are its pages changes with focus(): the old ones are
 * reported destroyed and the new ones created, as tabs closing and opening. */
const crypto = require('node:crypto');

const PATH = '/devtools/browser/simpld';
// Commands Puppeteer sends that this browser has no use for: answered quietly.
const QUIET = new Set(['Target.getDevToolsTarget', 'Autofill.enable', 'Autofill.setAddresses', 'Storage.getStorageKey']);

/* Typing. CDP's Input.dispatchKeyEvent and Input.insertText do nothing in a
 * webview that isn't the focused one, which a tab the AI works in usually isn't.
 * Electron's sendInputEvent reaches the page's focused field whatever has focus in
 * the window, so keys go that way, and the person's own focus stays where it is. */
const KEY_NAMES = {
  ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right', ' ': 'Space', CapsLock: 'Capslock',
};
const MODIFIER_BITS = [[1, 'alt'], [2, 'control'], [4, 'meta'], [8, 'shift']];

function typeInto(contents, method, params = {}) {
  const modifiers = MODIFIER_BITS.filter(([bit]) => (params.modifiers ?? 0) & bit).map(([, name]) => name);
  const chars = (text) => { for (const ch of String(text ?? '')) contents.sendInputEvent({ type: 'char', keyCode: ch, modifiers }); };
  if (method === 'Input.insertText') {
    chars(params.text);
    return {};
  }
  if (params.type === 'char') {
    chars(params.text);
    return {};
  }
  const keyCode = KEY_NAMES[params.key] ?? params.key ?? params.text;
  if (!keyCode || keyCode === 'Unidentified') return {};
  contents.sendInputEvent({ type: params.type === 'keyUp' ? 'keyUp' : 'keyDown', keyCode, modifiers });
  if (params.type === 'keyDown' && params.text) chars(params.text);
  return {};
}

/* A screenshot of what a tab shows. A tab out of sight (the panel hidden, or behind
 * the selected tab) may produce no new frames, and CDP's capture then waits for one;
 * Electron's capturePage takes the last painted frame at once. Screenshots of a
 * region or of the whole page still go to CDP. */
async function capture(contents, { format = 'png', quality } = {}) {
  const image = await contents.capturePage();
  const data = format === 'jpeg' ? image.toJPEG(Math.min(100, Math.max(0, quality ?? 80))) : image.toPNG();
  return { data: data.toString('base64') };
}

function createBridge({ WebSocketServer, openTab, closeTab, activateTab }) {
  const token = crypto.randomBytes(32).toString('hex');
  const pages = new Map(); // targetId -> { targetId, sessionId, contents, onMessage, onChange }
  const childOwner = new Map(); // a child session's id -> its page's targetId
  let client = null; // one connection at a time
  let discover = false;
  let autoAttach = false;

  const send = (message) => { if (client?.readyState === 1) client.send(JSON.stringify(message)); };
  const browserInfo = { targetId: 'simpld-browser', type: 'browser', title: '', url: '', attached: true, canAccessOpener: false };
  const infoOf = (page) => ({
    targetId: page.targetId, type: 'page', title: page.contents.getTitle(), url: page.contents.getURL(),
    attached: autoAttach, canAccessOpener: false, browserContextId: 'simpld-context',
  });
  const announce = (page) => {
    if (discover) send({ method: 'Target.targetCreated', params: { targetInfo: infoOf(page) } });
    if (autoAttach) send({ method: 'Target.attachedToTarget', params: { sessionId: page.sessionId, targetInfo: infoOf(page), waitingForDebugger: false } });
  };

  async function add(contents) {
    if (contents.isDestroyed() || [...pages.values()].some((page) => page.contents === contents)) return null;
    const dbg = contents.debugger;
    if (!dbg.isAttached()) dbg.attach('1.3');
    const { targetInfo } = await dbg.sendCommand('Target.getTargetInfo');
    // The tab keeps focus as far as its page can tell, while the person works elsewhere
    // in Simpld: keys the tools type land in the field they focused.
    await dbg.sendCommand('Emulation.setFocusEmulationEnabled', { enabled: true }).catch(() => {});
    const page = { targetId: targetInfo.targetId, sessionId: `simpld-${targetInfo.targetId}`, contents };
    page.onMessage = (_event, method, params, sessionId) => {
      if (method === 'Target.attachedToTarget') childOwner.set(params.sessionId, page.targetId);
      if (method === 'Target.detachedFromTarget') childOwner.delete(params.sessionId);
      send({ method, params, sessionId: sessionId || page.sessionId });
    };
    page.onChange = () => { if (discover) send({ method: 'Target.targetInfoChanged', params: { targetInfo: infoOf(page) } }); };
    page.onGone = () => remove(contents);
    dbg.on('message', page.onMessage);
    contents.on('page-title-updated', page.onChange);
    contents.on('did-navigate', page.onChange);
    contents.on('did-navigate-in-page', page.onChange);
    contents.once('destroyed', page.onGone);
    pages.set(page.targetId, page);
    announce(page);
    return page.targetId;
  }

  function remove(contents) {
    const page = [...pages.values()].find((item) => item.contents === contents);
    if (!page) return;
    pages.delete(page.targetId);
    for (const [session, owner] of childOwner) if (owner === page.targetId) childOwner.delete(session);
    if (!contents.isDestroyed()) {
      contents.debugger.removeListener('message', page.onMessage);
      contents.removeListener('page-title-updated', page.onChange);
      contents.removeListener('did-navigate', page.onChange);
      contents.removeListener('did-navigate-in-page', page.onChange);
      contents.removeListener('destroyed', page.onGone);
      // Undo what the tools set up (emulation, interception): the person keeps using this tab.
      try { contents.debugger.detach(); } catch { /* already detached */ }
    }
    send({ method: 'Target.detachedFromTarget', params: { sessionId: page.sessionId, targetId: page.targetId } });
    send({ method: 'Target.targetDestroyed', params: { targetId: page.targetId } });
  }

  // Make these tabs the browser's pages: the others go, the new ones come.
  async function show(list) {
    const keep = new Set(list);
    for (const page of [...pages.values()]) if (!keep.has(page.contents)) remove(page.contents);
    for (const contents of list) await add(contents);
  }

  const pageFor = (targetId) => {
    const page = pages.get(targetId);
    if (!page) throw new Error('No tab with that id.');
    return page;
  };

  async function browserCommand(method, params = {}) {
    switch (method) {
      case 'Browser.getVersion':
        return { protocolVersion: '1.3', product: `Chrome/${process.versions.chrome}`, revision: '', userAgent: '', jsVersion: process.versions.v8 };
      case 'Target.getBrowserContexts': return { browserContextIds: [] };
      case 'Target.setDiscoverTargets':
        discover = !!params.discover;
        if (discover) for (const page of pages.values()) send({ method: 'Target.targetCreated', params: { targetInfo: infoOf(page) } });
        return {};
      case 'Target.setAutoAttach':
        autoAttach = !!params.autoAttach;
        if (autoAttach) {
          for (const page of pages.values()) {
            send({ method: 'Target.attachedToTarget', params: { sessionId: page.sessionId, targetInfo: infoOf(page), waitingForDebugger: false } });
          }
        }
        return {};
      case 'Target.getTargets': return { targetInfos: [...pages.values()].map(infoOf) };
      case 'Target.getTargetInfo':
        return { targetInfo: params.targetId ? infoOf(pageFor(params.targetId)) : browserInfo };
      case 'Target.attachToTarget': return { sessionId: pageFor(params.targetId).sessionId };
      case 'Target.detachFromTarget': return {};
      case 'Target.createTarget': {
        const contents = await openTab(String(params.url || 'about:blank'), !!params.background);
        const targetId = await add(contents) ?? [...pages.values()].find((page) => page.contents === contents)?.targetId;
        if (!targetId) throw new Error('The new tab did not open.');
        return { targetId };
      }
      case 'Target.closeTarget':
        await closeTab(pageFor(params.targetId).contents);
        return { success: true };
      case 'Target.activateTarget':
        await activateTab(pageFor(params.targetId).contents);
        return {};
      case 'Target.createBrowserContext':
        throw new Error('Separate browser contexts are not available in Simpld’s browser.');
      case 'Browser.getWindowForTarget': return { windowId: 1, bounds: {} };
      case 'Browser.setDownloadBehavior':
      case 'Browser.setPermission':
      case 'Browser.grantPermissions':
      case 'Browser.resetPermissions':
        return {};
      default:
        throw new Error(`${method} is not available in Simpld’s browser.`);
    }
  }

  async function pageCommand(sessionId, method, params) {
    const owner = [...pages.values()].find((page) => page.sessionId === sessionId);
    if (owner) {
      if (method === 'Runtime.runIfWaitingForDebugger') return {};
      if (method === 'Page.bringToFront') { await activateTab(owner.contents); return {}; }
      if (method === 'Input.dispatchKeyEvent' || method === 'Input.insertText') return typeInto(owner.contents, method, params);
      if (method === 'Page.captureScreenshot' && !params?.clip && !params?.captureBeyondViewport) return capture(owner.contents, params);
      return owner.contents.debugger.sendCommand(method, params);
    }
    const page = pages.get(childOwner.get(sessionId));
    if (!page) throw new Error('That session is gone.');
    return page.contents.debugger.sendCommand(method, params, sessionId);
  }

  function attachTo(server) {
    const expected = Buffer.from(`Bearer ${token}`);
    const wss = new WebSocketServer({ noServer: true });
    server.on('upgrade', (request, socket, head) => {
      const supplied = Buffer.from(request.headers.authorization || '');
      if (new URL(request.url, 'http://x').pathname !== PATH || supplied.length !== expected.length || !crypto.timingSafeEqual(supplied, expected)) {
        socket.write('HTTP/1.1 401 Unauthorized\r\n\r\n');
        socket.destroy();
        return;
      }
      wss.handleUpgrade(request, socket, head, (ws) => connected(ws));
    });
    return wss;
  }

  function connected(socket) {
    client?.close();
    // A new connection starts on fresh debugger sessions: nothing the last one set up carries over.
    const tabs = [...pages.values()].map((page) => page.contents);
    tabs.forEach(remove);
    client = socket;
    discover = false;
    autoAttach = false;
    const ready = Promise.all(tabs.map((contents) => add(contents).catch(() => null)));
    socket.on('message', async (data) => {
      await ready;
      let message;
      try { message = JSON.parse(data); } catch { return; }
      const { id, method, params, sessionId } = message;
      const tag = sessionId ? { sessionId } : {};
      try {
        const result = sessionId ? await pageCommand(sessionId, method, params) : await browserCommand(method, params);
        send({ id, result: result ?? {}, ...tag });
      } catch (err) {
        if (!QUIET.has(method)) console.warn(`Simpld browser: ${method} failed: ${err.message}`);
        send({ id, error: { code: -32000, message: err.message }, ...tag });
      }
    });
    socket.on('close', () => { if (client === socket) client = null; });
  }

  return { token, path: PATH, show, add, remove, attachTo };
}

module.exports = { createBridge };
