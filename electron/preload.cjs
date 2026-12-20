// Preload bridge: safe Electron APIs exposed to the React renderer as
// window.electron. The renderer never gets full node access.
const { contextBridge, ipcRenderer } = require('electron');

// Passed by main.cjs via webPreferences.additionalArguments. Synchronous, so
// the file:// renderer knows the backend port before its first fetch.
function getArgument(name) {
  const prefix = `--${name}=`;
  return process.argv.find((arg) => arg.startsWith(prefix))?.slice(prefix.length);
}

const port = Number(getArgument('backend-port'));

contextBridge.exposeInMainWorld('electron', {
  backendPort: Number.isInteger(port) && port > 0 ? port : null,
  backendToken: getArgument('backend-token'),
  platform: process.platform,
  openFolder: () => ipcRenderer.invoke('dialog:open-folder'),
  openPath: (target) => ipcRenderer.invoke('files:open', target),
  revealPath: (target) => ipcRenderer.invoke('files:reveal', target),
  checkForUpdates: () => ipcRenderer.invoke('update:check'),
  openReleases: () => ipcRenderer.invoke('update:releases'),
  installUpdate: () => ipcRenderer.invoke('update:install'),
  getUpdateStatus: () => ipcRenderer.invoke('update:status'),
  setTheme: (theme) => ipcRenderer.invoke('theme:set', theme),
  // Keep computer awake: true/false, resolves to whether it is now on.
  getKeepAwake: () => ipcRenderer.invoke('awake:get'),
  setKeepAwake: (on) => ipcRenderer.invoke('awake:set', on),
  // Each chat has its own browser: forget a deleted chat's, and at start every
  // browser whose chat is gone.
  forgetBrowser: (conversation) => ipcRenderer.invoke('browser:forget', conversation),
  pruneBrowsers: (conversations) => ipcRenderer.invoke('browser:prune', conversations),
  // The AI's browser tools ask for a chat's browser when it isn't open yet.
  onBrowserOpen: (callback) => {
    const listener = (_event, conversation) => callback(conversation);
    ipcRenderer.on('browser:open', listener);
    return () => ipcRenderer.removeListener('browser:open', listener);
  },
  // A chat's tabs: the saved ones to open with, and each tab's webview once attached.
  browserTabs: (conversation) => ipcRenderer.invoke('browser:tabs', conversation),
  browserTabClosed: (conversation, tab) => ipcRenderer.invoke('browser:tab-closed', conversation, tab),
  browserTabSelected: (conversation, tab) => ipcRenderer.invoke('browser:tab-selected', conversation, tab),
  // The AI opens, closes and switches tabs: (conversation, tab, url, background).
  onBrowserTab: (callback) => {
    const listeners = {
      'browser:new-tab': (_event, conversation, tab, url, background) => callback('new', conversation, tab, url, background),
      'browser:close-tab': (_event, conversation, tab) => callback('close', conversation, tab),
      'browser:select-tab': (_event, conversation, tab) => callback('select', conversation, tab),
    };
    for (const [name, listener] of Object.entries(listeners)) ipcRenderer.on(name, listener);
    return () => { for (const [name, listener] of Object.entries(listeners)) ipcRenderer.removeListener(name, listener); };
  },
  onUpdateStatus: (callback) => {
    const listener = (_event, status) => callback(status);
    ipcRenderer.on('update:status', listener);
    return () => ipcRenderer.removeListener('update:status', listener);
  },
});
