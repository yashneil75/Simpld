import { splitThinking } from './ChatThread.jsx';

/* Which act (AvatarArt.jsx) the composer avatar plays for what is going on. */

const TOOL_ACTS = {
  read_file: 'reading', write_file: 'coding', edit_file: 'coding',
  shell: 'running', background_output: 'running', stop_background: 'running',
  search_web: 'searching', web_fetch: 'browsing',
  add_memory: 'remembering', update_memory: 'remembering', delete_memory: 'remembering',
  skill: 'magic',
};

function toolAct({ name, display }) {
  if (display?.kind === 'skill') return 'magic';
  if (display?.kind === 'mcp' || name?.startsWith('mcp__')) return 'plugging';
  return TOOL_ACTS[name] ?? 'tinkering';
}

const REPLY_WORDS = [
  ['party', /\b(congrat\w*|happy birthday|well done|hooray|woo-?hoo)\b|🎉|🥳|🎂/gi],
  ['sorry', /\b(i'm sorry|i am sorry|i apologi[sz]e|my apologies|my mistake|unfortunately)\b|😢|😔/gi],
  ['laughing', /\b(ha(ha)+|just kidding|punchline|why did the)\b|😂|🤣|😄/gi],
  ['love', /\b(i love|you're welcome|my pleasure|glad (i|to|you)|happy to help)\b|❤️|💖|🥰/gi],
  ['idea', /\b(aha|eureka|here's an idea|pro tip|fun fact)\b|💡/gi],
  ['music', /\b(songs?|melody|guitar|piano|lyrics)\b|🎵|🎶/gi],
  ['space', /\b(astronauts?|galax(y|ies)|outer space|planets?|black holes?|nasa|spacecraft)\b|🚀|🪐/gi],
  ['cooking', /\b(recipes?|preheat|tablespoons?|teaspoons?|simmer)\b|🍳|🍕/gi],
  ['cat', /\b(kittens?|cats|meow|purr\w*)\b|🐱|🐈/gi],
];

// How the newest words of an answer look on its face. Only the tail counts, so a
// reaction passes by itself as the answer goes on.
export function reactionTo(answer) {
  if ((answer.match(/^\s*```/gm)?.length ?? 0) % 2) return 'coding';
  const tail = answer.slice(-160).replaceAll('’', "'");
  let found = null;
  let latest = -1;
  for (const [act, words] of REPLY_WORDS) {
    for (const match of tail.matchAll(words)) {
      if (match.index > latest) { found = act; latest = match.index; }
    }
  }
  return found;
}

// `reply` is App's reply state; an approval waits for the person.
export function activityOf(reply, { approval, error, startup } = {}) {
  if (startup === 'connecting') return 'loading';
  if (reply.phase === 'idle') return error ? 'oops' : 'idle';
  if (reply.phase === 'stopping') return 'stopping';
  const tools = reply.tools ?? [];
  if (approval || tools.some((tool) => tool.status === 'awaiting_permission')) return 'asking';
  if (reply.loadingModel) return reply.loadingModel === 'downloading' ? 'downloading' : 'loading';
  const tool = tools.findLast((item) => item.status === 'running') ?? reply.composing;
  if (tool) return toolAct(tool);
  const { answer, done } = splitThinking(reply.text ?? '', true);
  if (answer && done) return reactionTo(answer) ?? 'writing';
  return tools.at(-1)?.status === 'error' ? 'puzzled' : 'thinking';
}

const DRAFT_WORDS = [
  ['roll', /\bbarrel roll\b/i],
  ['dance', /\b(dance|disco)\b/i],
  ['cool', /\bdeal with it\b/i],
  ['love', /\b(good (bot|job)|thank you|thanks|love you)\b/i],
  ['hello', /^\s*(hi|hello|hey|howdy|good morning)\b/i],
];
// Easter eggs: words in the message being written.
export const draftAct = (draft) => DRAFT_WORDS.find(([, words]) => words.test(draft.slice(0, 400)))?.[0] ?? (draft.trim() ? 'watching' : null);

// Easter egg: a hat for the day.
export function hatFor(date = new Date()) {
  const month = date.getMonth() + 1;
  const day = date.getDate();
  if (month === 12 && day <= 26) return 'santa';
  if ((month === 12 && day === 31) || (month === 1 && day === 1)) return 'party';
  if (month === 10 && day >= 25) return 'witch';
  return null;
}
