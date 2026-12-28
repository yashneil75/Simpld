import { useEffect, useRef, useState } from 'react';
import { api, desktop } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import GuideDialog from './GuideDialog.jsx';
import AddConnectorDialog from './AddConnectorDialog.jsx';
import { hostOf, joinArgs, readConfig, whereOf } from './connectorConfig.js';
import { HeaderActions, MoreMenu, Row } from './SettingsBits.jsx';
import { BIN, CHEVRON, EDIT, PLUS } from './icons.jsx';

const POLL_MS = 1500;
const toolsOf = (server) => (Array.isArray(server?.tools) ? server.tools : []);
const plural = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`;
// A tool's own name, made readable. The connector-supplied title is shown
// beside it but never instead of it: a connector can title anything anything.
export const toolName = (tool) => String(tool.name ?? '').replaceAll('_', ' ');

// A connector's state as one line under its name, and the tone of that line.
function summary(server) {
  const tools = toolsOf(server);
  const on = tools.filter((tool) => tool.enabled).length;
  const [tone, text] = (() => {
    if (server.auth?.state === 'signing_in') return ['busy', 'Waiting for your browser'];
    switch (server.state) {
      case 'connected':
        if (server.auth?.needs_more) return ['warn', 'Needs more access'];
        return ['ok', on === tools.length ? plural(tools.length, 'tool') : `${on} of ${plural(tools.length, 'tool')} on`];
      case 'connecting': return ['busy', 'Connecting…'];
      case 'failed': return ['bad', server.retrying ? 'Couldn’t connect, trying again' : 'Couldn’t connect'];
      case 'needs_auth':
        if (server.auth?.state === 'expired') return ['warn', 'Sign in again'];
        if (server.auth?.can_sign_in) return ['warn', 'Not signed in'];
        return ['warn', server.auth?.state === 'key' ? 'The key wasn’t accepted' : 'Needs a key'];
      case 'disabled': return ['off', 'Off'];
      default: return ['off', ''];
    }
  })();
  return { tone, text: [text, whereOf(server)].filter(Boolean).join(' · ') };
}

// What went wrong in plain words, then whatever the program itself printed.
function Problem({ text }) {
  const [first, ...rest] = String(text ?? '').split('\n\n');
  const output = rest.join('\n\n').replace(/^What the server said:\n/, '');
  return <>
    <span className="notice-text">{first}</span>
    {output && <details className="disclosure conn-output"><summary>What it said</summary><pre className="code-block">{output}</pre></details>}
  </>;
}

function ToolRow({ server, tool, onChange }) {
  const always = server.auto_approve || tool.auto;
  const label = toolName(tool);
  return (
    <Row className={tool.enabled ? '' : 'is-inactive'} title={label} wrap
      desc={<>
        {tool.description && <span title={tool.description}>{tool.description}</span>}
        {tool.omitted && tool.enabled && <span className="error-text"> Not being sent to the AI right now, because too many tools are on. Turn off ones you don’t need.</span>}
      </>}>
      {tool.enabled && <button type="button" className="link-btn" aria-pressed={always} disabled={server.auto_approve}
        aria-label={`Always allow ${label} without asking`} title={server.auto_approve ? 'Everything from this connector is always allowed' : always ? 'Simpld uses this without asking. Click to ask first.' : 'Simpld asks you first. Click to always allow.'}
        onClick={() => onChange({ auto: !tool.auto })}>
        {always ? 'Always allowed' : 'Asks first'}
      </button>}
      <input className="switch" type="checkbox" role="switch" aria-label={`Let the AI use ${label}`} checked={tool.enabled} onChange={(event) => onChange({ enabled: event.target.checked })} />
    </Row>
  );
}

function ConnectorRow({ server, configPath, open, onToggleOpen, error, busy, onEnable, onAutoApprove, onTool, onRetry, onSignIn, onCancelSignIn, onSignOut, onEdit, onRemove }) {
  const status = summary(server);
  const tools = toolsOf(server);
  const config = readConfig(server);
  const bodyId = `conn-body-${server.name}`;
  const omitted = tools.filter((tool) => tool.omitted && tool.enabled).length;
  const technical = server.transport === 'stdio' ? joinArgs(config.command ? [config.command, ...config.args] : config.args) : config.url;
  const auth = server.auth ?? {};
  const host = hostOf(config.url);
  const signingIn = auth.state === 'signing_in';
  const signedIn = auth.state === 'signed_in';
  const canSignIn = server.enabled && (auth.can_sign_in || auth.needs_more);
  const signInLabel = auth.needs_more ? 'Allow access' : signedIn || auth.state === 'expired' ? 'Sign in again' : 'Sign in';
  const broken = !signingIn && (server.state === 'failed' || server.state === 'needs_auth');
  return (
    <li id={`conn-${server.name}`}>
      <div className="set-row">
        <button type="button" className="set-row-main" aria-expanded={open} aria-controls={bodyId} onClick={onToggleOpen}>
          <span className="set-row-text">
            <span className="set-row-title">{server.name}</span>
            <span className={`set-row-desc is-${status.tone}`}>
              {status.text}
            </span>
          </span>
          {CHEVRON}
        </button>
        <span className="set-row-side">
          {(canSignIn || signingIn) && (
            <button type="button" className={`btn btn-small${signingIn ? '' : ' btn-primary'}`} disabled={busy} onClick={signingIn ? onCancelSignIn : onSignIn}
              aria-label={signingIn ? `Cancel signing in to ${server.name}` : `${signInLabel}: ${server.name}`}>
              {busy && <span className="spinner" />}{signingIn ? 'Cancel' : signInLabel}
            </button>
          )}
          <input className="switch" type="checkbox" role="switch" aria-label={`Turn ${server.name} on`} checked={server.enabled} onChange={(event) => onEnable(event.target.checked)} />
        </span>
      </div>
      {error && !open && <div className="conn-body error-text" role="alert">{error}</div>}
      {open && (
        <div className="conn-body" id={bodyId}>
          {error && <div className="notice is-bad" role="alert">{error}</div>}
          {signingIn && (
            <div className="notice" role="status">
              <span className="notice-text">Sign in to {host} on the page that opened in your browser, then come back here.</span>
              {auth.url && <span className="notice-actions"><a className="btn btn-small" href={auth.url} target="_blank" rel="noreferrer">Open the page again</a></span>}
            </div>
          )}
          {auth.error && !signingIn && (
            <div className="notice is-bad" role="alert">
              <span className="notice-text">{auth.error}</span>
              {auth.error_kind === 'client' && <span className="notice-actions"><button type="button" className="btn btn-small" onClick={() => onEdit('client')}>Edit</button></span>}
            </div>
          )}
          {broken && !(auth.error && auth.can_sign_in) && (
            <div className={`notice ${server.state === 'needs_auth' ? 'is-warn' : 'is-bad'}`}>
              <Problem text={server.error || 'It couldn’t start or be reached.'} />
              <span className="notice-actions">
                {server.state === 'needs_auth' && !auth.can_sign_in && <button type="button" className="btn btn-small" onClick={() => onEdit('key')}>{auth.state === 'key' ? 'Change the key' : 'Add a key'}</button>}
                {!auth.can_sign_in && <button type="button" className="btn btn-small" disabled={busy} onClick={onRetry}>{busy && <span className="spinner" />}{busy ? 'Trying…' : 'Try again'}</button>}
              </span>
            </div>
          )}
          {server.state === 'connected' && auth.needs_more && !signingIn && (
            <div className="notice is-warn"><span className="notice-text">A tool was turned away, because it needs more access than your sign-in gives. Press Allow access to add it.</span></div>
          )}
          {signedIn && (
            <ul className="set-list">
              <Row title="Signed in" desc={`Your sign-in to ${host} is kept on this computer.`} wrap>
                {!canSignIn && !signingIn && server.enabled && <button type="button" className="link-btn" disabled={busy} onClick={onSignIn}>Switch account</button>}
                <button type="button" className="btn btn-small" disabled={busy} onClick={onSignOut}>Sign out</button>
              </Row>
            </ul>
          )}
          {server.state === 'connecting' && server.transport === 'stdio' && <p className="hint">The first start can take a minute while it downloads.</p>}

          {tools.length > 0 && (
            <>
              <ul className="set-list">
                <li><Row as="label" title={`Always allow everything from ${server.name}`} desc="Leave off for connectors that can change, delete or send things." wrap>
                  <input className="switch" type="checkbox" role="switch" checked={server.auto_approve} onChange={(event) => onAutoApprove(event.target.checked)} />
                </Row></li>
              </ul>
              <h3 className="label">What it can do</h3>
              {omitted > 0 && <div className="notice is-warn">{omitted === 1 ? 'One tool isn’t' : `${omitted} tools aren’t`} being sent to the AI, because too many are turned on across your connectors.</div>}
              <ul className="set-list">
                {tools.map((tool) => <ToolRow key={tool.name} server={server} tool={tool} onChange={(change) => onTool(tool.name, change)} />)}
              </ul>
            </>
          )}
          {server.state === 'connected' && tools.length === 0 && <p className="hint">It’s connected, but it doesn’t offer any tools.</p>}

          <div className="conn-foot">
            <details className="disclosure">
              <summary>Technical details</summary>
              <div className="disclosure-body path">
                <div>{server.transport === 'stdio' ? 'Runs' : server.transport === 'sse' ? 'Connects (SSE) to' : 'Connects to'}: {technical || 'nothing set'}</div>
                {server.server_info?.name && <div>Reports itself as {String(server.server_info.name)}{server.server_info.version ? ` ${String(server.server_info.version)}` : ''}</div>}
                {configPath && <div>Saved in {configPath}</div>}
              </div>
            </details>
            <button type="button" className="btn btn-small btn-ghost" onClick={() => onEdit()}>{EDIT}Edit</button>
            <button type="button" className="btn btn-small btn-ghost is-danger" onClick={onRemove}>{BIN}Remove</button>
          </div>
        </div>
      )}
    </li>
  );
}

export default function ConnectorsPage({ confirm, intent, actions, onPrompt }) {
  const [guide, setGuide] = useState(false);
  const mounted = useMounted();
  const [data, setData] = useState(null);
  const [pollError, setPollError] = useState('');
  // Switches flipped but not yet confirmed by the backend, keyed by what they change.
  const [pending, setPending] = useState({});
  const [rowErrors, setRowErrors] = useState({});
  const [busy, setBusy] = useState([]);   // names with a button's request under way
  const [expanded, setExpanded] = useState([]);
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState('');
  const noticeTimer = useRef(null);
  // Bumped by every change, so a poll that started before it can't undo it.
  const version = useRef(0);
  const order = useRef([]);
  const refresh = useRef(() => {});
  const lastAuth = useRef({});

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
    window.addEventListener('focus', poll);   // back from the browser
    return () => { controller?.abort(); clearTimeout(timer); document.removeEventListener('visibilitychange', onVisible); window.removeEventListener('focus', poll); };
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

  // A button whose answer is the connector's new state.
  async function act(name, call) {
    if (busy.includes(name)) return null;
    clearError(name);
    setBusy((current) => [...current, name]);
    version.current += 1;
    try {
      const next = await call();
      version.current += 1;
      if (mounted.current) putServer(next);
      return next;
    } catch (err) {
      if (mounted.current) setRowErrors((current) => ({ ...current, [name]: err.message }));
      return null;
    } finally {
      if (mounted.current) setBusy((current) => current.filter((item) => item !== name));
    }
  }

  const show = (name) => setExpanded((current) => (current.includes(name) ? current : [...current, name]));

  async function signIn(name) {
    show(name);
    const started = act(name, () => api.signInMcp(name));
    try {
      await desktop.openPage(started.then((next) => next?.auth?.url));
    } catch {
      if (mounted.current) setRowErrors((current) => ({ ...current, [name]: 'Simpld couldn’t open your browser. Use “Open the page again” below.' }));
    }
  }

  async function signOut(name) {
    if (await act(name, () => api.signOutMcp(name))) say(`Signed out of ${name}.`);
  }

  // The browser part of a sign-in ends out of sight, so say when it worked.
  useEffect(() => {
    for (const { name, auth } of data?.servers ?? []) {
      if (lastAuth.current[name] === 'signing_in' && auth?.state === 'signed_in' && !auth.error) say(`Signed in to ${name}.`);
      lastAuth.current[name] = auth?.state;
    }
  });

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
      document.getElementById('add-connector')?.focus();   // its own button is gone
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
      say(`Added ${server.name}. It’s connecting now.`);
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
    <>
      <HeaderActions slot={actions}>
        <MoreMenu label="More connector actions" items={[{ label: 'How connectors work', onClick: () => setGuide(true) }]} />
        <button type="button" id="add-connector" className="btn btn-primary" onClick={() => setDialog({ start: 'choose' })}>{PLUS}Add a connector</button>
      </HeaderActions>

      {notice && <div className="notice is-ok" role="status">{notice}</div>}
      {pollError && <div className="notice is-bad" role="alert">{pollError}</div>}
      {data?.error && <div className="notice is-bad" role="alert">{data.error}</div>}
      {!data && !pollError && <p className="set-empty" role="status">One moment…</p>}

      {data && servers.length === 0 && (
        <div className="set-empty">
          <p>No connectors yet. A connector lets the AI use another app or service for you. Add one with the web address or command from its instructions. Simpld asks before the AI uses it, unless you say otherwise.</p>
          <div className="set-empty-actions"><button type="button" className="btn" onClick={() => setGuide(true)}>Show me how</button></div>
        </div>
      )}

      {servers.length > 0 && (
        <ul className="set-list" aria-label="Your connectors">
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
                busy={busy.includes(name)}
                onEnable={(value) => change(name, `${name}|enabled`, value, () => api.setMcpEnabled(name, value))}
                onAutoApprove={(value) => change(name, `${name}|auto`, value, () => api.setMcpAutoApprove(name, value))}
                onTool={(tool, patch) => {
                  const [field, value] = Object.entries(patch)[0];
                  change(name, `${name}|tool|${tool}|${field}`, value, () => api.setMcpTool(name, tool, patch));
                }}
                onRetry={() => act(name, () => api.reconnectMcpServer(name))}
                onSignIn={() => signIn(name)}
                onCancelSignIn={() => act(name, () => api.cancelMcpSignIn(name))}
                onSignOut={() => signOut(name)}
                onEdit={(focus) => setDialog({ focus, editing: (data?.servers ?? []).find((item) => item.name === name) ?? server })}
                onRemove={() => remove(server)}
              />
            );
          })}
        </ul>
      )}

      {guide && data && (
        <GuideDialog kind="connectors" have={taken.includes('deepwiki')} onClose={() => setGuide(false)}
          onAdded={() => { version.current += 1; refresh.current(); }} onTry={(prompt) => { setGuide(false); onPrompt(prompt); }} />
      )}
      {dialog && (
        <AddConnectorDialog
          taken={taken}
          editing={dialog.editing ?? null}
          start={dialog.start}
          focus={dialog.focus}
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
    </>
  );
}
