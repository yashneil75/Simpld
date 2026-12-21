import { useEffect, useState } from 'react';
import { useMenuKeys } from '../hooks/useMenuKeys.js';
import { CHATS, COFFEE, DIFF, DOWNLOAD, FOLDER, GEAR, MENU, STATS, TERMINAL } from './icons.jsx';
import { native } from '../native.js';

const mod = native?.platform === 'darwin' ? '⌘' : 'Ctrl+';

/* The top-right menu: everything that isn't the chat itself. Each item opens a
 * popup; in the desktop app, a switch keeps the computer
 * from sleeping (src-tauri keep_awake). */
export default function AppMenu({ open, onToggle, onPick, update }) {
  const ref = useMenuKeys(open);
  const [awake, setAwake] = useState(null);
  const canStayAwake = !!native;
  useEffect(() => {
    if (open && canStayAwake) native.getKeepAwake().then(setAwake, () => setAwake(false));
  }, [open, canStayAwake]);
  async function toggleAwake() {
    const want = !awake;
    setAwake(want);
    try { setAwake(await native.setKeepAwake(want)); } catch { setAwake(!want); }
  }
  const updateReady = update.phase === 'preview';
  const item = (key, icon, label, hint) => (
    <button type="button" role="menuitem" className="app-menu-item" onClick={() => onPick(key)}>
      {icon}<span>{label}</span>{hint && <kbd>{hint}</kbd>}
    </button>
  );
  return (
    <div className="app-menu-wrap model">
      <button type="button" className={`app-menu-trigger${updateReady ? ' has-dot' : ''}`} aria-label="Menu" title="Menu"
        aria-haspopup="menu" aria-expanded={open} onClick={onToggle}>
        {MENU}
      </button>
      {open && (
        <div ref={ref} className="app-menu menu" role="menu" aria-label="Menu">
          {item('chats', CHATS, 'Chats', `${mod}K`)}
          <div className="app-menu-sep" role="separator" />
          {item('programs', TERMINAL, 'Running')}
          {item('files', FOLDER, 'Files')}
          {item('changes', DIFF, 'Changes')}
          {item('stats', STATS, 'Stats')}
          <div className="app-menu-sep" role="separator" />
          {canStayAwake && (
            <button type="button" role="menuitemcheckbox" aria-checked={!!awake} className="app-menu-item"
              title="Stop the computer from going to sleep while Simpld is open" onClick={toggleAwake}>
              {COFFEE}<span>Keep computer awake</span><span className={`mini-switch${awake ? ' is-on' : ''}`} aria-hidden="true" />
            </button>
          )}
          {item('settings', GEAR, 'Settings', `${mod},`)}
          {updateReady && item('updates', DOWNLOAD, `Version ${update.version} is out`)}
        </div>
      )}
    </div>
  );
}
