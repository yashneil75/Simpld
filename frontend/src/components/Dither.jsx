import { useEffect, useRef } from 'react';

/* Ordered-dither field, shared with the public site: a procedural "dunes"
 * value field quantised onto a short blue palette through an 8x8 Bayer
 * matrix, drawn at a chunky pixel size. Pauses off-screen and draws one
 * still frame when the user prefers reduced motion. */

const BAYER = [
  [0, 32, 8, 40, 2, 34, 10, 42], [48, 16, 56, 24, 50, 18, 58, 26],
  [12, 44, 4, 36, 14, 46, 6, 38], [60, 28, 52, 20, 62, 30, 54, 22],
  [3, 35, 11, 43, 1, 33, 9, 41], [51, 19, 59, 27, 49, 17, 57, 25],
  [15, 47, 7, 39, 13, 45, 5, 37], [63, 31, 55, 23, 61, 29, 53, 21],
].map((row) => row.map((n) => (n + 0.5) / 64));

const rgb = (hex) => { const n = parseInt(hex.slice(1), 16); return [n >> 16 & 255, n >> 8 & 255, n & 255]; };
// Each palette starts at its theme's --bg so the field fades into the pane.
const PALETTES = {
  light: ['#fafafa', '#eef2fa', '#dfe6f5', '#c5d3ef', '#9fb5e6', '#6f91dc', '#4a73d6'].map(rgb),
  dark: ['#0d0d10', '#10131c', '#141b2e', '#1a2747', '#223766', '#2d4a8c', '#3b5fc0'].map(rgb),
};

function hash(x, y) {
  const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
  return n - Math.floor(n);
}

function noise(x, y) {
  const ix = Math.floor(x), iy = Math.floor(y), fx = x - ix, fy = y - iy;
  const u = fx * fx * (3 - 2 * fx), v = fy * fy * (3 - 2 * fy);
  const a = hash(ix, iy), b = hash(ix + 1, iy), c = hash(ix, iy + 1), d = hash(ix + 1, iy + 1);
  return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
}

function dunes(x, y, t) {
  const horizon = 0.5 + 0.07 * Math.sin(x * 2.6 + t * 0.06) + 0.035 * Math.sin(x * 6.1 - t * 0.09 + 1.2) + 0.015 * Math.sin(x * 14 + t * 0.05);
  if (y < horizon) {
    const k = Math.max(0, (y - horizon + 0.35) / 0.35);
    return k * k * 0.28 + noise(x * 30, y * 30 + t * 0.03) * 0.04;
  }
  const d = y - horizon;
  const glow = Math.exp(-d * 55) * 0.55;
  const ripple = 0.12 * Math.sin(x * 9 + d * 26 - t * 0.12) * Math.exp(-d * 3);
  const grain = (noise(x * 70, y * 70 + t * 0.05) - 0.5) * 0.12;
  return Math.min(1, 0.32 + Math.min(1, d * 1.7) * 0.62 + glow + ripple + grain);
}

export default function Dither({ className, pixel = 3, fps = 24, dark = false }) {
  const ref = useRef(null);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext('2d');
    if (!ctx) return undefined;
    const PALETTE = dark ? PALETTES.dark : PALETTES.light;
    const top = PALETTE.length - 1;
    const buffer = document.createElement('canvas');
    const bctx = buffer.getContext('2d');
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const start = performance.now();
    let image, cols = 0, rows = 0, raf = 0, last = 0, visible = true;

    const draw = (now) => {
      if (!image) return;
      const t = (now - start) / 1000;
      const data = image.data;
      let i = 0;
      for (let y = 0; y < rows; y++) {
        const fy = y / rows, threshold = BAYER[y & 7];
        for (let x = 0; x < cols; x++) {
          const level = Math.max(0, Math.min(top, dunes(x / cols, fy, t) * top));
          const base = Math.floor(level);
          const c = PALETTE[level - base > threshold[x & 7] ? Math.min(top, base + 1) : base];
          data[i++] = c[0]; data[i++] = c[1]; data[i++] = c[2]; data[i++] = 255;
        }
      }
      bctx.putImageData(image, 0, 0);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(buffer, 0, 0, canvas.width, canvas.height);
    };

    const resize = () => {
      const box = canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.round(box.width * dpr));
      canvas.height = Math.max(1, Math.round(box.height * dpr));
      cols = Math.max(1, Math.ceil(box.width / pixel));
      rows = Math.max(1, Math.ceil(box.height / pixel));
      buffer.width = cols;
      buffer.height = rows;
      image = bctx.createImageData(cols, rows);
      draw(performance.now());
    };

    const loop = (now) => {
      raf = requestAnimationFrame(loop);
      if (!visible || document.hidden || now - last < 1000 / fps) return;
      last = now;
      draw(now);
    };

    const ro = new ResizeObserver(resize);
    ro.observe(canvas);
    const io = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; });
    io.observe(canvas);
    resize();
    if (!reduce) raf = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); io.disconnect(); };
  }, [pixel, fps, dark]);

  return <canvas ref={ref} className={className} aria-hidden="true" />;
}
