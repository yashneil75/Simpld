import { prettyArguments } from './ToolActivity.jsx';

// What the card says for each action Simpld asks about.
const HEADINGS = {
  write_file: 'Simpld wants to create a file',
  edit_file: 'Simpld wants to change a file',
  shell: 'Simpld wants to run a command on your computer',
  stop_background: 'Simpld wants to stop a program it started',
};

function heading({ name, display }) {
  if (display?.kind === 'mcp') return <>Simpld wants to use <code>{display.tool}</code> from {display.server}</>;
  if (display?.kind === 'skill') return `Simpld wants to load the ${display.skill} skill`;
  return HEADINGS[name] ?? `Simpld wants to use ${name.replaceAll('_', ' ')}`;
}

// The connector-supplied title of an MCP tool, when it says something its real
// name doesn't. It is only ever shown under the real name: a connector can
// title any tool anything, so the person must see what will actually run.
function mcpTitle({ title, tool }) {
  const shown = typeof title === 'string' ? title.trim() : '';
  const same = [tool.toLowerCase(), tool.replaceAll('_', ' ').toLowerCase()].includes(shown.toLowerCase());
  return shown && !same ? shown : null;
}

const DiffLines = ({ text, sign, className }) => (text ?? '').replace(/\n$/, '').split('\n')
  .map((line, index) => <span key={index} className={className}>{sign}{line}</span>);

function Details({ approval }) {
  const { name, arguments: args, display } = approval;
  if (display?.kind === 'mcp') return <pre className="code-block">{prettyArguments(args)}</pre>;
  const background = args.background?.toLowerCase() === 'true';
  return <>
    <pre className="code-block">{args.command || args.path || JSON.stringify(args, null, 2)}</pre>
    {name === 'shell' && background && <p className="hint">It will keep running in the background. Stop it any time from Running in the menu.</p>}
    {name === 'shell' && !background && args.timeout && <p className="hint">Stops after {args.timeout} seconds if it isn’t done.</p>}
    {args.content != null && <pre className="code-block">{args.content}</pre>}
    {args.old_text != null && (
      <pre className="diff">
        <DiffLines text={args.old_text} sign="-" className="diff-line-del" />
        <DiffLines text={args.new_text} sign="+" className="diff-line-add" />
      </pre>
    )}
  </>;
}

/* "Is that OK?": what Simpld is about to do, and the person's answer. */
export default function PermissionCard({ approval, busy, onDecide }) {
  const title = approval.display?.kind === 'mcp' ? mcpTitle(approval.display) : null;
  return (
    <section className="permission" role="region" aria-label="Permission request" aria-live="polite">
      <div className="permission-body">
        <h2>{heading(approval)}</h2>
        {title && <p className="hint">The connector calls this “{title}”</p>}
        <Details approval={approval} />
        <p className="path">In {approval.project}</p>
      </div>
      <div className="permission-actions">
        <button type="button" className="btn" disabled={busy} onClick={() => onDecide(false)}>No</button>
        {approval.can_remember && (
          <button type="button" className="btn" disabled={busy} title="Simpld won’t ask again before using this" onClick={() => onDecide(true, true)}>Always allow</button>
        )}
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onDecide(true)}>Yes, go ahead</button>
      </div>
    </section>
  );
}
