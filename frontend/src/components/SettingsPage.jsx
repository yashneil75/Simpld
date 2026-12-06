import { useEffect, useRef, useState } from 'react';
import { api, desktop } from '../api.js';
import { BACK, GEAR, PLUG, SEARCH, SKILL } from './icons.jsx';

const groups = [['Preferences', ['General']], ['AI', ['Models']], ['App', ['Updates']]];
// What each tab is called on screen.
const tabTitles = { General: 'General', Models: 'AI models', Skills: 'Skills', Connectors: 'Connectors', Updates: 'Updates' };
// The line under each tab's title.
const tabSubtitles = {
  Models: 'Pick which AI answers you. It runs right on your computer, so your chats stay private. Not sure? Start with the first one.',
  Updates: 'Get the newest version of Simpld.',
};
// What the settings search matches: each setting's name plus the words
// someone might type when looking for it. Skills and Connectors have their own
// pages now; their results jump there (`page`).
const searchIndex = [
  { tab: 'General', label: 'Appearance', keywords: 'theme dark light mode system color colour' },
  { tab: 'General', label: 'Ask before deleting', keywords: 'delete remove chat project folder ask prompt warning confirm' },
  { tab: 'Models', label: 'Choose and download AI models', keywords: 'ai model download delete remove use switch gpu graphics card memory ram space bonsai ornith qwen' },
  { tab: 'Skills', page: 'skills', label: 'Skills the AI can use', keywords: 'skill skills add install instructions slash command create write agent' },
  { tab: 'Connectors', page: 'connectors', label: 'Connect other apps and services', keywords: 'connector connectors mcp server tool tools plugin integration add connect always allow' },
  { tab: 'Updates', label: 'Get the newest version', keywords: 'update version install release check upgrade new' },
];
const runningDownload = new Set(['queued', 'downloading', 'cancelling']);

function formatSize(bytes) {
  if (bytes == null) return 'Size unknown';
  if (bytes < 1e9) return `${Math.round(bytes / 1e6)} MB`;
  return `${(bytes / 1e9).toFixed(1)} GB`;
}

// [label, tone] where tone is the badge style: compatible, may-be-slow, or
// insufficient-memory.
function compatibility(model, system) {
  if (!system) return null;
  const { gpu_type: gpu, vram_available_gb: vram, ram_available_gb: ram } = system;
  if (gpu === 'discrete') {
    if (vram >= model.min_vram_gb) return ['Runs well on this computer', 'compatible'];
    return ram >= model.min_ram_gb ? ['Works, but a bit slow here', 'may-be-slow'] : ['Too big for this computer', 'insufficient-memory'];
  }
  // An iGPU's memory is shared system RAM, so it needs the RAM target.
  if (gpu === 'integrated') {
    return vram >= model.min_ram_gb ? ['Runs well on this computer', 'compatible'] : ['Too big for this computer', 'insufficient-memory'];
  }
  return ram >= model.min_ram_gb ? ['Works, but slowly here', 'may-be-slow'] : ['Too big for this computer', 'insufficient-memory'];
}

function ModelCard({ model, library, system, busy, run, onUsed, confirm }) {
  const [expanded, setExpanded] = useState(false);
  const current = model.id === library.current;
  const phase = current ? library.phase : 'unloaded';
  const download = library.downloads[model.id];
  const downloading = runningDownload.has(download?.status);
  const cancelling = download?.status === 'cancelling';
  const percent = download?.total
    ? Math.min(100, Math.floor(100 * download.downloaded / download.total))
    : undefined;
  const state = downloading ? (cancelling ? 'Stopping…' : 'Downloading…') : ({
    loading: 'Starting…', ready: 'In use', failed: 'Couldn’t start', unloading: 'Switching…',
  })[phase] ?? (current ? 'Chosen' : model.downloaded ? 'Ready to use' : 'Not downloaded yet');
  const compat = compatibility(model, system);
  const loading = phase === 'loading' || phase === 'unloading';

  return (
    <div className={`model-card${current ? ' is-current' : ''}`}>
      <div className="model-card-head">
        <div>
          <div className="model-card-title">{model.label}</div>
          <div className="model-card-desc">{model.description}</div>
        </div>
        <div className="model-card-status">
          {(loading || downloading) && <span className="spinner" />}
          <span className="status-text">{state}</span>
        </div>
      </div>
      <div className="model-meta">
        <span>{model.downloaded ? `Uses ${formatSize(model.size_bytes ?? model.remote_bytes)} of space` : `${formatSize(model.size_bytes ?? model.remote_bytes)} download`}</span>
        {compat && <span className={`compat ${compat[1]}`}>{compat[0]}</span>}
      </div>

      {downloading && (
        <div className="progress-block">
          <div className="progress" role="progressbar" aria-label="Model download" aria-valuenow={percent}>
            <div className="progress-fill" style={{ width: `${percent ?? 0}%` }} />
          </div>
          <div className="progress-label">
            {download.total
              ? `${percent}% · ${formatSize(download.downloaded)} of ${formatSize(download.total)}`
              : formatSize(download.downloaded)}
          </div>
        </div>
      )}
      {download?.status === 'error' && !model.downloaded && (
        <div className="progress-error" role="alert">{download.error || 'The download didn’t work. Check your internet and try again.'}</div>
      )}
      {download?.status === 'cancelled' && !model.downloaded && <div className="progress-error">Download stopped</div>}
      {phase === 'failed' && library.error && <div className="progress-error" role="alert">{library.error}</div>}

      <div className="model-actions">
        {!model.downloaded && !downloading && (
          <button type="button" className="btn btn-primary" disabled={busy || loading} onClick={() => run(() => api.startDownload(model.id))}>
            {['error', 'cancelled'].includes(download?.status) ? 'Try downloading again' : 'Download'}
          </button>
        )}
        {downloading && (
          <button type="button" className="btn btn-danger" disabled={busy || cancelling} onClick={() => run(() => api.cancelDownload(model.id))}>
            Stop download
          </button>
        )}
        {model.downloaded && !current && (
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => run(async () => onUsed(await api.selectModel(model.id)))}>
            Use this one
          </button>
        )}
        {model.downloaded && current && phase !== 'ready' && !loading && (
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => run(api.loadModel)}>
            {phase === 'failed' ? 'Try again' : 'Start'}
          </button>
        )}
        {model.downloaded && (
          <button type="button" className="btn btn-danger" disabled={busy || loading} onClick={async () => {
            if (await confirm('Remove this AI model?', `This frees up ${formatSize(model.size_bytes)} on your computer. You can download "${model.label}" again any time.`, false, 'Remove')) {
              await run(() => api.deleteModel(model.id));
            }
          }}>
            Remove
          </button>
        )}
        <button type="button" className="btn btn-ghost" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Hide technical details' : 'Technical details'}
        </button>
      </div>
      {expanded && (
        <div className="model-details">
          <div>Memory needed: {model.min_ram_gb} GB RAM, or {model.min_vram_gb} GB on a graphics card</div>
          <div>Context window: up to {Math.round(model.ctx / 1024)}K tokens</div>
          <div>Architecture: {model.arch}</div>
          <div>Quantization: {model.quant}</div>
          <div>Repository: {model.repo}</div>
          {model.path && <div>Path: {model.path}</div>}
        </div>
      )}
    </div>
  );
}

function tabIcon(name) {
  if (name === 'General') return GEAR;
  if (name === 'Skills') return SKILL;
  if (name === 'Connectors') return PLUG;
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      {name === 'Models'
        ? <><rect x="5" y="5" width="14" height="14" rx="3" /><path d="M9 1v4m6-4v4M9 19v4m6-4v4M1 9h4m-4 6h4m14-6h4m-4 6h4" /></>
        : <><path d="M20 7v5h-5M4 17v-5h5" /><path d="M6 6a8 8 0 0 1 13 2M5 16a8 8 0 0 0 13 2" /></>}
    </svg>
  );
}

function UpdateSettings({ update }) {
  const [checkError, setCheckError] = useState('');
  const message = ({
    checking: 'Checking for updates…',
    available: 'A new version is available. Downloading it now…',
    current: 'You have the newest version.',
    downloading: `Downloading the new version: ${update.progress}%`,
    ready: 'The new version is ready. Click Install to restart Simpld with it.',
    failed: 'Couldn’t check for a new version. Check your internet and try again.',
    preview: `Version ${update.version} is out. Download it from the website to update.`,
  })[update.phase];
  return (
    <section className="settings-section">
      <h3>Updates</h3>
      <div className="setting-row">
        <div><div className="setting-title">Simpld{update.currentVersion ? ` · version ${update.currentVersion}` : ''}</div>
          <div className="settings-sub" role="status">{checkError || (desktop.isElectron ? (message || 'See if there is a newer version of Simpld.') : 'Updates are available in the desktop app.')}</div>
          {update.checkedAt && <div className="settings-sub">Last checked {new Date(update.checkedAt).toLocaleString()}</div>}
        </div>
      <div className="setting-actions">
        <button type="button" className="btn" disabled={['checking', 'available', 'downloading', 'ready'].includes(update.phase)}
          onClick={async () => {
            setCheckError('');
            try { await window.electron.checkForUpdates(); } catch (err) { setCheckError(err.message); }
          }} hidden={!desktop.isElectron}>
          Check for a new version
        </button>
        {update.phase === 'preview' && <button type="button" className="btn" onClick={() => window.electron.openReleases().catch((err) => setCheckError(err.message))}>Get it</button>}
        {update.phase === 'ready' && (
          <button type="button" className="btn" onClick={() => window.electron.installUpdate().catch((err) => setCheckError(err.message))}>
            Install and restart
          </button>
        )}
      </div>
      </div>
    </section>
  );
}

export default function SettingsPage({
  tab, onTabChange, onClose, confirm, onUsed, confirmDelete, onToggleConfirmDelete, update, error, theme, onThemeChange, onOpenPage,
}) {
  const [library, setLibrary] = useState(null);
  const [system, setSystem] = useState(null);
  const [pollError, setPollError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (tab !== 'Models') return;
    const controller = new AbortController();
    api.system(controller.signal).then(setSystem).catch(() => {});
    return () => controller.abort();
  }, [tab]);

  useEffect(() => {
    if (tab !== 'Models' || busy) return;
    const controller = new AbortController();
    let timer;
    async function poll() {
      try {
        const data = await api.library(controller.signal);
        if (!controller.signal.aborted) {
          setLibrary(data);
          setPollError('');
        }
      } catch (err) {
        if (!controller.signal.aborted) setPollError(err.message);
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 1000);
      }
    }
    poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [tab, busy]);

  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  const results = searchIndex.filter((item) => {
    const text = `${item.label} ${item.tab} ${item.keywords}`.toLowerCase();
    return terms.every((term) => text.includes(term));
  });

  async function run(action) {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setActionError('');
    try {
      await action();
    } catch (err) {
      setActionError(err.message);
    } finally {
      setBusy(false);
      busyRef.current = false;
    }
  }

  return (
    <>
    <aside className="sidebar settings-sidebar">
      <div className="settings-sidebar-top">
        <span>Settings</span>
        <button type="button" className="side-icon" aria-label="Back to chat" title="Back to chat" onClick={onClose}>{BACK}</button>
      </div>
      <label className="settings-search">{SEARCH}<input aria-label="Search settings" placeholder="Search settings..." value={query} onChange={(event) => setQuery(event.target.value)} /></label>
      <nav className="settings-navigation" aria-label="Settings">
        {terms.length > 0 ? (
          <div className="settings-nav-group">
            <div className="settings-nav-label">Results</div>
            {results.map((item) => (
              <button key={item.label} type="button" className={`side-item settings-result${tab === item.tab ? ' is-active' : ''}`} onClick={() => (item.page ? onOpenPage(item.page) : onTabChange(item.tab))}>
                {tabIcon(item.tab)}
                <span><span className="settings-result-name">{item.label}</span><span className="settings-result-tab">{item.page ? `Opens the ${tabTitles[item.tab]} page` : tabTitles[item.tab]}</span></span>
              </button>
            ))}
            {results.length === 0 && <div className="side-empty">No matching settings</div>}
          </div>
        ) : groups.map(([group, names]) => (
          <div key={group} className="settings-nav-group"><div className="settings-nav-label">{group}</div>
            {names.map((name) => (
              <button key={name} type="button" className={`side-item${tab === name ? ' is-active' : ''}`} aria-current={tab === name ? 'page' : undefined} onClick={() => onTabChange(name)}>
                {tabIcon(name)}
                <span>{tabTitles[name]}</span>
              </button>
            ))}</div>
        ))}
      </nav>
    </aside>
    <div className="pane settings-pane">
      <div className="bar settings-bar">
        <div className={`bar-drag${desktop.isElectron ? ' draggable' : ''}`} />
      </div>
      <div className="settings-page">
        <div className="settings-page-head">
          <div>
            <h2>{tabTitles[tab]}</h2>
            <div className="settings-sub">
              {tabSubtitles[tab] ?? 'How Simpld looks and behaves.'}
            </div>
          </div>
        </div>
        <div className="settings-page-body" key={tab}>
          {error && <div className="error-bubble" role="alert">{error}</div>}
          {tab === 'Models' ? (
            <>
              {system?.ram_total_gb > 0 && (
                <div className="hw-panel">
                  <span>Your computer has {Math.round(system.ram_total_gb)} GB of memory</span>
                  {system.gpu_name && <span>Graphics card: {system.gpu_name}</span>}
                  {system.gpu_type === 'none' && <span>No graphics card found, so answers will be slower</span>}
                </div>
              )}
              {pollError && <div className="progress-error" role="alert">{pollError}</div>}
              {actionError && <div className="progress-error" role="alert">{actionError}</div>}
              <div className="settings-list">
                {!library && !pollError && <div className="settings-sub">One moment…</div>}
                {library?.models.map((model) => (
                  <ModelCard key={model.id} model={model} library={library} system={system}
                    busy={busy} run={run} onUsed={onUsed} confirm={confirm} />
                ))}
              </div>
            </>
          ) : tab === 'Updates' ? <UpdateSettings update={update} /> : (
            <div className="settings-general">
              <section className="settings-section">
                <h3>Appearance</h3>
                <div className="setting-row">
                  <div><div className="setting-title" id="theme-label">Light or dark</div><div className="settings-sub">Match your computer, or always use light or dark.</div></div>
                  <div className="segmented" role="radiogroup" aria-labelledby="theme-label">
                    {[['system', 'Match computer'], ['light', 'Light'], ['dark', 'Dark']].map(([value, label]) => (
                      <button key={value} type="button" role="radio" aria-checked={theme === value} className="segment" onClick={() => onThemeChange(value)}>{label}</button>
                    ))}
                  </div>
                </div>
              </section>
              <section className="settings-section">
                <h3>Preferences</h3>
                <label className="setting-row setting-toggle-row">
                  <div><div className="setting-title">Ask before deleting</div><div className="settings-sub">Double-check with you before a chat or folder is removed.</div></div>
                  <input className="settings-switch" type="checkbox" role="switch" checked={confirmDelete} onChange={(event) => onToggleConfirmDelete(event.target.checked)} />
                </label>
              </section>
            </div>
          )}
        </div>
      </div>
    </div>
    </>
  );
}
