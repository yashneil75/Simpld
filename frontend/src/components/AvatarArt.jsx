import { memo } from 'react';

/* The composer avatar's drawing, as pixel art: one body, plus the eyes, mouth, arms,
 * hat and prop its act asks for. The body is one flat colour,
 * low and wide. One unit is one pixel of a 20 × 12 grid with the feet on the bottom row;
 * hats and props may reach past the edges. A sprite is rows of
 * letters, each a colour below ("." is empty). Movement is CSS (styles/avatar.css). */

const COLORS = {
  M: '#3ecbb0', D: '#2aa793', // the body, and an arm in front of it
  K: '#143a3c', W: '#ffffff', I: '#dfe7ee', S: '#94a3b8', T: '#334155',
  R: '#f0476b', P: '#ff9aa5', O: '#f08c2e', Y: '#ffcf40', G: '#4ade80', C: '#4a9df0', V: '#8b5cf6', U: '#5b3a9c', N: '#8a5430',
  c: '#9bdcff70', b: '#5cc3f5', // glass, water
  w: 'var(--surface)', o: 'var(--faint)', a: 'var(--accent)', s: 'var(--muted)',
};
const GOLD = { M: '#ffcf40', D: '#e3a51f' };

// One path per colour, so a sprite is a handful of elements.
const Sprite = memo(function Sprite({ rows, x = 0, y = 0, colors, className, delay }) {
  const paths = {};
  rows.forEach((row, top) => {
    for (const run of row.matchAll(/([^.])\1*/g)) {
      const width = run[0].length;
      paths[run[1]] = `${paths[run[1]] ?? ''}M${x + run.index} ${y + top}h${width}v1h-${width}z`;
    }
  });
  return <g className={className} style={delay ? { animationDelay: delay } : undefined}>
    {Object.entries(paths).map(([key, d]) => <path key={key} d={d} fill={colors?.[key] ?? COLORS[key]} />)}
  </g>;
});
const sprite = (x, y, rows, props) => <Sprite x={x} y={y} rows={rows} {...props} />;

const BODY = [
  '....MMMMMMMMMMMM....',
  ...Array(7).fill('...MMMMMMMMMMMMMM...'),
];
const LEGS = Array(2).fill('.....MMM....MMM.....');

// Moves drawings up by whole cells.
const raise = (cells, children) => <g transform={`translate(0 ${-cells})`}>{children}</g>;
const pair = (left, right, y, rows) => <>{sprite(left, y, rows)}{sprite(right, y, rows)}</>;
const EYE = ['KK', 'KK', 'KK'];
const EYES = {
  open: <g className="av-blink">{pair(6, 12, 5, EYE)}</g>,
  wide: pair(5, 12, 4, ['KKK', 'KWK', 'KKK', 'KKK']),
  happy: pair(5, 11, 6, ['.KK.', 'K..K']),
  closed: pair(5, 11, 6, ['K..K', '.KK.']),
  sad: <>{pair(6, 12, 5, EYE)}{sprite(4, 3, ['..KK....KK..', 'KK........KK'])}</>,
  dizzy: pair(5, 12, 5, ['K.K', '.K.', 'K.K']),
};
const MOUTHS = {
  smile: sprite(8, 9, ['K..K', '.KK.']),
  flat: sprite(8, 10, ['KKKK']),
  sad: sprite(8, 9, ['.KK.', 'K..K']),
  oh: sprite(9, 9, ['KK', 'KK']),
  talk: <>{sprite(9, 10, ['KK'])}{sprite(8, 9, ['KKKK', 'KRRK'], { className: 'av-talk' })}</>,
  grin: sprite(7, 9, ['KKKKKK', '.KRRK.']),
  gulp: <>{sprite(8, 10, ['KKKK'])}{sprite(7, 8, ['.KKKK.', 'KKKKKK', 'KRRRRK', '.KKKK.'], { className: 'av-talk' })}</>,
};
const DOWN = [1, 5, ['MM', 'MM']];
const ARMS = {
  down: [DOWN, [17, 5, ['MM', 'MM']]],
  up: [[1, 2, ['M.', 'MM', 'MM']], [17, 2, ['.M', 'MM', 'MM']]],
  wave: [DOWN, [17, 2, ['.M', 'MM', 'MM']]],
  front: [[2, 7, ['DD...', 'DDDDD']], [13, 7, ['...DD', 'DDDDD']]],
  chin: [DOWN, [10, 8, ['..DDDDDD', 'DDD.....']]],
  out: [DOWN, [17, 5, ['MMM', 'MMM']]],
};

const bubble = (children, tail = ['.oo', 'oo.']) => <g className="av-float">
  {sprite(20, -7, ['.ooooooo.', 'owwwwwwwo', 'owwwwwwwo', 'owwwwwwwo', 'owwwwwwwo', 'owwwwwwwo', '.ooooooo.'])}
  {sprite(19, 0, tail)}
  {children}
</g>;
const STAR = ['.Y.', 'YYY', '.Y.'];
const star = (x, y, delay, color = COLORS.Y) => sprite(x, y, STAR, { className: 'av-twinkle', delay, colors: { Y: color } });
const heart = (x, y, delay) => sprite(x, y, ['.R.R.', 'RPRRR', '.RRR.', '..R..'], { className: 'av-rise', delay });
const note = (x, y, delay) => sprite(x, y, ['..aa', '..a.', 'aaa.', 'aaa.'], { className: 'av-rise', delay });
const STEAM = ['.o..o', 'o..o.', '.o..o'];
const HELMET = Array.from({ length: 13 }, (_, row) => {
  const inset = [4, 2, 1, 1][Math.min(row, 12 - row)] ?? 0;
  const edge = [10, 2, 1, 1][Math.min(row, 12 - row)] ?? 1;
  const side = 'I'.repeat(edge);
  const line = edge === 10 ? side : `${side}${'c'.repeat(18 - 2 * (inset + edge))}${side}`;
  return `${'.'.repeat(inset)}${line}`;
});

const PROPS = {
  thought: bubble(<>{[22, 24, 26].map((x, index) => <Sprite key={x} x={x} y={-4} rows={['a']} className="av-dot" delay={`${index * 0.2}s`} />)}</>, ['..o', '...', 'o..']),
  question: bubble(sprite(23, -6, ['OOO.', '..OO', '.OO.', '....', '.OO.'])),
  check: bubble(sprite(22, -6, ['....G', '...GG', 'G.GG.', 'GGG..', '.G...'])),
  halt: bubble(sprite(23, -6, ['RRRR', 'RRRR', 'RRRR', 'RRRR'])),
  idea: <g className="av-float">
    {sprite(20, -7, ['..YYYY..', '.YWWYYY.', '.YWYYYY.', '.YYYYYY.', '..YYYY..', '...SS...', '...SS...'])}
    {sprite(18, -7, ['O..........O', '............', '............', 'O..........O'], { className: 'av-twinkle' })}
  </g>,
  pencil: <>
    {sprite(20, 15, ['aaaaaaaa'], { className: 'av-ink' })}
    {sprite(20, 5, ['....PP', '...PPS', '...YYS', '..YYO.', '..YYO.', '.YYO..', '.YYO..', '.II...', '.K....'], { className: 'av-scribble' })}
  </>,
  laptop: <>
    {sprite(4, 11, ['SSSSSSSSSSSS', 'STTGTTTTGTTS', 'STGTTTTTTGTS', 'STTGTTTTGTTS'])}
    {sprite(3, 15, ['IIIIIIIIIIIIII'])}
  </>,
  terminal: <g className="av-float">
    {sprite(20, 1, ['SRYGSSSSSSS', 'STTTTTTTTTS', 'STGTTTTTTTS', 'STTGTTTTTTS', 'STGTTTTTTTS', 'STTTTTTTTTS', 'SSSSSSSSSSS'])}
    {sprite(25, 5, ['III'], { className: 'av-cursor' })}
  </g>,
  book: sprite(4, 11, ['.WWWW..WWWW.', 'OWSSWWWWSSWO', 'OWWWWNNWWWWO', 'OWSSWNNWSSWO', 'OOOOOOOOOOOO']),
  lens: sprite(10, 3, ['.YYYYY...', 'YcccccY..', 'YcccccY..', 'YcccccY..', 'YcccccY..', '.YYYYY...', '.....NN..', '......NN.', '.......NN'], { className: 'av-search' }),
  globe: sprite(20, 0, ['..CCCC..', '.CCGGCC.', 'CCGGGGCC', 'CGGGCCCC', 'CCGGCCGC', 'CCCCCGGC', '.CCCCGC.', '..CCCC..'], { className: 'av-float' }),
  memo: sprite(20, 0, ['YYYRRYYY', 'YYYRRYYY', 'YYYYYYYY', 'YOOOOOOY', 'YYYYYYYY', 'YOOOOYYY', 'YYYYYYOO', 'YYYYYYO.'], { className: 'av-float' }),
  wand: <>
    {sprite(20, 3, ['....W', '...N.', '..N..', '.N...', 'N....'], { className: 'av-search' })}
    {star(25, 0)}{star(28, 4, '.3s', COLORS.V)}{star(23, -5, '.6s', COLORS.C)}
  </>,
  plug: <>
    {sprite(21, -3, ['IIIIIII', 'IIKIKII', 'IIKIKII', 'IIIIIII'])}
    {sprite(21, 3, ['..S.S..', '..S.S..', '.VVVVV.', '.VVVVV.', '..VVV..', '...s...'], { className: 'av-connect' })}
    {sprite(20, 9, ['ssss'])}
    {star(18, 1)}{star(28, 1, '.4s')}
  </>,
  wrench: sprite(20, 2, ['...SS..', '..SS..S', '..SS.SS', '..SSSSS', '.SSSSS.', 'SSS....', 'SS.....'], { className: 'av-search' }),
  mug: <>{sprite(20, 2, STEAM, { className: 'av-steam' })}{sprite(20, 6, ['RNNNNR..', 'RRRRRRRR', 'RRRRRR.R', 'RRRRRRRR', 'RRRRRR..', '.RRRR...'])}</>,
  pan: <g className="av-search">{sprite(23, 1, STEAM, { className: 'av-steam' })}{sprite(20, 6, ['....IYYI..', '...IIYYII.', 'NNNTTTTTTT', '....TTTTT.'])}</g>,
  parcel: <>
    {sprite(22, 2, ['.aa.', '.aa.', 'aaaa', '.aa.'], { className: 'av-fall' })}
    {sprite(20, 10, ['OOOYYOOO', 'NNNYYNNN', 'OOOYYOOO', 'OOOOOOOO', 'OOOOOOOO', 'NNNNNNNN'])}
  </>,
  hearts: <>{heart(19, 1, '0s')}{heart(24, -3, '.6s')}{heart(-4, 0, '1.1s')}</>,
  notes: <>{note(20, 1, '0s')}{note(25, -2, '.8s')}</>,
  zzz: <>{sprite(18, 0, ['aaa', '.a.', 'aaa'], { className: 'av-rise' })}{sprite(22, -5, ['aaaa', '..a.', '.a..', 'aaaa'], { className: 'av-rise', delay: '.7s' })}</>,
  confetti: <>{[...'RYCVOGRCYV'].map((color, index) => <Sprite key={index} x={index * 3 - 4} y={(index % 3) * 2 - 5} rows={[color]} className="av-confetti" delay={`${(index % 5) * -0.31}s`} />)}</>,
  tear: sprite(6, 8, ['b', 'b'], { className: 'av-tear' }),
  sweat: sprite(15, 2, ['.b', 'bb', 'bb'], { className: 'av-tear' }),
  stars: <g className="av-orbit">{star(1, -1)}{star(9, -4, '.2s')}{star(16, -1, '.4s')}</g>,
  butterfly: <g className="av-flutter">{sprite(8, -4, ['OO..OO', 'OOKKOO', '.RKKR.'])}</g>,
  juggle: <>{['R', 'Y', 'C'].map((color, index) => <Sprite key={color} x={9} y={0} rows={[color + color, color + color]} className="av-juggle" delay={`${index * -0.4}s`} />)}</>,
  shades: sprite(4, 5, ['KKKKKKKKKKKK', '.KWKK..KWKK.', '..KK....KK..']),
  glasses: sprite(4, 4, ['.NNNN..NNNN.', '.N..NNNN..N.', '.N..N..N..N.', '.N..N..N..N.', '.NNNN..NNNN.']),
  helmet: <>{sprite(1, -2, HELMET)}{sprite(4, 0, ['.WW', 'W..', 'W..'])}{star(22, 0)}{star(26, 6, '.5s')}{star(-4, -3, '.8s')}</>,
  parachute: sprite(0, -12, [
    '......RRRIIRRR......', '...RRRRIIIIIIRRRR...', '.IIRRRRIIIIIIRRRRII.', 'IIIRRRRIIIIIIRRRRIII', 'II.RRR..IIII..RRR.II',
    ...Array(4).fill('.s................s.'), ...Array(5).fill('..s..............s..'),
  ]),
};

// How far each prop moves up to meet the low body: 1 where it goes with the head (the
// default), 3 in a hand, 4 on the ground.
const LIFT = { pencil: 4, laptop: 4, book: 4, parcel: 4, terminal: 3, wand: 3, plug: 3, wrench: 3, mug: 3, pan: 3, globe: 2, memo: 2, confetti: 2 };
const propFor = (name) => name && raise(LIFT[name] ?? 1, PROPS[name]);

const SLEEPY = ['.....RRRR.....', '...RRRRRRRR...', '..RRRRRRRRRRII', '..RRRRRRRRR.II', '.IIIIIIIIIIII.'];
const HATS = {
  wizard: sprite(3, -4, ['.......VVV....', '......VVVV....', '.....VVYVV....', '.....VVVVVV...', '....VVVVVYV...', '...VVVVVVVV...', 'UUUUUUUUUUUUUU']),
  party: sprite(6, -4, ['...RR...', '...CC...', '..CYYC..', '..YYCC..', '.CCCCYY.', '.CYYYYC.', 'CCCCCCCC']),
  santa: sprite(3, -2, SLEEPY),
  night: sprite(3, -2, SLEEPY, { colors: { R: '#4f6bd6', I: '#ffe08a' } }),
  witch: sprite(2, -4, ['........UU......', '.......UUU......', '......UUUU......', '.....UUUUUU.....', '.....OOYYOO.....', '....UUUUUUUU....', 'UUUUUUUUUUUUUUUU']),
  chef: sprite(5, -3, ['.III.IIII.', 'IIIIIIIIII', 'IIIIIIIIII', '.IIIIIIII.', '.ISIISIII.', '.IIIIIIII.']),
  hard: sprite(3, -2, ['....YYYYYY....', '..YYYWWYYYYY..', '.YYYYWWYYYYYY.', '.YYYYWWYYYYYY.', 'OOOOOOOOOOOOOO']),
  crown: sprite(5, -2, ['Y...YY...Y', 'YY.YYYY.YY', 'YYYYYYYYYY', 'YRYYCCYYRY', 'OOOOOOOOOO']),
  cat: <>{sprite(3, 0, ['MM..........MM', 'MPM........MPM', 'MPPM......MPPM'])}{sprite(0, 7, ['KK................KK', '....................', 'KK................KK'])}</>,
};

// Each act: what it shows, and `move`, how the whole body moves. `gaze` fixes the
// eyes ("scan" reads lines); without it they follow the pointer while resting. A resting
// face is only eyes: a mouth is for feelings and talking.
const ACTS = {
  idle: {},
  watching: { gaze: [1, 1] },
  sleeping: { eyes: 'closed', mouth: 'oh', prop: 'zzz', move: 'sleep', hat: 'night', lamp: '#7b8794' },
  awake: { eyes: 'wide', mouth: 'oh', arms: 'up', move: 'hop' },
  // What the model is doing
  loading: { eyes: 'closed', mouth: 'smile', arms: 'out', prop: 'mug', lamp: '#ff9f43' },
  downloading: { arms: 'out', gaze: [1, 1], hat: 'hard', prop: 'parcel' },
  thinking: { mouth: 'flat', arms: 'chin', gaze: [1, -1], prop: 'thought', pulse: true },
  puzzled: { eyes: 'sad', mouth: 'flat', arms: 'chin', gaze: [1, -1], prop: 'thought', extra: 'sweat', lamp: '#ff7a59' },
  writing: { mouth: 'talk', arms: 'out', gaze: [1, 1], prop: 'pencil' },
  coding: { arms: 'front', gaze: [0, 0], prop: 'laptop', move: 'tap', lamp: '#7dd3fc' },
  running: { mouth: 'oh', arms: 'out', gaze: [1, 0], prop: 'terminal', lamp: '#4ade80', pulse: true },
  reading: { arms: 'front', gaze: 'scan', extra: 'glasses', prop: 'book' },
  searching: { eyes: 'wide', mouth: 'oh', arms: 'front', prop: 'lens', pulse: true },
  browsing: { mouth: 'smile', arms: 'out', gaze: [1, -1], prop: 'globe', lamp: '#38a3e8' },
  remembering: { eyes: 'happy', arms: 'out', prop: 'memo' },
  magic: { eyes: 'happy', mouth: 'grin', arms: 'out', hat: 'wizard', prop: 'wand' },
  plugging: { arms: 'out', gaze: [1, 0], prop: 'plug', lamp: '#8b5cf6', pulse: true },
  tinkering: { mouth: 'flat', arms: 'out', gaze: [1, 0], hat: 'hard', prop: 'wrench' },
  asking: { eyes: 'wide', mouth: 'smile', arms: 'wave', waving: true, prop: 'question', lamp: '#ff9f43', pulse: true },
  stopping: { eyes: 'wide', mouth: 'oh', arms: 'up', prop: 'halt', lamp: '#f05252' },
  oops: { eyes: 'dizzy', mouth: 'sad', prop: 'sweat', lamp: '#f05252' },
  done: { eyes: 'happy', mouth: 'grin', arms: 'up', prop: 'check', move: 'hop', lamp: '#4ade80' },
  // What it is saying
  party: { eyes: 'happy', mouth: 'grin', arms: 'up', hat: 'party', prop: 'confetti', move: 'hop' },
  love: { eyes: 'happy', mouth: 'smile', arms: 'front', prop: 'hearts', move: 'sway' },
  sorry: { eyes: 'sad', mouth: 'sad', gaze: [0, 1], prop: 'tear', lamp: '#7b8794' },
  laughing: { eyes: 'happy', mouth: 'grin', arms: 'front', move: 'giggle' },
  idea: { eyes: 'wide', mouth: 'grin', arms: 'wave', prop: 'idea' },
  music: { eyes: 'closed', mouth: 'oh', prop: 'notes', move: 'sway' },
  space: { eyes: 'open', mouth: 'smile', arms: 'wave', waving: true, prop: 'helmet', move: 'drift' },
  cooking: { eyes: 'happy', mouth: 'smile', arms: 'out', hat: 'chef', prop: 'pan' },
  cat: { eyes: 'open', mouth: 'smile', arms: 'front', hat: 'cat', move: 'sway' },
  // Being played with
  hungry: { eyes: 'wide', mouth: 'gulp', arms: 'up', move: 'giggle' },
  poked: { eyes: 'happy', mouth: 'grin', arms: 'up', move: 'squish' },
  hello: { eyes: 'happy', mouth: 'grin', arms: 'wave', waving: true },
  dizzy: { eyes: 'dizzy', mouth: 'oh', prop: 'stars', move: 'sway' },
  dance: { eyes: 'happy', mouth: 'grin', arms: 'up', extra: 'shades', prop: 'notes', move: 'dance' },
  cool: { mouth: 'smile', arms: 'front', extra: 'shades' },
  roll: { eyes: 'wide', mouth: 'grin', arms: 'up', move: 'roll' },
  juggling: { arms: 'up', gaze: [0, -1], prop: 'juggle' },
  butterfly: { eyes: 'wide', gaze: [1, -1], mouth: 'smile', prop: 'butterfly' },
  dragged: { eyes: 'wide', mouth: 'oh', arms: 'up', move: 'dangle' },
  rocket: { eyes: 'wide', mouth: 'grin', rocket: true, move: 'still' },
  parachute: { eyes: 'happy', mouth: 'smile', arms: 'up', prop: 'parachute', move: 'dangle' },
};

export const ACT_NAMES = Object.keys(ACTS);

export default function AvatarArt({ act = 'idle', hat, golden = false }) {
  const pose = ACTS[act] ?? ACTS.idle;
  const { eyes = 'open', mouth, arms = 'down', prop, extra, gaze, move = 'breathe', lamp = '#ffcf40', pulse, waving, rocket } = pose;
  // The act's own hat wins over the one for the day; a helmet, canopy or butterfly leaves no room for one.
  const worn = HATS[pose.hat ?? (['helmet', 'parachute', 'butterfly'].includes(prop) ? null : golden ? 'crown' : hat)];
  const colors = golden ? GOLD : undefined;
  const [left, right] = ARMS[arms];
  return (
    <svg className={`av is-${move}`} viewBox="0 0 20 12" shapeRendering="crispEdges" aria-hidden="true">
      <g className="av-body">
        {sprite(0, 10, LEGS, { colors })}
        <g className="av-top">
          {prop === 'parachute' && propFor(prop)}
          {rocket && raise(4, <>
            {pair(0, 17, 11, ['OYO', 'OYO', 'OYO', '.O.'])}
            <g className="av-flame">{pair(0, 17, 15, ['.O.', '.Y.'])}</g>
            {pair(0, 17, 4, ['.R.', 'RRR', 'III', 'III', 'III', 'III', 'SSS'])}
          </>)}
          {!worn && raise(1, <>
            {pulse && sprite(9, -1, ['.YY.', 'Y..Y', 'Y..Y', '.YY.'], { className: 'av-lamp', colors: { Y: lamp } })}
            {sprite(10, 0, ['WY', 'YY'], { colors: { Y: lamp } })}{sprite(10, 2, ['M'], { colors })}
          </>)}
          {sprite(0, 2, BODY, { colors })}
          {raise(1, <g className={gaze === 'scan' ? 'av-scan' : act === 'idle' ? 'av-gaze' : undefined}
            transform={Array.isArray(gaze) ? `translate(${gaze.join(' ')})` : undefined}>{EYES[eyes]}</g>)}
          {mouth && raise(2, MOUTHS[mouth])}
          {worn && raise(1, worn)}
          {propFor(extra)}
          {prop !== 'parachute' && propFor(prop)}
          {!rocket && <>
            {sprite(...left, { colors })}
            {sprite(...right, { colors, className: waving ? 'av-wave' : undefined })}
          </>}
        </g>
      </g>
    </svg>
  );
}
