import { useEffect, useId, useRef, useState } from 'react';
import { useAutosize } from '../hooks/useAutosize.js';

const clip = (text = '', size = 90) => (text.length > size ? `${text.slice(0, size - 1)}…` : text);

// `skills` are the ones the slash menu may offer (enabled and usable);
// `onSlashSeen` tells the app to fetch them the first time a "/" is typed.
export default function Composer({ value, onChange, onSend, phase, disabled, onStop, skills = [], onSlashSeen, inputRef }) {
  const own = useRef(null);
  // The app can focus the box (after it puts a /skill in it) through inputRef.
  const area = inputRef ?? own;
  const menuId = useId();
  const [active, setActive] = useState(0);
  const [dismissedFor, setDismissedFor] = useState(null);
  useAutosize(area, value);

  const hasText = value.trim() !== '';
  const showStop = phase !== 'idle';

  // "/" then letters, before any space: the person is still choosing a skill.
  const slash = /^\/(\S*)$/.exec(value);
  const slashing = !!slash;
  useEffect(() => { if (slashing) onSlashSeen?.(); }, [slashing, onSlashSeen]);

  const prefix = slash ? slash[1].toLowerCase() : '';
  const items = slash ? skills.filter((skill) => skill.name.toLowerCase().startsWith(prefix)) : [];
  const open = items.length > 0 && dismissedFor !== value && !disabled;
  const current = Math.min(active, Math.max(items.length - 1, 0));
  const optionId = (index) => `${menuId}-${index}`;

  useEffect(() => {
    if (open) document.getElementById(optionId(current))?.scrollIntoView({ block: 'nearest' });
  }, [open, current]); // eslint-disable-line react-hooks/exhaustive-deps

  function complete(skill) {
    onChange(`/${skill.name} `);
    setActive(0);
    area.current?.focus();
  }

  function onKeyDown(e) {
    if (e.nativeEvent.isComposing) return;
    if (open) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const step = e.key === 'ArrowDown' ? 1 : -1;
        setActive((current + step + items.length) % items.length);
        return;
      }
      if ((e.key === 'Enter' && !e.shiftKey) || e.key === 'Tab') {
        e.preventDefault();
        complete(items[current]);
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        setDismissedFor(value);
        return;
      }
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      e.currentTarget.form.requestSubmit();
    }
  }

  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        if (!hasText || disabled || showStop) return;
        onSend(value.trim());
      }}
    >
      {open && (
        <ul className="slash-menu" id={menuId} role="listbox" aria-label="Skills">
          {items.map((skill, index) => (
            <li key={skill.id} id={optionId(index)} role="option" aria-selected={index === current} className={`slash-item${index === current ? ' is-active' : ''}`}
              onMouseDown={(e) => e.preventDefault()} onMouseMove={() => setActive(index)} onClick={() => complete(skill)}>
              <span className="slash-name">/{skill.name}</span>
              {skill.description && <span className="slash-desc" title={skill.description}>{clip(skill.description)}</span>}
            </li>
          ))}
        </ul>
      )}
      <textarea
        ref={area}
        rows={1}
        placeholder="Ask anything, or tell Simpld what to do…"
        aria-label="Write a message"
        role="combobox"
        aria-haspopup="listbox"
        aria-autocomplete="list"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-activedescendant={open ? optionId(current) : undefined}
        value={value}
        onChange={(e) => { onChange(e.target.value); setActive(0); }}
        onKeyDown={onKeyDown}
      />
      <button type="submit" className="send" aria-label="Send" hidden={showStop} disabled={disabled || !hasText}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 19V5" />
          <path d="m5 12 7-7 7 7" />
        </svg>
      </button>
      {showStop && (
        <button type="button" className="stop" aria-label={phase === 'stopping' ? 'Stopping…' : 'Stop'}
          disabled={phase === 'stopping'} onClick={onStop}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
            <circle cx="12" cy="12" r="9" />
            <rect x="9.5" y="9.5" width="5" height="5" rx="1" stroke="none" fill="currentColor" />
          </svg>
        </button>
      )}
    </form>
  );
}
