import { useEffect, useRef, useState } from 'react';
import { api, desktop } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import Modal from './Modal.jsx';
import { ConnectorTile, Gallery } from './ConnectorBits.jsx';
import { freeName, joinArgs, nameForCommand, nameForUrl, popularConnectors, readConfig, splitArgs } from './connectorCatalog.js';
import { CHEVRON, CLOSE, FOLDER, GLOBE, PASTE, TERMINAL } from './icons.jsx';

const nameRule = /^[A-Za-z0-9_-]{1,32}$/;
const rowsFrom = (map = {}) => Object.entries(map).map(([key, value]) => ({ key, value: String(value), show: false }));
const mapFrom = (rows) => Object.fromEntries(rows.filter((row) => row.key.trim()).map((row) => [row.key.trim(), row.value]));
const SAFETY = 'A connector on this computer is a program that runs with your access to your files and accounts. Only add ones you trust.';
const NODE_LINK = 'https://nodejs.org/en/download';

const CUSTOM = [
  { step: 'stdio', icon: TERMINAL, title: 'A program on this computer', hint: 'Paste the command from its instructions.' },
  { step: 'remote', icon: GLOBE, title: 'A web address', hint: 'For connectors that run online.' },
  { step: 'paste', icon: PASTE, title: 'Paste a config', hint: 'Setup text copied from another AI app or a website.' },
];

const blankForm = { name: '', nameTouched: false, command: '', env: [], cwd: '', url: '', headers: [], sse: false, timeout: undefined, values: {} };

function formFor(server) {
  const config = readConfig(server);
  const base = { ...blankForm, name: server.name, nameTouched: true, timeout: config.timeout };
  if (server.transport === 'stdio') {
    return { ...base, command: joinArgs(config.command ? [config.command, ...config.args] : config.args), env: rowsFrom(config.env), cwd: config.cwd };
  }
  return { ...base, url: config.url, headers: rowsFrom(config.headers), sse: server.transport === 'sse' };
}

function PairRows({ label, rows, onChange, keyHint, valueHint, addLabel }) {
  const update = (index, patch) => onChange(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  return (
    <div className="field">
      <span className="field-label">{label}</span>
      {rows.map((row, index) => (
        <div key={index} className="pair-row">
          <input className="text-input mono" aria-label={`${label}: name ${index + 1}`} placeholder={keyHint} value={row.key} onChange={(event) => update(index, { key: event.target.value })} autoComplete="off" spellCheck={false} />
          <span className="secret-input">
            <input className="text-input mono" aria-label={`${label}: value ${index + 1}`} placeholder={valueHint} type={row.show ? 'text' : 'password'} value={row.value} onChange={(event) => update(index, { value: event.target.value })} autoComplete="off" spellCheck={false} />
            <button type="button" className="secret-toggle" aria-pressed={row.show} aria-label={row.show ? 'Hide value' : 'Show value'} onClick={() => update(index, { show: !row.show })}>{row.show ? 'Hide' : 'Show'}</button>
          </span>
          <button type="button" className="icon-button" aria-label={`Remove ${label.toLowerCase()} ${index + 1}`} title="Remove" onClick={() => onChange(rows.filter((_, i) => i !== index))}>{CLOSE}</button>
        </div>
      ))}
      <div><button type="button" className="link-button" onClick={() => onChange([...rows, { key: '', value: '', show: false }])}>+ {addLabel}</button></div>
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

function NodeNote() {
  return <p className="field-note">Needs Node.js on this computer. <a href={NODE_LINK} target="_blank" rel="noreferrer">Get Node.js</a></p>;
}

export default function AddConnectorDialog({ taken, editing, start, onClose, onSaved, onImported }) {
  const mounted = useMounted();
  const initialPopular = typeof start === 'string' && start.startsWith('popular:') ? popularConnectors.find((item) => `popular:${item.id}` === start) : null;
  const [step, setStep] = useState(editing ? (editing.transport === 'stdio' ? 'stdio' : 'remote') : initialPopular ? 'popular' : ['stdio', 'remote', 'paste'].includes(start) ? start : 'choose');
  const [popular, setPopular] = useState(initialPopular);
  const [form, setFormState] = useState(() => (editing ? formFor(editing)
    : initialPopular ? { ...blankForm, name: freeName(initialPopular.name, taken), nameTouched: true } : blankForm));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [paste, setPaste] = useState({ text: '', overwrite: false, result: null });
  const firstStep = useRef(true);

  const set = (patch) => { setFormState((current) => ({ ...current, ...patch })); setError(''); };
  const setValue = (key, value) => { setFormState((current) => ({ ...current, values: { ...current.values, [key]: value } })); setError(''); };

  // A new step's first field gets focus, as if the dialog had just opened.
  useEffect(() => {
    if (firstStep.current) { firstStep.current = false; return; }
    const dialog = document.querySelector('dialog.sheet[open]');
    const target = [...(dialog?.querySelectorAll('[data-autofocus]') ?? [])].find((node) => node.offsetParent !== null)
      ?? dialog?.querySelector('.sheet-body button, .sheet-body input, .sheet-body textarea');
    target?.focus();
  }, [step]);

  function go(next, item = null) {
    setError('');
    setPopular(item);
    setFormState({ ...blankForm, name: item ? freeName(item.name, taken) : '', nameTouched: !!item });
    setStep(next);
  }

  // The name shown before someone types one: guessed from the command or address.
  const suggested = step === 'stdio' ? nameForCommand(form.command) : step === 'remote' ? nameForUrl(form.url) : '';
  const name = form.nameTouched ? form.name : (suggested ? freeName(suggested, taken) : '');

  function buildConfig() {
    if (step === 'popular') {
      for (const field of popular.fields) {
        if (!(form.values[field.key] ?? '').trim()) {
          return { error: field.kind === 'folder' ? 'Choose the folder it can use.' : `Paste your ${field.label.toLowerCase()}.` };
        }
      }
      return { config: popular.config(Object.fromEntries(popular.fields.map((field) => [field.key, form.values[field.key] ?? '']))) };
    }
    if (step === 'stdio') {
      const { args, error: splitError } = splitArgs(form.command.trim());
      if (splitError) return { error: splitError };
      if (!args.length) return { error: 'Paste the command that starts the connector.' };
      const env = mapFrom(form.env);
      return { config: { command: args[0], args: args.slice(1), ...(Object.keys(env).length ? { env } : {}), ...(form.cwd.trim() ? { cwd: form.cwd.trim() } : {}), ...(form.timeout ? { timeout: form.timeout } : {}) } };
    }
    let parsed;
    try { parsed = new URL(form.url.trim()); } catch { return { error: 'Type the full web address, starting with https://.' }; }
    if (!/^https?:$/.test(parsed.protocol)) return { error: 'The address should start with https://.' };
    const headers = mapFrom(form.headers);
    return { config: { type: form.sse ? 'sse' : 'http', url: form.url.trim(), ...(Object.keys(headers).length ? { headers } : {}), ...(form.timeout ? { timeout: form.timeout } : {}) } };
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

  async function chooseFolder(key) {
    try {
      const path = await desktop.openFolder();
      if (path && mounted.current) setValue(key, path);
    } catch (err) {
      if (mounted.current) setError(err.message);
    }
  }

  const title = editing ? `Edit ${editing.name}` : step === 'popular' ? popular.title : CUSTOM.find((item) => item.step === step)?.title ?? 'Add a connector';
  const subtitle = step === 'popular' ? popular.blurb : step === 'choose' ? 'Pick one to set up. Nothing runs until you press Add.' : null;
  const local = step === 'stdio' || step === 'paste' || (step === 'popular' && popular.needsNode);
  const preview = step === 'popular' && (() => {
    const config = popular.config(Object.fromEntries(popular.fields.map((field) => [field.key, form.values[field.key] || (field.kind === 'folder' ? '<folder>' : '<token>')])));
    return config.url ? `${config.url}` : joinArgs([config.command, ...config.args]);
  })();
  const result = paste.result;

  let footer = null;
  if (step === 'paste') {
    footer = <>
      <p className="sheet-note">{SAFETY}</p>
      {result?.added.length > 0
        ? <button type="button" className="btn btn-primary" onClick={onClose}>Done</button>
        : <button type="button" className="btn btn-primary" disabled={saving || !paste.text.trim()} onClick={importPasted} aria-busy={saving}>{saving && <span className="spinner" />}{saving ? 'Adding…' : 'Add'}</button>}
    </>;
  } else if (step !== 'choose') {
    footer = <>
      {local ? <p className="sheet-note">{SAFETY}</p> : <span className="sheet-foot-gap" />}
      <button type="button" className="btn btn-primary" disabled={saving} onClick={save} aria-busy={saving}>
        {saving && <span className="spinner" />}{saving ? (editing ? 'Saving…' : 'Adding…') : editing ? 'Save changes' : 'Add'}
      </button>
    </>;
  }

  return (
    <Modal
      className={step === 'choose' ? 'is-wide' : ''}
      labelId="add-connector-title"
      title={title}
      subtitle={subtitle}
      onClose={onClose}
      onBack={!editing && step !== 'choose' ? () => go('choose') : undefined}
      footer={footer}
    >
      {step === 'choose' && (
        <div className="chooser">
          <h3 className="detail-label is-first">Popular</h3>
          <Gallery taken={taken} onPick={(item) => go('popular', item)} />
          <h3 className="detail-label">Or set one up yourself</h3>
          <ul className="option-list">
            {CUSTOM.map((item) => (
              <li key={item.step}>
                <button type="button" className="option-row" onClick={() => go(item.step)}>
                  <span className="conn-tile">{item.icon}</span>
                  <span className="option-text"><span className="option-title">{item.title}</span><span className="option-hint">{item.hint}</span></span>
                  {CHEVRON}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {step === 'popular' && (
        <form className="conn-form" onSubmit={save}>
          {popular.fields.length === 0 && (
            <div className="ready-note">
              <ConnectorTile icon={popular.icon} size="large" />
              <p>There’s nothing to fill in. Press Add and Simpld will start it.</p>
            </div>
          )}
          {popular.fields.map((field, index) => (
            <div key={field.key} className="field">
              <label className="field-label" htmlFor={`popular-${field.key}`}>{field.label}</label>
              <div className="field-row">
                <input id={`popular-${field.key}`} className={`text-input${field.kind === 'folder' ? ' mono' : ''}`} data-autofocus={index === 0 ? '' : undefined}
                  type={field.kind === 'secret' ? 'password' : 'text'} value={form.values[field.key] ?? ''} onChange={(event) => setValue(field.key, event.target.value)}
                  placeholder={field.kind === 'folder' ? 'C:\\Users\\you\\Documents' : 'Paste it here'} autoComplete="off" spellCheck={false} aria-describedby={`popular-${field.key}-hint`} />
                {field.kind === 'folder' && desktop.isElectron && <button type="button" className="btn" onClick={() => chooseFolder(field.key)}>{FOLDER}Choose folder</button>}
              </div>
              <span className="field-hint" id={`popular-${field.key}-hint`}>
                {field.hint}{field.link && <> <a href={field.link.href} target="_blank" rel="noreferrer">{field.link.text}</a></>}
              </span>
            </div>
          ))}
          {popular.needsNode && <NodeNote />}
          <details className="disclosure" open={/name/i.test(error) || undefined}>
            <summary>Technical details</summary>
            <div className="disclosure-body">
              <NameField value={form.name} onChange={(value) => set({ name: value, nameTouched: true })} />
              <div className="field">
                <span className="field-label">{popular.needsNode ? 'Command it runs' : 'Address'}</span>
                <code className="code-preview">{preview}</code>
              </div>
            </div>
          </details>
          {error && <div className="lib-error" role="alert">{error}</div>}
          <button type="submit" hidden aria-hidden="true" tabIndex={-1} />
        </form>
      )}

      {step === 'stdio' && (
        <form className="conn-form" onSubmit={save}>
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
          {error && <div className="lib-error" role="alert">{error}</div>}
          <button type="submit" hidden aria-hidden="true" tabIndex={-1} />
        </form>
      )}

      {step === 'remote' && (
        <form className="conn-form" onSubmit={save}>
          <div className="field">
            <label className="field-label" htmlFor="connector-url">Web address</label>
            <input id="connector-url" className="text-input mono" data-autofocus type="url" placeholder="https://example.com/mcp" value={form.url}
              onChange={(event) => set({ url: event.target.value })} autoComplete="off" spellCheck={false} />
          </div>
          <NameField value={name} disabled={!!editing} onChange={(value) => set({ name: value, nameTouched: true })} hint={editing ? 'The name can’t be changed. Remove it and add it again to rename it.' : undefined} />
          <details className="disclosure" open={form.headers.length > 0 || form.sse || undefined}>
            <summary>More options</summary>
            <div className="disclosure-body">
              <PairRows label="Headers, such as a key" rows={form.headers} onChange={(headers) => set({ headers })} keyHint="Authorization" valueHint="Bearer …" addLabel="Add a header" />
              <label className="check-row">
                <input type="checkbox" checked={form.sse} onChange={(event) => set({ sse: event.target.checked })} />
                <span>It uses the older connection type (SSE)</span>
              </label>
            </div>
          </details>
          {error && <div className="lib-error" role="alert">{error}</div>}
          <button type="submit" hidden aria-hidden="true" tabIndex={-1} />
        </form>
      )}

      {step === 'paste' && (
        <form className="conn-form" onSubmit={importPasted}>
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
          {error && <div className="lib-error" role="alert">{error}</div>}
          {result && (
            <div className={`lib-notice${result.added.length ? '' : ' is-quiet'}`} role="status">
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
