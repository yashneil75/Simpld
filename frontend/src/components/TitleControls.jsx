import { useEffect, useState } from 'react';
import { WindowControls } from 'tauri-controls';
import { native } from '../native.js';

// The window has no system title bar (src-tauri decorations off): tauri-controls
// draws each OS's own minimize, maximize and close buttons in our top bar. We
// always pass the platform: its own detection calls the OS plugin's old
// `os_type` command, which Tauri 2's plugin no longer has.
const PLATFORM = { win32: 'windows', darwin: 'macos', linux: 'gnome' };

// tauri-controls styles its dark buttons under a .dark ancestor.
function useDarkTheme() {
  const read = () => {
    const chosen = document.documentElement.dataset.theme;
    return chosen ? chosen === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
  };
  const [dark, setDark] = useState(read);
  useEffect(() => {
    const update = () => setDark(read());
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    media.addEventListener('change', update);
    const observer = new MutationObserver(update);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => {
      media.removeEventListener('change', update);
      observer.disconnect();
    };
  }, []);
  return dark;
}

/* side "start" renders macOS's traffic lights, side "end" everyone else's buttons,
 * so each OS gets them where it puts them. Nothing outside the desktop app. */
export default function TitleControls({ side }) {
  const dark = useDarkTheme();
  const platform = native ? PLATFORM[native.platform] : null;
  if (!platform || (side === 'start') !== (platform === 'macos')) return null;
  return (
    <div className={`window-controls is-${platform}${dark ? ' dark' : ''}`}>
      <WindowControls platform={platform} />
    </div>
  );
}
