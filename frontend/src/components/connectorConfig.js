// Reading and writing a connector's settings (the entries of mcp.json).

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
    oauth: config.oauth && typeof config.oauth === 'object' && !Array.isArray(config.oauth) ? config.oauth : {},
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
    const { hostname } = new URL(text.trim());
    if (hostname === 'localhost' || /^[\d.]+$|^\[/.test(hostname)) return 'local'; // an address of numbers is no name
    const host = hostname.replace(/^(www|api|mcp)\./, '');
    return host.split('.')[0] ?? '';
  } catch { return ''; }
}

export function hostOf(url) {
  if (typeof url !== 'string' || !url) return 'a web address';
  try { return new URL(url).host; } catch { return url; }
}

export const whereOf = (server) => (server.transport === 'stdio' ? 'runs on this computer' : hostOf(readConfig(server).url));

// Most services take their key as "Authorization: Bearer <key>". The form asks
// for just the key; any other kind of Authorization header stays a header.
export function splitKey(headers) {
  const name = Object.keys(headers).find((item) => item.toLowerCase() === 'authorization');
  const match = name && /^Bearer\s+(.+)$/i.exec(headers[name].trim());
  if (!match) return { key: '', headers };
  const { [name]: _, ...rest } = headers;
  return { key: match[1], headers: rest };
}
export function joinKey(key, headers) {
  const bare = key.trim().replace(/^(Authorization:\s*)?Bearer\s+/i, '');
  return bare ? { ...headers, Authorization: `Bearer ${bare}` } : headers;
}
