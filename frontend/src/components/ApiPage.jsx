import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import Modal from './Modal.jsx';
import { HeaderActions, MoreMenu, Row, Section } from './SettingsBits.jsx';
import { PLUS } from './icons.jsx';

const ACCESS = [
  ['local', 'This computer', 'Only programs on this computer can connect.'],
  ['network', 'My network', 'Devices on your Wi-Fi or network can connect. The connection isn’t encrypted, so use it on networks you trust. Your computer may ask you to allow it.'],
  ['public', 'Public link', 'Anyone with a key can connect from anywhere, through Cloudflare. Requests pass through their network.'],
];
const CONTEXTS = [4096, 8192, 16384, 32768, 65536, 131072];
const TUNNEL = { downloading: 'Getting Cloudflare’s tunnel program…', starting: 'Making your public link…' };

function CopyButton({ text, label = 'Copy' }) {
  const [state, setState] = useState('');
  useEffect(() => {
    if (!state) return undefined;
    const timer = setTimeout(() => setState(''), 1600);
    return () => clearTimeout(timer);
  }, [state]);
  return (
    <button type="button" className="btn btn-small" onClick={() => navigator.clipboard.writeText(text).then(() => setState('Copied'), () => setState('Couldn’t copy'))}>
      {state || label}
    </button>
  );
}

function ContextSelect({ id, value, none, onChange, disabled, ...rest }) {
  const sizes = value && !CONTEXTS.includes(value) ? [...CONTEXTS, value].sort((a, b) => a - b) : CONTEXTS;
  return (
    <select id={id} className="text-input is-compact" value={value} disabled={disabled} onChange={(event) => onChange(Number(event.target.value))} {...rest}>
      <option value={0}>{none}</option>
      {sizes.map((size) => <option key={size} value={size}>{size.toLocaleString()} tokens</option>)}
    </select>
  );
}

// Saved when the person leaves the field or presses Enter, not on every digit.
function NumberInput({ value, min, max, onSave, ...rest }) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  function save() {
    const next = Math.min(max, Math.max(min, Math.round(Number(text))));
    if (!text.trim() || !Number.isFinite(next)) { setText(String(value)); return; }
    setText(String(next));
    if (next !== value) onSave(next);
  }
  return <input className="text-input is-compact" type="number" min={min} max={max} value={text} onChange={(event) => setText(event.target.value)}
    onBlur={save} onKeyDown={(event) => { if (event.key === 'Enter') save(); }} {...rest} />;
}

function KeyDialog({ editing, onClose, onSaved }) {
  const mounted = useMounted();
  const [name, setName] = useState(editing?.name ?? '');
  const [concurrency, setConcurrency] = useState(editing?.concurrency ?? 1);
  const [context, setContext] = useState(editing?.context ?? 0);
  const [made, setMade] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function save(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const body = { name, concurrency: Number(concurrency), context };
      const saved = editing ? await api.updateApiKey(editing.id, body) : await api.createApiKey(body);
      if (!mounted.current) return;
      onSaved();
      if (editing) onClose(); else setMade(saved.key);
    } catch (err) {
      if (mounted.current) setError(err.message);
    } finally {
      if (mounted.current) setBusy(false);
    }
  }
  if (made) {
    return (
      <Modal title="Your new key" subtitle="Copy it now. Simpld doesn’t keep it, so it can’t be shown again." onClose={onClose}
        footer={<><CopyButton text={made} label="Copy the key" /><button type="button" className="btn btn-primary" onClick={onClose}>I’ve saved it</button></>}>
        <code className="code-block">{made}</code>
        <p className="hint">Treat it like a password. Anyone who has it can use your AI until you delete it.</p>
      </Modal>
    );
  }
  return (
    <Modal title={editing ? 'Edit key' : 'New key'} subtitle="Make one for each app or person, so you can remove them one at a time." onClose={onClose}
      footer={<><button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button type="submit" form="api-key" className="btn btn-primary" disabled={busy || !name.trim()}>{editing ? 'Save' : 'Make the key'}</button></>}>
      <form id="api-key" className="form" onSubmit={save}>
        <div className="field">
          <label className="field-label" htmlFor="key-name">Name</label>
          <input id="key-name" className="text-input" data-autofocus maxLength={60} placeholder="My phone" value={name} autoComplete="off" onChange={(event) => setName(event.target.value)} />
        </div>
        <div className="field">
          <label className="field-label" htmlFor="key-concurrency">Requests at once</label>
          <input id="key-concurrency" className="text-input is-compact" type="number" min={1} max={16} required value={concurrency} onChange={(event) => setConcurrency(event.target.value)} />
          <span className="field-hint">More than this at the same time are refused.</span>
        </div>
        <div className="field">
          <label className="field-label" htmlFor="key-context">Most context</label>
          <ContextSelect id="key-context" value={context} none="Same as the server" onChange={setContext} />
          <span className="field-hint">The prompt and answer of one request, together.</span>
        </div>
        {error && <p className="error-text" role="alert">{error}</p>}
      </form>
    </Modal>
  );
}

function AddressDialog({ hostname, hasToken, port, onClose, onSaved }) {
  const mounted = useMounted();
  const [host, setHost] = useState(hostname);
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function save(next) {
    setBusy(true);
    setError('');
    try {
      const status = await api.setTunnel(next);
      if (mounted.current) onSaved(status);
    } catch (err) {
      if (mounted.current) { setError(err.message); setBusy(false); }
    }
  }
  return (
    <Modal title="Use your own address" subtitle="A permanent link, with streaming. You need a domain on a free Cloudflare account." onClose={onClose}
      footer={<>
        {hostname && <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => save({ hostname: '', token: '' })}>Go back to a free link</button>}
        <button type="submit" form="own-address" className="btn btn-primary" disabled={busy || !host.trim() || !(token.trim() || hasToken)}>Save</button>
      </>}>
      <form id="own-address" className="form" onSubmit={(event) => { event.preventDefault(); save({ hostname: host, token }); }}>
        <ol className="steps">
          <li>In Cloudflare’s dashboard, open Zero Trust → Networks → Connectors and create a Cloudflare tunnel.</li>
          <li>Give it a public hostname that points to <code>http://127.0.0.1:{port}</code>.</li>
          <li>Copy the install command it shows, and paste it here. You don’t need to run it.</li>
        </ol>
        <div className="field">
          <label className="field-label" htmlFor="tunnel-host">Your address</label>
          <input id="tunnel-host" className="text-input" data-autofocus placeholder="ai.example.com" value={host} autoComplete="off" spellCheck={false} onChange={(event) => setHost(event.target.value)} />
        </div>
        <div className="field">
          <label className="field-label" htmlFor="tunnel-token">Install command or token</label>
          <input id="tunnel-token" className="text-input mono" type="password" placeholder={hasToken ? 'Saved. Paste a new one to replace it.' : ''} value={token} autoComplete="off" onChange={(event) => setToken(event.target.value)} />
          <span className="field-hint">Kept on this computer only.</span>
        </div>
        {error && <p className="error-text" role="alert">{error}</p>}
      </form>
    </Modal>
  );
}

/* Settings → API: lets other programs use the model, over an OpenAI-compatible server. */
export default function ApiPage({ confirm, actions }) {
  const mounted = useMounted();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState(null);
  const version = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function poll() {
      const started = version.current;
      try {
        const next = await api.server(controller.signal);
        // A poll that began before a change must not undo it.
        if (!controller.signal.aborted && started === version.current) setData(next);
      } catch (err) {
        if (!controller.signal.aborted) setError(err.message);
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 1500);
      }
    }
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);

  async function act(action) {
    version.current += 1;
    setBusy(true);
    setError('');
    try {
      const next = await action();
      if (mounted.current && next?.keys) setData(next);
    } catch (err) {
      if (mounted.current) setError(err.message);
    } finally {
      version.current += 1;
      if (mounted.current) setBusy(false);
    }
  }
  const change = (patch) => act(() => api.setServer(patch));
  const reload = () => act(() => api.server());

  if (!data) return error ? <div className="notice is-bad" role="alert">{error}</div> : <p className="set-empty">One moment…</p>;
  const { tunnel } = data;
  const isPublic = data.access === 'public';
  const quick = isPublic && !data.hostname;
  const problem = data.error || (isPublic && tunnel.error);
  const example = data.url && `curl ${data.url}/chat/completions \\
  -H "Authorization: Bearer YOUR_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{"model": "simpld", "messages": [{"role": "user", "content": "Hello!"}]}'`;

  async function toggle(on) {
    if (on && isPublic && !await confirm('Turn on the public link?', 'Anyone who has the link and one of your keys can use the AI on this computer, until you turn it off or delete the key.', false, 'Turn it on')) return;
    change({ enabled: on });
  }
  async function choose(access) {
    if (access === data.access) return;
    if (access === 'public' && data.enabled && !await confirm('Make a public link?', 'Anyone who has the link and one of your keys can use the AI on this computer, until you turn it off or delete the key. Simpld downloads Cloudflare’s tunnel program (20 to 56 MB) the first time.', false, 'Make the link')) return;
    change({ access });
  }
  async function removeKey(key) {
    if (await confirm('Delete this key?', `Anything using “${key.name}” stops working right away. This can’t be undone.`, false, 'Delete')) {
      await act(() => api.deleteApiKey(key.id));
      reload();
    }
  }

  return (
    <>
      <HeaderActions slot={actions}>
        <button type="button" className="btn btn-primary" onClick={() => setDialog({ kind: 'key' })}>{PLUS}New key</button>
      </HeaderActions>
      {error && <div className="notice is-bad" role="alert">{error}</div>}
      {problem && <div className="notice is-bad" role="alert"><span className="notice-text">{problem}</span>
        {!data.error && <button type="button" className="btn btn-small" disabled={busy} onClick={() => act(async () => { await api.setServer({ enabled: false }); return api.setServer({ enabled: true }); })}>Try again</button>}</div>}

      <Section label="Server">
        <ul className="set-list">
          <li><Row as="label" title="API server" wrap desc={data.running ? `On, using ${data.model_label}. ${data.active} running, ${data.waiting} waiting.` : 'Let other apps use the AI in Simpld. They can’t see your chats, files or settings.'}>
            <input className="switch" type="checkbox" role="switch" checked={data.enabled} disabled={busy} onChange={(event) => toggle(event.target.checked)} />
          </Row></li>
          <Row title={<span id="access-label">Who can connect</span>} wrap desc={ACCESS.find(([value]) => value === data.access)[2]}>
            <span className="segmented" role="radiogroup" aria-labelledby="access-label">
              {ACCESS.map(([value, label]) => (
                <button key={value} type="button" role="radio" aria-checked={data.access === value} className="segment" disabled={busy} onClick={() => choose(value)}>{label}</button>
              ))}
            </span>
          </Row>
          {isPublic && (
            <Row title={data.hostname ? 'Your own address' : 'Free link'} wrap
              desc={data.hostname ? data.hostname : 'For trying things out: it changes each time Simpld starts, and answers may arrive all at once instead of word by word. Use your own address for anything lasting.'}>
              <button type="button" className="btn" disabled={busy} onClick={() => setDialog({ kind: 'address' })}>{data.hostname ? 'Change' : 'Use my own'}</button>
            </Row>
          )}
          {data.running && (
            <Row title="Address" wrap desc={data.url ? <code>{data.url}</code> : <span role="status">{TUNNEL[tunnel.state] ?? 'No link right now.'}</span>}>
              {data.url && <CopyButton text={data.url} />}
            </Row>
          )}
          <Row title={<label htmlFor="api-port">Port</label>} desc="Change it only if another program uses this one.">
            <NumberInput id="api-port" value={data.port} min={1024} max={65535} disabled={busy} onSave={(port) => change({ port })} />
          </Row>
        </ul>
      </Section>

      <Section label="Limits for everyone">
        <ul className="set-list">
          <Row title={<label htmlFor="api-concurrency">Requests at once</label>} wrap desc={data.one_at_a_time
            ? `${data.model_label} runs on the Simpld engine, which answers one at a time. The rest wait their turn.`
            : 'The rest wait their turn. Answers running together share the model’s speed and context. Changing this restarts the model.'}>
            <NumberInput id="api-concurrency" value={data.concurrency} min={1} max={16} disabled={busy} onSave={(concurrency) => change({ concurrency })} />
          </Row>
          <Row title={<label htmlFor="api-context">Most context for a request</label>} wrap desc="The prompt and answer together. A key can have a lower limit of its own.">
            <ContextSelect id="api-context" value={data.context} none={`All of it (${data.model_context.toLocaleString()})`} disabled={busy} onChange={(context) => change({ context })} />
          </Row>
        </ul>
      </Section>

      <Section label="Keys">
        {data.keys.length === 0 ? (
          <div className="set-empty"><p>No keys yet. Nothing can connect without one, so make a key for the app you want to use.</p></div>
        ) : (
          <ul className="set-list" aria-label="API keys">
            {data.keys.map((key) => (
              <Row key={key.id} title={key.name} meta={`…${key.hint}`} wrap
                desc={`${key.concurrency} at once · ${key.context ? `${key.context.toLocaleString()} tokens` : 'server’s context limit'} · ${key.requests ? `${key.requests.toLocaleString()} ${key.requests === 1 ? 'request' : 'requests'}, ${key.tokens.toLocaleString()} tokens` : 'never used'}`}>
                <MoreMenu label={`Actions for ${key.name}`} items={[
                  { label: 'Edit', onClick: () => setDialog({ kind: 'key', editing: key }) },
                  { label: 'Delete', danger: true, onClick: () => removeKey(key) },
                ]} />
              </Row>
            ))}
          </ul>
        )}
      </Section>

      {example && (
        <Section label="Try it" aside={<CopyButton text={example} />}>
          <pre className="code-block">{example}</pre>
          <p className="hint">In an app that works with OpenAI, set the base URL to the address above and the model to “simpld”.{quick ? ' Turn streaming off if answers never arrive.' : ''}</p>
        </Section>
      )}

      {dialog?.kind === 'key' && <KeyDialog editing={dialog.editing} onClose={() => setDialog(null)} onSaved={reload} />}
      {dialog?.kind === 'address' && <AddressDialog hostname={data.hostname} hasToken={data.has_token} port={data.port} onClose={() => setDialog(null)} onSaved={(next) => { setData(next); setDialog(null); }} />}
    </>
  );
}
