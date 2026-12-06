import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import { useMenuKeys } from '../hooks/useMenuKeys.js';
import { StatusDot, statusOf } from './ConnectorBits.jsx';
import { PLUG, PLUS, SKILL } from './icons.jsx';

const clip = (text = '', size = 64) => (text.length > size ? `${text.slice(0, size - 1)}…` : text);

/* The composer's "Tools" popover: connectors with a quick on/off, the skills
 * that are on (picking one starts a /skill message), and the ways to the two
 * pages. It loads when opened and keeps connector states fresh while open. */
export default function ToolsMenu({ open, onPickSkill, onOpenPage }) {
  const mounted = useMounted();
  const [skills, setSkills] = useState(null);
  const [servers, setServers] = useState(null);
  const [pending, setPending] = useState({});
  const [error, setError] = useState('');
  const ref = useMenuKeys(open && skills != null && servers != null);

  useEffect(() => {
    if (!open) return undefined;
    const controller = new AbortController();
    let timer;
    setError('');
    api.skills(controller.signal)
      .then((data) => { if (!controller.signal.aborted) setSkills(data.skills.filter((skill) => skill.enabled && !skill.problem && !skill.shadowed)); })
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

  if (!open) return null;
  const loading = skills == null || servers == null;
  const empty = !loading && skills.length === 0 && servers.length === 0;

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
                <span className="opt-text"><span className="opt-name">Add a connector</span><span className="opt-sub">Your files, a web browser and more</span></span>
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

          {!empty && skills.length > 0 && (
            <div role="group" aria-labelledby="tools-skills">
              <div className="tools-head" id="tools-skills">Skills <span className="tools-head-hint">pick one to use it</span></div>
              <div className="tools-skills">
                {skills.map((skill) => (
                  <button key={skill.id} type="button" role="menuitem" className="menu-option tools-skill" onClick={() => onPickSkill(skill.name)} title={skill.description}>
                    <span className="opt-text">
                      <span className="opt-name">/{skill.name}</span>
                      {skill.description && <span className="opt-sub">{clip(skill.description)}</span>}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {!empty && (
            <div className="tools-foot">
              {skills.length === 0 && <button type="button" role="menuitem" className="menu-option tools-link" onClick={() => onOpenPage('skills', 'browse')}>{PLUS}<span>Add a skill</span></button>}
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
