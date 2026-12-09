import { useState } from 'react';
import { BROWSER, EDIT, FILE, GLOBE, IDEA, MEMORY, PLUG, SEARCH, SKILL, TERMINAL } from './icons.jsx';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

/* The "work" block above an answer: a summary pill ("Edited app.py, ran
 * 2 commands +4 −1") that opens into the list of steps. Each step reads
 * verb + target, and opens on its own to show its detail: a command and its
 * output, an edit as removed/added lines, search results, or the thinking. */

const ICONS = {
  search_web: SEARCH, web_fetch: GLOBE, read_file: FILE, write_file: EDIT, edit_file: EDIT,
  shell: TERMINAL, background_output: TERMINAL, stop_background: TERMINAL,
  browser_navigate: BROWSER, browser_snapshot: BROWSER, browser_click: BROWSER, browser_type: BROWSER,
  browser_scroll: BROWSER, browser_screenshot: BROWSER,
  add_memory: MEMORY, update_memory: MEMORY, delete_memory: MEMORY,
};
const isMemory = (run) => run.name?.endsWith('_memory');
const isBrowser = (run) => run.name?.startsWith('browser_');

// What a skill or connector call is, from the backend's `display` when it sent
// one. Older saved messages and "composing" events may not have it, so fall
// back to the mcp__server__tool shape of the name.
function extension(name, display, args) {
  if (display?.kind === 'skill') return { kind: 'skill', skill: display.skill ?? args?.name ?? 'a' };
  if (display?.kind === 'mcp') return { kind: 'mcp', server: display.server, tool: display.tool, title: display.title };
  if (name === 'skill') return { kind: 'skill', skill: args?.name ?? 'a' };
  const match = /^mcp__(.+?)__(.+)$/.exec(name ?? '');
  return match ? { kind: 'mcp', server: match[1], tool: match[2], title: null } : null;
}
const extensionOf = (run) => extension(run.name, run.display, run.arguments);
const toolLabel = (info) => info.title || info.tool;

const pretty = (value) => JSON.stringify(value ?? {}, null, 2);

// A connector's arguments as the model wrote them: every value is text, so a list
// or object arrives as JSON inside a string. Show those as the JSON they are.
export function prettyArguments(args) {
  const shown = {};
  for (const [key, value] of Object.entries(args ?? {})) {
    let parsed = value;
    if (typeof value === 'string' && /^\s*[[{]/.test(value)) {
      try { parsed = JSON.parse(value); } catch { /* not JSON after all: show the text */ }
    }
    shown[key] = parsed;
  }
  return pretty(shown);
}
// A connector's reply: its text if it sent text, else the whole thing as JSON.
function resultText(result) {
  const { content } = result ?? {};
  if (typeof content === 'string') return content;
  if (Array.isArray(content) && content.length && content.every((item) => typeof item?.text === 'string')) return content.map((item) => item.text).join('\n');
  return pretty(result);
}
const cut = (text, size = 6000) => (text.length > size ? `${text.slice(0, size)}\n[There was more, but it was cut short]` : text);

function summaryIcon(steps) {
  const has = (...names) => steps.some((run) => names.includes(run.name));
  if (has('write_file', 'edit_file')) return EDIT;
  if (has('shell', 'background_output', 'stop_background')) return TERMINAL;
  if (has('read_file')) return FILE;
  if (has('search_web')) return SEARCH;
  if (has('web_fetch')) return GLOBE;
  if (steps.some(isBrowser)) return BROWSER;
  if (steps.some(isMemory)) return MEMORY;
  if (steps.some((run) => extensionOf(run)?.kind === 'mcp')) return PLUG;
  if (steps.some((run) => extensionOf(run)?.kind === 'skill')) return SKILL;
  return IDEA;
}

const lines = (text) => (text ? text.replace(/\n$/, '').split('\n').length : 0);
const base = (path = '') => path.split(/[\\/]/).filter(Boolean).at(-1) || path;
const host = (url = '') => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return url; } };
const plural = (count, one, many = `${one}s`) => `${count === 1 ? 'a' : count} ${count === 1 ? one : many}`;
const clip = (text = '', size = 80) => (text.length > size ? `${text.slice(0, size - 1)}…` : text);

// What a finished (or running) step says, and its +/− line counts.
function describe(run) {
  const args = run.arguments ?? {};
  const info = extensionOf(run);
  if (info?.kind === 'skill') return { verb: 'Used the', target: `${info.skill} skill` };
  if (info?.kind === 'mcp') return { verb: 'Used', target: toolLabel(info), title: info.tool, extra: ` from ${info.server}` };
  switch (run.name) {
    case 'read_file': {
      const range = args.offset || args.limit ? ` (from line ${args.offset || 1})` : '';
      return { verb: 'Read', target: base(args.path), title: args.path, extra: range };
    }
    case 'write_file': return { verb: 'Created', target: base(args.path), title: args.path, add: lines(args.content), del: 0 };
    case 'edit_file': return { verb: 'Edited', target: base(args.path), title: args.path, add: lines(args.new_text), del: lines(args.old_text) };
    case 'shell': return { verb: args.background?.toLowerCase() === 'true' ? 'Started' : 'Ran', target: clip(args.command), title: args.command, code: true };
    case 'search_web': return { verb: 'Searched', target: args.query };
    case 'web_fetch': return { verb: 'Read', target: host(args.url), title: args.url };
    case 'background_output': return { verb: 'Checked on', target: args.id ? `program #${args.id}` : 'running programs' };
    case 'stop_background': return { verb: 'Stopped', target: `program #${args.id}` };
    case 'add_memory': return { verb: 'Remembered', target: clip(args.text, 120), title: args.text };
    case 'update_memory': return { verb: 'Updated a memory:', target: clip(args.text, 120), title: args.text };
    case 'delete_memory': return { verb: 'Forgot', target: run.result?.text ? clip(run.result.text, 120) : `memory ${args.id}` };
    case 'browser_navigate': return ['back', 'forward'].includes(args.url) ? { verb: 'Went', target: args.url } : { verb: 'Opened', target: host(args.url), title: args.url };
    case 'browser_snapshot': return { verb: 'Read', target: host(run.result?.url) || 'the page' };
    case 'browser_click': return { verb: 'Clicked', target: browserTarget(run) };
    case 'browser_type': return { verb: 'Typed into', target: browserTarget(run) };
    case 'browser_scroll': return { verb: 'Scrolled', target: args.direction || 'down' };
    case 'browser_screenshot': return { verb: 'Looked at', target: host(run.result?.url) || 'the page' };
    default: return { verb: 'Used', target: run.name };
  }
}

// A clicked or typed-into element, by its ref.
const browserTarget = (run) => (run.arguments?.ref ? `element ${run.arguments.ref}` : 'the page');

// What the model is doing right now, for the line under a streaming answer.
const LIVE = {
  read_file: (t) => `Reading ${t ? base(t) : 'a file'}`,
  write_file: (t) => `Writing ${t ? base(t) : 'a file'}`,
  edit_file: (t) => `Editing ${t ? base(t) : 'a file'}`,
  shell: (t) => (t ? `Running ${clip(t, 60)}` : 'Preparing a command'),
  search_web: (t) => (t ? `Searching the web for “${clip(t, 60)}”` : 'Searching the web'),
  web_fetch: (t) => (t ? `Fetching ${host(t)}` : 'Fetching a page'),
  background_output: () => 'Checking on a program',
  stop_background: () => 'Stopping a program',
  browser_navigate: (t) => (t && !['back', 'forward'].includes(t) ? `Opening ${host(t)}` : 'Browsing'),
  add_memory: () => 'Saving to memory',
  update_memory: () => 'Updating memory',
  delete_memory: () => 'Updating memory',
  browser_snapshot: () => 'Reading the page',
  browser_click: () => 'Clicking on the page',
  browser_type: () => 'Typing on the page',
  browser_scroll: () => 'Scrolling the page',
  browser_screenshot: () => 'Looking at the page',
};
const TARGET_ARG = { read_file: 'path', write_file: 'path', edit_file: 'path', shell: 'command', search_web: 'query', web_fetch: 'url', browser_navigate: 'url' };

function extensionStatus(info) {
  return info.kind === 'skill' ? `Loading the ${info.skill} skill` : `Using ${toolLabel(info)} from ${info.server}`;
}

export function liveStatus({ runs = [], composing, thinkingOpen, answer }) {
  if (runs.some((run) => run.status === 'awaiting_permission')) return 'Waiting for your OK';
  const running = runs.findLast((run) => run.status === 'running');
  if (running) {
    const info = extensionOf(running);
    if (info) return `${extensionStatus(info)}…`;
    return `${(LIVE[running.name] ?? (() => 'Working'))(running.arguments?.[TARGET_ARG[running.name]])}…`;
  }
  if (composing) {
    // For a skill the target is the skill's name.
    const info = composing.name ? extension(composing.name, composing.display, { name: composing.target }) : null;
    if (info) return `${extensionStatus(info)}…`;
    return composing.name ? `${(LIVE[composing.name] ?? (() => 'Getting a tool ready'))(composing.target)}…` : 'Getting a tool ready…';
  }
  if (thinkingOpen || !answer) return 'Thinking…';
  return 'Writing…';
}

// The one-line summary of every step, e.g. "Edited app.py, read 3 files, ran a command".
function summarize(steps, hasThinking) {
  const tools = steps.filter((run) => run.type !== 'message');
  const paths = (names) => [...new Set(tools.filter((run) => names.includes(run.name)).map((run) => run.arguments?.path))];
  const count = (...names) => tools.filter((run) => names.includes(run.name)).length;
  const changed = paths(['write_file', 'edit_file']);
  const created = paths(['write_file']);
  const read = paths(['read_file']).filter((path) => !changed.includes(path));
  const parts = [];
  if (changed.length === 1) parts.push(`${created.length === 1 && count('edit_file') === 0 ? 'Created' : 'Edited'} ${base(changed[0])}`);
  else if (changed.length) parts.push(`Edited ${changed.length} files`);
  if (read.length === 1) parts.push(`read ${base(read[0])}`);
  else if (read.length) parts.push(`read ${read.length} files`);
  if (count('shell')) parts.push(`ran ${plural(count('shell'), 'command')}`);
  if (count('search_web')) parts.push(count('search_web') === 1 ? 'searched the web' : `searched the web ${count('search_web')} times`);
  if (count('web_fetch')) parts.push(`read ${plural(count('web_fetch'), 'page')}`);
  const browsing = tools.filter(isBrowser).length;
  if (browsing) parts.push(browsing === 1 ? 'used the browser' : `used the browser ${browsing} times`);
  if (count('background_output', 'stop_background')) parts.push('checked on programs');
  if (tools.some(isMemory)) parts.push('updated memory');
  const infos = tools.map(extensionOf).filter(Boolean);
  const skillNames = [...new Set(infos.filter((info) => info.kind === 'skill').map((info) => info.skill))];
  if (skillNames.length === 1) parts.push(`used the ${skillNames[0]} skill`);
  else if (skillNames.length) parts.push(`used ${skillNames.length} skills`);
  const calls = infos.filter((info) => info.kind === 'mcp');
  const servers = [...new Set(calls.map((info) => info.server))];
  if (servers.length > 2) parts.push(`used ${calls.length} tools from ${servers.length} connectors`);
  else {
    servers.forEach((server) => {
      const own = calls.filter((info) => info.server === server);
      parts.push(own.length === 1 ? `used ${toolLabel(own[0])} from ${server}` : `used ${own.length} tools from ${server}`);
    });
  }
  if (!parts.length) return hasThinking || steps.length ? 'Thought it through' : '';
  const text = parts.join(', ');
  return text[0].toUpperCase() + text.slice(1);
}

const STATUS = { awaiting_permission: 'Waiting for your OK', denied: 'You said no', error: 'Didn’t work', cancelled: 'Stopped' };

const link = ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />;
// For text written by other people (a skill's SKILL.md): an image would be
// fetched as soon as it shows, which can tell its author you opened it, so it
// becomes a plain link named after its alt text instead.
const imageAsLink = ({ src, alt }) => {
  const label = `Image: ${alt || 'untitled'}`;
  return typeof src === 'string' && /^https?:/i.test(src)
    ? <a href={src} target="_blank" rel="noopener noreferrer" className="md-image-link">{label}</a>
    : <span className="md-image-link">{label}</span>;
};

export function Markdown({ children, noImages = false }) {
  return <ReactMarkdown remarkPlugins={[remarkGfm]} components={noImages ? { a: link, img: imageAsLink } : { a: link }}>{children}</ReactMarkdown>;
}

function Counts({ add, del }) {
  if (!add && !del) return null;
  return <span className="work-counts"><span className="diff-add">+{add}</span> <span className="diff-del">−{del}</span></span>;
}

function Chevron({ open }) {
  return <svg className={`work-chevron${open ? ' is-open' : ''}`} viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 4 4 4-4 4" /></svg>;
}

// The opened-up body of one step.
function Detail({ run }) {
  const args = run.arguments ?? {};
  const result = run.result ?? {};
  const info = extensionOf(run);
  if (info?.kind === 'skill') {
    return <div className="work-note">{result.directory ? <>Skill folder: <span className="work-path">{result.directory}</span></> : 'Loaded its instructions.'}</div>;
  }
  if (info?.kind === 'mcp') {
    return <>
      <div className="work-note">Tool <span className="work-path">{info.tool}</span> from {info.server}{info.title && info.title !== info.tool ? ` (the connector calls it “${info.title}”)` : ''}</div>
      <div className="work-note">What it was asked</div>
      <pre className="work-output">{prettyArguments(args)}</pre>
      {run.result && !run.result.error && <><div className="work-note">What it answered</div><pre className="work-output">{cut(resultText(result))}</pre></>}
    </>;
  }
  if (run.name === 'shell') {
    return <>
      <pre className="work-command"><span className="work-prompt">$ </span>{args.command}</pre>
      {result.output != null && <pre className="work-output">{result.output || '(no output)'}{result.truncated ? '\n[There was more, but it was cut short]' : ''}{result.timed_out ? `\n${result.note}` : result.exit_code ? `\nExited with code ${result.exit_code}` : ''}</pre>}
      {result.id != null && result.background && <div className="work-note">Running in the background as program #{result.id}.</div>}
    </>;
  }
  if (run.name === 'edit_file' || run.name === 'write_file') {
    const removed = run.name === 'edit_file' ? (args.old_text ?? '').replace(/\n$/, '').split('\n') : [];
    const added = (run.name === 'edit_file' ? args.new_text : args.content ?? '').replace(/\n$/, '').split('\n');
    const shown = added.slice(0, 400);
    return <pre className="diff work-diff">
      <span className="diff-hunk">{args.path}</span>
      {removed.map((line, index) => <span key={`d${index}`} className="diff-line-del">-{line}</span>)}
      {shown.map((line, index) => <span key={`a${index}`} className="diff-line-add">+{line}</span>)}
      {added.length > shown.length && <span className="diff-hunk">… {added.length - shown.length} more lines</span>}
    </pre>;
  }
  if (run.name === 'search_web' && result.results) {
    return <ul className="work-sources">{result.results.map((item, index) => (
      <li key={index}><a href={item.url} target="_blank" rel="noopener noreferrer" title={item.url}><span className="work-source-title">{item.title || item.url}</span><span className="work-source-host">{host(item.url)}</span></a></li>
    ))}</ul>;
  }
  if (run.name === 'web_fetch' && (result.url || args.url)) {
    return <a className="work-link" href={result.url || args.url} target="_blank" rel="noopener noreferrer">{result.url || args.url}</a>;
  }
  if (run.name === 'read_file' && result.content != null) {
    const preview = result.content.split('\n').slice(0, 40).join('\n');
    return <pre className="work-output">{preview}{result.next_offset ? `\n… continues at line ${result.next_offset} of ${result.total_lines}` : ''}</pre>;
  }
  if (run.name === 'background_output' || run.name === 'stop_background') {
    return <pre className="work-output">{result.output ?? JSON.stringify(result, null, 2)}</pre>;
  }
  return null;
}

function hasDetail(run) {
  const info = extensionOf(run);
  if (info?.kind === 'skill') return !!run.result?.directory;
  if (info?.kind === 'mcp') return true;
  if (['shell', 'edit_file', 'write_file', 'background_output', 'stop_background'].includes(run.name)) return true;
  if (run.name === 'search_web') return !!run.result?.results?.length;
  if (run.name === 'web_fetch') return true;
  if (run.name === 'read_file') return run.result?.content != null;
  return false;
}

function Step({ run }) {
  const [open, setOpen] = useState(false);
  const { verb, target, title, extra, add, del, code } = describe(run);
  const info = extensionOf(run);
  const expandable = hasDetail(run);
  const label = <>
    {ICONS[run.name] ?? (info?.kind === 'mcp' ? PLUG : info?.kind === 'skill' ? SKILL : IDEA)}
    <span className="work-text"><span className="work-verb">{verb}</span>{' '}
    <span className={`work-target${code ? ' is-code' : ''}`} title={title}>{target}</span>
    {extra && <span className="work-verb">{extra}</span>}</span>
    <Counts add={add} del={del} />
    {run.status === 'running' && <span className="spinner work-spinner" />}
    {STATUS[run.status] && <span className={`work-status is-${run.status}`}>{STATUS[run.status]}</span>}
    {expandable && <Chevron open={open} />}
  </>;
  return <li className="work-step">
    {expandable
      ? <button type="button" className="work-step-head" aria-expanded={open} onClick={() => setOpen((value) => !value)}>{label}</button>
      : <div className="work-step-head">{label}</div>}
    {run.result?.error && <div className="work-error">{run.result.error}</div>}
    {open && expandable && <div className="work-step-body"><Detail run={run} /></div>}
  </li>;
}

function Thinking({ content, live }) {
  const [open, setOpen] = useState(false);
  return <li className="work-step">
    <button type="button" className="work-step-head" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
      {IDEA}
      <span className="work-text"><span className="work-verb">{live ? 'Thinking' : 'Thought'}</span></span>
      {live && <span className="spinner work-spinner" />}
      <Chevron open={open} />
    </button>
    {open && <div className="work-step-body work-thinking"><Markdown>{content}</Markdown></div>}
  </li>;
}

export default function ToolActivity({ runs = [], thinking = '', streaming = false, thinkingOpen = false }) {
  const [open, setOpen] = useState(false);
  if (!runs.length && !thinking) return null;
  const tools = runs.filter((run) => run.type !== 'message');
  const add = tools.reduce((sum, run) => sum + (describe(run).add ?? 0), 0);
  const del = tools.reduce((sum, run) => sum + (describe(run).del ?? 0), 0);
  const title = summarize(runs, !!thinking) || 'Thinking';
  const clean = (text) => text.replace(/<\/?(?:think|thinking)>/g, '\n\n');
  return <div className={`work${open ? ' is-open' : ''}`}>
    <button type="button" className="work-summary" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
      {summaryIcon(tools)}
      <span>{title}</span>
      <Counts add={add} del={del} />
      {streaming && <span className="spinner" />}
      <Chevron open={open} />
    </button>
    {open && <ul className="work-steps">
      {runs.map((run) => run.type === 'message'
        ? <li key={run.id} className="work-step work-message"><Markdown>{clean(run.content)}</Markdown></li>
        : <Step key={run.id} run={run} />)}
      {thinking && <Thinking content={clean(thinking)} live={streaming && thinkingOpen} />}
    </ul>}
  </div>;
}
