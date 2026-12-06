import { useEffect, useRef, useState } from 'react';
import { api, desktop } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import AddConnectorDialog from './AddConnectorDialog.jsx';
import { ConnectorTile, Gallery, statusOf, whereOf } from './ConnectorBits.jsx';
import { joinArgs, readConfig } from './connectorCatalog.js';
import { BIN, CHEVRON, EDIT, PLUG, PLUS } from './icons.jsx';

const POLL_MS = 1500;
const toolsOf = (server) => (Array.isArray(server?.tools) ? server.tools : []);
const plural = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`;
// A tool's own name, made readable. The connector-supplied title is shown
// beside it but never instead of it: a connector can title anything anything.
export const toolName = (tool) => String(tool.name ?? '').replaceAll('_', ' ');

function summary(server) {
  const tools = toolsOf(server);
  const on = tools.filter((tool) => tool.enabled).length;
  const where = whereOf(server);
  switch (server.state) {
    case 'connected': return `${on === tools.length ? plural(tools.length, 'tool') : `${on} of ${plural(tools.length, 'tool')} on`} · ${where}`;
    case 'connecting': return `Connecting… · ${where}`;
    case 'failed': return `Couldn’t connect · ${where}`;
    case 'needs_auth': return `Needs a key · ${where}`;
    case 'disabled': return `Off · ${where}`;
    default: return where;
  }
}

function ToolRow({ server, tool, onChange }) {
  const title = typeof tool.title === 'string' && tool.title.trim() && tool.title.trim().toLowerCase() !== toolName(tool).toLowerCase() ? tool.title.trim() : null;
  const always = server.auto_approve || tool.auto;
  const label = toolName(tool);
  return (
    <li className={`tool-row${tool.enabled ? '' : ' is-off'}`}>
      <div className="tool-text">
        <div className="tool-name">{label}</div>
        {title && <div className="tool-title">The connector calls this “{title}”</div>}
        {tool.description && <div className="tool-desc" title={tool.description}>{tool.description}</div>}
        {tool.omitted && tool.enabled && <div className="tool-warn">Not being sent to the AI right now, because too many tools are on. Turn off ones you don’t need.</div>}
      </div>
      <button type="button" className={`ask-pill${always ? ' is-always' : ''}`} aria-pressed={always} disabled={!tool.enabled || server.auto_approve}
        aria-label={`Always allow ${label} without asking`} title={server.auto_approve ? 'Everything from this connector is always allowed' : always ? 'Simpld uses this without asking. Click to ask first.' : 'Simpld asks you first. Click to always allow.'}
        onClick={() => onChange({ auto: !tool.auto })}>
        {always ? 'Always allowed' : 'Asks first'}
      </button>
      <input className="settings-switch" type="checkbox" role="switch" aria-label={`Let the AI use ${label}`} checked={tool.enabled} onChange={(event) => onChange({ enabled: event.target.checked })} />
    </li>
  );
}

function ConnectorRow({ server, configPath, open, onToggleOpen, error, retrying, onEnable, onAutoApprove, onTool, onRetry, onEdit, onRemove }) {
  const status = statusOf(server);
  const tools = toolsOf(server);
  const config = readConfig(server);
  const bodyId = `conn-body-${server.name}`;
  const omitted = tools.filter((tool) => tool.omitted && tool.enabled).length;
  const technical = server.transport === 'stdio' ? joinArgs(config.command ? [config.command, ...config.args] : config.args) : config.url;
  const broken = server.state === 'failed' || server.state === 'needs_auth';
  return (
    <li className={`lib-row conn-row${open ? ' is-open' : ''}`} id={`conn-${server.name}`}>
      <div className="conn-head">
        <button type="button" className="lib-row-main" aria-expanded={open} aria-controls={bodyId} onClick={onToggleOpen}>
          <ConnectorTile server={server} />
          <span className="lib-row-text">
            <span className="lib-row-title"><span className="lib-row-name">{server.name}</span></span>
            <span className={`lib-row-desc is-one-line conn-summary is-${status.tone}`}>
              <span className="sr-only">{status.label}. </span>{summary(server)}
            </span>
          </span>
          {CHEVRON}
        </button>
        <span className="lib-row-side">
          <input className="settings-switch" type="checkbox" role="switch" aria-label={`Turn ${server.name} on`} checked={server.enabled} onChange={(event) => onEnable(event.target.checked)} />
        </span>
      </div>
      {error && !open && <div className="conn-row-error" role="alert">{error}</div>}
      {open && (
        <div className="conn-body" id={bodyId}>
          {error && <div className="lib-error" role="alert">{error}</div>}
          {broken && (
            <div className={`lib-callout ${server.state === 'needs_auth' ? 'is-warn' : 'is-bad'} has-action`}>
              <span>{server.error || (server.state === 'needs_auth' ? 'It needs a key before it can connect.' : 'It couldn’t start or be reached.')}</span>
              <span className="callout-actions">
                {server.state === 'needs_auth' && <button type="button" className="btn btn-small" onClick={onEdit}>Add a key</button>}
                <button type="button" className="btn btn-small" disabled={retrying} onClick={onRetry}>{retrying && <span className="spinner" />}{retrying ? 'Trying…' : 'Try again'}</button>
              </span>
            </div>
          )}
          {server.state === 'connecting' && (
            <div className="lib-loading"><span className="spinner" /> {server.transport === 'stdio' ? 'Starting it up. The first time can take a minute while it downloads.' : 'Connecting to it now.'}</div>
          )}
          {server.state === 'disabled' && <p className="lib-muted">This connector is off, so the AI can’t use it. Turn it on with the switch above.</p>}

          {tools.length > 0 && (
            <>
              <label className="always-row">
                <span className="always-text">
                  <span className="always-title">Always allow everything from {server.name}</span>
                  <span className="always-hint">Simpld uses its tools without asking you first. Leave this off for connectors that can change, delete or send things.</span>
                </span>
                <input className="settings-switch" type="checkbox" role="switch" checked={server.auto_approve} onChange={(event) => onAutoApprove(event.target.checked)} />
              </label>
              <h3 className="detail-label">What it can do <span className="detail-count">{plural(tools.length, 'tool')}</span></h3>
              {omitted > 0 && <div className="lib-callout is-warn">{omitted === 1 ? 'One tool isn’t' : `${omitted} tools aren’t`} being sent to the AI, because too many are turned on across your connectors.</div>}
              <ul className="tool-list">
                {tools.map((tool) => <ToolRow key={tool.name} server={server} tool={tool} onChange={(change) => onTool(tool.name, change)} />)}
              </ul>
            </>
          )}
          {server.state === 'connected' && tools.length === 0 && <p className="lib-muted">It’s connected, but it doesn’t offer any tools.</p>}

          <div className="conn-actions">
            <details className="disclosure is-inline">
              <summary>Technical details</summary>
              <div className="disclosure-body detail-path">
                <div>{server.transport === 'stdio' ? 'Runs' : server.transport === 'sse' ? 'Connects (SSE) to' : 'Connects to'}: {technical || 'nothing set'}</div>
                {server.server_info?.name && <div>Reports itself as {String(server.server_info.name)}{server.server_info.version ? ` ${String(server.server_info.version)}` : ''}</div>}
                {configPath && <div>Saved in {configPath}</div>}
              </div>
            </details>
            <span className="sheet-foot-gap" />
            <button type="button" className="btn btn-small btn-ghost" onClick={onEdit}>{EDIT}Edit</button>
            <button type="button" className="btn btn-small btn-ghost btn-danger-quiet" onClick={onRemove}>{BIN}Remove</button>
          </div>
        </div>
      )}
    </li>
  );
}

export default function ConnectorsPage({ confirm, intent }) {
  const mounted = useMounted();
  const [data, setData] = useState(null);
  const [pollError, setPollError] = useState('');
  // Switches flipped but not yet confirmed by the backend, keyed by what they change.
  const [pending, setPending] = useState({});
  const [rowErrors, setRowErrors] = useState({});
  const [retrying, setRetrying] = useState([]);
  const [expanded, setExpanded] = useState([]);
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState('');
  const noticeTimer = useRef(null);
  // Bumped by every change, so a poll that started before it can't undo it.
  const version = useRef(0);
  const order = useRef([]);
  const refresh = useRef(() => {});

  useEffect(() => {
    let timer;
    let controller;
    async function poll() {
      clearTimeout(timer);
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      const started = version.current;
      try {
        const next = await api.mcp(signal);
        if (signal.aborted) return;
        if (started === version.current) setData(next);
        setPollError('');
      } catch (err) {
        if (!signal.aborted) setPollError(err.message);
      } finally {
        if (!signal.aborted && document.visibilityState === 'visible') timer = setTimeout(poll, POLL_MS);
      }
    }
    refresh.current = poll;
    const onVisible = () => { if (document.visibilityState === 'visible') poll(); };
    poll();
    document.addEventListener('visibilitychange', onVisible);
    return () => { controller?.abort(); clearTimeout(timer); document.removeEventListener('visibilitychange', onVisible); };
  }, []);

  useEffect(() => { if (intent?.add) setDialog({ start: intent.add }); }, [intent]);
  useEffect(() => () => clearTimeout(noticeTimer.current), []);

  function say(text) {
    setNotice(text);
    clearTimeout(noticeTimer.current);
    noticeTimer.current = setTimeout(() => { if (mounted.current) setNotice(''); }, 9000);
  }

  const putServer = (next) => setData((current) => {
    if (!current || !next?.name) return current;
    const has = current.servers.some((item) => item.name === next.name);
    return { ...current, servers: has ? current.servers.map((item) => (item.name === next.name ? next : item)) : [...current.servers, next] };
  });
  const clearError = (name) => setRowErrors(({ [name]: _, ...rest }) => rest);

  // Show the change at once; the backend's answer replaces it, or it springs back.
  async function change(name, key, value, call) {
    version.current += 1;
    clearError(name);
    setPending((current) => ({ ...current, [key]: value }));
    try {
      const next = await call();
      version.current += 1;
      if (mounted.current) putServer(next);
    } catch (err) {
      if (mounted.current) setRowErrors((current) => ({ ...current, [name]: err.message }));
    } finally {
      if (mounted.current) setPending(({ [key]: _, ...rest }) => rest);
    }
  }

  async function retry(server) {
    if (retrying.includes(server.name)) return;
    clearError(server.name);
    setRetrying((current) => [...current, server.name]);
    version.current += 1;
    try {
      const next = await api.reconnectMcpServer(server.name);
      version.current += 1;
      if (mounted.current) putServer(next);
    } catch (err) {
      if (mounted.current) setRowErrors((current) => ({ ...current, [server.name]: err.message }));
    } finally {
      if (mounted.current) setRetrying((current) => current.filter((name) => name !== server.name));
    }
  }

  async function remove(server) {
    if (!await confirm('Remove this connector?', `“${server.name}” will be taken out of Simpld, and the AI won’t be able to use it any more.`, false, 'Remove')) return;
    clearError(server.name);
    version.current += 1;
    try {
      await api.removeMcpServer(server.name);
      version.current += 1;
      if (!mounted.current) return;
      setData((current) => current && ({ ...current, servers: current.servers.filter((item) => item.name !== server.name) }));
      setExpanded((current) => current.filter((name) => name !== server.name));
      say(`Removed ${server.name}.`);
    } catch (err) {
      if (mounted.current) setRowErrors((current) => ({ ...current, [server.name]: err.message }));
    }
  }

  function saved(server, isNew) {
    version.current += 1;
    putServer(server);
    setDialog(null);
    if (isNew) {
      setExpanded((current) => (current.includes(server.name) ? current : [...current, server.name]));
      say(`Added ${server.name}. It’s starting now.`);
      requestAnimationFrame(() => document.getElementById(`conn-${server.name}`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }));
    } else {
      say(`Saved ${server.name}. It’s reconnecting.`);
    }
    refresh.current();
  }

  // Apply switches still waiting on the backend over the latest poll.
  const servers = (data?.servers ?? []).map((server) => {
    const tools = toolsOf(server);
    const own = (key) => pending[`${server.name}|${key}`];
    const enabled = own('enabled');
    const auto = own('auto');
    return {
      ...server,
      ...(enabled !== undefined ? { enabled, state: enabled ? (server.state === 'disabled' ? 'connecting' : server.state) : 'disabled' } : {}),
      ...(auto !== undefined ? { auto_approve: auto } : {}),
      tools: tools.map((tool) => ({
        ...tool,
        ...(own(`tool|${tool.name}|enabled`) !== undefined ? { enabled: own(`tool|${tool.name}|enabled`) } : {}),
        ...(own(`tool|${tool.name}|auto`) !== undefined ? { auto: own(`tool|${tool.name}|auto`) } : {}),
      })),
    };
  });
  // Rows keep the order they first appeared in, whatever order a poll returns.
  const names = servers.map((server) => server.name);
  order.current = [...order.current.filter((name) => names.includes(name)), ...names.filter((name) => !order.current.includes(name))];
  servers.sort((a, b) => order.current.indexOf(a.name) - order.current.indexOf(b.name));
  const taken = servers.map((server) => server.name);

  return (
    <div className="pane lib-pane">
      <div className="bar">
        <div className={`bar-drag${desktop.isElectron ? ' draggable' : ''}`} />
      </div>
      <div className="lib-scroll">
        <div className="lib">
          <header className="lib-head">
            <div className="lib-head-text">
              <h1>Connectors</h1>
              <p>Connectors let the AI use other apps and services, like a folder of files, a web browser or GitHub. They’re built on MCP, an open standard, so most made for other AI apps work here too.</p>
            </div>
            <div className="lib-head-actions">
              <button type="button" className="btn btn-primary" onClick={() => setDialog({ start: 'choose' })}>{PLUS}Add a connector</button>
            </div>
          </header>

          {notice && <div className="lib-notice" role="status">{notice}</div>}
          {pollError && <div className="lib-error" role="alert">{pollError}</div>}
          {data?.error && <div className="lib-error" role="alert">{data.error}</div>}
          {!data && !pollError && <div className="lib-loading"><span className="spinner" /> One moment…</div>}

          {data && servers.length === 0 && (
            <div className="lib-empty is-gallery">
              <div className="lib-empty-icon">{PLUG}</div>
              <h2>Connect the AI to more things</h2>
              <p>Each connector gives the AI a new ability. Start with one of these, or set up your own.</p>
              <Gallery onPick={(item) => setDialog({ start: `popular:${item.id}` })} />
              <button type="button" className="btn btn-ghost" onClick={() => setDialog({ start: 'choose' })}>Set up a different one</button>
            </div>
          )}

          {servers.length > 0 && (
            <ul className="lib-list" aria-label="Your connectors">
              {servers.map((server) => {
                const { name } = server;
                return (
                  <ConnectorRow
                    key={name}
                    server={server}
                    configPath={data?.config_path}
                    open={expanded.includes(name)}
                    onToggleOpen={() => setExpanded((current) => (current.includes(name) ? current.filter((item) => item !== name) : [...current, name]))}
                    error={rowErrors[name]}
                    retrying={retrying.includes(name)}
                    onEnable={(value) => change(name, `${name}|enabled`, value, () => api.setMcpEnabled(name, value))}
                    onAutoApprove={(value) => change(name, `${name}|auto`, value, () => api.setMcpAutoApprove(name, value))}
                    onTool={(tool, patch) => {
                      const [field, value] = Object.entries(patch)[0];
                      change(name, `${name}|tool|${tool}|${field}`, value, () => api.setMcpTool(name, tool, patch));
                    }}
                    onRetry={() => retry(server)}
                    onEdit={() => setDialog({ editing: (data?.servers ?? []).find((item) => item.name === name) ?? server })}
                    onRemove={() => remove(server)}
                  />
                );
              })}
            </ul>
          )}
        </div>
      </div>

      {dialog && (
        <AddConnectorDialog
          taken={taken}
          editing={dialog.editing ?? null}
          start={dialog.start}
          onClose={() => setDialog(null)}
          onSaved={saved}
          onImported={(result) => {
            if (result.added.length) {
              setExpanded((current) => [...current, ...result.added.filter((name) => !current.includes(name))]);
              refresh.current();
            }
          }}
        />
      )}
    </div>
  );
}
