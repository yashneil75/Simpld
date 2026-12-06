import { BRANCH, DOCS, FOLDER, GLOBE, MEMORY, PLUG, TERMINAL } from './icons.jsx';
import { hostOf, popularConnectors, readConfig } from './connectorCatalog.js';

const ICONS = { folder: FOLDER, memory: MEMORY, globe: GLOBE, docs: DOCS, branch: BRANCH, terminal: TERMINAL, plug: PLUG };

// What the status dot means, in words (also read out to screen readers).
export const STATUS = {
  connected: { tone: 'ok', label: 'Connected' },
  connecting: { tone: 'busy', label: 'Connecting…' },
  failed: { tone: 'bad', label: 'Couldn’t connect' },
  needs_auth: { tone: 'warn', label: 'Needs a key' },
  disabled: { tone: 'off', label: 'Off' },
};
export const statusOf = (server) => STATUS[server.state] ?? { tone: 'off', label: server.state };

// The popular connector this one was made from, if any, to borrow its icon.
export function popularFor(server) {
  const config = readConfig(server);
  return popularConnectors.find((item) => {
    const made = item.config(Object.fromEntries(item.fields.map((field) => [field.key, ''])));
    if (made.url) return config.url === made.url;
    const pkg = made.args?.find((arg) => arg.startsWith('@'));
    return !!pkg && config.args.includes(pkg);
  });
}

export const whereOf = (server) => (server.transport === 'stdio' ? 'runs on this computer' : hostOf(readConfig(server).url));

export function ConnectorTile({ icon, server, size }) {
  const name = icon ?? (server ? popularFor(server)?.icon ?? (server.transport === 'stdio' ? 'terminal' : 'globe') : 'plug');
  const status = server ? statusOf(server) : null;
  return (
    <span className={`conn-tile${size ? ` is-${size}` : ''}`} aria-hidden="true">
      {ICONS[name] ?? PLUG}
      {status && <span className={`status-dot is-${status.tone}`} />}
    </span>
  );
}

export function StatusDot({ server }) {
  const status = statusOf(server);
  return <span className={`status-dot is-inline is-${status.tone}`} title={status.label} aria-hidden="true" />;
}

// The popular connectors as cards: on the empty page and in the add dialog.
export function Gallery({ onPick, taken = [] }) {
  return (
    <ul className="gallery">
      {popularConnectors.map((item) => {
        const added = taken.includes(item.name);
        return (
          <li key={item.id}>
            <button type="button" className="gallery-card" onClick={() => onPick(item)}>
              <ConnectorTile icon={item.icon} />
              <span className="gallery-text">
                <span className="gallery-title">{item.title}</span>
                <span className="gallery-blurb">{item.blurb}</span>
                {(item.needsNode || added) && (
                  <span className="gallery-tags">
                    {added && <span className="lib-tag is-ok">Added</span>}
                    {item.needsNode && <span className="lib-tag">Needs Node.js</span>}
                  </span>
                )}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
