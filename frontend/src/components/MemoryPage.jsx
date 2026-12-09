import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';

const number = (value) => value.toLocaleString();

/* Settings → Memory: the short notes the AI keeps about the person across chats.
 * The AI adds, rewrites and deletes them itself (backend/memory.py); here the
 * person can read every one, change or delete any of them, add their own, or
 * switch memory off. Notes live on this computer. */
export default function MemoryPage({ confirm }) {
  const mounted = useMounted();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [draft, setDraft] = useState('');
  const [editing, setEditing] = useState(null); // { id, text }
  const [busy, setBusy] = useState(false);
  const editor = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    api.memory(controller.signal)
      .then(setData)
      .catch((err) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, []);
  useEffect(() => { editor.current?.focus(); }, [editing?.id]);

  // Run a change; the backend answers with the whole list.
  async function act(call) {
    if (busy) return false;
    setBusy(true);
    setError('');
    try {
      const next = await call();
      if (mounted.current) setData(next);
      return true;
    } catch (err) {
      if (mounted.current) setError(err.message);
      return false;
    } finally {
      if (mounted.current) setBusy(false);
    }
  }

  async function add(event) {
    event.preventDefault();
    if (draft.trim() && await act(() => api.addMemory(draft))) setDraft('');
  }

  async function save(event) {
    event.preventDefault();
    if (editing && await act(() => api.editMemory(editing.id, editing.text))) setEditing(null);
  }

  async function toggle(value) {
    setData((current) => current && { ...current, enabled: value });
    try {
      await api.setSetting('memory_enabled', value);
    } catch (err) {
      if (!mounted.current) return;
      setData((current) => current && { ...current, enabled: !value });
      setError(err.message);
    }
  }

  async function clearAll() {
    if (await confirm('Delete all memories?', 'The AI will forget everything it has saved about you. You can’t undo this.', false, 'Delete all')) {
      await act(api.clearMemory);
    }
  }

  if (!data) return error ? <div className="lib-error" role="alert">{error}</div> : <div className="lib-loading"><span className="spinner" /> One moment…</div>;

  const { memories, enabled, tokens, limit, max_chars: maxChars } = data;
  const over = tokens > limit;

  return (
    <div className="memory">
      <div className="setting-card">
        <label className="setting-row is-toggle">
          <div>
            <div className="setting-title">Remember things between chats</div>
            <div className="setting-sub">The AI saves short notes about you and reads them at the start of every chat. They stay on this computer.</div>
          </div>
          <input className="switch" type="checkbox" role="switch" checked={enabled} onChange={(event) => toggle(event.target.checked)} />
        </label>
      </div>

      {error && <div className="lib-error" role="alert">{error}</div>}

      <form className="memory-add" onSubmit={add}>
        <input type="text" aria-label="Add a memory" placeholder="Add a note, like “Prefers short answers”" value={draft} maxLength={maxChars}
          onChange={(event) => setDraft(event.target.value)} />
        <button type="submit" className="btn" disabled={busy || !draft.trim()}>Add</button>
      </form>

      {memories.length === 0 ? (
        <div className="lib-empty">
          <h2>Nothing remembered yet</h2>
          <p>As you chat, the AI saves things worth knowing next time. You can also add notes yourself above, or tell it “remember that…”.</p>
        </div>
      ) : (
        <>
          <ul className={`lib-list memory-list${enabled ? '' : ' is-off'}`} aria-label="Memories">
            {memories.map((item) => (
              <li key={item.id} className="memory-row">
                {editing?.id === item.id ? (
                  <form className="memory-edit" onSubmit={save}>
                    <input ref={editor} type="text" aria-label="Edit memory" value={editing.text} maxLength={maxChars}
                      onChange={(event) => setEditing({ id: item.id, text: event.target.value })}
                      onKeyDown={(event) => { if (event.key === 'Escape') { event.stopPropagation(); setEditing(null); } }} />
                    <button type="submit" className="btn btn-small btn-primary" disabled={busy || !editing.text.trim()}>Save</button>
                    <button type="button" className="btn btn-small btn-ghost" onClick={() => setEditing(null)}>Cancel</button>
                  </form>
                ) : (
                  <>
                    <span className="memory-text">{item.text}</span>
                    <span className="memory-actions">
                      <button type="button" className="link-btn" onClick={() => setEditing({ id: item.id, text: item.text })}>Edit</button>
                      <button type="button" className="link-btn is-danger" disabled={busy} onClick={() => act(() => api.removeMemory(item.id))}>Delete</button>
                    </span>
                  </>
                )}
              </li>
            ))}
          </ul>
          {!enabled && <p className="lib-muted">Memory is off, so the AI isn’t saving or reading these notes. They’re kept until you turn it back on.</p>}
          <div className="memory-foot">
            <div className="memory-usage">
              <div className="memory-meter" role="img" aria-label={`About ${number(tokens)} of ${number(limit)} tokens used`}>
                <span className={over ? 'is-over' : ''} style={{ width: `${Math.min(100, (100 * tokens) / limit)}%` }} />
              </div>
              <span>About {number(tokens)} of {number(limit)} tokens{over ? ' · over the limit, so the AI will merge and trim notes as it goes' : ''}</span>
            </div>
            <button type="button" className="link-btn is-danger" disabled={busy} onClick={clearAll}>Delete all</button>
          </div>
        </>
      )}
    </div>
  );
}
