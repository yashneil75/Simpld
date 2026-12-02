import { useMenuKeys } from '../hooks/useMenuKeys.js';

export default function EffortMenu({ open, options, value, onChange }) {
  // No menu items here; the hook only hands focus back to the trigger on close.
  const ref = useMenuKeys(open);
  if (!open) return null;
  const index = Math.max(0, options.findIndex((option) => option.name === value));
  const reset = options.find((option) => option.name === 'medium') ?? options[0];
  return (
    <div ref={ref} className="selector-popover effort-popover" role="dialog" aria-label="How hard it thinks">
      <div className="effort-panel">
        <div className="effort-heading">
          <div className="effort-value">{options[index].label}</div>
          <div className="effort-hint">Careful takes longer, but gives better answers to hard questions.</div>
        </div>
        <button type="button" className="effort-reset" aria-label={`Go back to ${reset.label}`} title={`Go back to ${reset.label}`} onClick={() => onChange(reset.name)}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"><path d="M4 10a8 8 0 1 1 1 7M4 4v6h6" /></svg>
        </button>
        <div className="effort-slider" style={{ '--effort-fill': `${options.length > 1 ? index / (options.length - 1) * 100 : 100}%` }}>
          <div className="effort-ticks" aria-hidden="true">{options.map((option) => <span key={option.name} />)}</div>
          {/* useMenuKeys focuses this on open so arrow keys change the level at once. */}
          <input type="range" min="0" max={options.length - 1} step="1" value={index} aria-label="How hard it thinks" aria-valuetext={options[index].label} onChange={(event) => onChange(options[Number(event.target.value)].name)} />
        </div>
        <div className="effort-labels" aria-hidden="true">{options.map((option) => <span key={option.name}>{option.label}</span>)}</div>
      </div>
    </div>
  );
}
