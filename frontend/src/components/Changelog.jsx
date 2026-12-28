import changelog from '../../../CHANGELOG.md?raw';
import { isNewer } from '../native.js';
import Popup, { PopupClose } from './Popup.jsx';
import { Markdown } from './ToolActivity.jsx';

/* CHANGELOG.md, built into the app: all of it in Settings, and the entries the
 * person hasn't seen in a popup after an update. Each "## 1.2.3 — date" heading
 * starts an entry, newest first. */
const SEEN = 'simpld.seenChangelog';
const entries = changelog.replace(/\r/g, '').split(/^(?=## )/m).slice(1)
  .map((text) => ({ version: /^## (\d+\.\d+\.\d+)/.exec(text)?.[1], text }));

/* Goes by the changelog's newest version, not the app's, so a build without new
 * notes opens nothing. With nothing seen yet, only the newest entry. */
export function unseenEntries() {
  let seen;
  try { seen = localStorage.getItem(SEEN); } catch { return []; }
  if (!seen) return entries.slice(0, 1);
  return entries.filter((entry) => isNewer(entry.version, seen));
}

export function ChangelogNotes({ list = entries }) {
  return <div className="changelog md"><Markdown>{list.map((entry) => entry.text).join('\n')}</Markdown></div>;
}

// The newest notes, for showing the usage notice when nothing is unseen.
export const latestEntry = () => entries.slice(0, 1);

export default function WhatsNewPopup({ list, usageNotice, onClose }) {
  function close() {
    try { localStorage.setItem(SEEN, entries[0].version); } catch { /* Storage may be unavailable. */ }
    onClose();
  }
  return (
    <Popup label="What’s new" className="whatsnew-popup" onClose={close}>
      <header className="whatsnew-head"><h2>What’s new</h2><PopupClose onClose={close} /></header>
      <div className="whatsnew-body"><ChangelogNotes list={list} /></div>
      {usageNotice && (
        <p className="whatsnew-notice"><strong>Simpld now counts how many people use it.</strong> At most once a day it adds to public counters on GitHub: that a copy is in use, whether it’s on Windows, Mac or Linux, and how many tokens it processed. No ID, chats, files or name. You can turn this off in Settings → General → Privacy.</p>
      )}
      <footer className="whatsnew-foot"><button type="button" className="btn btn-primary" data-autofocus onClick={close}>Got it</button></footer>
    </Popup>
  );
}
