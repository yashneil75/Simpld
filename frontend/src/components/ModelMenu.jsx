import { CHECK } from './icons.jsx';
import { useMenuKeys } from '../hooks/useMenuKeys.js';

const Choice = ({ option, checked, onSelect }) => (
  <button type="button" className={`menu-item${option.risky ? ' is-risky' : ''}`} role="menuitemradio"
    aria-checked={checked} onClick={() => onSelect(option.name)}>
    <span className="menu-label">{option.label}</span>{CHECK}
  </button>
);

/* A composer picker's menu: groups of choices, one checked in each.
 * groups: [{ label, options: [{ name, label, risky }], current, onSelect }]. */
export default function ModelMenu({ open, label, groups }) {
  const ref = useMenuKeys(open);
  if (!open) return null;
  const shown = groups.filter((group) => group.options.length > 0);
  return (
    <div ref={ref} className="menu" role="menu" aria-label={label}>
      {shown.map((group, index) => (
        <div key={group.label} role="group" aria-label={group.label}>
          {index > 0 && <div className="menu-sep" role="separator" />}
          {shown.length > 1 && <div className="menu-heading" aria-hidden="true">{group.label}</div>}
          {group.options.map((option) => (
            <Choice key={option.name} option={option} checked={option.name === group.current} onSelect={group.onSelect} />
          ))}
        </div>
      ))}
    </div>
  );
}
