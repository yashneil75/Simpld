import { useEffect, useRef, useState } from 'react';
import ToolActivity, { Markdown, liveStatus } from './ToolActivity.jsx';
import { CHECK, COPY, FILE } from './icons.jsx';
import { splitAttachments } from '../attachments.js';

// A model may use either marker spelling, including across streamed chunks.
const OPEN_MARKERS = ['<think>', '<thinking>'];
const OPEN_MARKER = /<(?:think|thinking)>/;
const CLOSE_MARKER = /<\/(?:think|thinking)>/;

export function splitThinking(content, isStreaming = false) {
  const close = content.match(CLOSE_MARKER);
  if (close) {
    // Sequential passes also remove markers formed by removing nested markers.
    const thinking = content.slice(0, close.index)
      .replaceAll('<think>', '').replaceAll('<thinking>', '').replaceAll('<thinking>', '').trim();
    const answer = content.slice(close.index + close[0].length).trim();
    return { thinking, answer, done: true };
  }
  const open = content.match(OPEN_MARKER);
  if (open) {
    const thinking = content.slice(open.index + open[0].length).trim();
    const answer = content.slice(0, open.index).trim();
    return { thinking, answer, done: false };
  }
  const text = content.trim();
  if (isStreaming && OPEN_MARKERS.some((marker) => marker.startsWith(text))) {
    return { thinking: '', answer: '', done: false };
  }
  return { thinking: '', answer: text, done: true };
}

function activityFor(message) {
  const runs = message.tool_runs || [];
  if (runs.some((entry) => entry.type === 'message') || !message.tool_history?.length) return runs;
  // Earlier chats already saved intermediate messages in model context.
  const entries = [];
  const used = new Set();
  message.tool_history.forEach((entry, index) => {
    if (entry.role !== 'assistant') return;
    if (entry.content?.trim()) entries.push({ id: `history-${index}`, type: 'message', content: entry.content });
    entry.tool_calls?.forEach((call) => {
      const run = runs.find((item) => item.id === call.id);
      if (run) { entries.push(run); used.add(run.id); }
    });
  });
  return [...entries, ...runs.filter((run) => !used.has(run.id))];
}

function formatDuration(total) {
  const seconds = Math.max(0, Math.floor(total));
  const units = [[Math.floor(seconds / 3600), 'hour'], [Math.floor(seconds / 60) % 60, 'minute'], [seconds % 60, 'second']];
  return units.filter(([value]) => value > 0).map(([value, unit]) => `${value} ${unit}${value === 1 ? '' : 's'}`).join(' ') || '0 seconds';
}

function CopyButton({ text }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return undefined;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);
  const copy = () => navigator.clipboard.writeText(text).then(() => setCopied(true), (err) => console.error('Copy failed:', err));
  return (
    <button type="button" className={`icon-btn is-small${copied ? ' is-copied' : ''}`} aria-label={copied ? 'Copied' : 'Copy'} title="Copy" onClick={copy}>
      {copied ? CHECK : COPY}
    </button>
  );
}

function Message({ role, content, images = [], streaming, tokPerSec, streamStatus, composing, toolRuns = [], workSeconds }) {
  if (role === 'user') {
    const { text, files } = splitAttachments(content);
    return (
      <div className={`msg ${role}`}>
        {(images.length > 0 || files.length > 0) && (
          <div className="msg-attachments">
            {images.map((url, index) => <img key={index} src={url} alt={`Attached picture ${index + 1}`} />)}
            {files.map((name, index) => <span key={index} className="msg-file" title={name}>{FILE}<span>{name}</span></span>)}
          </div>
        )}
        {text && <p>{text}</p>}
      </div>
    );
  }

  const { thinking, answer, done } = splitThinking(content, streaming);
  const thinkingOpen = streaming && !done;
  const status = streaming ? streamStatus || liveStatus({ runs: toolRuns, composing, thinkingOpen, answer }) : null;
  const statusTitle = answer && !thinkingOpen ? `${(tokPerSec || 0).toFixed(1)} tokens per second` : undefined;
  const hasActivity = toolRuns.length > 0 || !!thinking;

  return (
    <div className={`msg ${role}${streaming ? ' streaming' : ''}`}>
      <ToolActivity runs={toolRuns} thinking={thinking} streaming={streaming} thinkingOpen={thinkingOpen} status={status} statusTitle={statusTitle} />
      {answer && <div className="md"><Markdown>{answer}</Markdown></div>}
      {streaming && !hasActivity && <span className="msg-status shimmer" role="status" title={statusTitle}>{status}</span>}
      {!streaming && (content || workSeconds != null) && (
        <div className="msg-foot">
          {content && <CopyButton text={content} />}
          {workSeconds != null && <span>Worked for {formatDuration(workSeconds)}</span>}
        </div>
      )}
    </div>
  );
}

export default function ChatThread({ messages, streamingText, streamingTools = [], workSeconds, tokPerSec, streamStatus, composing }) {
  const ref = useRef(null);
  const stickToBottom = useRef(true);

  const isNearBottom = () => {
    const el = ref.current;
    if (!el) return true;
    return el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  useEffect(() => {
    const el = ref.current;
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight;
  }, [messages, streamingText, streamingTools]);

  const onScroll = (event) => {
    if (event.target !== event.currentTarget) return;
    stickToBottom.current = isNearBottom();
  };

  const visible = messages.filter(
    ({ role, content, tool_runs, images }) => (role === 'user' || role === 'assistant') && (content || tool_runs?.length || images?.length),
  );
  const displayed = [...visible];
  if (streamingText !== null) displayed.push({ role: 'assistant', content: streamingText, tool_runs: streamingTools, streaming: true, work_seconds: workSeconds });

  return (
    <main ref={ref} className="thread" aria-live="polite" onScroll={onScroll}>
      {displayed.map((m, i) => (
        <Message key={i} role={m.role} content={m.content || ''} images={m.role === 'user' ? m.images : undefined} toolRuns={activityFor(m)} streaming={m.streaming} workSeconds={m.work_seconds} tokPerSec={tokPerSec} streamStatus={m.streaming ? streamStatus : null} composing={m.streaming ? composing : null} />
      ))}
    </main>
  );
}
