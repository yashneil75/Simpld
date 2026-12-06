import { useEffect, useRef, useState } from 'react';
import { BIN, PEN, GEAR, FOLDER, PLUG, SEARCH, SIDEBAR, SKILL } from './icons.jsx';
import logo from '../assets/mark.svg';

// The closed sidebar: a slim rail to open it again, with the sidebar's own items as icons.
export function SidebarRail({ onOpen, onNew, onOpenPage, onOpenSettings, active }) {
  return (
    <aside className="sidebar-rail" aria-label="Sidebar (closed)">
      <button type="button" className="rail-button" aria-label="Open the sidebar" title="Open the sidebar (Ctrl+B)" onClick={onOpen}>{SIDEBAR}</button>
      <button type="button" className="rail-button" aria-label="New chat" title="New chat" onClick={onNew}>{PEN}</button>
      {[['skills', SKILL, 'Skills'], ['connectors', PLUG, 'Connectors']].map(([name, icon, label]) => (
        <button key={name} type="button" className={`rail-button${active === name ? ' is-active' : ''}`} aria-label={label} title={label}
          aria-current={active === name ? 'page' : undefined} onClick={() => onOpenPage(name)}>{icon}</button>
      ))}
      <button type="button" className="rail-button" aria-label="Settings" title="Settings" onClick={onOpenSettings}>{GEAR}</button>
    </aside>
  );
}

/* Sidebar layout: brand, New chat, Skills, Connectors, Settings, a "Your chats" header with an
 * inline search, an Open a folder row, chat groups, and a status footer
 * (update progress / availability). */
export default function Sidebar({
  chats,
  current,
  projectList,
  onNew,
  onOpen,
  onDelete,
  onOpenSettings,
  onOpenPage,
  active,
  onBrowse,
  update,
  onClose,
}) {
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState('');
  const inputRef = useRef(null);

  useEffect(() => {
    if (searchOpen) inputRef.current?.focus();
  }, [searchOpen]);

  const q = query.trim().toLowerCase();
  const groups = new Map();
  for (const chat of chats) {
    if (q && !chat.title.toLowerCase().includes(q)) continue;
    if (!groups.has(chat.project)) groups.set(chat.project, []);
    groups.get(chat.project).push(chat);
  }
  const order = [...new Set([...projectList.map((p) => p.path), ...groups.keys()])]
    .filter((path) => groups.has(path));

  const toggleSearch = () => {
    setSearchOpen((v) => !v);
    setQuery('');
  };

  return (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <img src={logo} alt="Simpld" className="sidebar-logo" />
        <span className="sidebar-title">Simpld</span>
        <button type="button" className="side-icon sidebar-close" aria-label="Close the sidebar" title="Close the sidebar (Ctrl+B)" onClick={onClose}>
          {SIDEBAR}
        </button>
      </div>

      <div className="side-items">
        <button type="button" className="side-item" onClick={onNew}>
          {PEN}
          <span>New chat</span>
        </button>
        {[['skills', SKILL, 'Skills'], ['connectors', PLUG, 'Connectors']].map(([name, icon, label]) => (
          <button key={name} type="button" className={`side-item${active === name ? ' is-active' : ''}`} aria-current={active === name ? 'page' : undefined} onClick={() => onOpenPage(name)}>
            {icon}
            <span>{label}</span>
          </button>
        ))}
        <button type="button" className="side-item" onClick={onOpenSettings}>
          {GEAR}
          <span>Settings</span>
        </button>
      </div>

      <div className="side-head">
        <span>Your chats</span>
        <button
          type="button"
          className="side-icon"
          aria-label="Search your chats"
          aria-pressed={String(searchOpen)}
          title="Search your chats"
          onClick={toggleSearch}
        >
          {SEARCH}
        </button>
      </div>
      {searchOpen && (
        <input
          ref={inputRef}
          type="text"
          className="sidebar-search"
          placeholder="Search your chats…"
          aria-label="Search your chats"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      )}

      <button type="button" className="side-item" onClick={onBrowse}>
        {FOLDER}
        <span>Open a folder</span>
      </button>

      <nav className="chats" aria-label="Chats">
        {order.map((path) => {
          const name = projectList.find((p) => p.path === path)?.name ?? path;
          return (
            <div key={path}>
              <div className="group-name" title={path}>
                {FOLDER}
                <span className="group-title">{name}</span>
              </div>
              {groups.get(path).map(({ id, title }) => (
                <div key={id} className="chat" aria-current={String(id === current)}>
                  <button
                    type="button"
                    className="chat-open"
                    title={title}
                    onClick={() => onOpen(id)}
                  >
                    {title}
                  </button>
                  <button
                    type="button"
                    className="chat-delete"
                    aria-label={`Delete chat: ${title}`}
                    onClick={() => onDelete(id, title)}
                  >
                    {BIN}
                  </button>
                </div>
              ))}
            </div>
          );
        })}
        {q && order.length === 0 && <div className="side-empty">No chats found</div>}
      </nav>

      {['available', 'downloading', 'ready'].includes(update.phase) && (
        <div className="sidebar-foot">
          {update.phase === 'downloading' ? (
            <div className="foot-status" aria-live="polite">
              <span className="spinner" />
              <span>{update.progress}%</span>
            </div>
          ) : (
            <button type="button" className="foot-status as-button" onClick={onOpenSettings}>
              {update.phase === 'ready' ? 'New version ready. Click to install' : 'A new version is available'}
            </button>
          )}
        </div>
      )}
    </aside>
  );
}
