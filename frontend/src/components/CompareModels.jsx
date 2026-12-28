import { useState } from 'react';
import Modal from './Modal.jsx';
import { compatibility, ENGINES, formatSize, tradeoffs, memoryNeeds } from './modelFacts.js';

const speed = (model) => (model.speed?.output ? `${model.speed.output} tokens a second` : 'Not measured yet');

/* Two models side by side: the facts, then what changes going from the left one to the right. */
export default function CompareModels({ models, current, system, onClose }) {
  const start = Math.max(models.findIndex((model) => model.id === current), 0);
  const [ids, setIds] = useState(() => [models[start].id, (models[start + 1] ?? models[start - 1] ?? models[start]).id]);
  const pair = ids.map((id) => models.find((model) => model.id === id) ?? models[0]);
  const same = pair[0].id === pair[1].id;
  const lines = same ? [] : tradeoffs(...pair);
  const scores = [...new Map(pair.flatMap((model) => model.scores).map((score) => [score.name, score])).keys()];
  const rows = [
    ['Size', (model) => formatSize(model.size_bytes ?? model.remote_bytes)],
    ['Memory', memoryNeeds],
    ['On this computer', (model) => compatibility(model, system)?.[0] ?? '—'],
    ['Speed here', speed],
    ['Context', (model) => `${model.ctx.toLocaleString()} tokens`],
    ['Sees pictures', (model) => (model.vision ? 'Yes' : 'No')],
    ['Thinking levels', (model) => (model.reasoning_levels.length ? model.reasoning_levels.join(', ') : 'No choice')],
    ['Type', (model) => model.arch],
    ['Engine', (model) => ENGINES[model.engine]],
    ...scores.map((name) => [name, (model) => {
      const score = model.scores.find((item) => item.name === name);
      return score ? <>{score.value}% · <a href={score.source} target="_blank" rel="noreferrer">source</a></> : 'No published score';
    }]),
  ];
  return (
    <Modal title="Compare models" subtitle="What you gain and give up by switching." className="is-wide" onClose={onClose}>
      <table className="compare">
        <thead>
          <tr>
            <td />
            {pair.map((model, side) => (
              <th key={side} scope="col">
                <select className="text-input" aria-label={side ? 'Second model' : 'First model'} value={model.id}
                  onChange={(event) => setIds(ids.map((id, index) => (index === side ? event.target.value : id)))}>
                  {models.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
                </select>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, show]) => (
            <tr key={name}><th scope="row">{name}</th>{pair.map((model, side) => <td key={side}>{show(model)}</td>)}</tr>
          ))}
        </tbody>
      </table>
      <div className="compare-sum" aria-live="polite">
        {same ? <p className="hint">Pick two different models.</p> : <>
          <h3>Going from {pair[0].label} to {pair[1].label}</h3>
          <ul>{lines.map((line) => <li key={line}>{line}</li>)}</ul>
          {pair.some((model) => !model.speed?.output) && <p className="hint">Speed comes from your own chats. Send a message with each model to see it here.</p>}
        </>}
      </div>
    </Modal>
  );
}
