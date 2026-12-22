import { useEffect, useState } from 'preact/hooks';
import type { CalendarEvent } from '../../types';
import { clockTime, pad } from '../helpers';
import { ScheduleMarquee } from './ScheduleMarquee';

export type Condition = 'red' | 'warn' | 'ok';

interface Props {
  events: CalendarEvent[];
  connected: boolean;
  chatUnseen: number;
  soundMuted: boolean;
  onWorkspace: (workspace: number) => void;
  onToggleSoundMute: () => void;
}

export function StatusBar({
  events,
  connected,
  chatUnseen,
  soundMuted,
  onWorkspace,
  onToggleSoundMute,
}: Props) {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const interval = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(interval);
  }, []);

  const nowMs = now.getTime();
  const ongoing = events
    .filter((event) => event.start * 1000 <= nowMs && nowMs < event.end * 1000)
    .sort((a, b) => a.start - b.start)[0];

  return (
    <header class="status">
      <div class="status__left">
        <button
          type="button"
          class="ws__btn"
          onClick={() => onWorkspace(1)}
          title="Switch to workspace 1"
          aria-label="Switch to workspace 1"
        >
          WORK
        </button>

        <span class="status__clock mono">
          {pad(now.getHours())}:{pad(now.getMinutes())}
        </span>

        {!connected && <span class="status__item status__item--alert">OFFLINE</span>}
      </div>

      {ongoing && (
        <span class="next-event is-now" role="status">
          <span class="next-event__label">Now</span>
          <span class="next-event__time">until {clockTime(ongoing.end)}</span>
          <span class="next-event__name">{ongoing.summary}</span>
        </span>
      )}

      <ScheduleMarquee events={events} />

      <div class="status__right">
        {chatUnseen > 0 && (
          <p class="unseen" role="status" aria-live="polite">
            <span class="unseen__dot" aria-hidden="true" />
            <b>{chatUnseen}</b> chat unseen
          </p>
        )}
        <button
          type="button"
          class="icon-btn"
          aria-pressed={soundMuted}
          aria-label={soundMuted ? 'Unmute sounds' : 'Mute sounds'}
          title={soundMuted ? 'Unmute sounds' : 'Mute sounds'}
          onClick={onToggleSoundMute}
        >
          {soundMuted ? (
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" />
              <path d="M10.3 21a1.9 1.9 0 0 0 3.4 0" />
              <line x1="3" y1="3" x2="21" y2="21" />
            </svg>
          ) : (
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" />
              <path d="M10.3 21a1.9 1.9 0 0 0 3.4 0" />
            </svg>
          )}
        </button>
      </div>
    </header>
  );
}
