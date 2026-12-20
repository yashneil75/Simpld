/* Electron main process: frameless window + Python backend sidecar.
 *
 * Dev:     vite on http://localhost:5173, backend from `python -m backend.app`.
 * Packaged: backend from the PyInstaller bundle in resources/backend/,
 *           frontend from frontend/dist/. No browser, no localhost tabs.
 *
 * The renderer reaches the backend over HTTP (see frontend/src/api.js; the
 * port arrives via --backend-port, exposed synchronously by preload.cjs) and
 * reaches Electron-only features (folder dialog, updates, theme) through
 * window.electron.
 */

const { app, BrowserWindow, dialog, ipcMain, nativeTheme, powerSaveBlocker, shell } = require('electron');
const { autoUpdater } = require('electron-updater');
const { randomBytes } = require('node:crypto');
const { spawn } = require('node:child_process');
const path = require('node:path');
const net = require('node:net');
const fs = require('node:fs');
const { latestRelease } = require('./github-release.cjs');
const { startBrowserControl, watchWindow } = require('./browser.cjs');

const isDev = !app.isPackaged;

// Single instance, like any real desktop app: a second launch just
// focuses the existing window instead of spawning a second backend.
const ownsInstance = app.requestSingleInstanceLock();
if (!ownsInstance) app.quit();

let backendProc = null;
let backendToken = '';
let backendPort = Number(process.env.SIMPLD_PORT || 8000);
let mainWindow = null;
let quitting = false;
let browserEnv = {};

function backendBin() {
  if (process.env.BACKEND_BIN) return process.env.BACKEND_BIN;
  if (!app.isPackaged) return null; // dev: use `python -m backend.app`
  const exe = process.platform === 'win32' ? 'simpld-backend.exe' : 'simpld-backend';
  const bundled = path.join(process.resourcesPath, 'backend', exe);
  if (fs.existsSync(bundled)) return bundled;
  // Fallback for unpacked/portable layouts.
  const sibling = path.join(path.dirname(app.getPath('exe')), 'backend', exe);
  if (fs.existsSync(sibling)) return sibling;
  return null;
}

function findFreePort(start) {
  return new Promise((resolve) => {
    const tryPort = (port) => {
      const srv = net.createServer();
      srv.once('error', () => tryPort(port + 1));
      srv.once('listening', () => srv.close(() => resolve(port)));
      srv.listen(port, '127.0.0.1');
    };
    tryPort(start);
  });
}

function backendHealth(port) {
  return fetch(`http://127.0.0.1:${port}/api/health`, { signal: AbortSignal.timeout(1000) })
    .then((r) => r.ok)
    .catch(() => false);
}

async function waitForBackend(port, timeoutMs = 45000) {
  const start = Date.now();
  for (;;) {
    if (await backendHealth(port)) return true;
    if (!backendProc || Date.now() - start > timeoutMs) return false;
    await new Promise((r) => setTimeout(r, 300));
  }
}

function startBackend(port) {
  const projectRoot = path.join(__dirname, '..');
  backendToken = randomBytes(32).toString('hex');
  const env = {
    ...process.env,
    SIMPLD_PORT: String(port),
    SIMPLD_WATCH_STDIN: '1',
    SIMPLD_BACKEND_TOKEN: backendToken,
    // Where the backend's browser tools reach the Browser panel (browser.cjs).
    ...browserEnv,
  };
  // The bundled `skills` CLI (unpacked from the asar so plain Node can read it too),
  // and Electron itself as a Node to run it with (ELECTRON_RUN_AS_NODE; Electron 45
  // ships Node 24, the CLI needs 22+). The RunAsNode fuse must stay on in packaged
  // builds for this. The backend checks that Node's version first; if it can't use
  // it, it runs the same file with a system `node`, then falls back to npx.
  const skillsCli = path.join(isDev ? projectRoot : path.join(process.resourcesPath, 'app.asar.unpacked'),
    'node_modules', 'skills', 'bin', 'cli.mjs');
  if (fs.existsSync(skillsCli)) {
    env.SIMPLD_SKILLS_CLI = skillsCli;
    env.SIMPLD_NODE = process.execPath;
  }
  // chrome-devtools-mcp, the browser tools (see browser.cjs), run the same way.
  const browserTools = path.join(isDev ? projectRoot : path.join(process.resourcesPath, 'app.asar.unpacked'),
    'node_modules', 'chrome-devtools-mcp', 'out', 'Default', 'gen', 'src', 'bin', 'chrome-devtools-mcp.js');
  if (fs.existsSync(browserTools)) {
    env.SIMPLD_BROWSER_MCP = browserTools;
    env.SIMPLD_NODE = process.execPath;
  }
  const bin = backendBin();
  const command = bin || (process.platform === 'win32' ? 'python' : 'python3');
  const args = bin ? [] : ['-m', 'backend.app'];
  console.log(`starting backend: ${[command, ...args].join(' ')}`);
  backendProc = spawn(command, args, {
    ...(bin ? {} : { cwd: projectRoot }),
    env,
    stdio: ['pipe', bin ? 'ignore' : 'inherit', bin ? 'ignore' : 'inherit'],
    windowsHide: true,
  });
  backendProc.once('close', () => { backendProc = null; });
  backendProc.on('error', (err) => console.error('backend failed to start:', err));
  backendProc.stdin.on('error', (err) => {
    if (err.code !== 'EPIPE') console.error('backend stdin failed:', err);
  });
}

// Caption-button glyphs must contrast with the page behind them (--ink-2).
function titleBarOverlay() {
  return { color: '#00000000', symbolColor: nativeTheme.shouldUseDarkColors ? '#e4e4e7' : '#27272a', height: 40 };
}

function applyTheme() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  mainWindow.setBackgroundColor(nativeTheme.shouldUseDarkColors ? '#0d0d0d' : '#ececec');
  if (process.platform === 'win32') mainWindow.setTitleBarOverlay(titleBarOverlay());
}

// The renderer's Settings → Theme choice. themeSource also drives the page's
// prefers-color-scheme, so "system" keeps following the OS.
ipcMain.handle('theme:set', (_event, theme) => {
  nativeTheme.themeSource = ['light', 'dark'].includes(theme) ? theme : 'system';
  applyTheme();
});
nativeTheme.on('updated', applyTheme);

function createWindow(port) {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 800,
    // Below 720px the stylesheet hides the sidebar, leaving no way to reach
    // chats or settings, so never let the window get that narrow.
    minWidth: 760,
    minHeight: 520,
    // Hidden title bar with native caption buttons: the web page keeps drawing
    // its own header (TopBar/SettingsPage), -webkit-app-region strips give the
    // native drag, and Windows paints the system minimize/maximize/close
    // buttons in the header's top-right. The overlay color matches --bg so the
    // native strip blends into the pane instead of reading as a separate bar.
    titleBarStyle: 'hidden',
    ...(process.platform === 'win32' ? { titleBarOverlay: titleBarOverlay() } : {}),
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#0d0d0d' : '#ececec',
    icon: path.join(__dirname, '..', 'Logo.png'),
    show: false, // show when ready, no white flash
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      // Sync channel for the backend port; preload parses this. Keeps the
      // file:// renderer working with zero race (no executeJavaScript timing).
      additionalArguments: [`--backend-port=${port}`, `--backend-token=${backendToken}`],
      // The Browser panel's page is a <webview>; browser.cjs locks down every one.
      webviewTag: true,
    },
  });
  watchWindow(mainWindow);

  mainWindow.webContents.on('will-navigate', (event) => event.preventDefault());
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (['https:', 'http:'].includes(new URL(url).protocol)) {
      shell.openExternal(url).catch(console.error);
    }
    return { action: 'deny' };
  });
  mainWindow.once('ready-to-show', () => mainWindow.show());

  if (isDev) {
    mainWindow.loadURL('http://localhost:5173');
  } else {
    mainWindow.loadFile(path.join(__dirname, '..', 'frontend', 'dist', 'index.html'));
  }

  mainWindow.on('closed', () => { mainWindow = null; });
  // Zoom shortcuts: Electron has no default menu/accelerators, so Ctrl/Cmd
  // +/-/0 do nothing unless we handle them here. Also covers the numpad.
  mainWindow.webContents.on('before-input-event', (event, input) => {
    if (input.type !== 'keyDown') return;
    if (!(input.control || input.meta)) return;
    const wc = mainWindow.webContents;
    const key = input.key;
    if (key === '=' || key === '+' || key === 'Add') {
      wc.setZoomFactor(Math.min(3, Math.round((wc.getZoomFactor() + 0.1) * 10) / 10));
      event.preventDefault();
    } else if (key === '-' || key === 'Subtract') {
      wc.setZoomFactor(Math.max(0.25, Math.round((wc.getZoomFactor() - 0.1) * 10) / 10));
      event.preventDefault();
    } else if (key === '0' || key === 'NumPad0') {
      wc.setZoomFactor(1.0);
      event.preventDefault();
    }
  });
}

// Since Electron 43 the dialog opens in Downloads unless given a defaultPath (the OS
// no longer remembers the last folder), so remember it ourselves for this session.
let lastFolderParent;
ipcMain.handle('dialog:open-folder', async () => {
  const res = await dialog.showOpenDialog(mainWindow, {
    properties: ['openDirectory'],
    ...(lastFolderParent ? { defaultPath: lastFolderParent } : {}),
  });
  if (res.canceled || res.filePaths.length === 0) return null;
  lastFolderParent = path.dirname(res.filePaths[0]);
  return res.filePaths[0];
});

// File explorer panel: open a file in its default app, or show it in the
// system file manager. Paths must be absolute.
ipcMain.handle('files:open', async (_event, target) => {
  if (typeof target !== 'string' || !path.isAbsolute(target)) return 'Invalid path.';
  return shell.openPath(target);
});
ipcMain.handle('files:reveal', (_event, target) => {
  if (typeof target === 'string' && path.isAbsolute(target)) shell.showItemInFolder(target);
});

let updateStatus = { phase: 'idle', currentVersion: app.getVersion() };

function publishUpdate(phase, fields = {}) {
  updateStatus = { currentVersion: app.getVersion(), checkedAt: updateStatus.checkedAt, phase, ...fields };
  mainWindow?.webContents.send('update:status', updateStatus);
}

async function checkForUpdates() {
  if (['checking', 'available', 'downloading', 'ready'].includes(updateStatus.phase)) return;
  publishUpdate('checking');
  try {
    if (isDev) {
      const release = await latestRelease(app.getVersion());
      publishUpdate(release.newer ? 'preview' : 'current', {
        version: release.version, checkedAt: new Date().toISOString(),
      });
      return;
    }
    const result = await autoUpdater.checkForUpdates();
    if (result === null && updateStatus.phase === 'checking') {
      publishUpdate('failed', { error: 'Updates are available in packaged builds.' });
    }
  } catch (err) {
    publishUpdate('failed', { error: err.message });
  }
}

ipcMain.handle('update:status', () => updateStatus);
ipcMain.handle('update:check', checkForUpdates);
ipcMain.handle('update:releases', () => shell.openExternal('https://github.com/yashneil75/Simpld/releases/latest'));
ipcMain.handle('update:install', () => {
  if (updateStatus.phase === 'ready') autoUpdater.quitAndInstall();
});

// Keep computer awake (the app menu's switch): while it's on, the computer
// doesn't go to sleep with Simpld open, so long answers, downloads and
// background programs keep going. The screen may still turn off. Remembered in
// userData/keep-awake.json and applied again at start.
let awakeBlocker = null;
const awakeFile = () => path.join(app.getPath('userData'), 'keep-awake.json');

function keepAwake(on) {
  if (on && awakeBlocker == null) awakeBlocker = powerSaveBlocker.start('prevent-app-suspension');
  if (!on && awakeBlocker != null) {
    powerSaveBlocker.stop(awakeBlocker);
    awakeBlocker = null;
  }
  return awakeBlocker != null;
}

ipcMain.handle('awake:get', () => awakeBlocker != null);
ipcMain.handle('awake:set', (_event, on) => {
  const now = keepAwake(on === true);
  try {
    fs.writeFileSync(awakeFile(), JSON.stringify({ on: now }));
  } catch (err) {
    console.error('could not save keep-awake:', err);
  }
  return now;
});

app.on('second-instance', () => {
  if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  }
});

if (ownsInstance) app.whenReady().then(async () => {
  try {
    keepAwake(JSON.parse(fs.readFileSync(awakeFile(), 'utf8')).on === true);
  } catch { /* Never set, or unreadable: stay off. */ }
  browserEnv = await startBrowserControl(() => mainWindow);
  if (!(isDev && process.env.SIMPLD_PORT && await backendHealth(backendPort))) {
    backendPort = await findFreePort(backendPort);
    startBackend(backendPort);
    if (!(await waitForBackend(backendPort))) console.error('backend did not become healthy in time');
  }
  createWindow(backendPort);

  // Auto-update from GitHub Releases (published by the release workflow).
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.allowPrerelease = false;
  autoUpdater.allowDowngrade = false;
  autoUpdater.on('update-available', (info) => publishUpdate('available', { version: info.version, checkedAt: new Date().toISOString() }));
  autoUpdater.on('update-not-available', () => publishUpdate('current', { checkedAt: new Date().toISOString() }));
  autoUpdater.on('download-progress', (info) => publishUpdate('downloading', {
    version: updateStatus.version, progress: Math.round(info.percent),
  }));
  autoUpdater.on('update-downloaded', (info) => publishUpdate('ready', { version: info.version }));
  autoUpdater.on('error', (err) => publishUpdate('failed', { error: err.message }));
  void checkForUpdates();
  const updateTimer = setInterval(() => void checkForUpdates(), 4 * 60 * 60 * 1000);
  updateTimer.unref();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow(backendPort);
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});

app.on('will-quit', (event) => {
  if (!backendProc) return;
  event.preventDefault();
  if (quitting) return;
  quitting = true;
  const child = backendProc;
  const timer = setTimeout(() => child.kill(), 8000);
  child.once('close', () => {
    clearTimeout(timer);
    app.quit();
  });
  child.stdin.end();
});
