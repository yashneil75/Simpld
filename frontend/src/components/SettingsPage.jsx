import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import Popup, { PopupClose } from './Popup.jsx';
import PageBoundary from './PageBoundary.jsx';
import SkillsPage from './SkillsPage.jsx';
import ConnectorsPage from './ConnectorsPage.jsx';
import MemoryPage from './MemoryPage.jsx';
import ApiPage from './ApiPage.jsx';
import AddModelDialog from './AddModelDialog.jsx';
import CompareModels from './CompareModels.jsx';
import { ChangelogNotes } from './Changelog.jsx';
import { HeaderActions, Row, Section } from './SettingsBits.jsx';
import { compatibility, ENGINES, formatSize, memoryNeeds } from './modelFacts.js';
import { CHECK, CHIP, FILE, GEAR, GLOBE, MEMORY, PLUG, PLUS, SKILL } from './icons.jsx';
import { native } from '../native.js';

const tabs = [['General', GEAR], ['Models', CHIP], ['Memory', MEMORY], ['Skills', SKILL], ['Connectors', PLUG], ['API', GLOBE], ['Changelog', FILE]];
const tabSubtitles = {
  General: 'How Simpld looks and behaves.',
  Models: 'Simpld runs on this computer, so your chats stay private.',
  Memory: 'Short notes the AI keeps about you, so you don’t have to repeat yourself.',
  Skills: 'Instructions that teach the AI a job, done your way.',
  Connectors: 'Let the AI use other apps and services, over MCP.',
  API: 'Use the AI in Simpld from your other apps and devices.',
  Changelog: 'What changed in each version of Simpld.',
};
const runningDownload = new Set(['queued', 'downloading', 'cancelling']);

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
    <li className="set-row is-top">
      <div className="set-row-text">
        <span className="set-row-title">{model.label}</span>
        <span className="set-row-desc is-wrap">{model.description}</span>
        <span className="model-facts">
          <span>{model.downloaded ? `${size} on disk` : `${size} download`}</span>
          {compat && compat[1] !== 'compatible' && <span className={`is-${compat[1]}`}>{compat[0]}</span>}
          <button type="button" className="link-btn" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? 'Hide details' : 'Details'}
          </button>
          {model.custom && !downloading && (
            <button type="button" className="link-btn is-danger" disabled={busy || loading} onClick={async () => {
              const what = model.local ? 'It leaves Simpld’s list. The file stays where it is on your computer.'
                : `It leaves Simpld’s list${model.downloaded ? `, and its download is deleted (${formatSize(model.size_bytes)})` : ''}. You can add it again any time.`;
              if (await confirm('Remove this AI model?', what, false, 'Remove')) await run(async () => onUsed(await api.forgetCustomModel(model.id)));
            }}>
              Remove
            </button>
          )}
          {model.downloaded && !model.custom && (
            <button type="button" className="link-btn is-danger" disabled={busy || loading} onClick={async () => {
              if (await confirm('Remove this AI model?', `This frees up ${formatSize(model.size_bytes)} on your computer. You can download "${model.label}" again any time.`, false, 'Remove')) {
                await run(() => api.deleteModel(model.id));
              }
            }}>
              Remove
            </button>
          )}
        </span>

        {downloading && (
          <span className="model-progress">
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
          <span className="error-text" role="alert">{download.error || 'The download didn’t work. Check your internet and try again.'}</span>
        )}
        {download?.status === 'cancelled' && !model.downloaded && <span className="error-text">Download stopped</span>}
        {phase === 'failed' && library.error && <span className="error-text" role="alert">{library.error}</span>}

        {expanded && (
          <dl className="model-details">
            <dt>Memory</dt><dd>{memoryNeeds(model)}</dd>
            <dt>Context</dt><dd>{model.ctx.toLocaleString()} tokens</dd>
            <dt>Architecture</dt><dd>{model.arch}</dd>
            <dt>Quantization</dt><dd>{model.quant}</dd>
            <dt>Source</dt><dd>{model.repo}</dd>
            {model.speed?.output && <><dt>Speed here</dt><dd>{model.speed.output} tokens a second</dd></>}
            {(model.path || model.local) && <><dt>Path</dt><dd>{model.path || model.local}</dd></>}
          </dl>
        )}
        {expanded && (model.engines.length > 1 ? (
          <span className="model-engine">
            <span className="segmented" role="radiogroup" aria-label={`Engine for ${model.label}`}>
              {model.engines.map((engine) => (
                <button key={engine} type="button" role="radio" aria-checked={model.engine === engine} className="segment" disabled={busy || loading}
                  onClick={() => engine !== model.engine && run(() => api.setModelEngine(model.id, engine))}>{ENGINES[engine]}</button>
              ))}
            </span>
            <span className="field-hint">{model.engine === 'simpld'
              ? 'The Simpld engine reads parts of the model from your SSD, so it needs less memory. It answers one request at a time.'
              : 'llama.cpp keeps the whole model in memory. It’s fast when the model fits, and can answer several API requests at once.'}</span>
          </span>
        ) : model.engine === 'llama' && (
          <span className="field-hint model-engine">Runs on llama.cpp. The Simpld engine is for mixture-of-experts models, which it can read from the SSD in parts.</span>
        ))}
      </div>

      <span className="set-row-side">
        {working && <span className="set-state">{working}</span>}
        {!working && failed && <span className="set-state is-bad">Couldn’t start</span>}
        {model.local && !model.downloaded && !failed && <span className="set-state is-bad">File not found</span>}
        {!model.downloaded && !downloading && !model.local && (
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

const STREAMING_MODES = [
  ['eco', 'Eco', 'Keeps the most memory free for other apps, reads more from the SSD and uses 2 fewer threads. Slower.'],
  ['standard', 'Standard', 'A balance of speed and free memory.'],
  ['performance', 'Performance', 'Uses more memory and 2 more threads, and reads less from the SSD. Faster, but other apps get less room.'],
];

// How much Simpld XL and XXL read from the SSD instead of keeping in memory.
function StreamingRow() {
  const [mode, setMode] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.settings(controller.signal).then((settings) => setMode(settings.streaming_mode))
      .catch((err) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, []);
  async function choose(next) {
    setError('');
    try {
      await api.setSetting('streaming_mode', next);
      setMode(next);
    } catch (err) {
      setError(err.message);
    }
  }
  const about = STREAMING_MODES.find(([value]) => value === mode)?.[2];
  return (
    <Row title={<span id="streaming-label">SSD streaming</span>} wrap
      desc={<span role="status">{error || `For models on the Simpld engine, like XL and XXL. ${about ?? ''}`}</span>}>
      <span className="segmented" role="radiogroup" aria-labelledby="streaming-label">
        {STREAMING_MODES.map(([value, label]) => (
          <button key={value} type="button" role="radio" aria-checked={mode === value} className="segment"
            disabled={mode === null} onClick={() => choose(value)}>{label}</button>
        ))}
      </span>
    </Row>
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
        <button type="button" className="btn btn-primary" onClick={() => native.openDownloads().catch((err) => setCheckError(err.message))}>Get it</button>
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

function UsageCountsSection() {
  const [on, setOn] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.settings(controller.signal).then((settings) => setOn(settings.usage_counts)).catch(() => {});
    return () => controller.abort();
  }, []);
  async function change(next) {
    setOn(next);
    setError('');
    try {
      await api.setSetting('usage_counts', next);
    } catch (err) {
      setOn(!next);
      setError(err.message);
    }
  }
  if (on == null) return null;
  return (
    <Section label="Privacy">
      {error && <div className="notice is-bad" role="alert">{error}</div>}
      <ul className="set-list">
        <li><Row as="label" title="Share anonymous usage counts" wrap desc="At most once a day, Simpld adds to public counters on GitHub: that a copy is in use, whether it’s on Windows, Mac or Linux, and how many tokens it processed. No ID, chats, files or name.">
          <input className="switch" type="checkbox" role="switch" checked={on} onChange={(event) => change(event.target.checked)} />
        </Row></li>
      </ul>
    </Section>
  );
}

export default function SettingsPopup({
  tab: asked, onTabChange, onClose, confirm, onUsed, confirmDelete, onToggleConfirmDelete, update, theme, onThemeChange, intent, onUseSkill, onPrompt,
}) {
  const [dialog, setDialog] = useState(null);
  const [added, setAdded] = useState('');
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
          <button key={name} type="button" className="settings-nav-item"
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
              <HeaderActions slot={actions}>
                <button type="button" className="btn" disabled={!library} onClick={() => setDialog('compare')}>Compare</button>
                <button type="button" className="btn btn-primary" onClick={() => setDialog('add')}>{PLUS}Add a model</button>
              </HeaderActions>
              {added && <div className="notice is-ok" role="status">{added}</div>}
              {pollError && <div className="notice is-bad" role="alert">{pollError}</div>}
              {actionError && <div className="notice is-bad" role="alert">{actionError}</div>}
              <ul className="set-list"><StreamingRow /></ul>
              {!library && !pollError && <div className="set-empty">One moment…</div>}
              {library && (
                <ul className="set-list" aria-label="AI models">
                  {library.models.map((model) => (
                    <ModelRow key={model.id} model={model} library={library} system={system}
                      busy={busy} run={run} onUsed={onUsed} confirm={confirm} />
                  ))}
                </ul>
              )}
              {dialog === 'add' && <AddModelDialog system={system} onClose={() => setDialog(null)} onAdded={(model, downloading) => {
                setDialog(null);
                setAdded(downloading ? `Added ${model.label}. It’s downloading at the bottom of the list.` : `Added ${model.label}, at the bottom of the list.`);
                api.models().then(onUsed).catch(() => {});  // the message box's model picker
              }} />}
              {dialog === 'compare' && library && <CompareModels models={library.models} current={library.current} system={system} onClose={() => setDialog(null)} />}
            </>
          ) : tab === 'Memory' ? (
            <PageBoundary what="memory"><MemoryPage confirm={confirm} actions={actions} /></PageBoundary>
          ) : tab === 'Skills' ? (
            <PageBoundary what="skills"><SkillsPage confirm={confirm} intent={intent} onUseSkill={onUseSkill} actions={actions} /></PageBoundary>
          ) : tab === 'API' ? (
            <PageBoundary what="the API"><ApiPage confirm={confirm} actions={actions} /></PageBoundary>
          ) : tab === 'Changelog' ? (
            <ChangelogNotes />
          ) : tab === 'Connectors' ? (
            <PageBoundary what="connectors"><ConnectorsPage confirm={confirm} intent={intent} actions={actions} onPrompt={onPrompt} /></PageBoundary>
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
                  <li><Row as="label" title="Ask before deleting" desc="Confirm before a chat or folder is removed.">
                    <input className="switch" type="checkbox" role="switch" checked={confirmDelete} onChange={(event) => onToggleConfirmDelete(event.target.checked)} />
                  </Row></li>
                </ul>
              </Section>
              <Section label="Version">
                <ul className="set-list"><VersionRow update={update} /></ul>
              </Section>
              <UsageCountsSection />
            </>
          )}
        </div>
      </div>
    </Popup>
  );
}
