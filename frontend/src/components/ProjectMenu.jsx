import { BIN, CHECK } from './icons.jsx';
import { useMenuKeys } from '../hooks/useMenuKeys.js';

export default function ProjectMenu({
  open,
  projects,
  current,
  workspace,
  onOpen,
  onDelete,
}) {
  const ref = useMenuKeys(open);
  if (!open) return null;
  return (
    <div ref={ref} className="project-menu menu" role="menu" aria-label="Project folder">
      {projects.map(({ path, name }) => (
        <div key={path} className="menu-row">
          <button
            type="button"
            className="menu-option"
            role="menuitemradio"
            aria-checked={String(path === current)}
            onClick={() => onOpen(path)}
          >
            <span className="opt-text">
              <span className="opt-name">{name}</span>
              <span className="opt-path">{path}</span>
            </span>
            {CHECK}
          </button>
          {path !== workspace && (
            <button
              type="button"
              className="menu-delete"
              aria-label={`Delete project: ${name}`}
              onClick={() => onDelete(path, name)}
            >
              {BIN}
            </button>
          )}
        </div>
      ))}
    </div>
  );
}
