import { useEffect, useMemo, useState } from 'preact/hooks';
import type { CalendarEvent } from '../../types';
import { clockTime } from '../helpers';

interface Props {
  events: CalendarEvent[];
}

function relativeIn(startSeconds: number, nowMs: number): string {
  const diffMs = startSeconds * 1000 - nowMs;
  if (diffMs <= 0) return 'now';
  const minutes = Math.max(1, Math.round(diffMs / 60000));
  if (minutes < 60) return `in ${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest > 0 ? `in ${hours}h ${rest}m` : `in ${hours}h`;
}

export function ScheduleMarquee({ events }: Props) {
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [holding, setHolding] = useState(false);

  useEffect(() => {
    const interval = setInterval(() => setNowMs(Date.now()), 30000);
    return () => clearInterval(interval);
  }, []);

  const todayEvents = useMemo(() => {
    const now = new Date(nowMs);
    const dayStart = new Date(now);
    dayStart.setHours(0, 0, 0, 0);
    const dayEnd = new Date(now);
    dayEnd.setHours(23, 59, 59, 999);
    const startMs = dayStart.getTime();
    const endMs = dayEnd.getTime();

    return events
      .filter((event) => {
        const eventStart = event.start * 1000;
        return eventStart >= startMs && eventStart <= endMs && event.end * 1000 > nowMs;
      })
      .sort((a, b) => a.start - b.start);
  }, [events, nowMs]);

  if (todayEvents.length === 0) return null;

  const items = todayEvents.map((event) => {
    const location = (event.location ?? '').trim();
    return {
      id: `${event.id}-${event.start}`,
      time: clockTime(event.start),
      datetime: new Date(event.start * 1000).toISOString(),
      title: location ? `${event.summary} · ${location}` : event.summary,
      rel: relativeIn(event.start, nowMs),
    };
  });

  const renderGroup = (clone: boolean) => (
    <ul
      class={'schedule__group' + (clone ? ' schedule__group--clone' : '')}
      aria-hidden="true"
    >
      {items.map((item) => (
        <li class="sched__item" key={(clone ? 'clone-' : '') + item.id}>
          <time class="sched__time" datetime={item.datetime}>
            {item.time}
          </time>
          <span class="sched__title">{item.title}</span>
          <span class="sched__rel">{item.rel}</span>
        </li>
      ))}
    </ul>
  );

  return (
    <section
      class={'schedule' + (holding ? ' is-holding' : '')}
      aria-labelledby="schedule-h"
      onPointerDown={() => setHolding(true)}
      onPointerUp={() => setHolding(false)}
      onPointerCancel={() => setHolding(false)}
      onPointerLeave={() => setHolding(false)}
    >
      <h2 class="sr-only" id="schedule-h">
        Schedule for the rest of today
      </h2>
      <ul class="sr-only">
        {items.map((item) => (
          <li key={'sr-' + item.id}>
            <time datetime={item.datetime}>{item.time}</time> {item.title}, {item.rel}
          </li>
        ))}
      </ul>

      <span class="schedule__label" aria-hidden="true">
        SCHEDULE
      </span>

      <div class="schedule__viewport" aria-hidden="true">
        <div class="schedule__track">
          {renderGroup(false)}
          {renderGroup(true)}
        </div>
      </div>
    </section>
  );
}
