import { useEffect, useRef } from 'react';
import { ART, CONFETTI, LAYOUTS } from '../stickers/art.js';

/* A cluster of flat stickers that pop in with a springy stagger; the
 * confetti pieces then wobble gently (JS rotate). Decorative only. */
export default function Stickers({ layout, className = '', delay = 0 }) {
  const root = useRef(null);
  const { bg, items } = LAYOUTS[layout];

  useEffect(() => {
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return undefined;
    const pieces = [...root.current.querySelectorAll('[data-wobble]')].map((el, i) => ({
      el, base: Number(el.dataset.wobble), phase: i * 1.7, speed: 0.0011 + (i % 3) * 0.00035,
    }));
    let frame;
    const tick = (t) => {
      for (const p of pieces) p.el.style.transform = `rotate(${p.base + Math.sin(t * p.speed + p.phase) * 14}deg)`;
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [layout]);

  return (
    <div ref={root} className={`stickers ${className}`} aria-hidden="true">
      {bg.map(([x, y, s], i) => (
        <span key={`bg${i}`} className="stk-bg" style={{ left: `${x - s / 2}%`, top: `${y - s / 2}%`, width: `${s}%`, animationDelay: `${delay + i * 60}ms` }} />
      ))}
      {items.map(([art, x, y, s, rot, color], i) => {
        const confetti = CONFETTI.has(art);
        return (
          <span key={i} className={`stk${confetti ? ' is-confetti' : ''}`} style={{ left: `${x - s / 2}%`, top: `${y - s / 2}%`, width: `${s}%`, color, animationDelay: `${delay + 120 + i * 70}ms` }}>
            <span className="stk-art" style={{ transform: `rotate(${rot}deg)` }} {...(confetti ? { 'data-wobble': rot } : {})} dangerouslySetInnerHTML={{ __html: ART[art] }} />
          </span>
        );
      })}
    </div>
  );
}
