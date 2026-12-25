import { BIN, CHECK, PLUS } from './icons.jsx';
import { useMenuKeys } from '../hooks/useMenuKeys.js';

export default function ProjectMenu({ open, projects, current, workspace, onOpen, onDelete, onBrowse }) {
  const ref = useMenuKeys(open);
  if (!open) return null;
  return (
    <div ref={ref} className="menu project-menu" role="menu" aria-label="Folder Simpld is working in">
      {projects.map(({ path, name }) => (
        <div key={path} className="menu-row">
          <button type="button" className="menu-item" role="menuitemradio" aria-checked={path === current} onClick={() => onOpen(path)}>
            <span className="menu-label">{name}<span className="menu-path">{path}</span></span>
            {CHECK}
          </button>
          {path !== workspace && (
            <button type="button" className="icon-btn is-small is-danger" aria-label={`Remove folder from Simpld: ${name}`} title="Remove from Simpld"
              onClick={() => onDelete(path, name)}>
              {BIN}
            </button>
          )}
        </div>
      ))}
      <div className="menu-sep" role="separator" />
      <button type="button" role="menuitem" className="menu-item" onClick={onBrowse}>{PLUS}<span className="menu-label">Open a folder…</span></button>
    </div>
  );
}
