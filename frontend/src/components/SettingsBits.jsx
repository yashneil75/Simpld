import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { MORE } from './icons.jsx';

/* The shared pieces every settings page is built from, so they all look and
 * behave the same: a page's actions sit in the settings header (the primary
 * one plus a "…" menu for the rest), and its content is flat sections of rows. */

// Puts a page's actions in the settings header, beside its title.
export function HeaderActions({ slot, children }) {
  return slot ? createPortal(children, slot) : null;
}

// The "…" menu for a page's less common actions. items: [{ label, onClick, danger, disabled }].
export function MoreMenu({ label = 'More actions', items }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (event) => { if (!box.current?.contains(event.target)) setOpen(false); };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);
  const shown = items.filter(Boolean);
  if (!shown.length) return null;
  return (
    <div className="more-menu" ref={box} onKeyDown={(event) => {
      if (event.key === 'Escape' && open) { event.stopPropagation(); setOpen(false); box.current?.querySelector('button')?.focus(); }
    }}>
      <button type="button" className="icon-button" aria-label={label} title={label} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>{MORE}</button>
      {open && (
        <div className="more-menu-list" role="menu">
          {shown.map((item) => (
            <button key={item.label} type="button" role="menuitem" className={item.danger ? 'is-danger' : undefined} disabled={item.disabled}
              onClick={() => { setOpen(false); item.onClick(); }}>
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// A row: what it is on the left, its one control on the right.
export function Row({ title, meta, desc, wrap, children, className = '', as: Tag = 'li', ...rest }) {
  return (
    <Tag className={`set-row ${className}`} {...rest}>
      <span className="set-row-text">
        <span className="set-row-title">{title}{meta && <span className="set-row-meta">{meta}</span>}</span>
        {desc && <span className={`set-row-desc${wrap ? ' is-wrap' : ''}`}>{desc}</span>}
      </span>
      {children != null && <span className="set-row-side">{children}</span>}
    </Tag>
  );
}

// A group of rows, with an optional small label (and something on its right).
export function Section({ label, aside, children }) {
  return (
    <section className="set-section">
      {(label || aside) && <div className="set-label"><span>{label}</span>{aside && <span className="set-label-aside">{aside}</span>}</div>}
      {children}
    </section>
  );
}
