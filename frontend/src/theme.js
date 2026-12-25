// The person's choice is "system", "light" or "dark". The page always carries the
// resolved one as data-theme on <html>, so the styles have a single dark block.
const KEY = 'simpld.theme';
const systemDark = window.matchMedia('(prefers-color-scheme: dark)');
let choice = 'system';

function show() {
  document.documentElement.dataset.theme = choice === 'system' ? (systemDark.matches ? 'dark' : 'light') : choice;
}
systemDark.addEventListener('change', show);

export function savedTheme() {
  try {
    const saved = localStorage.getItem(KEY);
    return saved === 'light' || saved === 'dark' ? saved : 'system';
  } catch { return 'system'; }
}

export function applyTheme(theme) {
  choice = theme;
  show();
  try { localStorage.setItem(KEY, theme); } catch { /* Storage may be unavailable. */ }
}
