import { useEffect, useRef, useState } from 'react';
import { api, desktop } from '../api.js';
import Popup, { PopupClose } from './Popup.jsx';
import PageBoundary from './PageBoundary.jsx';
import SkillsPage from './SkillsPage.jsx';
import ConnectorsPage from './ConnectorsPage.jsx';
import MemoryPage from './MemoryPage.jsx';
import { CHECK, CHIP, DOWNLOAD, GEAR, MEMORY, PLUG, SKILL } from './icons.jsx';

const groups = [
  ['App', [['General', GEAR], ['Updates', DOWNLOAD]]],
  ['AI', [['Models', CHIP], ['Memory', MEMORY], ['Skills', SKILL], ['Connectors', PLUG]]],
];
const tabTitles = { General: 'General', Models: 'Models', Memory: 'Memory', Skills: 'Skills', Connectors: 'Connectors', Updates: 'Updates' };
const tabSubtitles = {
  Models: 'Simpld runs on this computer, so your chats stay private.',
  Memory: 'Short notes the AI keeps about you, so you don’t have to repeat yourself.',
  Skills: 'Instructions that teach the AI a job, done your way.',
  Connectors: 'Let the AI use other apps and services, over MCP.',
};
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

function ModelRow({ model, library, system, busy, run, onUsed, confirm }) {
  const [expanded, setExpanded] = useState(false);
  const current = model.id === library.current;
  const phase = current ? library.phase : 'unloaded';
  const download = library.downloads[model.id];
  const downloading = runningDownload.has(download?.status);
  const cancelling = download?.status === 'cancelling';
  const percent = download?.total
    ? Math.min(100, Math.floor(100 * download.downloaded / download.total))
    : undefined;
  const loading = phase === 'loading' || phase === 'unloading';
  const failed = phase === 'failed' || download?.status === 'error';
  // Only what is happening now. Whether a model is downloaded is already said by
  // its button (Download / Use), and the one in use says so itself.
  const working = downloading ? (cancelling ? 'Stopping…' : 'Downloading…') : ({ loading: 'Starting…', unloading: 'Switching…' })[phase];
  const compat = compatibility(model, system);
  const size = formatSize(model.size_bytes ?? model.remote_bytes);

  return (
    <div className={`model-row${current ? ' is-current' : ''}`}>
      <div className="model-row-main">
        <div className="model-row-title">{model.label}</div>
        <p className="model-row-desc">{model.description}</p>
        <p className="model-row-facts">
          <span>{model.downloaded ? `${size} on disk` : `${size} download`}</span>
          {compat && compat[1] !== 'compatible' && <span className={`fit is-${compat[1]}`}>{compat[0]}</span>}
        </p>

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

        <div className="model-row-links">
          <button type="button" className="link-btn" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? 'Hide details' : 'Details'}
          </button>
          {model.downloaded && (
            <button type="button" className="link-btn is-danger" disabled={busy || loading} onClick={async () => {
              if (await confirm('Remove this AI model?', `This frees up ${formatSize(model.size_bytes)} on your computer. You can download "${model.label}" again any time.`, false, 'Remove')) {
                await run(() => api.deleteModel(model.id));
              }
            }}>
              Remove
            </button>
          )}
        </div>
        {expanded && (
          <dl className="model-details">
            <dt>Memory</dt><dd>{model.min_ram_gb} GB RAM, or {model.min_vram_gb} GB on a graphics card</dd>
            <dt>Context</dt><dd>{model.ctx.toLocaleString()} tokens</dd>
            <dt>Architecture</dt><dd>{model.arch}</dd>
            <dt>Quantization</dt><dd>{model.quant}</dd>
            <dt>Source</dt><dd>{model.repo}</dd>
            {model.path && <><dt>Path</dt><dd>{model.path}</dd></>}
          </dl>
        )}
      </div>

      <div className="model-row-side">
        {(loading || downloading) && <span className="spinner" />}
        {working && <span className="model-row-state">{working}</span>}
        {!working && failed && <span className="model-row-state is-bad">Couldn’t start</span>}
        {!model.downloaded && !downloading && (
          <button type="button" className="btn btn-primary" disabled={busy || loading} onClick={() => run(() => api.startDownload(model.id))}>
            {['error', 'cancelled'].includes(download?.status) ? 'Try again' : 'Download'}
          </button>
        )}
        {downloading && (
          <button type="button" className="btn" disabled={busy || cancelling} onClick={() => run(() => api.cancelDownload(model.id))}>
            Stop
          </button>
        )}
        {model.downloaded && !current && (
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => run(async () => onUsed(await api.selectModel(model.id)))}>
            Use
          </button>
        )}
        {model.downloaded && current && phase !== 'ready' && !loading && (
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => run(api.loadModel)}>
            {phase === 'failed' ? 'Try again' : 'Start'}
          </button>
        )}
        {model.downloaded && current && phase === 'ready' && <span className="model-row-state is-ok">{CHECK}In use</span>}
      </div>
    </div>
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
    <div className="setting-card">
      <div className="setting-row">
        <div><div className="setting-title">Simpld{update.currentVersion ? ` ${update.currentVersion}` : ''}</div>
          <div className="setting-sub" role="status">{checkError || (desktop.isElectron ? (message || 'Check for a newer version.') : 'Updates come through the desktop app.')}</div>
          {update.checkedAt && <div className="setting-sub is-faint">Last checked {new Date(update.checkedAt).toLocaleString()}</div>}
        </div>
      <div className="setting-actions">
        <button type="button" className="btn" disabled={['checking', 'available', 'downloading', 'ready'].includes(update.phase)}
          onClick={async () => {
            setCheckError('');
            try { await window.electron.checkForUpdates(); } catch (err) { setCheckError(err.message); }
          }} hidden={!desktop.isElectron}>
          Check now
        </button>
        {update.phase === 'preview' && <button type="button" className="btn" onClick={() => window.electron.openReleases().catch((err) => setCheckError(err.message))}>Get it</button>}
        {update.phase === 'ready' && (
          <button type="button" className="btn" onClick={() => window.electron.installUpdate().catch((err) => setCheckError(err.message))}>
            Install and restart
          </button>
        )}
      </div>
      </div>
    </div>
  );
}

export default function SettingsPopup({
  tab, onTabChange, onClose, confirm, onUsed, confirmDelete, onToggleConfirmDelete, update, theme, onThemeChange, intent, onUseSkill,
}) {
  const [library, setLibrary] = useState(null);
  const [system, setSystem] = useState(null);
  const [pollError, setPollError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);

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
    <Popup label="Settings" className="settings-popup" onClose={onClose}>
      <nav className="settings-nav" aria-label="Settings">
        {groups.map(([group, names]) => (
          <div key={group} className="settings-nav-group">
            <div className="settings-nav-label">{group}</div>
            {names.map(([name, icon]) => (
              <button key={name} type="button" className={`settings-nav-item${tab === name ? ' is-active' : ''}`}
                aria-current={tab === name ? 'page' : undefined} onClick={() => onTabChange(name)}>
                {icon}<span>{tabTitles[name]}</span>
              </button>
            ))}
          </div>
        ))}
        <div className="settings-nav-foot">Simpld{update.currentVersion ? <span>v{update.currentVersion}</span> : null}</div>
      </nav>
      <div className="settings-main">
        <header className="settings-head">
          <div>
            <h2>{tabTitles[tab]}</h2>
            {tabSubtitles[tab] && <p>{tabSubtitles[tab]}</p>}
          </div>
          <PopupClose onClose={onClose} />
        </header>
        <div className="settings-body" key={tab}>
          {tab === 'Models' ? (
            <>
              {pollError && <div className="progress-error" role="alert">{pollError}</div>}
              {actionError && <div className="progress-error" role="alert">{actionError}</div>}
              {!library && !pollError && <div className="lib-loading"><span className="spinner" /> One moment…</div>}
              {library && (
                <>
                  <div className="model-list">
                    {library.models.map((model) => (
                      <ModelRow key={model.id} model={model} library={library} system={system}
                        busy={busy} run={run} onUsed={onUsed} confirm={confirm} />
                    ))}
                  </div>
                </>
              )}
            </>
          ) : tab === 'Memory' ? (
            <PageBoundary what="memory"><MemoryPage confirm={confirm} /></PageBoundary>
          ) : tab === 'Skills' ? (
            <PageBoundary what="skills"><SkillsPage confirm={confirm} intent={intent} onUseSkill={onUseSkill} /></PageBoundary>
          ) : tab === 'Connectors' ? (
            <PageBoundary what="connectors"><ConnectorsPage confirm={confirm} intent={intent} /></PageBoundary>
          ) : tab === 'Updates' ? <UpdateSettings update={update} /> : (
            <div className="setting-card">
              <div className="setting-row">
                <div><div className="setting-title" id="theme-label">Theme</div><div className="setting-sub">Follow your computer, or pick one.</div></div>
                <div className="segmented" role="radiogroup" aria-labelledby="theme-label">
                  {[['system', 'System'], ['light', 'Light'], ['dark', 'Dark']].map(([value, label]) => (
                    <button key={value} type="button" role="radio" aria-checked={theme === value} className="segment" onClick={() => onThemeChange(value)}>{label}</button>
                  ))}
                </div>
              </div>
              <label className="setting-row is-toggle">
                <div><div className="setting-title">Ask before deleting</div><div className="setting-sub">Confirm before a chat or folder is removed.</div></div>
                <input className="switch" type="checkbox" role="switch" checked={confirmDelete} onChange={(event) => onToggleConfirmDelete(event.target.checked)} />
              </label>
            </div>
          )}
        </div>
      </div>
    </Popup>
  );
}
