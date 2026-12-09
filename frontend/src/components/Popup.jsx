import { useEffect, useRef } from 'react';
import { CLOSE } from './icons.jsx';

/* The app's popups (chats, workspace, settings): a window over a dimmed app.
 * Not a native <dialog>: the workspace's browser lives outside the popup (its
 * webview must never be re-parented) and is laid over the popup's body, which
 * the top layer would hide. Escape and a click on the backdrop close it, unless
 * a native dialog (add a skill, confirm) is open on top. Focus moves in on open,
 * Tab stays inside, and focus goes back to the opener on close. */
export default function Popup({ label, className = '', onClose, children }) {
  const ref = useRef(null);
  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    const box = ref.current;
    const opener = document.activeElement;
    const first = box.querySelector('[data-autofocus]') ?? box;
    first.focus();
    const onKey = (event) => {
      if (document.querySelector('dialog[open]')) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        close.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const items = [...box.querySelectorAll('button, input, textarea, select, a[href], [tabindex]:not([tabindex="-1"])')]
        .filter((node) => !node.disabled && node.offsetParent !== null);
      if (!items.length) return;
      const [head, tail] = [items[0], items.at(-1)];
      if (event.shiftKey && (document.activeElement === head || !box.contains(document.activeElement))) { event.preventDefault(); tail.focus(); }
      else if (!event.shiftKey && document.activeElement === tail) { event.preventDefault(); head.focus(); }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      if (opener?.isConnected && (!document.activeElement || document.activeElement === document.body || box.contains(document.activeElement))) opener.focus?.();
    };
  }, []);

  return (
    <div className="popup-layer" onMouseDown={(event) => { ref.current.pressedOutside = event.target === event.currentTarget; }}
      onClick={(event) => { if (event.target === event.currentTarget && ref.current.pressedOutside) close.current(); }}>
      <div ref={ref} className={`popup ${className}`} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1}>
        {children}
      </div>
    </div>
  );
}

export function PopupClose({ onClose }) {
  return <button type="button" className="popup-close" aria-label="Close" title="Close (Esc)" onClick={onClose}>{CLOSE}</button>;
}
