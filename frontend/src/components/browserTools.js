/* How the browser_* tools (chrome-devtools-mcp's, see backend/browser.py) read in
 * the activity list, the live status line and the approval card. */

const host = (url = '') => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return url; } };
const clip = (text = '', size = 80) => (text.length > size ? `${text.slice(0, size - 1)}…` : text);

export const isBrowserTool = (name) => typeof name === 'string' && name.startsWith('browser_');

// The latest snapshot's line for an element, e.g. 'button "Buy now"' for uid=1_12.
export function browserElement(tools, uid) {
  if (!uid) return null;
  for (const tool of [...(tools ?? [])].reverse()) {
    const text = tool.result?.content;
    if (typeof text !== 'string') continue;
    const line = text.split('\n').find((row) => row.trimStart().startsWith(`uid=${uid} `));
    if (line) return line.trimStart().slice(`uid=${uid} `.length);
  }
  return null;
}

const element = (tools, uid) => browserElement(tools, uid) ?? (uid ? `element ${uid}` : 'the page');

// { verb, target, title } for a finished or running step.
export function describeBrowser(run, tools) {
  const args = run.arguments ?? {};
  const tool = run.name.slice('browser_'.length);
  const el = (uid) => clip(element(tools, uid), 60);
  switch (tool) {
    case 'navigate_page':
      if (args.type && args.type !== 'url') return { verb: { back: 'Went back', forward: 'Went forward', reload: 'Reloaded' }[args.type] ?? 'Navigated', target: '' };
      return { verb: 'Opened', target: host(args.url), title: args.url };
    case 'new_page': return { verb: 'Opened a tab with', target: host(args.url), title: args.url };
    case 'select_page': return { verb: 'Switched to', target: `tab ${args.pageId ?? ''}`.trim() };
    case 'close_page': return { verb: 'Closed', target: `tab ${args.pageId ?? ''}`.trim() };
    case 'list_pages': return { verb: 'Listed', target: 'the tabs' };
    case 'take_snapshot': return { verb: 'Read', target: 'the page' };
    case 'take_screenshot': return { verb: 'Looked at', target: args.uid ? el(args.uid) : 'the page' };
    case 'click': return { verb: args.dblClick ? 'Double-clicked' : 'Clicked', target: el(args.uid) };
    case 'hover': return { verb: 'Hovered over', target: el(args.uid) };
    case 'fill': return { verb: 'Filled in', target: el(args.uid) };
    case 'fill_form': return { verb: 'Filled in', target: `${args.elements?.length ?? 0} fields` };
    case 'type_text': return { verb: 'Typed', target: clip(`“${args.text ?? ''}”`, 60) };
    case 'press_key': return { verb: 'Pressed', target: args.key };
    case 'drag': return { verb: 'Dragged', target: `${el(args.from_uid)} to ${el(args.to_uid)}` };
    case 'upload_file': return { verb: 'Uploaded', target: args.filePath, title: args.filePath };
    case 'handle_dialog': return { verb: args.action === 'dismiss' ? 'Dismissed' : 'Accepted', target: 'a dialog' };
    case 'wait_for': return { verb: 'Waited for', target: clip(`“${[].concat(args.text ?? '').join('”, “')}”`, 60) };
    case 'evaluate_script': return { verb: 'Ran a script on', target: 'the page', title: args.function };
    default: return { verb: 'Used the browser:', target: tool.replaceAll('_', ' ') };
  }
}

// The line under a streaming answer while a browser tool runs.
export function liveBrowser(name, args = {}) {
  const tool = name.slice('browser_'.length);
  if (tool === 'navigate_page' || tool === 'new_page') return args.url ? `Opening ${host(args.url)}` : 'Browsing';
  return {
    take_snapshot: 'Reading the page', take_screenshot: 'Looking at the page', click: 'Clicking on the page',
    fill: 'Typing on the page', fill_form: 'Filling in a form', type_text: 'Typing on the page', press_key: 'Pressing a key',
    wait_for: 'Waiting for the page', evaluate_script: 'Running a script on the page', upload_file: 'Uploading a file',
  }[tool] ?? 'Using the browser';
}

// What the approval card shows the person before a browser tool runs.
export function browserApproval(name, args = {}, tools) {
  const tool = name.slice('browser_'.length);
  const el = (uid) => element(tools, uid);
  switch (tool) {
    case 'click': return `${args.dblClick ? 'Double-click' : 'Click'} ${el(args.uid)}`;
    case 'fill': return `Type “${args.value ?? ''}”\ninto ${el(args.uid)}`;
    case 'fill_form': return (args.elements ?? []).map((item) => `Type “${item.value ?? ''}” into ${el(item.uid)}`).join('\n');
    case 'type_text': return `Type “${args.text ?? ''}”${args.submitKey ? ` and press ${args.submitKey}` : ''}`;
    case 'press_key': return `Press ${args.key}`;
    case 'drag': return `Drag ${el(args.from_uid)}\nonto ${el(args.to_uid)}`;
    case 'upload_file': return `Upload ${args.filePath}\ninto ${el(args.uid)}`;
    case 'handle_dialog': return `${args.action === 'dismiss' ? 'Dismiss' : 'Accept'} the page’s dialog${args.promptText ? `, answering “${args.promptText}”` : ''}`;
    case 'evaluate_script': return `Run this on the page:\n${args.function ?? ''}`;
    default: return null;
  }
}

export const browserHeading = (name) => ({
  browser_click: 'Simpld wants to click on the page in the browser',
  browser_fill: 'Simpld wants to type into the page in the browser',
  browser_fill_form: 'Simpld wants to fill in a form in the browser',
  browser_type_text: 'Simpld wants to type into the page in the browser',
  browser_press_key: 'Simpld wants to press a key in the browser',
  browser_upload_file: 'Simpld wants to upload a file in the browser',
  browser_evaluate_script: 'Simpld wants to run a script on the page in the browser',
  browser_handle_dialog: 'Simpld wants to answer a dialog in the browser',
}[name] ?? (isBrowserTool(name) ? `Simpld wants to use the browser (${name.slice(8).replaceAll('_', ' ')})` : null));
