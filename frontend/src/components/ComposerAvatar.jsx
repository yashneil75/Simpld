import { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

// Each cell is two screen pixels. Empty cells let the current background
// show through, including the eyes and the stripes in the parachute.
function pixels(rows, top = 0) {
  return rows.flatMap((row, y) => Array.from(row, (cell, x) =>
    cell === '#' ? `${x * 2}px ${(y + top) * 2}px` : null)).filter(Boolean).join(', ');
}

const resting = pixels([
  '....########....',
  '...##########...',
  '...##.####.##...',
  '..###########...',
  '################',
  '##.##########.##',
  '...##########...',
  '...###....###...',
  '...##......##...',
], 1);

const raised = pixels([
  '##...######...##',
  '##..########..##',
  '.#####.##.#####.',
  '..############..',
  '...##########...',
  '...##########...',
  '....########....',
  '....##....##....',
  '....##....##....',
], 1);

const exhaust = pixels([
  '.###........###.',
  '.###........###.',
  '..#..........#..',
  '..#..........#..',
], 8);

const boosters = pixels([
  '..#..........#..',
  '.###........###.',
  '.###........###.',
  '.###........###.',
  '..#..........#..',
], 3);

const canopy = pixels([
  '.....######.....',
  '...##########...',
  '..####.##.####..',
  '.####..##..####.',
  '################',
  '#......##......#',
  '.#.....##.....#.',
  '.#.....##.....#.',
  '..#....##....#..',
  '..#....##....#..',
], -9);

const translate = (x, y) => `translate3d(${x}px, ${y}px, 0)`;
const position = (element) => {
  const { left: x, top: y } = element.getBoundingClientRect();
  return { x, y };
};

function Sprite({ pose }) {
  return <span className="composer-avatar-sprite" aria-hidden="true">
    {pose === 'parachute' && <span className="composer-avatar-pixels" style={{ boxShadow: canopy }} />}
    <span className="composer-avatar-pixels" style={{ boxShadow: pose === 'rest' || pose === 'rocket' ? resting : raised }} />
    {pose === 'rocket' && <>
      <span className="composer-avatar-pixels" style={{ boxShadow: boosters }} />
      <span className="composer-avatar-pixels composer-avatar-exhaust" style={{ boxShadow: exhaust }} />
    </>}
  </span>;
}

export default function ComposerAvatar() {
  const home = useRef(null);
  const floating = useRef(null);
  const drag = useRef(null);
  const [motion, setMotion] = useState(null);

  useLayoutEffect(() => {
    if (!motion?.destination) return undefined;
    const { x, y, destination, pose } = motion;
    const distance = Math.hypot(destination.x - x, destination.y - y);
    const frames = [{ transform: translate(x, y) }];
    if (pose === 'parachute') {
      const drift = Math.min(15, distance / 5) * (destination.x < x ? -1 : 1);
      frames.push({
        offset: 0.55,
        transform: translate(x + (destination.x - x) * 0.55 + drift, y + (destination.y - y) * 0.55),
      });
    }
    frames.push({ transform: translate(destination.x, destination.y) });
    const animation = floating.current.animate(frames, {
      duration: pose === 'parachute' ? Math.min(2500, 1050 + distance * 1.8) : Math.min(1600, 650 + distance * 1.35),
      easing: pose === 'rocket' ? 'cubic-bezier(.55,.05,.3,1)' : 'ease-out',
      fill: 'forwards',
    });
    animation.onfinish = () => setMotion(null);
    return () => {
      animation.onfinish = null;
      animation.cancel();
    };
  }, [motion]);

  function lift(event) {
    if (event.button !== 0 || !event.isPrimary || drag.current) return;
    const { x, y } = position(event.currentTarget);
    drag.current = { id: event.pointerId, grabX: event.clientX - x, grabY: event.clientY - y };
    event.currentTarget.setPointerCapture(event.pointerId);
    setMotion({ x, y, pose: 'dragged' });
  }

  function move(event) {
    if (drag.current?.id !== event.pointerId) return;
    const { grabX, grabY } = drag.current;
    setMotion({ x: event.clientX - grabX, y: event.clientY - grabY, pose: 'dragged' });
  }

  function returnHome(x, y) {
    const destination = position(home.current);
    if (Math.hypot(destination.x - x, destination.y - y) < 3 || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setMotion(null);
      return;
    }
    const pose = y > destination.y ? 'rocket' : y < destination.y ? 'parachute' : 'rest';
    setMotion({ x, y, destination, pose });
  }

  function drop(event) {
    if (drag.current?.id !== event.pointerId) return;
    const { grabX, grabY } = drag.current;
    drag.current = null;
    returnHome(event.clientX - grabX, event.clientY - grabY);
  }

  function cancel(event) {
    if (drag.current?.id !== event.pointerId) return;
    drag.current = null;
    setMotion(null);
  }

  return <>
    <button ref={home} type="button" className="composer-avatar-spot" aria-label="Drag the composer avatar"
      title="Drag me" onPointerDown={lift} onPointerMove={move} onPointerUp={drop}
      onPointerCancel={cancel} onLostPointerCapture={cancel}
      onClick={(event) => {
        if (event.detail !== 0) return;
        const { x, y } = position(event.currentTarget);
        returnHome(x, Math.max(16, y - 64));
      }}>
      {!motion && <Sprite pose="rest" />}
    </button>
    {motion && createPortal(
      <span ref={floating} className={`composer-avatar-floating is-${motion.pose}`}
        style={{ transform: translate(motion.x, motion.y) }} aria-hidden="true">
        <Sprite pose={motion.pose} />
      </span>, document.body,
    )}
  </>;
}
