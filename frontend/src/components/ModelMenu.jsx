import { CHECK } from './icons.jsx';
import { useMenuKeys } from '../hooks/useMenuKeys.js';

export default function ModelMenu({ open, tiers, current, onSelect, label = 'Model' }) {
  const ref = useMenuKeys(open);
  if (!open) return null;
  return (
    <div className="model-menu menu selector-popover">
      <div ref={ref} className="selector-model-list" role="menu" aria-label={label}>
      {tiers.map(({ name, label, risky }) => (
        <button
          key={name}
          type="button"
          className={`menu-option${risky ? ' is-risky' : ''}`}
          role="menuitemradio"
          aria-checked={String(name === current)}
          onClick={() => onSelect(name)}
        >
          <span className="opt-text">
            <span className="opt-name">{label}</span>
          </span>
          {CHECK}
        </button>
      ))}
      </div>
    </div>
  );
}
