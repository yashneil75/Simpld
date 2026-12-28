import { useRef, useState } from 'react';
import { api } from '../api.js';
import { native } from '../native.js';
import { useMounted } from '../hooks/useMounted.js';
import Modal from './Modal.jsx';
import { formatSize } from './modelFacts.js';

const CONTEXTS = [8192, 16384, 32768, 65536, 131072, 262144];

/* Settings → Models → Add a model: a Hugging Face page (pick one of its versions)
 * or a .gguf file already on this computer, which is used from where it is. */
export default function AddModelDialog({ system, onClose, onAdded }) {
  const mounted = useMounted();
  const [from, setFrom] = useState('web');
  const [source, setSource] = useState('');
  const [found, setFound] = useState(null);
  const [file, setFile] = useState('');
  const [path, setPath] = useState('');
  const [label, setLabel] = useState('');
  const [ctx, setCtx] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const busyRef = useRef(false);

  async function act(what, action) {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(what);
    setError('');
    try {
      await action();
    } catch (err) {
      if (mounted.current) setError(err.message);
    } finally {
      busyRef.current = false;
      if (mounted.current) setBusy('');
    }
  }

  // The biggest version that fits this computer's memory with room to work, else the smallest.
  function suggest(files) {
    const memory = 1e9 * (system?.gpu_type === 'discrete' ? system.vram_total_gb : (system?.ram_total_gb ?? 16) * 0.6);
    return (files.filter((item) => item.size_bytes * 1.25 < memory).at(-1) ?? files[0]).file;
  }

  const look = () => act('look', async () => {
    const next = await api.findCustomModel(source);
    if (!mounted.current) return;
    setFound(next);
    setFile(next.asked ?? suggest(next.files));
  });
  const add = () => act('add', async () => {
    const shared = { label: label.trim() || null, ctx: ctx ? Number(ctx) : null };
    const added = await api.addCustomModel(from === 'web' ? { source: found.repo, file, ...shared } : { path, ...shared });
    if (mounted.current) onAdded(added, from === 'web');
  });

  const ready = from === 'web' ? !!found : !!path.trim();
  function submit(event) {
    event.preventDefault();
    if (from === 'web' && !found) { if (source.trim()) look(); } else if (ready) add();
  }

  return (
    <Modal title="Add a model" subtitle="Run almost any GGUF chat model, not just Simpld’s own." onClose={onClose}
      tabs={<div className="tabs" role="tablist" aria-label="Where the model is">
        {[['web', 'From Hugging Face'], ['file', 'A file on this computer']].map(([id, name]) => (
          <button key={id} type="button" role="tab" className="tab" aria-selected={from === id} disabled={!!busy}
            onClick={() => { setFrom(id); setError(''); }}>{name}</button>
        ))}
      </div>}
      footer={<>
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button type="submit" form="add-model" className="btn btn-primary" disabled={!!busy || !(ready || (from === 'web' && source.trim()))}>
          {busy === 'look' ? 'Looking…' : busy === 'add' ? 'Adding…' : from === 'web' ? (found ? 'Add and download' : 'Find it') : 'Add it'}
        </button>
      </>}>
      <form id="add-model" className="form" onSubmit={submit}>
        {from === 'web' ? <>
          <div className="field">
            <label className="field-label" htmlFor="model-source">Link or name</label>
            <input id="model-source" className="text-input" data-autofocus value={source} placeholder="unsloth/Qwen3-8B-GGUF"
              autoComplete="off" spellCheck={false} aria-describedby="model-source-hint" disabled={!!busy}
              onChange={(event) => { setSource(event.target.value); setFound(null); setError(''); }} />
            <span className="field-hint" id="model-source-hint">Copy it from the model’s page on huggingface.co. Look for “GGUF” in the name.</span>
          </div>
          {found && (
            <div className="field">
              <label className="field-label" htmlFor="model-file">Version</label>
              <select id="model-file" className="text-input" value={file} disabled={!!busy} onChange={(event) => setFile(event.target.value)}>
                {found.files.map((item) => (
                  <option key={item.file} value={item.file}>{`${item.quant || item.file} · ${formatSize(item.size_bytes)}`}</option>
                ))}
              </select>
              <span className="field-hint">Bigger versions give better answers and need more memory. We picked one for this computer.</span>
            </div>
          )}
        </> : (
          <div className="field">
            <label className="field-label" htmlFor="model-path">Model file</label>
            <div className="field-row">
              <input id="model-path" className="text-input mono" data-autofocus value={path} placeholder="C:\Models\my-model.gguf"
                autoComplete="off" spellCheck={false} disabled={!!busy} onChange={(event) => { setPath(event.target.value); setError(''); }} />
              {native && (
                <button type="button" className="btn" disabled={!!busy} onClick={() => act('pick', async () => {
                  const picked = await native.openModelFile();
                  if (picked && mounted.current) setPath(picked);
                })}>Browse…</button>
              )}
            </div>
            <span className="field-hint">Simpld uses the file where it is, and never moves or deletes it.</span>
          </div>
        )}
        {ready && (
          <details className="disclosure">
            <summary>Name and context</summary>
            <div className="disclosure-body">
              <div className="field">
                <label className="field-label" htmlFor="model-label">Name</label>
                <input id="model-label" className="text-input" maxLength={60} value={label} placeholder="The file’s name" autoComplete="off" onChange={(event) => setLabel(event.target.value)} />
              </div>
              <div className="field">
                <label className="field-label" htmlFor="model-ctx">Context</label>
                <select id="model-ctx" className="text-input" value={ctx} onChange={(event) => setCtx(event.target.value)}>
                  <option value="">Automatic</option>
                  {CONTEXTS.map((size) => <option key={size} value={size}>{size.toLocaleString()} tokens</option>)}
                </select>
                <span className="field-hint">How much of a chat the model can keep in mind. More uses more memory.</span>
              </div>
            </div>
          </details>
        )}
        {error && <p className="error-text" role="alert">{error}</p>}
      </form>
    </Modal>
  );
}
