import { useLayoutEffect, useRef } from 'react';

// Keyboard support for a popup menu: on open, focus the checked item (or the
// first, or the popup's first input when it has no items); Arrow keys, Home
// and End move between items; on close, focus goes back to whatever opened
// the popup, unless the user has already moved focus somewhere else.
export function useMenuKeys(open) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    const menu = ref.current;
    if (!open || !menu) return undefined;
    const opener = document.activeElement;
    const items = () => [...menu.querySelectorAll('[role^="menuitem"]:not(:disabled)')];
    (items().find((item) => item.getAttribute('aria-checked') === 'true') ?? items()[0] ?? menu.querySelector('input'))?.focus();
    const onKey = (event) => {
      const list = items();
      const at = list.indexOf(document.activeElement);
      const next = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: list.length - 1 }[event.key];
      if (next === undefined || list.length === 0) return;
      event.preventDefault();
      list[(next + list.length) % list.length].focus();
    };
    menu.addEventListener('keydown', onKey);
    return () => {
      menu.removeEventListener('keydown', onKey);
      const focus = document.activeElement;
      if (!focus || focus === document.body || menu.contains(focus)) opener?.focus?.();
    };
  }, [open]);
  return ref;
}
