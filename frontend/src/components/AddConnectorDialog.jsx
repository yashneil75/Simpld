import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import Modal from './Modal.jsx';
import { freeName, joinArgs, joinKey, nameForCommand, nameForUrl, readConfig, splitArgs, splitKey } from './connectorConfig.js';
import { CHEVRON, CLOSE, GLOBE, PASTE, TERMINAL } from './icons.jsx';

const nameRule = /^[A-Za-z0-9_-]{1,32}$/;
const rowsFrom = (map = {}) => Object.entries(map).map(([key, value]) => ({ key, value: String(value), show: false }));
const mapFrom = (rows) => Object.fromEntries(rows.filter((row) => row.key.trim()).map((row) => [row.key.trim(), row.value]));
const SAFETY = 'A connector on this computer is a program that runs with your access to your files and accounts. Only add ones you trust.';
// Where the browser returns to when a connector has its own client ID (CALLBACK_PORT in backend/mcp_auth.py).
const CALLBACK_PORT = 47823;

const KINDS = [
  { step: 'remote', icon: GLOBE, title: 'A web address', hint: 'For a service that runs online. You can sign in after adding it.' },
  { step: 'stdio', icon: TERMINAL, title: 'A program on this computer', hint: 'Paste the command from its instructions.' },
  { step: 'paste', icon: PASTE, title: 'Paste a config', hint: 'Setup text copied from another AI app or a website.' },
];

const blankForm = { name: '', nameTouched: false, command: '', env: [], cwd: '', url: '', key: '', showKey: false, headers: [], sse: false, oauth: {}, timeout: undefined };

function formFor(server) {
  const config = readConfig(server);
  const base = { ...blankForm, name: server.name, nameTouched: true, timeout: config.timeout };
  if (server.transport === 'stdio') {
    return { ...base, command: joinArgs(config.command ? [config.command, ...config.args] : config.args), env: rowsFrom(config.env), cwd: config.cwd };
  }
  const { key, headers } = splitKey(config.headers);
  return { ...base, url: config.url, key, headers: rowsFrom(headers), sse: server.transport === 'sse', oauth: config.oauth };
}

function PairRows({ label, rows, onChange, keyHint, valueHint, addLabel }) {
  const update = (index, patch) => onChange(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  return (
    <div className="field">
      <span className="field-label">{label}</span>
      {rows.map((row, index) => (
        <div key={index} className="field-row">
          <input className="text-input mono" aria-label={`${label}: name ${index + 1}`} placeholder={keyHint} value={row.key} onChange={(event) => update(index, { key: event.target.value })} autoComplete="off" spellCheck={false} />
          <span className="secret-input">
            <input className="text-input mono" aria-label={`${label}: value ${index + 1}`} placeholder={valueHint} type={row.show ? 'text' : 'password'} value={row.value} onChange={(event) => update(index, { value: event.target.value })} autoComplete="off" spellCheck={false} />
            <button type="button" className="link-btn" aria-pressed={row.show} aria-label={row.show ? 'Hide value' : 'Show value'} onClick={() => update(index, { show: !row.show })}>{row.show ? 'Hide' : 'Show'}</button>
          </span>
          <button type="button" className="icon-btn" aria-label={`Remove ${label.toLowerCase()} ${index + 1}`} title="Remove" onClick={() => onChange(rows.filter((_, i) => i !== index))}>{CLOSE}</button>
        </div>
      ))}
      <div><button type="button" className="link-btn is-accent" onClick={() => onChange([...rows, { key: '', value: '', show: false }])}>+ {addLabel}</button></div>
    </div>
  );
}

function NameField({ value, onChange, disabled, hint }) {
  return (
    <div className="field">
      <label className="field-label" htmlFor="connector-name">Name</label>
      <input id="connector-name" className="text-input" maxLength={32} value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)}
        autoComplete="off" spellCheck={false} aria-describedby="connector-name-hint" />
      <span className="field-hint" id="connector-name-hint">{hint ?? 'How it shows up in Simpld. Letters, numbers, dashes and underscores.'}</span>
    </div>
  );
}

export default function AddConnectorDialog({ taken, editing, start, focus, onClose, onSaved, onImported }) {
  const mounted = useMounted();
  const focusKey = focus === 'key';
  const [step, setStep] = useState(editing ? (editing.transport === 'stdio' ? 'stdio' : 'remote') : ['stdio', 'remote', 'paste'].includes(start) ? start : 'choose');
  const [form, setFormState] = useState(() => (editing ? formFor(editing) : blankForm));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [paste, setPaste] = useState({ text: '', overwrite: false, result: null });
  const firstStep = useRef(true);

  const set = (patch) => { setFormState((current) => ({ ...current, ...patch })); setError(''); };

  // A new step's first field gets focus, as if the dialog had just opened.
  useEffect(() => {
    if (firstStep.current) { firstStep.current = false; return; }
    const dialog = document.querySelector('dialog.dialog[open]');
    const target = [...(dialog?.querySelectorAll('[data-autofocus]') ?? [])].find((node) => node.offsetParent !== null)
      ?? dialog?.querySelector('.dialog-body button, .dialog-body input, .dialog-body textarea');
    target?.focus();
  }, [step]);

  function go(next) {
    setError('');
    setFormState(blankForm);
    setStep(next);
  }

  // The name shown before someone types one: guessed from the command or address.
  const suggested = step === 'stdio' ? nameForCommand(form.command) : step === 'remote' ? nameForUrl(form.url) : '';
  const name = form.nameTouched ? form.name : (suggested ? freeName(suggested, taken) : '');

  function buildConfig() {
    if (step === 'stdio') {
      const { args, error: splitError } = splitArgs(form.command.trim());
      if (splitError) return { error: splitError };
      if (/^https?:\/\//i.test(args[0] ?? '')) return { error: editing ? 'That’s a web address, not a command. Add it as a new connector instead.' : 'That’s a web address, not a command. Go back and pick “A web address”.' };
      if (!args.length) return { error: 'Paste the command that starts the connector.' };
      const env = mapFrom(form.env);
      return { config: { command: args[0], args: args.slice(1), ...(Object.keys(env).length ? { env } : {}), ...(form.cwd.trim() ? { cwd: form.cwd.trim() } : {}), ...(form.timeout ? { timeout: form.timeout } : {}) } };
    }
    let parsed;
    try { parsed = new URL(form.url.trim()); } catch { return { error: 'Type the full web address, starting with https://.' }; }
    if (!/^https?:$/.test(parsed.protocol)) return { error: 'The address should start with https://.' };
    const headers = joinKey(form.key, mapFrom(form.headers));
    const oauth = Object.fromEntries(Object.entries(form.oauth).map(([key, value]) => [key, typeof value === 'string' ? value.trim() : value]).filter(([, value]) => value !== ''));
    if (oauth.clientSecret && !oauth.clientId) return { error: 'Fill in the client ID that goes with the client secret.' };
    return { config: { type: form.sse ? 'sse' : 'http', url: form.url.trim(), ...(Object.keys(headers).length ? { headers } : {}), ...(Object.keys(oauth).length ? { oauth } : {}), ...(form.timeout ? { timeout: form.timeout } : {}) } };
  }

  async function save(event) {
    event?.preventDefault();
    if (saving) return;
    const finalName = (editing ? editing.name : name).trim();
    if (!editing && !nameRule.test(finalName)) {
      setError(finalName ? 'Use only letters, numbers, dashes and underscores in the name, up to 32.' : 'Give it a name.');
      return;
    }
    if (!editing && taken.includes(finalName)) { setError(`You already have a connector called “${finalName}”. Pick another name.`); return; }
    const { config, error: configError } = buildConfig();
    if (configError) { setError(configError); return; }
    setSaving(true);
    setError('');
    try {
      const saved = editing ? await api.updateMcpServer(editing.name, config) : await api.addMcpServer(finalName, config);
      if (mounted.current) onSaved(saved, !editing);
    } catch (err) {
      if (mounted.current) setError(err.message);
    } finally {
      if (mounted.current) setSaving(false);
    }
  }

  async function importPasted(event) {
    event?.preventDefault();
    if (saving || !paste.text.trim()) return;
    setSaving(true);
    setError('');
    try {
      const result = await api.importMcp(paste.text, paste.overwrite);
      if (!mounted.current) return;
      setPaste((current) => ({ ...current, result, text: result.added.length ? '' : current.text }));
      onImported(result);
    } catch (err) {
      if (mounted.current) setError(err.message);
    } finally {
      if (mounted.current) setSaving(false);
    }
  }

  const title = editing ? `Edit ${editing.name}` : KINDS.find((item) => item.step === step)?.title ?? 'Add a connector';
  const subtitle = step === 'choose' ? 'What did its instructions give you?' : null;
  const local = step === 'stdio' || step === 'paste';
  const result = paste.result;

  let footer = null;
  if (step === 'paste') {
    footer = <>
      <p className="hint">{SAFETY}</p>
      {result?.added.length > 0
        ? <button type="button" className="btn btn-primary" onClick={onClose}>Done</button>
        : <button type="button" className="btn btn-primary" disabled={saving || !paste.text.trim()} onClick={importPasted} aria-busy={saving}>{saving && <span className="spinner" />}{saving ? 'Adding…' : 'Add'}</button>}
    </>;
  } else if (step !== 'choose') {
    footer = <>
      {local ? <p className="hint">{SAFETY}</p> : <span className="spacer" />}
      <button type="button" className="btn btn-primary" disabled={saving} onClick={save} aria-busy={saving}>
        {saving && <span className="spinner" />}{saving ? (editing ? 'Saving…' : 'Adding…') : editing ? 'Save changes' : 'Add'}
      </button>
    </>;
  }

  return (
    <Modal
      labelId="add-connector-title"
      title={title}
      subtitle={subtitle}
      onClose={onClose}
      onBack={!editing && step !== 'choose' ? () => go('choose') : undefined}
      footer={footer}
    >
      {step === 'choose' && (
        <ul className="rows">
          {KINDS.map((item) => (
            <li key={item.step}>
              <button type="button" className="row" onClick={() => go(item.step)}>
                {item.icon}
                <span className="row-text"><span className="row-title">{item.title}</span><span className="row-desc">{item.hint}</span></span>
                {CHEVRON}
              </button>
            </li>
          ))}
        </ul>
      )}

      {step === 'stdio' && (
        <form className="form" onSubmit={save}>
          <div className="field">
            <label className="field-label" htmlFor="connector-command">Command that starts it</label>
            <input id="connector-command" className="text-input mono" data-autofocus placeholder="npx -y @example/notes-server" value={form.command}
              onChange={(event) => set({ command: event.target.value })} autoComplete="off" spellCheck={false} aria-describedby="connector-command-hint" />
            <span className="field-hint" id="connector-command-hint">Copy it from the connector’s instructions. Put quotes around anything with spaces in it.</span>
          </div>
          <NameField value={name} disabled={!!editing} onChange={(value) => set({ name: value, nameTouched: true })} hint={editing ? 'The name can’t be changed. Remove it and add it again to rename it.' : undefined} />
          <details className="disclosure" open={form.env.length > 0 || !!form.cwd || undefined}>
            <summary>More options</summary>
            <div className="disclosure-body">
              <PairRows label="Keys and settings" rows={form.env} onChange={(env) => set({ env })} keyHint="API_KEY" valueHint="value" addLabel="Add a key or setting" />
              <div className="field">
                <label className="field-label" htmlFor="connector-cwd">Start it in this folder</label>
                <input id="connector-cwd" className="text-input mono" placeholder="Leave empty unless its instructions say so" value={form.cwd} onChange={(event) => set({ cwd: event.target.value })} autoComplete="off" spellCheck={false} />
              </div>
            </div>
          </details>
          {error && <div className="notice is-bad" role="alert">{error}</div>}
          <button type="submit" hidden aria-hidden="true" tabIndex={-1} />
        </form>
      )}

      {step === 'remote' && (
        <form className="form" onSubmit={save}>
          <div className="field">
            <label className="field-label" htmlFor="connector-url">Web address</label>
            <input id="connector-url" className="text-input mono" data-autofocus={focusKey ? undefined : ''} type="url" placeholder="https://example.com/mcp" value={form.url}
              onChange={(event) => set({ url: event.target.value })} autoComplete="off" spellCheck={false} />
          </div>
          <div className="field">
            <label className="field-label" htmlFor="connector-key">Key, if you have one</label>
            <div className="field-row"><span className="secret-input">
              <input id="connector-key" className="text-input mono" data-autofocus={focusKey ? '' : undefined} type={form.showKey ? 'text' : 'password'} value={form.key}
                onChange={(event) => set({ key: event.target.value })} autoComplete="off" spellCheck={false} aria-describedby="connector-key-hint" />
              <button type="button" className="link-btn" aria-pressed={form.showKey} aria-label={form.showKey ? 'Hide key' : 'Show key'} onClick={() => set({ showKey: !form.showKey })}>{form.showKey ? 'Hide' : 'Show'}</button>
            </span></div>
            <span className="field-hint" id="connector-key-hint">Only if the service gave you an API key or token. Leave it empty to sign in with your browser.</span>
          </div>
          <NameField value={name} disabled={!!editing} onChange={(value) => set({ name: value, nameTouched: true })} hint={editing ? 'The name can’t be changed. Remove it and add it again to rename it.' : undefined} />
          <details className="disclosure" open={form.headers.length > 0 || form.sse || !!form.oauth.clientId || focus === 'client' || undefined}>
            <summary>More options</summary>
            <div className="disclosure-body">
              <PairRows label="Extra headers" rows={form.headers} onChange={(headers) => set({ headers })} keyHint="Name" valueHint="value" addLabel="Add a header" />
              <div className="field">
                <span className="field-label">Your own client ID</span>
                <div className="field-row">
                  <input className="text-input mono" aria-label="Client ID" data-autofocus={focus === 'client' ? '' : undefined} placeholder="Client ID" value={typeof form.oauth.clientId === 'string' ? form.oauth.clientId : ''}
                    onChange={(event) => set({ oauth: { ...form.oauth, clientId: event.target.value } })} autoComplete="off" spellCheck={false} aria-describedby="connector-client-hint" />
                  <input className="text-input mono" aria-label="Client secret, if it has one" placeholder="Client secret, if it has one" type="password" value={typeof form.oauth.clientSecret === 'string' ? form.oauth.clientSecret : ''}
                    onChange={(event) => set({ oauth: { ...form.oauth, clientSecret: event.target.value } })} autoComplete="off" spellCheck={false} />
                </div>
                <span className="field-hint" id="connector-client-hint">Only for services that make you register an app before signing in. Give them this address to return to: <code>http://127.0.0.1:{form.oauth.callbackPort || CALLBACK_PORT}/callback</code></span>
              </div>
              <label className="check-row">
                <input type="checkbox" checked={form.sse} onChange={(event) => set({ sse: event.target.checked })} />
                <span>It uses the older connection type (SSE)</span>
              </label>
            </div>
          </details>
          {error && <div className="notice is-bad" role="alert">{error}</div>}
          <button type="submit" hidden aria-hidden="true" tabIndex={-1} />
        </form>
      )}

      {step === 'paste' && (
        <form className="form" onSubmit={importPasted}>
          <div className="field">
            <label className="field-label" htmlFor="connector-paste">Setup text</label>
            <textarea id="connector-paste" className="text-input text-area mono" data-autofocus rows={9} spellCheck={false}
              placeholder={'{\n  "mcpServers": {\n    "notes": { "command": "npx", "args": ["-y", "@example/notes-server"] }\n  }\n}'}
              value={paste.text} onChange={(event) => { setPaste((current) => ({ ...current, text: event.target.value, result: null })); setError(''); }} />
            <span className="field-hint">The kind other AI apps use, starting with <code>{'{"mcpServers": …'}</code>. You can add several at once.</span>
          </div>
          <label className="check-row">
            <input type="checkbox" checked={paste.overwrite} onChange={(event) => setPaste((current) => ({ ...current, overwrite: event.target.checked }))} />
            <span>Replace connectors that have the same name</span>
          </label>
          {error && <div className="notice is-bad" role="alert">{error}</div>}
          {result && (
            <div className={`notice${result.added.length ? ' is-ok' : ''}`} role="status">
              {result.added.length > 0 && <div>Added {result.added.join(', ')}. {result.added.length === 1 ? 'It’s' : 'They’re'} starting now.</div>}
              {result.skipped.length > 0 && <div>Skipped {result.skipped.join(', ')}{paste.overwrite ? '.' : result.skipped.length === 1 ? ': you already have one with that name.' : ': you already have ones with those names.'}</div>}
              {!result.added.length && !result.skipped.length && <div>There was nothing to add in that text.</div>}
            </div>
          )}
        </form>
      )}
    </Modal>
  );
}
