import { useRef, useState } from 'react';
import Popup from './Popup.jsx';
import { BIN, FOLDER, SEARCH } from './icons.jsx';

/* Every chat, grouped by folder, with a search box. Arrow keys move through
 * the results and Enter opens one. */
export default function ChatsPopup({ chats, projects, current, onOpen, onDelete, onBrowse, onClose }) {
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(null);
  const input = useRef(null);

  const q = query.trim().toLowerCase();
  const groups = new Map();
  for (const chat of chats) {
    if (q && !chat.title.toLowerCase().includes(q)) continue;
    if (!groups.has(chat.project)) groups.set(chat.project, []);
    groups.get(chat.project).push(chat);
  }
  const order = [...new Set([...projects.map((p) => p.path), ...groups.keys()])].filter((path) => groups.has(path));
  const flat = order.flatMap((path) => groups.get(path));
  const at = Math.min(active ?? Math.max(0, flat.findIndex((chat) => chat.id === current)), Math.max(flat.length - 1, 0));

  function onKey(event) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!flat.length) return;
      const next = (at + (event.key === 'ArrowDown' ? 1 : -1) + flat.length) % flat.length;
      setActive(next);
      document.getElementById(`chat-result-${flat[next].id}`)?.scrollIntoView({ block: 'nearest' });
    } else if (event.key === 'Enter' && flat[at]) {
      event.preventDefault();
      onOpen(flat[at].id);
    }
  }

  return (
    <Popup label="Chats" className="chats-popup" onClose={onClose}>
      <div className="chats-search">
        {SEARCH}
        <input ref={input} data-autofocus type="text" placeholder="Search chats" aria-label="Search chats" value={query}
          onChange={(event) => { setQuery(event.target.value); setActive(0); }} onKeyDown={onKey}
          role="combobox" aria-expanded="true" aria-controls="chat-results"
          aria-activedescendant={flat[at] ? `chat-result-${flat[at].id}` : undefined} />
      </div>
      <div className="chats-actions">
        <button type="button" className="chats-action" onClick={onBrowse}>{FOLDER}<span>Open a folder</span></button>
      </div>
      <div className="chats-results" id="chat-results" role="listbox" aria-label="Chats">
        {order.map((path) => (
          <div key={path} role="group" aria-label={projects.find((p) => p.path === path)?.name ?? path}>
            <div className="chats-group" title={path}>{projects.find((p) => p.path === path)?.name ?? path}</div>
            {groups.get(path).map((chat) => {
              const index = flat.indexOf(chat);
              return (
                <div key={chat.id} id={`chat-result-${chat.id}`} role="option" aria-selected={index === at}
                  className={`chats-row${index === at ? ' is-active' : ''}${chat.id === current ? ' is-current' : ''}`}
                  onMouseMove={() => setActive(index)}>
                  <button type="button" className="chats-open" tabIndex={-1} onClick={() => onOpen(chat.id)} title={chat.title}>
                    <span>{chat.title}</span>
                    {chat.id === current && <span className="chats-here">Open</span>}
                  </button>
                  <button type="button" className="chats-delete" aria-label={`Delete chat: ${chat.title}`} title="Delete"
                    onClick={async () => { await onDelete(chat.id, chat.title); input.current?.focus(); }}>{BIN}</button>
                </div>
              );
            })}
          </div>
        ))}
        {!flat.length && <p className="chats-empty">{q ? `No chats match “${query.trim()}”` : 'No chats yet. Start one and it shows up here.'}</p>}
      </div>
    </Popup>
  );
}
