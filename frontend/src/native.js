// The desktop shell (src-tauri): null when the page runs in a plain browser.
// window.__SIMPLD__ is set by the shell before any page script runs, so the
// backend's port and token are known before the first fetch.
import { getVersion } from '@tauri-apps/api/app';
import { invoke } from '@tauri-apps/api/core';

const boot = typeof window !== 'undefined' ? window.__SIMPLD__ : undefined;
const DOWNLOADS = 'https://yashneil75.github.io/Simpld/downloads.html';
const CHECK_EVERY = 4 * 60 * 60 * 1000;

// "1.2.3" or "v1.2.3" → [1, 2, 3]; anything else (pre-releases included) → null.
export function parseVersion(text) {
  const match = /^v?(\d+)\.(\d+)\.(\d+)$/.exec(String(text ?? '').trim());
  return match ? match.slice(1).map(Number) : null;
}

export function isNewer(candidate, current) {
  const a = parseVersion(candidate);
  const b = parseVersion(current);
  if (!a || !b) return false;
  for (let i = 0; i < 3; i += 1) if (a[i] !== b[i]) return a[i] > b[i];
  return false;
}

// Updates: the newest GitHub release, checked at start and every few hours. A newer
// one shows as 'preview' with a button to the website's download page.
let updateStatus = { phase: 'idle' };
const listeners = new Set();

function publish(phase, fields = {}) {
  updateStatus = { currentVersion: updateStatus.currentVersion, checkedAt: updateStatus.checkedAt, phase, ...fields };
  listeners.forEach((listener) => listener(updateStatus));
}

async function checkForUpdates() {
  if (updateStatus.phase === 'checking') return;
  const currentVersion = updateStatus.currentVersion ?? await getVersion();
  updateStatus = { ...updateStatus, currentVersion };
  publish('checking');
  try {
    const response = await fetch('https://api.github.com/repos/yashneil75/Simpld/releases/latest', {
      headers: { Accept: 'application/vnd.github+json' },
      signal: AbortSignal.timeout(15000),
    });
    if (!response.ok) {
      throw new Error(response.status === 404
        ? 'No published GitHub release is available yet.'
        : `GitHub update check failed (${response.status}). Try again later.`);
    }
    const release = await response.json();
    const version = parseVersion(release.tag_name)?.join('.');
    if (!version || release.draft || release.prerelease) throw new Error('GitHub did not return a valid stable release.');
    publish(isNewer(version, currentVersion) ? 'preview' : 'current', { version, checkedAt: new Date().toISOString() });
  } catch (err) {
    publish('failed', { error: err.message });
  }
}

let started = false;
function startChecking() {
  if (started) return;
  started = true;
  void checkForUpdates();
  setInterval(() => void checkForUpdates(), CHECK_EVERY);
}

export const native = boot ? {
  backendPort: Number.isInteger(boot.backendPort) && boot.backendPort > 0 ? boot.backendPort : null,
  backendToken: boot.backendToken || '',
  platform: boot.platform,
  openFolder: () => invoke('open_folder'),
  // A .gguf file's path, or null when the person cancels.
  openModelFile: () => invoke('open_model_file'),
  // Resolves to an error message, or '' when the file opened.
  openPath: (target) => invoke('open_path', { target }),
  revealPath: (target) => invoke('reveal_path', { target }),
  openUrl: (url) => invoke('open_url', { url }),
  setTheme: (theme) => invoke('set_theme', { theme }),
  getKeepAwake: () => invoke('get_keep_awake'),
  setKeepAwake: (on) => invoke('set_keep_awake', { on }),
  checkForUpdates,
  openDownloads: () => invoke('open_url', { url: DOWNLOADS }),
  getUpdateStatus: async () => {
    startChecking();
    return updateStatus;
  },
  onUpdateStatus: (callback) => {
    listeners.add(callback);
    startChecking();
    return () => listeners.delete(callback);
  },
} : null;

// Links that would open a new window (target="_blank") open in the person's own browser.
if (native) {
  document.addEventListener('click', (event) => {
    const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
    if (!link || event.defaultPrevented) return;
    const url = new URL(link.href, window.location.href);
    if (!['http:', 'https:'].includes(url.protocol) || url.origin === window.location.origin) return;
    event.preventDefault();
    native.openUrl(url.href).catch(console.error);
  });
}
