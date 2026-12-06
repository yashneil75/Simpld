import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import Modal from './Modal.jsx';
import { SEARCH } from './icons.jsx';

const TABS = [
  { id: 'browse', label: 'Browse' },
  { id: 'link', label: 'From a link' },
  { id: 'write', label: 'Write your own' },
];
// One click runs a search, so a first-time visitor sees what's out there.
const TOPICS = ['documents', 'spreadsheets', 'writing', 'presentations', 'coding', 'design', 'research'];
const nameRule = /^[a-z0-9]+(-[a-z0-9]+)*$/;

function installCount(count) {
  if (count == null) return null;
  if (count >= 1e6) return `${(count / 1e6).toFixed(1).replace(/\.0$/, '')}M installs`;
  if (count >= 1e3) return `${(count / 1e3).toFixed(1).replace(/\.0$/, '')}K installs`;
  return `${count} ${count === 1 ? 'install' : 'installs'}`;
}

// "Meeting Notes!" -> "meeting-notes" while typing, so the name rule rarely bites.
const slugify = (text) => text.toLowerCase().replace(/[\s_]+/g, '-').replace(/[^a-z0-9-]/g, '').replace(/-{2,}/g, '-').slice(0, 64);

function Unavailable({ cli }) {
  return (
    <div className="sheet-empty">
      <p className="sheet-empty-title">Adding shared skills doesn’t work on this computer yet</p>
      <p>{cli?.problem || 'Simpld couldn’t find the tool it uses to add skills.'}</p>
      <p className="lib-muted">You can still write your own skill.</p>
    </div>
  );
}

function Browse({ installed, busy, install }) {
  const mounted = useMounted();
  const [query, setQuery] = useState('');
  const [results, setResults] = useState(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState('');
  const [added, setAdded] = useState([]);
  const [rowError, setRowError] = useState(null);
  const input = useRef(null);
  const text = query.trim();

  useEffect(() => {
    if (!text) { setResults(null); setSearching(false); setError(''); return undefined; }
    const controller = new AbortController();
    setSearching(true);
    const timer = setTimeout(async () => {
      try {
        const found = await api.searchSkills(text, controller.signal);
        if (controller.signal.aborted) return;
        setResults(found.results ?? []);
        setError('');
      } catch (err) {
        if (!controller.signal.aborted) { setResults(null); setError(err.message); }
      } finally {
        if (!controller.signal.aborted) setSearching(false);
      }
    }, 300);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [text]);

  const have = new Set(installed.map((skill) => skill.name));
  const keyOf = (item) => `${item.source}:${item.name}`;

  async function add(item) {
    const key = keyOf(item);
    setRowError(null);
    try {
      await install(key, item.source, [item.name]);
      if (mounted.current) setAdded((current) => [...current, key]);
    } catch (err) {
      if (mounted.current) setRowError({ key, text: err.message });
    }
  }

  return (
    <div className="browse">
      <label className="sheet-search">
        {searching ? <span className="spinner" /> : SEARCH}
        <input ref={input} type="search" data-autofocus aria-label="Search for skills" placeholder="What should the AI get better at?" value={query} onChange={(event) => setQuery(event.target.value)} />
      </label>
      {!text && (
        <div className="topic-block">
          <div className="detail-label">Try a topic</div>
          <div className="topics">
            {TOPICS.map((topic) => (
              <button key={topic} type="button" className="topic" onClick={() => { setQuery(topic); input.current?.focus(); }}>{topic}</button>
            ))}
          </div>
        </div>
      )}
      {error && <div className="lib-error" role="alert">{error}</div>}
      {results && results.length === 0 && !searching && <div className="sheet-empty"><p>Nothing found for “{text}”. Try a different word.</p></div>}
      {results?.length > 0 && (
        <ul className="pick-results" aria-label="Search results" aria-busy={searching}>
          {results.map((item) => {
            const key = keyOf(item);
            const isAdding = busy === key;
            const done = added.includes(key) || have.has(item.name);
            const count = installCount(item.installs);
            return (
              <li key={key} className="pick-result">
                <div className="pick-result-text">
                  <div className="pick-result-name">{item.name}</div>
                  <div className="pick-result-meta">
                    <span className="pick-result-source">{item.source}</span>
                    {count && <span className="pick-result-count">{count}</span>}
                  </div>
                  {rowError?.key === key && <div className="lib-row-error" role="alert">{rowError.text}</div>}
                </div>
                <button type="button" className={`btn btn-small${done ? ' is-done' : ''}`} disabled={done || (busy != null && !isAdding)} aria-busy={isAdding}
                  onClick={() => !isAdding && add(item)} aria-label={done ? `${item.name} is added` : `Add ${item.name}`}>
                  {isAdding && <span className="spinner" />}{done ? 'Added' : isAdding ? 'Adding…' : 'Add'}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function FromLink({ link, setLink, busy, onLook }) {
  const { source, offer, picked, looking, error, done } = link;
  const adding = busy === 'link';
  const all = offer && picked.length === offer.skills.length;
  return (
    <div className="from-link">
      <form className="field" onSubmit={onLook}>
        <label className="field-label" htmlFor="skill-source">Where does the skill live?</label>
        <div className="field-row">
          <input id="skill-source" className="text-input" data-autofocus placeholder="owner/repo, a GitHub link, or a folder" value={source} disabled={adding}
            onChange={(event) => setLink({ source: event.target.value, error: '', done: '' })} autoComplete="off" spellCheck={false} />
          <button type="submit" className="btn" disabled={!source.trim() || looking || adding}>
            {looking && <span className="spinner" />}{looking ? 'Looking…' : 'Look inside'}
          </button>
        </div>
        <span className="field-hint">For example <code>vercel-labs/agent-skills</code>. You’ll see what’s there before anything is added.</span>
      </form>
      {error && <div className="lib-error" role="alert">{error}</div>}
      {done && <div className="lib-notice" role="status">{done}</div>}
      {offer && offer.skills.length === 0 && <div className="sheet-empty"><p>No skills were found there.</p></div>}
      {offer?.skills.length > 0 && (
        <fieldset className="pick-list" disabled={adding}>
          <legend className="pick-legend">
            <span>{offer.skills.length === 1 ? 'It has one skill' : `It has ${offer.skills.length} skills`}</span>
            {offer.skills.length > 1 && (
              <button type="button" className="link-button" onClick={() => setLink({ picked: all ? [] : offer.skills.map((skill) => skill.name) })}>{all ? 'Clear all' : 'Choose all'}</button>
            )}
          </legend>
          {offer.skills.map((skill) => (
            <label key={skill.name} className="pick-row">
              <input type="checkbox" checked={picked.includes(skill.name)}
                onChange={(event) => setLink({ picked: event.target.checked ? [...picked, skill.name] : picked.filter((name) => name !== skill.name) })} />
              <span className="pick-row-text">
                <span className="pick-result-name">{skill.name}</span>
                {skill.description && <span className="pick-row-desc">{skill.description}</span>}
              </span>
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
}

function WriteOwn({ draft, setDraft, error, onSubmit }) {
  return (
    <form className="write-own" onSubmit={onSubmit}>
      <div className="field">
        <label className="field-label" htmlFor="skill-name">Name</label>
        <input id="skill-name" className="text-input" data-autofocus placeholder="meeting-notes" maxLength={64} value={draft.name}
          onChange={(event) => setDraft({ name: slugify(event.target.value) })} aria-describedby="skill-name-hint" autoComplete="off" spellCheck={false} />
        <span className="field-hint" id="skill-name-hint">You’ll type <code>/{draft.name || 'meeting-notes'}</code> in a chat to use it.</span>
      </div>
      <div className="field">
        <label className="field-label" htmlFor="skill-description">When should the AI use it?</label>
        <input id="skill-description" className="text-input" placeholder="When I ask for notes from a meeting" value={draft.description}
          onChange={(event) => setDraft({ description: event.target.value })} aria-describedby="skill-description-hint" />
        <span className="field-hint" id="skill-description-hint">One line. The AI reads this to decide when the skill fits.</span>
      </div>
      <div className="field">
        <label className="field-label" htmlFor="skill-instructions">Instructions</label>
        <textarea id="skill-instructions" className="text-input text-area" rows={7}
          placeholder={'Explain it the way you would to a new colleague. For example:\n\nStart with a one-line summary. Then list the decisions, and who does what by when. Keep it under a page.'}
          value={draft.instructions} onChange={(event) => setDraft({ instructions: event.target.value })} />
      </div>
      {error && <div className="lib-error" role="alert">{error}</div>}
    </form>
  );
}

const emptyLink = { source: '', offer: null, picked: [], looking: false, error: '', done: '' };

export default function AddSkillDialog({ initialTab = 'browse', cli, project, installed, onClose, onChanged, onCreated }) {
  const mounted = useMounted();
  const [tab, setTab] = useState(TABS.some((item) => item.id === initialTab) ? initialTab : 'browse');
  const [scope, setScope] = useState('global');
  // The backend runs one skill job at a time, so this dialog does too.
  const [busy, setBusy] = useState(null);
  const busyRef = useRef(null);
  const [link, setLinkState] = useState(emptyLink);
  const [draft, setDraftState] = useState({ name: '', description: '', instructions: '' });
  const [draftError, setDraftError] = useState('');
  const tabRefs = useRef({});
  const setLink = (patch) => setLinkState((current) => ({ ...current, ...patch }));
  const setDraft = (patch) => { setDraftState((current) => ({ ...current, ...patch })); setDraftError(''); };

  // One skill job; the page refreshes its list even if this dialog has closed.
  async function run(key, action) {
    if (busyRef.current) throw new Error('Simpld is still working on a skill. One moment.');
    busyRef.current = key;
    setBusy(key);
    try {
      const result = await action();
      onChanged();
      return result;
    } finally {
      busyRef.current = null;
      if (mounted.current) setBusy(null);
    }
  }
  // Every install from this dialog goes where the footer says.
  const install = (key, source, skills) => run(key, () => api.installSkills(source, skills, scope));

  async function look(event) {
    event.preventDefault();
    const text = link.source.trim();
    if (!text || link.looking || busy) return;
    setLink({ looking: true, error: '', offer: null, done: '' });
    try {
      const found = await api.inspectSkills(text);
      if (mounted.current) setLink({ offer: found, picked: found.skills.map((skill) => skill.name), looking: false });
    } catch (err) {
      if (mounted.current) setLink({ error: err.message, looking: false });
    }
  }

  async function addPicked() {
    const { offer, picked } = link;
    if (!offer || picked.length === 0 || busyRef.current) return;
    setLink({ error: '' });
    try {
      const result = await install('link', offer.source, picked.length === offer.skills.length ? null : picked);
      const names = result.installed ?? [];
      if (mounted.current) setLink({ ...emptyLink, done: names.length ? `Added ${names.join(', ')}.` : 'Nothing new was added. You may have these already.' });
    } catch (err) {
      if (mounted.current) setLink({ error: err.message });
    }
  }

  async function save(event) {
    event?.preventDefault();
    const name = draft.name.replace(/^-+|-+$/g, '');
    if (!nameRule.test(name)) { setDraftError('Give it a name, like “meeting-notes”.'); return; }
    if (!draft.description.trim()) { setDraftError('Add one line saying when the AI should use it.'); return; }
    if (!draft.instructions.trim()) { setDraftError('Write the instructions the AI should follow.'); return; }
    try {
      const skill = await run('write', () => api.createSkill({ name, description: draft.description.trim(), instructions: draft.instructions, scope }));
      if (mounted.current) onCreated(skill);
    } catch (err) {
      if (mounted.current) setDraftError(err.message);
    }
  }

  function onTabKey(event) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const at = TABS.findIndex((item) => item.id === tab);
    const next = TABS[(at + step + TABS.length) % TABS.length].id;
    setTab(next);
    tabRefs.current[next]?.focus();
  }

  // Focus the new tab's first field when the person switches tabs by click.
  const firstTab = useRef(true);
  useEffect(() => {
    if (firstTab.current) { firstTab.current = false; return; }
    if (document.activeElement?.getAttribute('role') === 'tab' && document.activeElement.matches(':focus-visible')) return;
    document.querySelector(`#skill-panel-${tab} [data-autofocus]`)?.focus();
  }, [tab]);

  const cliOff = !cli?.available;
  const projectName = project?.split(/[\\/]/).filter(Boolean).pop();
  const { offer, picked } = link;
  const linkAdding = busy === 'link';

  return (
    <Modal
      className="is-tall"
      labelId="add-skill-title"
      title="Add a skill"
      onClose={onClose}
      tabs={(
        <div className="sheet-tabs" role="tablist" aria-label="How to add a skill" onKeyDown={onTabKey}>
          {TABS.map((item) => (
            <button key={item.id} ref={(node) => { tabRefs.current[item.id] = node; }} type="button" role="tab" id={`skill-tab-${item.id}`}
              aria-selected={tab === item.id} aria-controls={`skill-panel-${item.id}`} tabIndex={tab === item.id ? 0 : -1}
              className="sheet-tab" onClick={() => setTab(item.id)}>{item.label}</button>
          ))}
        </div>
      )}
      footer={<>
        <div className="scope-pick">
          <span className="scope-pick-label" id="skill-scope-label">Use in</span>
          <div className="segmented is-small" role="radiogroup" aria-labelledby="skill-scope-label">
            {[['global', 'All projects'], ['project', 'This project']].map(([id, label]) => (
              <button key={id} type="button" role="radio" aria-checked={scope === id} className="segment" disabled={busy != null}
                title={id === 'project' && project ? `Only when ${projectName} is open` : 'In every project you open'} onClick={() => setScope(id)}>{label}</button>
            ))}
          </div>
        </div>
        <span className="sheet-foot-gap" />
        {(tab === 'browse' || (tab === 'link' && !(offer?.skills.length > 0))) && <button type="button" className="btn" onClick={onClose}>Done</button>}
        {tab === 'link' && offer?.skills.length > 0 && (
          <button type="button" className="btn btn-primary" disabled={picked.length === 0 || (busy != null && !linkAdding)} aria-busy={linkAdding} onClick={addPicked}>
            {linkAdding && <span className="spinner" />}
            {linkAdding ? 'Adding… this can take a minute' : picked.length === 0 ? 'Choose at least one' : `Add ${picked.length === 1 ? 'this skill' : `${picked.length} skills`}`}
          </button>
        )}
        {tab === 'write' && (
          <button type="button" className="btn btn-primary" disabled={busy != null} onClick={save} aria-busy={busy === 'write'}>
            {busy === 'write' && <span className="spinner" />}{busy === 'write' ? 'Saving…' : 'Save skill'}
          </button>
        )}
      </>}
    >
      {/* All three stay mounted so a search or a half-written skill survives a tab switch. */}
      <div role="tabpanel" id="skill-panel-browse" aria-labelledby="skill-tab-browse" className="sheet-panel" hidden={tab !== 'browse'}>
        {cliOff ? <Unavailable cli={cli} /> : <Browse installed={installed} busy={busy} install={install} />}
      </div>
      <div role="tabpanel" id="skill-panel-link" aria-labelledby="skill-tab-link" className="sheet-panel" hidden={tab !== 'link'}>
        {cliOff ? <Unavailable cli={cli} /> : <FromLink link={link} setLink={setLink} busy={busy} onLook={look} />}
      </div>
      <div role="tabpanel" id="skill-panel-write" aria-labelledby="skill-tab-write" className="sheet-panel" hidden={tab !== 'write'}>
        <WriteOwn draft={draft} setDraft={setDraft} error={draftError} onSubmit={save} />
      </div>
      {tab !== 'write' && !cliOff && (
        <p className="trust-note">Skills are shared by other people and can include scripts, so only add ones from sources you trust. Simpld still asks before it runs commands, unless you’ve turned that off.</p>
      )}
    </Modal>
  );
}
