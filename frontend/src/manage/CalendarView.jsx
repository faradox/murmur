import { useEffect, useState } from "react";
import { api } from "../shared/api.js";
import { formatDuration } from "../shared/format.js";

function pad(n) {
  return String(n).padStart(2, "0");
}

export function currentMonth() {
  const now = new Date();
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}`;
}

function shiftMonth(month, delta) {
  const [year, mon] = month.split("-").map(Number);
  const date = new Date(year, mon - 1 + delta, 1);
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}`;
}

// Monday-first grid of the month, padded with nulls.
function monthCells(month) {
  const [year, mon] = month.split("-").map(Number);
  const offset = (new Date(year, mon - 1, 1).getDay() + 6) % 7;
  const days = new Date(year, mon, 0).getDate();
  const cells = Array(offset).fill(null);
  for (let day = 1; day <= days; day++) cells.push(`${month}-${pad(day)}`);
  while (cells.length % 7) cells.push(null);
  return cells;
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

// Days are the recording's local day in the timezone it was recorded in.
export default function CalendarView({ month, onMonth, onDay }) {
  const [days, setDays] = useState({});
  const [error, setError] = useState(null);
  const today = (() => {
    const now = new Date();
    return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  })();

  useEffect(() => {
    let active = true;
    setError(null);
    api
      .calendar(month)
      .then((res) => active && setDays(res.days))
      .catch((e) => active && setError(e.message));
    return () => {
      active = false;
    };
  }, [month]);

  const [year, mon] = month.split("-").map(Number);
  const title = new Date(year, mon - 1, 1).toLocaleDateString(undefined, { month: "long", year: "numeric" });
  const total = Object.values(days).reduce((sum, d) => sum + d.count, 0);

  return (
    <section>
      <div className="section-head">
        <h2>
          {title}
          <span className="muted">
            {" "}
            · {total} {total === 1 ? "note" : "notes"}
          </span>
        </h2>
        <div className="month-nav">
          <button type="button" className="ghost" onClick={() => onMonth(shiftMonth(month, -1))}>
            ‹
          </button>
          <button type="button" className="ghost" onClick={() => onMonth(currentMonth())}>
            Today
          </button>
          <button type="button" className="ghost" onClick={() => onMonth(shiftMonth(month, 1))}>
            ›
          </button>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      <div className="calendar">
        {WEEKDAYS.map((name) => (
          <div key={name} className="weekday">
            {name}
          </div>
        ))}
        {monthCells(month).map((day, index) => {
          if (!day) return <div key={`pad-${index}`} className="day pad" />;
          const entry = days[day];
          return (
            <button
              key={day}
              type="button"
              className={`day${entry ? " has" : ""}${day === today ? " today" : ""}`}
              disabled={!entry}
              onClick={() => onDay(day)}
            >
              <span className="day-number">{Number(day.slice(8))}</span>
              {entry && (
                <span className="day-info">
                  <strong>{entry.count}</strong>
                  <span>{formatDuration(entry.duration_ms)}</span>
                </span>
              )}
            </button>
          );
        })}
      </div>
    </section>
  );
}
