/* The empty chat's "simpld", in the style of the reference wordmark: lowercase
 * pixel glyphs one cell thick (letters 4 cells wide, 5 tall, with open
 * counters), square corners, one flat fill that fades from top to bottom
 * (the gradient stops are in styles.css). A ':' cell is the lower half of an
 * enclosed counter, filled in a second, deeper tone so the letters read as
 * recessed. Row 0 is the ascender row (the dot of the i, the top of the l and
 * d); the p reaches one row below the baseline. */
const LETTERS = {
  s: ['', '####', '#...', '####', '...#', '####'],
  i: ['#', '', '#', '#', '#', '#'],
  m: ['', '#####', '#.#.#', '#.#.#', '#:#:#', '#:#:#'],
  p: ['', '####', '#..#', '#::#', '#::#', '####', '#...'],
  l: ['#', '#', '#', '#', '#', '#'],
  d: ['...#', '####', '#..#', '#::#', '#::#', '####'],
};
const ROWS = 7; // ascender + five x-height rows + one descender
const LETTER_GAP = 1;

export default function Wordmark({ text = 'simpld' }) {
  const rects = [];
  const shade = [];
  let x = 0;
  for (const char of text) {
    const rows = LETTERS[char];
    rows.forEach((row, y) => [...row].forEach((cell, dx) => {
      const rect = <rect key={`${char}${x + dx}-${y}`} x={x + dx} y={y} width="1.01" height="1.01" />;
      if (cell === '#') rects.push(rect);
      else if (cell === ':') shade.push(rect);
    }));
    x += Math.max(...rows.map((row) => row.length)) + LETTER_GAP;
  }
  const width = x - LETTER_GAP;
  return (
    <svg className="wordmark" viewBox={`0 0 ${width} ${ROWS}`} role="img" aria-label="Simpld">
      <defs>
        <linearGradient id="wordmark-fade" gradientUnits="userSpaceOnUse" x1="0" y1="1" x2="0" y2="6">
          <stop offset="0" className="wordmark-top" />
          <stop offset="1" className="wordmark-bottom" />
        </linearGradient>
      </defs>
      <g className="wordmark-shade">{shade}</g>
      <g fill="url(#wordmark-fade)">{rects}</g>
    </svg>
  );
}
