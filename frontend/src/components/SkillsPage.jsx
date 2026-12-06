import { useEffect, useRef, useState } from 'react';
import { api, desktop } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import { Markdown } from './ToolActivity.jsx';
import Modal from './Modal.jsx';
import AddSkillDialog from './AddSkillDialog.jsx';
import { groupSkills, groupState, switchable } from './skillGroups.js';
import { BIN, FILE, PLUS, SEARCH, SKILL } from './icons.jsx';

export const scopeLabel = { project: 'This project', global: 'All projects' };
// A skill's details list this many bundled files before "Show all".
const FEW_FILES = 8;
// More than this many skills earns a filter box.
const FILTER_AFTER = 8;

// The last few meaningful lines of the skills tool's output, for a one-line note.
function lastLines(text = '') {
  const lines = text.split('\n').map((line) => line.replace(/\x1b\[[0-9;]*m/g, '').trim()).filter(Boolean);
  return lines.slice(-2).join(' ').slice(0, 220);
}

function SkillRow({ skill, error, onOpen, onToggle }) {
  const inactive = skill.problem || skill.shadowed;
  return (
    <li className={`lib-row${inactive ? ' is-inactive' : ''}`}>
      <button type="button" className="lib-row-main" onClick={() => onOpen(skill)} aria-haspopup="dialog">
        <span className="lib-row-text">
          <span className="lib-row-title">
            <span className="lib-row-name">{skill.name}</span>
            <span className="lib-tag">{scopeLabel[skill.scope] ?? skill.scope}</span>
          </span>
          {skill.problem
            ? <span className="lib-row-desc is-problem">Can’t be used: {skill.problem}</span>
            : skill.description && <span className="lib-row-desc">{skill.description}</span>}
          {skill.shadowed && !skill.problem && <span className="lib-row-note">Not in use: a skill with the same name in this project takes its place.</span>}
          {error && <span className="lib-row-error" role="alert">{error}</span>}
        </span>
      </button>
      <span className="lib-row-side">
        {inactive
          ? <span className="lib-state">{skill.problem ? 'Needs fixing' : 'Not in use'}</span>
          : <input className="settings-switch" type="checkbox" role="switch" aria-label={`Use the ${skill.name} skill`} title={skill.enabled ? 'On' : 'Off'}
              checked={skill.enabled} onChange={(event) => onToggle(skill, event.target.checked)} />}
      </span>
    </li>
  );
}

// Skills that came together, under one switch. Closed until opened (or while filtering).
function SkillGroup({ group, open, onOpenChange, error, rowErrors, onOpenSkill, onToggle, onToggleGroup }) {
  const state = groupState(group);
  const on = group.skills.filter((skill) => skill.enabled && !skill.problem).length;
  const switchRef = useRef(null);
  useEffect(() => { if (switchRef.current) switchRef.current.indeterminate = state === 'mixed'; }, [state]);
  return (
    <li className={`lib-group${open ? ' is-open' : ''}`}>
      <div className="lib-row lib-group-head">
        <button type="button" className="lib-row-main" aria-expanded={open} onClick={() => onOpenChange(!open)}>
          <span className="lib-group-caret" aria-hidden="true">›</span>
          <span className="lib-row-text">
            <span className="lib-row-title">
              <span className="lib-row-name">{group.label}</span>
              <span className="lib-tag">{group.skills.length} skills</span>
            </span>
            <span className="lib-row-desc is-one-line">
              {state === 'mixed' ? `${on} of ${group.skills.length} on` : state === 'on' ? 'All on' : 'All off'}
              {group.from ? ` · from ${group.from}` : ''}
            </span>
            {error && <span className="lib-row-error" role="alert">{error}</span>}
          </span>
        </button>
        <span className="lib-row-side">
          <input ref={switchRef} className="settings-switch" type="checkbox" role="switch"
            aria-label={`Use the ${group.label} skills`} title={state === 'off' ? 'Turn them all on' : 'Turn them all off'}
            checked={state !== 'off'} disabled={!switchable(group).length}
            onChange={() => onToggleGroup(group, state === 'off')} />
        </span>
      </div>
      {open && (
        <ul className="lib-group-list">
          {group.skills.map((skill) => (
            <SkillRow key={skill.id} skill={skill} error={rowErrors[skill.id]} onOpen={onOpenSkill} onToggle={onToggle} />
          ))}
        </ul>
      )}
    </li>
  );
}

function SkillDetails({ skill, onClose, onToggle, onRemove, onUse }) {
  const mounted = useMounted();
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState('');
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState('');
  const [showLede, setShowLede] = useState(false);
  const [showFiles, setShowFiles] = useState(false);
  const longLede = (skill.description ?? '').length > 260;

  useEffect(() => {
    const controller = new AbortController();
    api.skill(skill.id, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setDetail(data); })
      .catch((err) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [skill.id]);

  async function remove() {
    setRemoveError('');
    setRemoving(true);
    try {
      await onRemove(skill);
    } catch (err) {
      if (mounted.current) setRemoveError(err.message);
    } finally {
      if (mounted.current) setRemoving(false);
    }
  }

  const usable = !skill.problem && !skill.shadowed;
  const files = (Array.isArray(detail?.files) ? detail.files.map(String) : []).filter((file) => file.toLowerCase() !== 'skill.md');
  return (
    <Modal
      className="is-wide"
      labelId="skill-details-title"
      title={skill.name}
      subtitle={<>
        <span className="lib-tag">{scopeLabel[skill.scope] ?? skill.scope}</span>
        {skill.source && <span className="sheet-sub-text">From {skill.source}</span>}
      </>}
      onClose={onClose}
      footer={<>
        <button type="button" className="btn btn-ghost btn-danger-quiet" disabled={removing} onClick={remove}>
          {removing ? <span className="spinner" /> : BIN}{removing ? 'Removing…' : 'Remove'}
        </button>
        {removeError && <span className="sheet-error" role="alert">{removeError}</span>}
        <span className="sheet-foot-gap" />
        {usable && (
          <label className="sheet-switch">
            <span>{skill.enabled ? 'On' : 'Off'}</span>
            <input className="settings-switch" type="checkbox" role="switch" aria-label={`Use the ${skill.name} skill`} checked={skill.enabled} onChange={(event) => onToggle(skill, event.target.checked)} />
          </label>
        )}
        {usable && skill.enabled && (
          <button type="button" className="btn btn-primary" onClick={() => onUse(skill.name)}>Use in chat</button>
        )}
      </>}
    >
      {skill.problem && <div className="lib-callout is-bad">This skill can’t be used: {skill.problem}</div>}
      {skill.shadowed && <div className="lib-callout">Not in use: a skill called “{skill.name}” in this project takes its place. Remove that one to use this.</div>}
      {usable && !skill.enabled && <div className="lib-callout">This skill is off, so the AI won’t use it. Turn it on below.</div>}
      {skill.description && !skill.problem && (
        <div className="detail-lede-wrap">
          <p className={`detail-lede${longLede && !showLede ? ' is-clamped' : ''}`}>{skill.description}</p>
          {longLede && <button type="button" className="link-button" aria-expanded={showLede} onClick={() => setShowLede(!showLede)}>{showLede ? 'Show less' : 'Show more'}</button>}
        </div>
      )}

      <h3 className="detail-label">What it tells the AI</h3>
      {error && <div className="lib-error" role="alert">{error}</div>}
      {!detail && !error && <div className="lib-loading"><span className="spinner" /> One moment…</div>}
      {detail && (detail.body?.trim()
        ? <div className="skill-body msg"><Markdown noImages>{detail.body}</Markdown></div>
        : <div className="lib-muted">There are no instructions written in this skill.</div>)}

      {files.length > 0 && <>
        <h3 className="detail-label">Files that come with it</h3>
        <ul className="detail-files">
          {(showFiles ? files : files.slice(0, FEW_FILES)).map((file) => <li key={file}>{FILE}<span>{file}</span></li>)}
        </ul>
        {files.length > FEW_FILES && (
          <button type="button" className="link-button detail-more" aria-expanded={showFiles} onClick={() => setShowFiles(!showFiles)}>
            {showFiles ? 'Show fewer' : `Show all ${files.length} files`}
          </button>
        )}
      </>}

      <h3 className="detail-label">Where it’s kept</h3>
      <div className="detail-path">{detail?.path ?? skill.path}</div>
    </Modal>
  );
}

export default function SkillsPage({ confirm, intent, onUseSkill }) {
  const mounted = useMounted();
  const [data, setData] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [filter, setFilter] = useState('');
  const [openId, setOpenId] = useState(null);
  const [adding, setAdding] = useState(null);
  const [rowErrors, setRowErrors] = useState({});
  const [notice, setNotice] = useState(null);
  const [updating, setUpdating] = useState(false);
  const [openGroups, setOpenGroups] = useState(() => new Set());
  const [groupErrors, setGroupErrors] = useState({});
  const noticeTimer = useRef(null);

  async function load(signal) {
    try {
      const next = await api.skills(signal);
      if (signal?.aborted || !mounted.current) return;
      setData(next);
      setLoadError('');
    } catch (err) {
      if (!signal?.aborted && mounted.current) setLoadError(err.message);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Another screen (the composer's tools menu, the settings search) can ask
  // for the add dialog to open on a given tab.
  useEffect(() => { if (intent?.add) setAdding(intent.add); }, [intent]);
  useEffect(() => () => clearTimeout(noticeTimer.current), []);

  function say(text, tone = 'ok') {
    setNotice({ text, tone });
    clearTimeout(noticeTimer.current);
    noticeTimer.current = setTimeout(() => { if (mounted.current) setNotice(null); }, 9000);
  }

  const patchSkill = (id, patch) => setData((current) => current && ({ ...current, skills: current.skills.map((item) => (item.id === id ? { ...item, ...patch } : item)) }));

  // Flip the switch at once; put it back if the backend says no.
  async function toggle(skill, value) {
    setRowErrors(({ [skill.id]: _, ...rest }) => rest);
    patchSkill(skill.id, { enabled: value });
    try {
      const next = await api.setSkillEnabled(skill.id, value);
      if (mounted.current) patchSkill(skill.id, next);
    } catch (err) {
      if (!mounted.current) return;
      patchSkill(skill.id, { enabled: !value });
      setRowErrors((current) => ({ ...current, [skill.id]: err.message }));
    }
  }

  // A whole group at once: on if any were off, else off. Put back if it fails.
  async function toggleGroup(group, value) {
    const members = switchable(group);
    const before = new Map(members.map((skill) => [skill.id, skill.enabled]));
    setGroupErrors(({ [group.key]: _, ...rest }) => rest);
    members.forEach((skill) => patchSkill(skill.id, { enabled: value }));
    try {
      const next = await api.setSkillsEnabled(members.map((skill) => skill.id), value);
      if (mounted.current) next.skills.forEach((skill) => patchSkill(skill.id, skill));
    } catch (err) {
      if (!mounted.current) return;
      before.forEach((enabled, id) => patchSkill(id, { enabled }));
      setGroupErrors((current) => ({ ...current, [group.key]: err.message }));
    }
  }

  // Throws on failure so the details dialog can show why.
  async function remove(skill) {
    if (!await confirm('Remove this skill?', `“${skill.name}” will be taken off your computer. You can add it again later.`, false, 'Remove')) return;
    await api.removeSkill(skill.id);
    if (!mounted.current) return;
    setOpenId(null);
    setData((current) => current && ({ ...current, skills: current.skills.filter((item) => item.id !== skill.id) }));
    say(`Removed ${skill.name}.`);
    load();
  }

  async function checkUpdates() {
    if (updating) return;
    setUpdating(true);
    setNotice(null);
    try {
      const result = await api.updateSkills();
      if (!mounted.current) return;
      say(lastLines(result.output) || 'Your skills are up to date.');
      load();
    } catch (err) {
      if (mounted.current) say(err.message, 'bad');
    } finally {
      if (mounted.current) setUpdating(false);
    }
  }

  const skills = data?.skills ?? [];
  const terms = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = terms.length
    ? skills.filter((skill) => terms.every((term) => `${skill.name} ${skill.description ?? ''}`.toLowerCase().includes(term)))
    : skills;
  const open = skills.find((skill) => skill.id === openId);
  const { groups, loose } = groupSkills(shown);
  const setGroupOpen = (key, value) => setOpenGroups((current) => {
    const next = new Set(current);
    if (value) next.add(key); else next.delete(key);
    return next;
  });
  const cliOk = data?.cli?.available;

  return (
    <div className="pane lib-pane">
      <div className="bar">
        <div className={`bar-drag${desktop.isElectron ? ' draggable' : ''}`} />
      </div>
      <div className="lib-scroll">
        <div className="lib">
          <header className="lib-head">
            <div className="lib-head-text">
              <h1>Skills</h1>
              <p>Skills teach the AI to do particular jobs well, the way you like them done.</p>
            </div>
            <div className="lib-head-actions">
              {skills.length > 0 && cliOk && (
                <button type="button" className="btn btn-ghost" disabled={updating} onClick={checkUpdates}>
                  {updating && <span className="spinner" />}{updating ? 'Checking…' : 'Check for updates'}
                </button>
              )}
              <button type="button" className="btn btn-primary" onClick={() => setAdding('browse')}>{PLUS}Add a skill</button>
            </div>
          </header>

          {notice && <div className={`lib-notice${notice.tone === 'bad' ? ' is-bad' : ''}`} role={notice.tone === 'bad' ? 'alert' : 'status'}>{notice.text}</div>}
          {loadError && <div className="lib-error" role="alert">{loadError}</div>}
          {!data && !loadError && <div className="lib-loading"><span className="spinner" /> One moment…</div>}

          {data && skills.length === 0 && (
            <div className="lib-empty">
              <div className="lib-empty-icon">{SKILL}</div>
              <h2>Give the AI a new skill</h2>
              <p>A skill is a short set of instructions the AI follows for one kind of job, like turning rough notes into a tidy report, or making spreadsheets the way your team likes them.</p>
              <div className="lib-empty-actions">
                <button type="button" className="btn btn-primary" onClick={() => setAdding('browse')}>{SEARCH}Browse skills</button>
                <button type="button" className="btn" onClick={() => setAdding('write')}>Write your own</button>
              </div>
            </div>
          )}

          {skills.length > 0 && <>
            {skills.length > FILTER_AFTER && (
              <label className="lib-filter">{SEARCH}<input type="search" aria-label="Filter your skills" placeholder="Filter your skills…" value={filter} onChange={(event) => setFilter(event.target.value)} /></label>
            )}
            <ul className="lib-list" aria-label="Your skills">
              {groups.map((group) => (
                <SkillGroup key={group.key} group={group} open={terms.length > 0 || openGroups.has(group.key)}
                  onOpenChange={(value) => setGroupOpen(group.key, value)} error={groupErrors[group.key]} rowErrors={rowErrors}
                  onOpenSkill={(item) => setOpenId(item.id)} onToggle={toggle} onToggleGroup={toggleGroup} />
              ))}
              {loose.map((skill) => (
                <SkillRow key={skill.id} skill={skill} error={rowErrors[skill.id]} onOpen={(item) => setOpenId(item.id)} onToggle={toggle} />
              ))}
              {shown.length === 0 && <li className="lib-list-empty">No skills match “{filter.trim()}”.</li>}
            </ul>
            <p className="lib-foot-tip">Tip: type <kbd>/</kbd> in a chat to pick a skill yourself. Otherwise the AI picks one when the job calls for it.</p>
          </>}
        </div>
      </div>

      {open && (
        <SkillDetails skill={open} onClose={() => setOpenId(null)} onToggle={toggle} onRemove={remove}
          onUse={(name) => { setOpenId(null); onUseSkill(name); }} />
      )}
      {adding && data && (
        <AddSkillDialog
          initialTab={adding}
          cli={data.cli}
          project={data.project}
          installed={skills}
          onClose={() => setAdding(null)}
          onChanged={() => load()}
          onCreated={(skill) => { setAdding(null); say(`Made the ${skill.name} skill. Type /${skill.name} in a chat to use it.`); }}
        />
      )}
    </div>
  );
}
