import { useState } from 'react';
import { api } from '../api.js';
import { useMounted } from '../hooks/useMounted.js';
import Modal from './Modal.jsx';

const SKILL = {
  name: 'explain-simply',
  description: 'Explains any topic in plain words with an everyday example. Use when someone asks for a simple explanation or says something is confusing.',
  instructions: `Explain the topic so a curious 12-year-old would get it.

1. Start with one sentence that says what it is, with no jargon.
2. Give one everyday comparison, like cooking, sports or school.
3. List the three most important points, one short line each.
4. End with one question the person could ask next to learn more.

Keep the whole answer under 200 words. If a technical word is needed, say what it means in brackets.`,
};
const CONNECTOR = { name: 'deepwiki', config: { url: 'https://mcp.deepwiki.com/mcp' } };

const GUIDES = {
  skills: {
    title: 'How skills work',
    subtitle: 'A skill is a page of instructions for one kind of job.',
    steps: [
      ['Add one', 'Browse skills other people share, or write your own in plain words. No code needed.'],
      ['Use it', 'Type / in a chat and pick the skill. The AI can also choose it by itself when your message fits its description.'],
      ['Change it', 'Turn a skill off when you don’t need it, or ask the AI to help you improve one you wrote.'],
    ],
    sample: 'Try one: Explain simply',
    about: 'It tells the AI to explain any topic in plain words, with an everyday comparison and three key points.',
    prompt: 'how does a neural network learn?',
    add: () => api.createSkill({ ...SKILL, scope: 'global' }),
    text: SKILL.instructions,
  },
  connectors: {
    title: 'How connectors work',
    subtitle: 'A connector lets the AI use another app or service.',
    steps: [
      ['Add one', 'Paste the web address or command from the service’s instructions. Some ask you to sign in.'],
      ['Ask for something', 'Just ask in a chat. The AI sees what each connector can do and picks one when it helps.'],
      ['Stay in charge', 'Simpld asks before the AI uses a connector, unless you choose to always allow it.'],
    ],
    sample: 'Try one: DeepWiki',
    about: 'A free service that answers questions about public code projects on GitHub. No account needed. Your question goes to DeepWiki when the AI uses it.',
    prompt: 'Use DeepWiki to explain what the ggml-org/llama.cpp project does, in three short points.',
    add: () => api.addMcpServer(CONNECTOR.name, CONNECTOR.config),
    text: CONNECTOR.config.url,
  },
};

/* A short tutorial with one sample to add and try. `have` says the sample is already
 * added; onTry puts its prompt in the message box. */
export default function GuideDialog({ kind, have, onAdded, onTry, onClose }) {
  const guide = GUIDES[kind];
  const mounted = useMounted();
  const [added, setAdded] = useState(have);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function add() {
    setBusy(true);
    setError('');
    try {
      await guide.add();
      onAdded();
      if (mounted.current) setAdded(true);
    } catch (err) {
      if (mounted.current) setError(err.message);
    } finally {
      if (mounted.current) setBusy(false);
    }
  }
  return (
    <Modal title={guide.title} subtitle={guide.subtitle} onClose={onClose}
      footer={added
        ? <button type="button" className="btn btn-primary" onClick={() => onTry(guide.prompt)}>Try it in a chat</button>
        : <button type="button" className="btn btn-primary" disabled={busy} onClick={add}>{busy ? 'Adding…' : 'Add the sample'}</button>}>
      <ol className="steps">
        {guide.steps.map(([name, text]) => <li key={name}><strong>{name}.</strong> {text}</li>)}
      </ol>
      <section className="guide-sample">
        <h3>{guide.sample}</h3>
        <p>{guide.about}</p>
        <details className="disclosure"><summary>What gets added</summary><div className="disclosure-body"><pre className="code-block">{guide.text}</pre></div></details>
        {added && <p className="hint" role="status">Added. We’ll put this in your message box: “{guide.prompt}”</p>}
        {error && <p className="error-text" role="alert">{error}</p>}
      </section>
    </Modal>
  );
}
