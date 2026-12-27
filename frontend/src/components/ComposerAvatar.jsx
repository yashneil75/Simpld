import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import AvatarArt from './AvatarArt.jsx';
import { draftAct, hatFor } from './avatarMood.js';

/* The character on the message box. It acts out what the model is doing (`activity`,
 * from avatarMood.js), and can be poked, petted, shaken, dragged and dropped. */

const SLEEP_AFTER = 120_000;
const WHIMS = ['juggling', 'butterfly', 'music', 'hello', 'cool'];
const KONAMI = ['arrowup', 'arrowup', 'arrowdown', 'arrowdown', 'arrowleft', 'arrowright', 'arrowleft', 'arrowright', 'b', 'a'];
// Room above the avatar for the parachute.
const HEADROOM = 28;

// Counts quick changes of direction: petting it, or shaking it while it is held.
function countTurns(wiggle, x) {
  const now = performance.now();
  const step = x - (wiggle.x ?? x);
  if (Math.abs(step) < 4 && wiggle.x != null) return 0;
  const way = Math.sign(step);
  if (way && wiggle.way && way !== wiggle.way) wiggle.turns.push(now);
  wiggle.turns = wiggle.turns.filter((time) => now - time < 1500);
  wiggle.x = x;
  wiggle.way = way || wiggle.way;
  return wiggle.turns.length;
}
const stillness = () => ({ x: null, way: 0, turns: [] });

const translate = (x, y) => `translate3d(${x}px, ${y}px, 0)`;
const position = (element) => {
  const { left: x, top: y } = element.getBoundingClientRect();
  return { x, y };
};

// Where the pointer has carried the avatar, kept inside the window.
function carried(event, { grabX, grabY, width, height }) {
  const within = (value, min, max) => Math.max(min, Math.min(value, max));
  return {
    x: within(event.clientX - grabX, 0, window.innerWidth - width),
    y: within(event.clientY - grabY, HEADROOM, window.innerHeight - height),
  };
}

export default function ComposerAvatar({ activity = 'idle', draft = '', feeding = false }) {
  const home = useRef(null);
  const floating = useRef(null);
  const drag = useRef(null);
  const wiggle = useRef(stillness());
  const pokes = useRef([]);
  const previous = useRef(activity);
  const [motion, setMotion] = useState(null);
  // A short act that plays over the others: { act, ms }.
  const [moment, setMoment] = useState(null);
  const [asleep, setAsleep] = useState(false);
  const [golden, setGolden] = useState(() => {
    try { return localStorage.getItem('simpld.goldenAvatar') === 'yes'; } catch { return false; }
  });
  const play = (act, ms) => setMoment({ act, ms });

  useEffect(() => {
    if (!moment) return undefined;
    const timer = setTimeout(() => setMoment(null), moment.ms);
    return () => clearTimeout(timer);
  }, [moment]);

  // An answer just ended: keep its last feeling a little longer, or cheer.
  useEffect(() => {
    const before = previous.current;
    previous.current = activity;
    if (activity !== 'idle') { setMoment(null); return; }
    if (['idle', 'loading', 'stopping', 'oops'].includes(before)) return;
    const feelings = ['party', 'love', 'sorry', 'laughing', 'idea', 'music', 'space', 'cooking', 'cat'];
    play(feelings.includes(before) ? before : 'done', 2800);
  }, [activity]);

  // With nothing to do: look at the pointer, now and then do something, fall asleep.
  const resting = activity === 'idle' && !draft && !motion && !feeding;
  useEffect(() => {
    if (!resting) { setAsleep(false); return undefined; }
    let seen = Date.now();
    let sleeping = false;
    let frame = 0;
    const wake = () => {
      seen = Date.now();
      if (!sleeping) return;
      sleeping = false;
      setAsleep(false);
      play('awake', 1100);
    };
    const look = (event) => {
      wake();
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (!home.current) return;
        const { x, y } = position(home.current);
        const dx = event.clientX - x - 20;
        const dy = event.clientY - y - 12;
        const far = Math.max(Math.hypot(dx, dy), 60);
        home.current.style.setProperty('--gaze-x', `${Math.round(dx / far)}px`);
        home.current.style.setProperty('--gaze-y', `${Math.round(dy / far)}px`);
      });
    };
    const timer = setInterval(() => {
      if (document.hidden || sleeping) return;
      if (Date.now() - seen > SLEEP_AFTER) { sleeping = true; setAsleep(true); }
      else if (Math.random() < 0.1) setMoment((now) => now ?? { act: WHIMS[Math.floor(Math.random() * WHIMS.length)], ms: 6000 });
    }, 5000);
    window.addEventListener('pointermove', look);
    window.addEventListener('keydown', wake);
    return () => {
      clearInterval(timer);
      cancelAnimationFrame(frame);
      window.removeEventListener('pointermove', look);
      window.removeEventListener('keydown', wake);
    };
  }, [resting]);

  // The Konami code turns it to gold, and back.
  useEffect(() => {
    let at = 0;
    const onKey = (event) => {
      const key = event.key.toLowerCase();
      at = key === KONAMI[at] ? at + 1 : key === 'arrowup' ? Math.min(at, 2) || 1 : 0;
      if (at < KONAMI.length) return;
      at = 0;
      setGolden((now) => {
        try { localStorage.setItem('simpld.goldenAvatar', now ? 'no' : 'yes'); } catch { /* Storage may be unavailable. */ }
        return !now;
      });
      play('party', 4000);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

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
    animation.onfinish = () => {
      setMotion(null);
      if (motion.shaken) play('dizzy', 2800);
    };
    return () => {
      animation.onfinish = null;
      animation.cancel();
    };
  }, [motion]);

  function lift(event) {
    if (event.button !== 0 || !event.isPrimary || drag.current) return;
    const { x, y } = position(event.currentTarget);
    drag.current = { id: event.pointerId, grabX: event.clientX - x, grabY: event.clientY - y,
      startX: event.clientX, startY: event.clientY, moved: false, shaken: false,
      width: event.currentTarget.offsetWidth, height: event.currentTarget.offsetHeight };
    wiggle.current = stillness();
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function move(event) {
    if (!drag.current) {
      if (!motion && countTurns(wiggle.current, event.clientX) >= 4) {
        wiggle.current = stillness();
        play('love', 2600);
      }
      return;
    }
    if (drag.current.id !== event.pointerId) return;
    if (!drag.current.moved && Math.hypot(event.clientX - drag.current.startX, event.clientY - drag.current.startY) < 4) return;
    drag.current.moved = true;
    if (countTurns(wiggle.current, event.clientX) >= 5) drag.current.shaken = true;
    setMotion({ ...carried(event, drag.current), pose: 'dragged' });
  }

  // One poke tickles; quick ones make it dizzy, then start a disco.
  function poke() {
    const now = performance.now();
    pokes.current = [...pokes.current.filter((time) => now - time < 4000), now];
    const count = pokes.current.length;
    if (count >= 10) { pokes.current = []; play('dance', 7000); }
    else if (count >= 5) play('dizzy', 2200);
    else play('poked', 700 + count);
  }

  function returnHome(x, y, shaken = false) {
    const destination = position(home.current);
    if (Math.hypot(destination.x - x, destination.y - y) < 3 || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setMotion(null);
      if (shaken) play('dizzy', 2800);
      return;
    }
    const pose = y > destination.y ? 'rocket' : y < destination.y ? 'parachute' : 'rest';
    setMotion({ x, y, destination, pose, shaken });
  }

  function drop(event) {
    if (drag.current?.id !== event.pointerId) return;
    const { moved, shaken } = drag.current;
    const { x, y } = carried(event, drag.current);
    drag.current = null;
    if (moved) returnHome(x, y, shaken);
    else poke();
  }

  function cancel(event) {
    if (drag.current?.id !== event.pointerId) return;
    drag.current = null;
    setMotion(null);
  }

  const act = moment?.act ?? (feeding ? 'hungry' : activity !== 'idle' ? activity : draftAct(draft) ?? (asleep ? 'sleeping' : 'idle'));
  const look = { hat: hatFor(), golden };

  return <>
    <button ref={home} type="button" className="composer-avatar-spot" aria-label="Drag the composer avatar"
      title="Drag me" onPointerDown={lift} onPointerMove={move} onPointerUp={drop}
      onPointerCancel={cancel} onLostPointerCapture={cancel}
      onClick={(event) => {
        if (event.detail !== 0) return;
        const { x, y } = position(event.currentTarget);
        returnHome(x, Math.max(HEADROOM, y - 90));
      }}>
      {!motion && <AvatarArt key={`${act}${moment?.ms ?? ''}`} act={act} {...look} />}
    </button>
    {motion && createPortal(
      <span ref={floating} className="composer-avatar-floating"
        style={{ transform: translate(motion.x, motion.y) }} aria-hidden="true">
        <AvatarArt act={motion.pose === 'rest' ? 'idle' : motion.pose} {...look} />
      </span>, document.body,
    )}
  </>;
}
