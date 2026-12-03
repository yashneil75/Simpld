import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { BACK, FILE, FOLDER, TERMINAL } from './icons.jsx';

/* Right-hand panel: programs Simpld left running in the background, and a
 * file explorer for the current project. */

function elapsed(start, end) {
  const seconds = Math.max(0, Math.round((end ?? Date.now() / 1000) - start));
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

function size(bytes) {
  if (bytes == null) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

const statusLabel = { running: 'Running', stopped: 'Stopped', exited: 'Finished' };

function Programs({ onError }) {
  const [list, setList] = useState(null);
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    const poll = async () => {
      try {
        const { processes } = await api.processes(controller.signal);
        setList(processes);
      } catch (err) {
        if (err.name === 'AbortError') return;
      }
      if (!controller.signal.aborted) timer = setTimeout(poll, 2000);
    };
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);

  async function act(id, action) {
    setBusy(id);
    try {
      if (action === 'stop') {
        const updated = await api.stopProcess(id);
        setList((current) => current.map((item) => item.id === id ? { ...item, ...updated, output: item.output } : item));
      } else {
        await api.removeProcess(id);
        setList((current) => current.filter((item) => item.id !== id));
      }
    } catch (err) {
      onError(err.message);
    } finally {
      setBusy(null);
    }
  }

  if (list === null) return <p className="panel-empty">Loading…</p>;
  if (!list.length) return <p className="panel-empty">Nothing running. When Simpld starts a program that keeps going, like a website preview, it shows up here.</p>;
  return (
    <ul className="proc-list">
      {list.map((item) => (
        <li key={item.id} className={`proc is-${item.status}`}>
          <div className="proc-row">
            <button type="button" className="proc-main" aria-expanded={open === item.id} onClick={() => setOpen(open === item.id ? null : item.id)} title={item.command}>
              <span className="proc-dot" aria-hidden="true" />
              <span className="proc-command">{item.command}</span>
            </button>
            {item.status === 'running'
              ? <button type="button" className="proc-action is-stop" disabled={busy === item.id} onClick={() => act(item.id, 'stop')}>Stop</button>
              : <button type="button" className="proc-action" disabled={busy === item.id} onClick={() => act(item.id, 'remove')}>Clear</button>}
          </div>
          <div className="proc-meta">
            {statusLabel[item.status] ?? item.status}
            {item.status === 'exited' && item.exit_code ? ` (code ${item.exit_code})` : ''}
            {' · '}{elapsed(item.started, item.finished)}
            {' · #'}{item.id}
          </div>
          {open === item.id && <pre className="proc-output">{item.output || 'No output yet.'}</pre>}
        </li>
      ))}
    </ul>
  );
}

function Files({ project, refreshKey, onError }) {
  const [path, setPath] = useState('');
  const [data, setData] = useState(null);
  const [showHidden, setShowHidden] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => { setPath(''); }, [project]);

  useEffect(() => {
    const controller = new AbortController();
    api.files(path, controller.signal).then(setData).catch((err) => {
      if (err.name === 'AbortError') return;
      if (path) setPath('');
      else onError(err.message);
    });
    return () => controller.abort();
  }, [path, project, refreshKey, reload]);

  const absolute = (relative) => {
    const separator = data.root.includes('\\') ? '\\' : '/';
    return `${data.root}${separator}${relative.replaceAll('/', separator)}`;
  };

  async function openFile(entry) {
    if (entry.dir) { setPath(entry.path); return; }
    if (!window.electron?.openPath) { onError('Opening files works in the Simpld desktop app.'); return; }
    const problem = await window.electron.openPath(absolute(entry.path));
    if (problem) onError(problem);
  }

  const crumbs = path ? path.split('/') : [];
  const entries = data?.entries.filter((entry) => showHidden || !entry.hidden) ?? [];
  const hiddenCount = (data?.entries.length ?? 0) - entries.length;

  return (
    <>
      <div className="files-crumbs">
        {path && <button type="button" className="side-icon" aria-label="Up one folder" title="Up one folder" onClick={() => setPath(crumbs.slice(0, -1).join('/'))}>{BACK}</button>}
        <button type="button" className="crumb" onClick={() => setPath('')}>{project?.split(/[\\/]/).filter(Boolean).at(-1) || 'Project'}</button>
        {crumbs.map((part, index) => (
          <span key={index} className="crumb-part">
            <span className="crumb-sep">/</span>
            <button type="button" className="crumb" onClick={() => setPath(crumbs.slice(0, index + 1).join('/'))}>{part}</button>
          </span>
        ))}
        <button type="button" className="crumb-refresh" title="Refresh" aria-label="Refresh files" onClick={() => setReload((n) => n + 1)}>↻</button>
      </div>
      {data === null ? <p className="panel-empty">Loading…</p> : (
        <ul className="file-list">
          {!entries.length && <li className="panel-empty">This folder is empty.</li>}
          {entries.map((entry) => (
            <li key={entry.path}>
              <button type="button" className="file-row" onClick={() => openFile(entry)} title={entry.dir ? `Open ${entry.name}` : `Open ${entry.name} in its app`}>
                <span className={`file-icon${entry.dir ? ' is-dir' : ''}`}>{entry.dir ? FOLDER : FILE}</span>
                <span className="file-name">{entry.name}</span>
                {!entry.dir && <span className="file-size">{size(entry.size)}</span>}
              </button>
              {window.electron?.revealPath && <button type="button" className="file-reveal" title="Show in folder" aria-label={`Show ${entry.name} in folder`} onClick={() => window.electron.revealPath(absolute(entry.path))}>↗</button>}
            </li>
          ))}
        </ul>
      )}
      {(hiddenCount > 0 || showHidden) && <button type="button" className="files-hidden-toggle" onClick={() => setShowHidden((v) => !v)}>
        {showHidden ? 'Hide hidden files' : `Show ${hiddenCount} hidden`}
      </button>}
    </>
  );
}

export default function SidePanel({ project, refreshKey, onError }) {
  const [tab, setTab] = useState(() => {
    try { return localStorage.getItem('simpld.panelTab') === 'files' ? 'files' : 'programs'; } catch { return 'programs'; }
  });
  const choose = (next) => {
    setTab(next);
    try { localStorage.setItem('simpld.panelTab', next); } catch { /* Storage may be unavailable. */ }
  };
  return (
    <aside className="side-panel" aria-label="Programs and files">
      <div className="panel-tabs" role="tablist">
        <button type="button" role="tab" aria-selected={tab === 'programs'} className="panel-tab" onClick={() => choose('programs')}>{TERMINAL}<span>Running</span></button>
        <button type="button" role="tab" aria-selected={tab === 'files'} className="panel-tab" onClick={() => choose('files')}>{FOLDER}<span>Files</span></button>
      </div>
      <div className="panel-body">
        {tab === 'programs' ? <Programs onError={onError} /> : <Files project={project} refreshKey={refreshKey} onError={onError} />}
      </div>
    </aside>
  );
}
