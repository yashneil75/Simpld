import { useEffect, useState } from 'react';
import Popup, { PopupClose } from './Popup.jsx';
import ModelStats from './ModelStats.jsx';
import { api, desktop } from '../api.js';
import { BACK, BROWSER, DIFF, FILE, FOLDER, STATS, TERMINAL } from './icons.jsx';

/* The workspace popup's views: programs Simpld left running in the
 * background, a file explorer for the current project, and the changes this
 * chat's file tools made, as diffs. */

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

// A faint sketch of what will fill the tab, above a line saying when it will.
const SKETCH = {
  programs: [[0, 5, 2], [1, 7, 3], [2, 4, 2]],
  changes: [[0, 6, 2], [1, 4, 3], [2, 7, 2]],
};
function Empty({ kind, title, text }) {
  return (
    <div className="empty">
      <div className={`empty-sketch is-${kind}`} aria-hidden="true">
        {kind === 'browser' ? (
          <>
            <div className="sketch-bar"><i /><i /><i /><b /></div>
            <div className="sketch-page"><b style={{ width: '46%' }} /><b style={{ width: '72%' }} /><b style={{ width: '58%' }} /></div>
          </>
        ) : SKETCH[kind].map(([key, main, side]) => (
          <div key={key} className="sketch-row"><i /><b style={{ flex: main }} /><b style={{ flex: side }} /></div>
        ))}
      </div>
      <div className="empty-title">{title}</div>
      <p>{text}</p>
    </div>
  );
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
  if (!list.length) return <Empty kind="programs" title="Nothing running" text="Programs Simpld leaves running, like a website preview, show up here." />;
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

const statusMark = { added: 'A', modified: 'M', deleted: 'D' };

function Changes({ conversation, refreshKey, onError }) {
  const [files, setFiles] = useState(null);
  const [open, setOpen] = useState(() => new Set());
  const [reload, setReload] = useState(0);

  useEffect(() => { setOpen(new Set()); }, [conversation]);

  useEffect(() => {
    if (conversation == null) { setFiles([]); return undefined; }
    const controller = new AbortController();
    api.changes(conversation, controller.signal).then((data) => setFiles(data.files)).catch((err) => {
      if (err.name !== 'AbortError') onError(err.message);
    });
    return () => controller.abort();
  }, [conversation, refreshKey, reload]);

  const toggle = (path) => setOpen((current) => {
    const next = new Set(current);
    if (next.has(path)) next.delete(path); else next.add(path);
    return next;
  });

  const additions = files?.reduce((sum, file) => sum + file.additions, 0) ?? 0;
  const deletions = files?.reduce((sum, file) => sum + file.deletions, 0) ?? 0;

  return (
    <>
      <div className="files-crumbs">
        <span className="changes-total">
          {files?.length ? <>{files.length} {files.length === 1 ? 'file' : 'files'} <span className="diff-add">+{additions}</span> <span className="diff-del">−{deletions}</span></> : null}
        </span>
        <button type="button" className="crumb-refresh" title="Refresh" aria-label="Refresh changes" onClick={() => setReload((n) => n + 1)}>↻</button>
      </div>
      {files === null ? <p className="panel-empty">Loading…</p> : !files.length ? (
        <Empty kind="changes" title="No changes yet" text="Files Simpld writes or edits in this chat show up here." />
      ) : (
        <ul className="change-list">
          {files.map((file) => (
            <li key={file.path} className="change">
              <button type="button" className="change-row" aria-expanded={open.has(file.path)} onClick={() => toggle(file.path)} title={file.path}>
                <span className={`change-status is-${file.status}`} title={file.status}>{statusMark[file.status]}</span>
                <span className="change-name">{file.name}</span>
                {!file.binary && <span className="change-count"><span className="diff-add">+{file.additions}</span> <span className="diff-del">−{file.deletions}</span></span>}
              </button>
              {open.has(file.path) && (file.binary
                ? <p className="panel-empty">This file isn’t text, or is too big to show.</p>
                : <pre className="diff">{file.diff.split('\n').filter((line, index, lines) => line || index < lines.length - 1).map((line, index) => (
                    <span key={index} className={line.startsWith('@@') ? 'diff-hunk' : line.startsWith('+') ? 'diff-line-add' : line.startsWith('-') ? 'diff-line-del' : undefined}>{line || ' '}{'\n'}</span>
                  ))}{file.truncated && <span className="diff-hunk">… diff cut short</span>}</pre>)}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

const TABS = [
  { view: 'programs', icon: TERMINAL, label: 'Running' },
  { view: 'files', icon: FOLDER, label: 'Files' },
  { view: 'changes', icon: DIFF, label: 'Changes' },
  // Only the desktop app can show web pages.
  ...(desktop.isElectron ? [{ view: 'browser', icon: BROWSER, label: 'Browser' }] : []),
  { view: 'stats', icon: STATS, label: 'Stats' },
];

/* One popup for the chat's surroundings: programs it left running, the
 * project's files, the changes this chat made, and its browser. The browser
 * itself is rendered by App (its webview must never move in the DOM) and laid
 * over this popup's body by CSS (.browser-panel.is-shown). */
export default function WorkspacePopup({ view, onView, onClose, project, conversation, refreshKey }) {
  // Errors show here: the app's own error line is hidden under the popup.
  const [error, onError] = useState('');
  useEffect(() => { onError(''); }, [view]);
  return (
    <Popup label="Workspace" className="workspace-popup" onClose={onClose}>
      <div className="workspace-head">
        <div className="tabs" role="tablist" aria-label="Workspace">
          {TABS.map((tab) => (
            <button key={tab.view} type="button" role="tab" className="tab" aria-selected={view === tab.view}
              onClick={() => onView(tab.view)}>
              {tab.icon}<span>{tab.label}</span>
            </button>
          ))}
        </div>
        <PopupClose onClose={onClose} />
      </div>
      <div className="workspace-body" role="tabpanel" aria-label={TABS.find((tab) => tab.view === view)?.label}>
        {error && <div className="error-bubble workspace-error" role="alert">{error}</div>}
        {view === 'programs' && <Programs onError={onError} />}
        {view === 'files' && <Files project={project} refreshKey={refreshKey} onError={onError} />}
        {view === 'changes' && <Changes conversation={conversation} refreshKey={refreshKey} onError={onError} />}
        {view === 'browser' && conversation == null && <Empty kind="browser" title="No browser yet" text="Each chat has its own browser. Send a message and it opens here." />}
        {view === 'stats' && <ModelStats />}
      </div>
    </Popup>
  );
}
