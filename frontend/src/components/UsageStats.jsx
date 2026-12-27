import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';

const WEEKS = 53;
const count = new Intl.NumberFormat();
const short = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 });
const monthName = new Intl.DateTimeFormat(undefined, { month: 'short' });
const dayName = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });

// The backend's day keys are this computer's local dates.
const keyOf = (date) => [date.getFullYear(), date.getMonth() + 1, date.getDate()]
  .map((part) => String(part).padStart(2, '0')).join('-');

/* The last year, oldest first, ending today, starting on a Sunday. A day's level
 * is the quarter of the busy days it falls in, so one huge day can't wash out
 * all the others. */
function calendar(days) {
  const byDay = new Map(days.map((day) => [day.day, day]));
  const busy = days.map((day) => day.prompt + day.output).sort((a, b) => a - b);
  const quarters = [0.25, 0.5, 0.75].map((q) => busy[Math.floor(q * (busy.length - 1))]);
  const today = new Date();
  today.setHours(12, 0, 0, 0);
  const date = new Date(today);
  date.setDate(date.getDate() - date.getDay() - (WEEKS - 1) * 7);
  const cells = [];
  while (date <= today) {
    const { prompt = 0, output = 0 } = byDay.get(keyOf(date)) ?? {};
    const total = prompt + output;
    const level = total ? 1 + quarters.filter((edge) => total > edge).length : 0;
    cells.push({ key: keyOf(date), date: new Date(date), prompt, output, total, level });
    date.setDate(date.getDate() + 1);
  }
  return cells;
}

export default function UsageStats() {
  const [days, setDays] = useState(null);
  const [unavailable, setUnavailable] = useState(false);
  const scroller = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const next = await api.usage(controller.signal);
        if (controller.signal.aborted) return;
        setDays(next.days);
        setUnavailable(false);
      } catch {
        if (controller.signal.aborted) return;
        setUnavailable(true);
      }
      timer = setTimeout(refresh, 5000);
    }
    refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);

  // A narrow window starts at the newest weeks.
  const loaded = days !== null;
  useEffect(() => {
    if (scroller.current) scroller.current.scrollLeft = scroller.current.scrollWidth;
  }, [loaded]);

  if (!loaded) {
    return <p className="hint usage" role="status">{unavailable ? 'Token usage is unavailable. Retrying…' : 'Loading token usage…'}</p>;
  }

  const cells = calendar(days);
  const total = days.reduce((sum, day) => sum + day.prompt + day.output, 0);
  const today = cells[cells.length - 1].total;
  const months = cells.filter((cell, index) => index % 7 === 0)
    .map((cell, week) => ({ week, month: cell.date.getMonth(), date: cell.date }))
    // The first column's month is left out when the next one would overprint it.
    .filter((item, at, weeks) => (at === 0 ? weeks[2]?.month === item.month : weeks[at - 1].month !== item.month));

  return (
    <section className="usage" aria-label="Token usage">
      <div className="stats-heading">
        <div>
          <h3 title={`${count.format(total)} tokens`}>{short.format(total)} tokens processed</h3>
          <p className="hint">All chats, read and written. Cached text isn't counted again.</p>
        </div>
        <span className="hint">{short.format(today)} today</span>
      </div>
      <div className="usage-scroll" ref={scroller}>
        <div className="usage-grid" role="img" aria-label={`Tokens per day over the last year. ${count.format(today)} today.`}>
          {months.map(({ week, date }) => (
            <span key={week} className="usage-month" style={{ gridColumn: week + 1 }}>{monthName.format(date)}</span>
          ))}
          {cells.map((cell, index) => (
            <span key={cell.key} className="usage-day" data-level={cell.level}
              style={{ gridColumn: Math.floor(index / 7) + 1, gridRow: (index % 7) + 2 }}
              title={`${dayName.format(cell.date)}: ${count.format(cell.total)} tokens${cell.total
                ? ` (${count.format(cell.prompt)} read, ${count.format(cell.output)} written)` : ''}`} />
          ))}
        </div>
      </div>
      <div className="usage-legend hint" aria-hidden="true">
        <span>Less</span>
        {[0, 1, 2, 3, 4].map((level) => <span key={level} className="usage-day" data-level={level} />)}
        <span>More</span>
      </div>
    </section>
  );
}
