import { useEffect, useState } from 'react';
import { api } from '../api.js';

const count = new Intl.NumberFormat();
const decimal = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 });

function format(value, formatter = count, unit = '') {
  return Number.isFinite(value) ? formatter.format(value) + unit : '—';
}

function Speed({ label, tokens, seconds }) {
  return (
    <div className="stats-speed">
      <dt>{label}</dt>
      <dd>{format(seconds > 0 ? tokens / seconds : null, decimal, ' tok/s')}</dd>
      <dd className="stats-detail">{format(tokens, count, ' tokens')} · {format(seconds, decimal, ' s')}</dd>
    </div>
  );
}

export default function ModelStats() {
  const [snapshot, setSnapshot] = useState(null);
  const [unavailable, setUnavailable] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const next = await api.modelStats(controller.signal);
        if (controller.signal.aborted) return;
        setSnapshot(next);
        setUnavailable(false);
      } catch {
        if (controller.signal.aborted) return;
        setUnavailable(true);
      }
      timer = setTimeout(refresh, 1500);
    }
    refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);

  if (unavailable) return <p className="panel-empty" role="status">Model stats are unavailable. Retrying…</p>;
  if (!snapshot) return <p className="panel-empty" role="status">Loading model stats…</p>;

  const { model, phase, metrics } = snapshot;
  const active = metrics.active_requests > 0;
  const available = phase === 'ready' && Object.keys(metrics).length > 0;
  return (
    <section className="model-stats" aria-label="Model performance">
      <div className="stats-heading">
        <div><h3>{model}</h3>{available && <p>Average speeds since the model loaded</p>}</div>
        {available && <span className="stats-status" role="status">{active ? 'Processing' : 'Ready'}</span>}
      </div>
      {!available ? <p className="panel-empty" role="status">
        {phase === 'loading' || phase === 'unloading' ? 'Waiting for the model to load…'
          : phase === 'ready' ? 'Waiting for llama.cpp stats…'
          : 'Send a message to start the model and see its speeds.'}
      </p> : <>
        <dl className="stats-speeds">
          <Speed label="Decode speed" tokens={metrics.decode_tokens} seconds={metrics.decode_seconds} />
          <Speed label="Prefill speed" tokens={metrics.prefill_tokens} seconds={metrics.prefill_seconds} />
        </dl>
        <dl className="stats-totals">
          {metrics.peak_context_tokens != null &&
            <div><dt>Peak context</dt><dd>{format(metrics.peak_context_tokens, count, ' tokens')}</dd></div>}
          {metrics.draft_tokens > 0 && <>
            <div><dt>Draft acceptance</dt><dd>{format(metrics.accepted_draft_tokens / metrics.draft_tokens, percent)}</dd></div>
            <div><dt>Accepted draft tokens</dt><dd>{format(metrics.accepted_draft_tokens)} / {format(metrics.draft_tokens)}</dd></div>
          </>}
        </dl>
      </>}
    </section>
  );
}
