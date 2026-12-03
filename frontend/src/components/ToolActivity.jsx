import { EDIT, FILE, GLOBE, IDEA, SEARCH, TERMINAL } from './icons.jsx';
import { useLayoutEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const TOOLS = {
  search_web: { icon: SEARCH, verb: 'Searched the internet for ' },
  web_fetch: { icon: GLOBE, verb: 'Read the page ' },
  read_file: { icon: FILE, verb: 'Looked at ' },
  write_file: { icon: EDIT, verb: 'Created ' },
  edit_file: { icon: EDIT, verb: 'Changed ' },
  shell: { icon: TERMINAL, verb: 'Ran the command ' },
  background_output: { icon: TERMINAL, verb: 'Checked on background program ' },
  stop_background: { icon: TERMINAL, verb: 'Stopped background program ' },
};

function verb(run) {
  if (run.name === 'shell' && run.arguments?.background?.toLowerCase() === 'true') return 'Started in the background: ';
  return TOOLS[run.name]?.verb;
}

function target(run) {
  const args = run.arguments ?? {};
  if (run.name === 'background_output' && !args.id) return 'all background programs';
  return args.query || args.url || args.path || args.command || (args.id ? `#${args.id}` : run.name);
}

const STATUS = {
  awaiting_permission: 'Waiting for your OK', denied: 'You said no', running: 'Working…', error: 'Didn’t work', cancelled: 'Stopped',
};

function ActivityText({ content }) {
  return <div className="activity-model-message"><ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" /> }}>{content.replace(/<\/?(?:think|thinking)>/g, '\n\n')}</ReactMarkdown></div>;
}

function summarize(runs, streaming) {
  const has = (...names) => runs.some((run) => names.includes(run.name));
  const ran = has('shell', 'background_output', 'stop_background');
  const files = has('read_file', 'write_file', 'edit_file');
  const searched = has('search_web');
  const fetched = has('web_fetch');
  if (runs.some((run) => run.status === 'awaiting_permission')) return ['Waiting for your OK', ran ? TERMINAL : EDIT];
  if (runs.some((run) => run.status === 'running') || streaming) {
    const last = TOOLS[runs.at(-1)?.name];
    return ['Working', last?.icon ?? IDEA];
  }
  if (files || ran) {
    const parts = [files && 'Worked with your files', ran && (files ? 'ran commands' : 'Ran commands'), (searched || fetched) && 'searched the internet'];
    return [parts.filter(Boolean).join(', '), ran && !files ? TERMINAL : has('write_file', 'edit_file') ? EDIT : FILE];
  }
  if (searched && fetched) return ['Searched the internet and read pages', SEARCH];
  if (searched) return ['Searched the internet', SEARCH];
  if (fetched) return ['Read web pages', GLOBE];
  return ['Thought it through', IDEA];
}

export default function ToolActivity({ runs = [], thinking = '', streaming = false }) {
  const [open, setOpen] = useState(streaming);
  const list = useRef(null);
  const pinned = useRef(true);
  useLayoutEffect(() => {
    if (open && pinned.current && list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [runs, thinking, open]);
  if (!runs.length && !thinking) return null;
  const running = runs.some((run) => run.status === 'running');
  const [title, icon] = summarize(runs, streaming);
  return <details className="tool-activity" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>{icon}<span>{title}</span>{running && <span className="spinner" />}<span className="tool-chevron">›</span></summary>
    <div className="tool-activity-list" ref={list} onScroll={(event) => { const el = event.currentTarget; pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; }}>{runs.map((run) => run.type === 'message' ? <ActivityText key={run.id} content={run.content} /> : <div className="tool-activity-row" key={run.id}>
      {TOOLS[run.name]?.icon ?? IDEA}<div>
        <div className="tool-activity-label">{verb(run)}{target(run)}
          <span className="tool-run-status">{STATUS[run.status] ?? ''}</span>
        </div>
        {run.result?.error && <div className="tool-run-error">{run.result.error}</div>}
        {run.result?.output != null && <pre className="tool-output">{run.result.output}{run.result.truncated ? '\n[There was more, but it was cut short]' : ''}{run.result.timed_out ? `\n${run.result.note}` : run.result.exit_code ? `\nThe command didn’t finish cleanly (code ${run.result.exit_code})` : ''}</pre>}
        {run.result?.results?.map((result, index) => <a key={index} className="tool-source" href={result.url} target="_blank" rel="noopener noreferrer">{result.title || result.url}</a>)}
        {run.name === 'web_fetch' && run.result?.url && <a className="tool-source" href={run.result.url} target="_blank" rel="noopener noreferrer">{run.result.url}</a>}
      </div>
    </div>)}{thinking && <ActivityText content={thinking} />}</div>
  </details>;
}
