import { BRANCH, CHEVRON, DOCS, FOLDER, GLOBE, MEMORY, PLUG } from './icons.jsx';
import { hostOf, popularConnectors, readConfig } from './connectorCatalog.js';

const ICONS = { folder: FOLDER, memory: MEMORY, globe: GLOBE, docs: DOCS, branch: BRANCH };

// A connector's state, in words, and the tone of its line.
export const STATUS = {
  connected: { tone: 'ok', label: 'Connected' },
  connecting: { tone: 'busy', label: 'Connecting…' },
  failed: { tone: 'bad', label: 'Couldn’t connect' },
  needs_auth: { tone: 'warn', label: 'Needs a key' },
  disabled: { tone: 'off', label: 'Off' },
};
export const statusOf = (server) => STATUS[server.state] ?? { tone: 'off', label: server.state };

export const whereOf = (server) => (server.transport === 'stdio' ? 'runs on this computer' : hostOf(readConfig(server).url));

// The popular connectors, as rows in the add dialog.
export function Gallery({ onPick, taken = [] }) {
  return (
    <ul className="rows">
      {popularConnectors.map((item) => {
        const facts = [taken.includes(item.name) && 'Added', item.needsNode && 'Needs Node.js'].filter(Boolean).join(' · ');
        return (
          <li key={item.id}>
            <button type="button" className="row" onClick={() => onPick(item)}>
              {ICONS[item.icon] ?? PLUG}
              <span className="row-text">
                <span className="row-title">{item.title}</span>
                <span className="row-desc">{item.blurb}</span>
              </span>
              {facts && <span className="hint">{facts}</span>}
              {CHEVRON}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
