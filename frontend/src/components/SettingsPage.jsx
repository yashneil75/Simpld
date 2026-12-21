import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import Popup, { PopupClose } from './Popup.jsx';
import PageBoundary from './PageBoundary.jsx';
import SkillsPage from './SkillsPage.jsx';
import ConnectorsPage from './ConnectorsPage.jsx';
import MemoryPage from './MemoryPage.jsx';
import { Row, Section } from './SettingsBits.jsx';
import { CHECK, CHIP, GEAR, MEMORY, PLUG, SKILL } from './icons.jsx';
import { native } from '../native.js';

const tabs = [['General', GEAR], ['Models', CHIP], ['Memory', MEMORY], ['Skills', SKILL], ['Connectors', PLUG]];
const tabSubtitles = {
  General: 'How Simpld looks and behaves.',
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

function ModelRow({ model, library, system, busy, run, onUsed, confirm, ecoMode, onToggleEcoMode }) {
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
    <li className={`set-row is-top${current ? ' is-current' : ''}`}>
      <div className="set-row-text">
        <span className="set-row-title">{model.label}</span>
        <span className="set-row-desc is-wrap">{model.description}</span>
        <span className="set-row-facts">
          <span>{model.downloaded ? `${size} on disk` : `${size} download`}</span>
          {compat && compat[1] !== 'compatible' && <span className={`fit is-${compat[1]}`}>{compat[0]}</span>}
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
        </span>

        {model.eco && (
          <Row as="label" className="is-toggle is-inline" title="Eco mode"
            desc="Streams the weights from your SSD so Simpld XL runs in about 8 GB of memory, with an 8K context and no images. Answers come more slowly.">
            <input className="switch" type="checkbox" role="switch" checked={!!ecoMode} disabled={busy || loading}
              onChange={(event) => run(() => onToggleEcoMode(event.target.checked))} />
          </Row>
        )}

        {downloading && (
          <span className="progress-block">
            <span className="progress" role="progressbar" aria-label="Model download" aria-valuenow={percent}>
              <span className="progress-fill" style={{ width: `${percent ?? 0}%` }} />
            </span>
            <span className="progress-label">
              {download.total
                ? `${percent}% · ${formatSize(download.downloaded)} of ${formatSize(download.total)}`
                : formatSize(download.downloaded)}
            </span>
          </span>
        )}
        {download?.status === 'error' && !model.downloaded && (
          <span className="progress-error" role="alert">{download.error || 'The download didn’t work. Check your internet and try again.'}</span>
        )}
        {download?.status === 'cancelled' && !model.downloaded && <span className="progress-error">Download stopped</span>}
        {phase === 'failed' && library.error && <span className="progress-error" role="alert">{library.error}</span>}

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

      <span className="set-row-side">
        {working && <span className="set-state">{working}</span>}
        {!working && failed && <span className="set-state is-bad">Couldn’t start</span>}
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
        {model.downloaded && current && phase === 'ready' && <span className="set-state is-ok">{CHECK}In use</span>}
      </span>
    </li>
  );
}

// The version row on General: what's installed, and checking for a newer one.
function VersionRow({ update }) {
  const [checkError, setCheckError] = useState('');
  const message = ({
    checking: 'Checking for updates…',
    current: 'You have the newest version.',
    failed: 'Couldn’t check for a new version. Check your internet and try again.',
    preview: `Version ${update.version} is out. Download it from the website to update.`,
  })[update.phase];
  const checked = update.checkedAt ? ` Last checked ${new Date(update.checkedAt).toLocaleString()}.` : '';
  const desc = checkError || (native ? `${message || 'Check for a newer version.'}${update.phase === 'current' ? checked : ''}` : 'Updates come through the desktop app.');
  return (
    <Row title={`Simpld${update.currentVersion ? ` ${update.currentVersion}` : ''}`} desc={<span role="status">{desc}</span>} wrap>
      {native && update.phase === 'preview' && (
        <button type="button" className="btn btn-primary" onClick={() => native.openReleases().catch((err) => setCheckError(err.message))}>Get it</button>
      )}
      {native && update.phase !== 'preview' && (
        <button type="button" className="btn" disabled={update.phase === 'checking'}
          onClick={async () => {
            setCheckError('');
            try { await native.checkForUpdates(); } catch (err) { setCheckError(err.message); }
          }}>
          Check for updates
        </button>
      )}
    </Row>
  );
}

export default function SettingsPopup({
  tab: asked, onTabChange, onClose, confirm, onUsed, confirmDelete, onToggleConfirmDelete, ecoMode, onToggleEcoMode, update, theme, onThemeChange, intent, onUseSkill,
}) {
  const [library, setLibrary] = useState(null);
  const [system, setSystem] = useState(null);
  const [pollError, setPollError] = useState('');
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  // The header slot where a page puts its actions.
  const [actions, setActions] = useState(null);
  // Updates used to be its own tab; it lives on General now.
  const tab = asked === 'Updates' || !tabs.some(([name]) => name === asked) ? 'General' : asked;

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
        {tabs.map(([name, icon]) => (
          <button key={name} type="button" className={`settings-nav-item${tab === name ? ' is-active' : ''}`}
            aria-current={tab === name ? 'page' : undefined} onClick={() => onTabChange(name)}>
            {icon}<span>{name}</span>
          </button>
        ))}
      </nav>
      <div className="settings-main">
        <header className="settings-head">
          <div className="settings-head-text">
            <h2>{tab}</h2>
            <p>{tabSubtitles[tab]}</p>
          </div>
          <div className="settings-head-actions" ref={setActions} />
          <PopupClose onClose={onClose} />
        </header>
        <div className="settings-body" key={tab}>
          {tab === 'Models' ? (
            <>
              {pollError && <div className="lib-error" role="alert">{pollError}</div>}
              {actionError && <div className="lib-error" role="alert">{actionError}</div>}
              {!library && !pollError && <div className="set-empty">One moment…</div>}
              {library && (
                <ul className="set-list" aria-label="AI models">
                  {library.models.map((model) => (
                    <ModelRow key={model.id} model={model} library={library} system={system}
                      busy={busy} run={run} onUsed={onUsed} confirm={confirm}
                      ecoMode={ecoMode} onToggleEcoMode={onToggleEcoMode} />
                  ))}
                </ul>
              )}
            </>
          ) : tab === 'Memory' ? (
            <PageBoundary what="memory"><MemoryPage confirm={confirm} actions={actions} /></PageBoundary>
          ) : tab === 'Skills' ? (
            <PageBoundary what="skills"><SkillsPage confirm={confirm} intent={intent} onUseSkill={onUseSkill} actions={actions} /></PageBoundary>
          ) : tab === 'Connectors' ? (
            <PageBoundary what="connectors"><ConnectorsPage confirm={confirm} intent={intent} actions={actions} /></PageBoundary>
          ) : (
            <>
              <Section label="Preferences">
                <ul className="set-list">
                  <Row title={<span id="theme-label">Theme</span>} desc="Follow your computer, or pick one.">
                    <span className="segmented" role="radiogroup" aria-labelledby="theme-label">
                      {[['system', 'System'], ['light', 'Light'], ['dark', 'Dark']].map(([value, label]) => (
                        <button key={value} type="button" role="radio" aria-checked={theme === value} className="segment" onClick={() => onThemeChange(value)}>{label}</button>
                      ))}
                    </span>
                  </Row>
                  <li><Row as="label" className="is-toggle" title="Ask before deleting" desc="Confirm before a chat or folder is removed.">
                    <input className="switch" type="checkbox" role="switch" checked={confirmDelete} onChange={(event) => onToggleConfirmDelete(event.target.checked)} />
                  </Row></li>
                </ul>
              </Section>
              <Section label="Version">
                <ul className="set-list"><VersionRow update={update} /></ul>
              </Section>
            </>
          )}
        </div>
      </div>
    </Popup>
  );
}
