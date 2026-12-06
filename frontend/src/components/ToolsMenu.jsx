import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import { useMenuKeys } from '../hooks/useMenuKeys.js';
import { StatusDot, statusOf } from './ConnectorBits.jsx';
import { CHEVRON, PLUG, PLUS, SKILL } from './icons.jsx';
import { groupSkills, groupState, switchable } from './skillGroups.js';

const clip = (text = '', size = 64) => (text.length > size ? `${text.slice(0, size - 1)}…` : text);

/* The composer's "Tools" popover: connectors with a quick on/off, skill groups
 * with a quick on/off, the skills that are on (picking one starts a /skill
 * message), and the ways to the two pages. It loads when opened and keeps
 * connector states fresh while open. */
export default function ToolsMenu({ open, onPickSkill, onOpenPage, onSkillsChanged }) {
  const mounted = useMounted();
  const [skills, setSkills] = useState(null);
  const [servers, setServers] = useState(null);
  const [pending, setPending] = useState({});
  const [error, setError] = useState('');
  const [skillError, setSkillError] = useState('');
  const [expanded, setExpanded] = useState(() => new Set());
  const ref = useMenuKeys(open && skills != null && servers != null);

  useEffect(() => {
    if (!open) return undefined;
    const controller = new AbortController();
    let timer;
    setError('');
    setSkillError('');
    api.skills(controller.signal)
      .then((data) => { if (!controller.signal.aborted) setSkills(data.skills.filter((skill) => !skill.problem && !skill.shadowed)); })
      .catch(() => { if (!controller.signal.aborted) setSkills((current) => current ?? []); });
    async function poll() {
      try {
        const data = await api.mcp(controller.signal);
        if (!controller.signal.aborted) setServers(data.servers ?? []);
      } catch {
        if (!controller.signal.aborted) setServers((current) => current ?? []);
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, 1500);
      }
    }
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [open]);

  async function toggle(server) {
    const value = !(pending[server.name] ?? server.enabled);
    setError('');
    setPending((current) => ({ ...current, [server.name]: value }));
    try {
      const next = await api.setMcpEnabled(server.name, value);
      if (mounted.current) setServers((current) => current?.map((item) => (item.name === next.name ? next : item)) ?? current);
    } catch (err) {
      if (mounted.current) setError(err.message);
    } finally {
      if (mounted.current) setPending(({ [server.name]: _, ...rest }) => rest);
    }
  }

  const toggleOpen = (key) => setExpanded((current) => {
    const next = new Set(current);
    if (!next.delete(key)) next.add(key);
    return next;
  });

  // A whole skill group on or off. Shown at once; put back if it fails.
  async function toggleGroup(group) {
    const value = groupState(group) === 'off';
    const ids = new Set(switchable(group).map((skill) => skill.id));
    const before = skills;
    setSkillError('');
    setSkills((current) => current.map((skill) => (ids.has(skill.id) ? { ...skill, enabled: value } : skill)));
    try {
      await api.setSkillsEnabled([...ids], value);
      onSkillsChanged?.();
    } catch (err) {
      if (!mounted.current) return;
      setSkills(before);
      setSkillError(err.message);
    }
  }

  if (!open) return null;
  const loading = skills == null || servers == null;
  const { groups, loose } = groupSkills(skills ?? []);
  const looseOn = loose.filter((skill) => skill.enabled);
  const anySkills = groups.length > 0 || looseOn.length > 0;
  const empty = !loading && !anySkills && servers.length === 0;
  const skillButton = (skill, className) => (
    <button key={skill.id} type="button" role="menuitem" className={`menu-option ${className}`} onClick={() => onPickSkill(skill.name)} title={skill.description}>
      <span className="opt-text">
        <span className="opt-name">/{skill.name}</span>
        {skill.description && <span className="opt-sub">{clip(skill.description)}</span>}
      </span>
    </button>
  );

  return (
    <div className="menu selector-popover tools-menu">
      {loading ? (
        <div className="tools-loading"><span className="spinner" /> One moment…</div>
      ) : (
        <div ref={ref} role="menu" aria-label="Skills and connectors" className="tools-list">
          {empty && (
            <>
              <p className="tools-intro">Give the AI more to work with.</p>
              <button type="button" role="menuitem" className="menu-option tools-add" onClick={() => onOpenPage('skills', 'browse')}>
                <span className="tools-icon">{SKILL}</span>
                <span className="opt-text"><span className="opt-name">Add a skill</span><span className="opt-sub">Teach it to do a job your way</span></span>
              </button>
              <button type="button" role="menuitem" className="menu-option tools-add" onClick={() => onOpenPage('connectors', 'choose')}>
                <span className="tools-icon">{PLUG}</span>
                <span className="opt-text"><span className="opt-name">Add a connector</span><span className="opt-sub">Your files, apps and more</span></span>
              </button>
            </>
          )}

          {!empty && servers.length > 0 && (
            <div role="group" aria-labelledby="tools-connectors">
              <div className="tools-head" id="tools-connectors">Connectors</div>
              {servers.map((server) => {
                const enabled = pending[server.name] ?? server.enabled;
                const shown = enabled === server.enabled ? server : { ...server, enabled, state: enabled ? 'connecting' : 'disabled' };
                return (
                  <button key={server.name} type="button" role="menuitemcheckbox" aria-checked={enabled} className="menu-option tools-conn" onClick={() => toggle(server)}>
                    <StatusDot server={shown} />
                    <span className="opt-text">
                      <span className="opt-name">{server.name}</span>
                      <span className="opt-sub">{statusOf(shown).label}</span>
                    </span>
                    <span className={`mini-switch${enabled ? ' is-on' : ''}`} aria-hidden="true" />
                  </button>
                );
              })}
              {error && <div className="tools-error" role="alert">{error}</div>}
            </div>
          )}

          {!empty && anySkills && (
            <div role="group" aria-labelledby="tools-skills">
              <div className="tools-head" id="tools-skills">Skills <span className="tools-head-hint">pick one to use it</span></div>
              <div className="tools-skills">
                {groups.map((group) => {
                  const state = groupState(group);
                  const on = group.skills.filter((skill) => skill.enabled);
                  const isOpen = expanded.has(group.key);
                  return (
                    <div key={group.key} role="group" aria-label={group.label}>
                      <div className="tools-group-row">
                        <button type="button" role="menuitem" aria-expanded={isOpen}
                          className="menu-option tools-group" onClick={() => toggleOpen(group.key)}
                          title={isOpen ? 'Hide its skills' : 'Show its skills'}>
                          <span className={`tools-chevron${isOpen ? ' is-open' : ''}`}>{CHEVRON}</span>
                          <span className="tools-icon">{SKILL}</span>
                          <span className="opt-text">
                            <span className="opt-name">{group.label}</span>
                            <span className="opt-sub">{state === 'off' ? `${group.skills.length} skills, all off` : `${on.length} of ${group.skills.length} on`}</span>
                          </span>
                        </button>
                        <button type="button" role="menuitemcheckbox" aria-checked={state === 'mixed' ? 'mixed' : state === 'on'}
                          aria-label={`${group.label}: all skills`} className="menu-option tools-group-switch" onClick={() => toggleGroup(group)}
                          title={state === 'off' ? 'Turn them all on' : 'Turn them all off'}>
                          <span className={`mini-switch${state !== 'off' ? ' is-on' : ''}`} aria-hidden="true" />
                        </button>
                      </div>
                      {isOpen && on.map((skill) => skillButton(skill, 'tools-skill tools-group-skill'))}
                      {isOpen && on.length === 0 && <div className="tools-group-empty">All off. Use the switch to turn them on.</div>}
                    </div>
                  );
                })}
                {looseOn.map((skill) => skillButton(skill, 'tools-skill'))}
              </div>
              {skillError && <div className="tools-error" role="alert">{skillError}</div>}
            </div>
          )}

          {!empty && (
            <div className="tools-foot">
              {!anySkills && <button type="button" role="menuitem" className="menu-option tools-link" onClick={() => onOpenPage('skills', 'browse')}>{PLUS}<span>Add a skill</span></button>}
              {servers.length === 0 && <button type="button" role="menuitem" className="menu-option tools-link" onClick={() => onOpenPage('connectors', 'choose')}>{PLUS}<span>Add a connector</span></button>}
              <button type="button" role="menuitem" className="menu-option tools-link" onClick={() => onOpenPage('skills')}>{SKILL}<span>Manage skills</span></button>
              <button type="button" role="menuitem" className="menu-option tools-link" onClick={() => onOpenPage('connectors')}>{PLUG}<span>Manage connectors</span></button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
