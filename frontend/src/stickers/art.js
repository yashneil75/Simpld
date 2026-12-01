/* Simpld sticker set: flat, saturated, outline-free vector stickers in the
   four accent colours, plus confetti and warm-gray backing circles.
   This file is the single source of truth. docs/assets/sticker-art.js is
   generated from it (npm run stickers:site), so edit here, then regenerate. */

const C = {
  sky: '#04b3fe', red: '#fd3c06', green: '#03c975', gold: '#f6c25a',
  goldDeep: '#e3a63a', ink: '#1a1a1a', paper: '#fefefd', skyWash: '#d6f2ff',
};

const svg = (body) => `<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${body}</svg>`;
const face = (x, y, gap = 16, r = 3.6) =>
  `<circle cx="${x - gap / 2}" cy="${y}" r="${r}" fill="${C.ink}"/><circle cx="${x + gap / 2}" cy="${y}" r="${r}" fill="${C.ink}"/>` +
  `<path d="M${x - 8} ${y + 10} q8 7 16 0" fill="none" stroke="${C.ink}" stroke-width="3.4" stroke-linecap="round"/>`;
const petals = (n, ring, r, fill, cx = 60, cy = 60, start = -90) =>
  Array.from({ length: n }, (_, i) => {
    const a = ((start + (360 / n) * i) * Math.PI) / 180;
    return `<circle cx="${(cx + ring * Math.cos(a)).toFixed(1)}" cy="${(cy + ring * Math.sin(a)).toFixed(1)}" r="${r}" fill="${fill}"/>`;
  }).join('');
const sparklePath = (cx, cy, s) =>
  `M${cx} ${cy - s} C${cx + s * 0.12} ${cy - s * 0.12} ${cx + s * 0.12} ${cy - s * 0.12} ${cx + s} ${cy} ` +
  `C${cx + s * 0.12} ${cy + s * 0.12} ${cx + s * 0.12} ${cy + s * 0.12} ${cx} ${cy + s} ` +
  `C${cx - s * 0.12} ${cy + s * 0.12} ${cx - s * 0.12} ${cy + s * 0.12} ${cx - s} ${cy} ` +
  `C${cx - s * 0.12} ${cy - s * 0.12} ${cx - s * 0.12} ${cy - s * 0.12} ${cx} ${cy - s}Z`;

export const ART = {
  // The mascot: a blue flower with a square face.
  mascot: svg(`${petals(8, 34, 22, C.sky)}<circle cx="60" cy="60" r="36" fill="${C.sky}"/>
    <rect x="39" y="39" width="42" height="42" rx="10" fill="${C.paper}"/>${face(60, 56)}`),
  coin: svg(`<circle cx="62" cy="62" r="46" fill="${C.goldDeep}"/><circle cx="57" cy="57" r="45" fill="${C.gold}"/>
    <circle cx="57" cy="57" r="31" fill="none" stroke="${C.goldDeep}" stroke-width="5"/>
    <path d="${sparklePath(57, 57, 17)}" fill="${C.paper}"/>`),
  heart: svg(`<path d="M60 104 C22 78 8 56 16 37 C24 17 50 16 60 35 C70 16 96 17 104 37 C112 56 98 78 60 104Z" fill="${C.red}"/>
    <ellipse cx="34" cy="44" rx="6" ry="11" fill="${C.paper}" opacity=".55" transform="rotate(-32 34 44)"/>`),
  blobGreen: svg(`<path d="M47 90 L43 110 h-9 M73 90 L77 110 h9" class="ks" fill="none" stroke="${C.ink}" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="M60 10 C90 10 106 32 103 58 C100 84 84 96 60 96 C33 96 16 83 17 58 C18 32 32 10 60 10Z" fill="${C.green}"/>
    <circle cx="47" cy="50" r="9" fill="${C.paper}"/><circle cx="49" cy="52" r="4.5" fill="${C.ink}"/>
    <circle cx="73" cy="50" r="9" fill="${C.paper}"/><circle cx="75" cy="52" r="4.5" fill="${C.ink}"/>
    <path d="M51 71 q9 8 18 0" fill="none" stroke="${C.ink}" stroke-width="3.6" stroke-linecap="round"/>`),
  blobRed: svg(`<path d="M50 92 L48 112 h-8 M70 92 L72 112 h8" class="ks" fill="none" stroke="${C.ink}" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="M58 8 C80 6 92 26 96 48 C101 74 88 96 60 96 C32 96 20 78 24 54 C27 34 38 10 58 8Z" fill="${C.red}"/>
    <path d="M44 50 q6 -6 12 0" fill="none" stroke="${C.ink}" stroke-width="3.6" stroke-linecap="round"/>
    <circle cx="72" cy="50" r="4.5" fill="${C.ink}"/>
    <ellipse cx="60" cy="70" rx="7" ry="5.5" fill="${C.ink}"/>`),
  lock: svg(`<path class="ks" d="M38 58 V42 a22 22 0 0 1 44 0 V58" fill="none" stroke="${C.ink}" stroke-width="10" stroke-linecap="round"/>
    <rect x="22" y="52" width="76" height="60" rx="16" fill="${C.green}"/>
    <circle cx="60" cy="78" r="8" fill="${C.ink}"/><rect x="56.5" y="80" width="7" height="17" rx="3.5" fill="${C.ink}"/>`),
  magnifier: svg(`<path class="ks" d="M76 76 L104 104" stroke="${C.ink}" stroke-width="15" stroke-linecap="round"/>
    <circle cx="50" cy="50" r="33" fill="${C.skyWash}" stroke="${C.sky}" stroke-width="12"/>
    <path d="M33 44 a18 18 0 0 1 13 -12" fill="none" stroke="${C.paper}" stroke-width="6" stroke-linecap="round"/>`),
  flower: svg(`${petals(5, 25, 19, C.gold)}<circle cx="60" cy="60" r="15" fill="${C.red}"/>`),
  flowerGreen: svg(`${petals(6, 26, 17, C.green)}<circle cx="60" cy="60" r="15" fill="${C.gold}"/>`),
  // A GPU chip with the mascot's face: the product, as a character.
  chip: svg(`<g class="kf" fill="${C.ink}">${[36, 54, 72].map((p) => `<rect x="${p - 4}" y="10" width="8" height="18" rx="4"/><rect x="${p - 4}" y="92" width="8" height="18" rx="4"/><rect x="10" y="${p - 4}" width="18" height="8" rx="4"/><rect x="92" y="${p - 4}" width="18" height="8" rx="4"/>`).join('')}</g>
    <rect x="22" y="22" width="76" height="76" rx="16" fill="${C.green}"/>
    <rect x="38" y="38" width="44" height="44" rx="10" fill="${C.paper}"/>${face(60, 56)}`),
  bubble: svg(`<path d="M18 32 a16 16 0 0 1 16 -16 h52 a16 16 0 0 1 16 16 v34 a16 16 0 0 1 -16 16 H54 L34 102 V82 a16 16 0 0 1 -16 -16Z" class="kf" fill="${C.ink}"/>
    <circle cx="40" cy="49" r="7" fill="${C.sky}"/><circle cx="60" cy="49" r="7" fill="${C.gold}"/><circle cx="80" cy="49" r="7" fill="${C.green}"/>`),
  sparkle: svg(`<path d="${sparklePath(60, 60, 50)}" fill="${C.gold}"/>`),
  sparkleSky: svg(`<path d="${sparklePath(60, 60, 50)}" fill="${C.sky}"/>`),
  // Confetti: small pieces that wobble.
  dot: svg(`<circle cx="60" cy="60" r="44" fill="currentColor"/>`),
  ring: svg(`<circle cx="60" cy="60" r="36" fill="none" stroke="currentColor" stroke-width="18"/>`),
  squiggle: svg(`<path d="M12 72 q12 -32 24 0 t24 0 t24 0 t24 0" fill="none" stroke="currentColor" stroke-width="13" stroke-linecap="round"/>`),
  tri: svg(`<path d="M60 14 L106 98 H14Z" fill="currentColor" stroke="currentColor" stroke-width="10" stroke-linejoin="round"/>`),
  plus: svg(`<path d="M60 18 V102 M18 60 H102" stroke="currentColor" stroke-width="22" stroke-linecap="round"/>`),
};

export const CONFETTI = new Set(['dot', 'ring', 'squiggle', 'tri', 'plus']);

/* Layouts: each item is [art, x, y, size, rotation, colour?] in percent of a
   square box (x/y = centre). "bg" lists the warm-gray backing circles. */
export const LAYOUTS = {
  heroLeft: {
    bg: [[52, 46, 74], [18, 86, 34]],
    items: [
      ['mascot', 36, 34, 46, -8], ['coin', 80, 16, 23, 14], ['heart', 72, 64, 30, 10],
      ['lock', 22, 78, 27, -12], ['coin', 54, 90, 15, -6], ['sparkle', 90, 44, 11, 0],
      ['dot', 10, 18, 5, 0, C.red], ['squiggle', 60, 6, 12, -8, C.green], ['tri', 8, 50, 6, 18, C.gold],
      ['ring', 92, 82, 7, 0, C.sky], ['plus', 40, 64, 5, 12, C.gold], ['dot', 86, 96, 4, 0, C.green],
    ],
  },
  heroRight: {
    bg: [[48, 48, 72], [84, 12, 30]],
    items: [
      ['blobGreen', 62, 38, 40, 6], ['chip', 22, 20, 25, -12], ['magnifier', 28, 70, 32, 10],
      ['blobRed', 80, 78, 28, -6], ['flower', 88, 10, 17, 0], ['flowerGreen', 52, 92, 14, 0],
      ['dot', 6, 44, 5, 0, C.sky], ['tri', 92, 50, 6, -14, C.red], ['squiggle', 40, 4, 12, 6, C.gold],
      ['ring', 10, 94, 7, 0, C.green], ['plus', 52, 62, 5, 0, C.red], ['dot', 96, 30, 4, 0, C.gold],
    ],
  },
  smallLeft: {
    bg: [[50, 50, 70]],
    items: [['bubble', 40, 40, 44, -8], ['coin', 76, 72, 30, 10], ['dot', 14, 80, 7, 0, C.green], ['sparkleSky', 82, 18, 14, 0]],
  },
  smallRight: {
    bg: [[50, 50, 70]],
    items: [['heart', 58, 42, 42, 8], ['flower', 24, 74, 28, 0], ['tri', 86, 82, 8, 12, C.sky], ['squiggle', 20, 16, 16, -10, C.red]],
  },
  coins: {
    bg: [],
    items: [['coin', 30, 40, 40, -12], ['coin', 68, 62, 32, 16], ['sparkle', 82, 20, 14, 0], ['dot', 14, 84, 7, 0, C.red], ['ring', 50, 10, 9, 0, C.sky]],
  },
};
