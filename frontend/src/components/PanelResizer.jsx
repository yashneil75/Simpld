import { useRef } from 'react';

/* The drag handle on a side panel's left edge. Dragging (or the arrow keys
 * while it has focus) sets the panel's width; a double-click puts it back. The
 * chat always keeps room of its own. */

const MIN_WIDTH = 240;
const CHAT_ROOM = 420;   // the chat beside the panel keeps at least this much

// room: the width the panel shares with the chat (its parent's).
function clampWidth(width, room) {
  const most = Math.max(MIN_WIDTH, room - CHAT_ROOM);
  return Math.round(Math.min(Math.max(width, MIN_WIDTH), most));
}

export default function PanelResizer({ label, onResize, onReset }) {
  const ref = useRef(null);
  const current = () => ref.current.parentElement.getBoundingClientRect().width;
  const room = () => ref.current.parentElement.parentElement.getBoundingClientRect().width;

  function start(event) {
    if (event.button !== 0) return;
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = current();
    const shared = room();
    // Pages (the browser's webview above all) would swallow the pointer mid-drag.
    document.body.classList.add('is-resizing');
    const move = (moved) => onResize(clampWidth(startWidth + startX - moved.clientX, shared));
    const end = () => {
      document.body.classList.remove('is-resizing');
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', end);
      window.removeEventListener('pointercancel', end);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', end);
    window.addEventListener('pointercancel', end);
  }

  function key(event) {
    const step = event.shiftKey ? 64 : 16;
    if (event.key === 'ArrowLeft') onResize(clampWidth(current() + step, room()));
    else if (event.key === 'ArrowRight') onResize(clampWidth(current() - step, room()));
    else if (event.key === 'Home' || event.key === 'Enter') onReset();
    else return;
    event.preventDefault();
  }

  return (
    <div
      ref={ref}
      className="panel-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      title="Drag to resize. Double-click to reset."
      tabIndex={0}
      onPointerDown={start}
      onDoubleClick={onReset}
      onKeyDown={key}
    />
  );
}
