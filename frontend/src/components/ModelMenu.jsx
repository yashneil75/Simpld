import { useState } from 'react';
import { CARET, CHECK } from './icons.jsx';
import { useMenuKeys } from '../hooks/useMenuKeys.js';

export default function ModelMenu({ open, tiers, current, onSelect, label = 'Model',
  effortOptions = [], effort, effortLabel, onSelectEffort }) {
  const ref = useMenuKeys(open);
  const [effortOpen, setEffortOpen] = useState(false);
  if (!open) return null;
  return (
    <div ref={ref} className={`model-menu menu selector-popover${effortOpen ? ' has-effort' : ''}`} role="menu" aria-label={label}>
      <div className="selector-model-list">
        {onSelectEffort && <div className="selector-heading" aria-hidden="true">Model</div>}
        {tiers.map(({ name, label, risky }) => (
          <button key={name} type="button" className={`menu-option${risky ? ' is-risky' : ''}`}
            role="menuitemradio" aria-checked={name === current} onClick={() => onSelect(name)}>
            <span className="opt-text"><span className="opt-name">{label}</span></span>
            {CHECK}
          </button>
        ))}
        {effortOptions.length > 0 && <>
          <div className="selector-rule" role="separator" />
          <button type="button" className="menu-option selector-effort" role="menuitem"
            aria-expanded={effortOpen} onClick={() => setEffortOpen(!effortOpen)}>
            <span className="opt-text"><span className="opt-name">Effort</span></span>
            <span className="selector-effort-value">{effortLabel}</span>{CARET}
          </button>
        </>}
      </div>
      {effortOpen && <div className="selector-effort-list" role="group" aria-label="Reasoning effort">
        {effortOptions.map(({ name, label }) => (
          <button key={name} type="button" className="menu-option" role="menuitemradio"
            aria-checked={name === effort} onClick={() => onSelectEffort(name)}>
            <span className="opt-text"><span className="opt-name">{label}</span></span>
            {CHECK}
          </button>
        ))}
      </div>}
    </div>
  );
}
