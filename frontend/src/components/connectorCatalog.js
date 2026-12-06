// Popular connectors offered in the "Add a connector" dialog and on the empty
// Connectors page. Each one asks only for what it needs (`fields`) and turns
// the answers into the config the backend stores (`config`).
// Every package and address here was checked before it was listed
// (`npm view <package> version`; the GitHub address answers 401 without a key).
// Only add entries you have checked the same way.
export const popularConnectors = [
  {
    id: 'files',
    name: 'files',
    title: 'Files in a folder',
    blurb: 'Read, search and tidy the files in one folder you choose.',
    icon: 'folder',
    needsNode: true,
    fields: [{ key: 'folder', kind: 'folder', label: 'Which folder?', hint: 'The AI can only see inside this folder and the folders in it.' }],
    config: ({ folder }) => ({ command: 'npx', args: ['-y', '@modelcontextprotocol/server-filesystem', folder.trim()] }),
  },
  {
    id: 'memory',
    name: 'memory',
    title: 'Memory that lasts between chats',
    blurb: 'Lets the AI remember things you tell it, from one chat to the next.',
    icon: 'memory',
    needsNode: true,
    fields: [],
    config: () => ({ command: 'npx', args: ['-y', '@modelcontextprotocol/server-memory'] }),
  },
  {
    id: 'browser',
    name: 'browser',
    title: 'A web browser it can drive',
    blurb: 'Opens web pages, clicks, and fills in forms in a browser window.',
    icon: 'globe',
    needsNode: true,
    fields: [],
    config: () => ({ command: 'npx', args: ['-y', '@playwright/mcp@latest'] }),
  },
  {
    id: 'context7',
    name: 'context7',
    title: 'Up-to-date docs for code libraries',
    blurb: 'Looks up current documentation when the AI writes code.',
    icon: 'docs',
    needsNode: true,
    fields: [],
    config: () => ({ command: 'npx', args: ['-y', '@upstash/context7-mcp'] }),
  },
  {
    id: 'github',
    name: 'github',
    title: 'GitHub',
    blurb: 'Work with your repositories, issues and pull requests.',
    icon: 'branch',
    needsNode: false,
    fields: [{
      key: 'token',
      kind: 'secret',
      label: 'Personal access token',
      hint: 'Make one on GitHub, then paste it here. It stays on this computer.',
      link: { href: 'https://github.com/settings/personal-access-tokens', text: 'Make a token on GitHub' },
    }],
    config: ({ token }) => ({ type: 'http', url: 'https://api.githubcopilot.com/mcp/', headers: { Authorization: `Bearer ${token.trim()}` } }),
  },
];

// Split "npx -y 'my pkg' --flag" the way a shell would, so people can paste a
// command as they found it. A backslash only escapes a quote or a space, which
// keeps Windows paths like C:\tools\run.exe intact.
export function splitArgs(text) {
  const args = [];
  let current = '';
  let started = false;
  let quote = null;
  for (let i = 0; i < text.length; i += 1) {
    const char = text[i];
    if (quote) {
      if (char === quote) quote = null;
      else if (char === '\\' && quote === '"' && text[i + 1] === '"') { current += '"'; i += 1; }
      else current += char;
    } else if (char === '"' || char === "'") {
      quote = char;
      started = true;
    } else if (char === '\\' && /["' ]/.test(text[i + 1] ?? '')) {
      current += text[i + 1];
      started = true;
      i += 1;
    } else if (/\s/.test(char)) {
      if (started || current) { args.push(current); current = ''; started = false; }
    } else {
      current += char;
      started = true;
    }
  }
  if (quote) return { args, error: 'A quote in the command is never closed.' };
  if (started || current) args.push(current);
  return { args };
}

// A connector's config comes back exactly as stored, and a hand-edited file can
// hold anything. Read it through this so a wrong shape never breaks a screen:
// strings stay strings, lists become lists of strings, maps become string maps.
const text = (value) => (typeof value === 'string' ? value : value == null ? '' : typeof value === 'object' ? '' : String(value));
const stringMap = (value) => (value && typeof value === 'object' && !Array.isArray(value)
  ? Object.fromEntries(Object.entries(value).map(([key, item]) => [key, typeof item === 'object' && item !== null ? JSON.stringify(item) : text(item)]))
  : {});
export function readConfig(server) {
  const config = server?.config && typeof server.config === 'object' && !Array.isArray(server.config) ? server.config : {};
  const args = Array.isArray(config.args) ? config.args.map(text) : typeof config.args === 'string' ? splitArgs(config.args).args : [];
  return {
    command: text(config.command),
    args,
    env: stringMap(config.env),
    cwd: text(config.cwd),
    url: text(config.url),
    headers: stringMap(config.headers),
    timeout: typeof config.timeout === 'number' && config.timeout > 0 ? config.timeout : undefined,
  };
}

export const joinArgs = (args = []) => (Array.isArray(args) ? args : []).map(text).map((arg) => (arg === '' || /[\s"']/.test(arg) ? `"${arg.replaceAll('"', '\\"')}"` : arg)).join(' ');

// A connector name the backend accepts ([A-Za-z0-9_-]{1,32}) that isn't taken yet.
export function freeName(base, taken) {
  const clean = (base || 'connector').toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 28) || 'connector';
  if (!taken.includes(clean)) return clean;
  for (let n = 2; ; n += 1) if (!taken.includes(`${clean}-${n}`)) return `${clean}-${n}`;
}

// A name to suggest for a command: "npx -y @scope/notes-server@1" -> "notes-server".
// For a runner like npx the package says what it is; otherwise the program does.
const RUNNERS = /^(npx|bunx|pnpx|uvx|pipx|uv|node|python3?|py|deno|docker|pnpm|yarn|npm)$/i;
const RUNNER_WORDS = new Set(['run', 'dlx', 'x', 'exec', 'tool']);
export function nameForCommand(text) {
  const { args } = splitArgs(text);
  const base = (word) => (word.split(/[\\/]/).filter(Boolean).pop() ?? '').replace(/\.(exe|cmd|bat|js|mjs|py)$/i, '');
  const program = base(args[0] ?? '');
  const word = RUNNERS.test(program)
    ? args.slice(1).find((arg) => arg && !arg.startsWith('-') && !RUNNER_WORDS.has(arg)) ?? program
    : args[0] ?? '';
  // "@scope/server-notes@1.2" -> "notes"
  const name = word.startsWith('@') ? word.split('/').slice(1).join('/') : word;
  return base(name.replace(/@[^@/]*$/, '')).replace(/^(mcp-server-|server-)|(-mcp-server|-server)$/g, '');
}

export function nameForUrl(text) {
  try {
    const host = new URL(text.trim()).hostname.replace(/^(www|api|mcp)\./, '');
    return host.split('.')[0] ?? '';
  } catch { return ''; }
}

export function hostOf(url) {
  if (typeof url !== 'string' || !url) return 'a web address';
  try { return new URL(url).host; } catch { return url; }
}
