import type { MonitorData, SpotifyState } from '../../types';

interface Props {
  spotify: SpotifyState | null;
  monitor: MonitorData | null;
  mediaOpen: boolean;
  onMedia: () => void;
}

function Meter({ label, value }: { label: string; value?: number }) {
  const percent = Math.max(0, Math.min(100, value ?? 0));
  const lit = value === undefined ? 0 : Math.round((percent / 100) * 8);

  return (
    <span class="meter">
      <span>{label}</span>
      <span class="meter__value">
        {value === undefined ? '—' : Math.round(percent) + '%'}
      </span>
      <span class="meter__bar" aria-hidden="true">
        {Array.from({ length: 8 }, (_, index) => (
          <i
            key={index}
            class={
              index >= lit
                ? ''
                : percent >= 60 && index === lit - 1
                  ? 'warn'
                  : 'on'
            }
          />
        ))}
      </span>
    </span>
  );
}

export function Strip({
  spotify,
  monitor,
  mediaOpen,
  onMedia,
}: Props) {
  const nowPlaying = spotify && spotify.available && spotify.title ? spotify : null;
  const trackText = nowPlaying
    ? [nowPlaying.artist, nowPlaying.title].filter(Boolean).join(' — ')
    : spotify === null
      ? 'Connecting…'
      : !spotify.available
        ? 'Audio offline'
        : 'Nothing playing';

  return (
    <footer class="strip" aria-label="Now playing and system monitor">
      <button
        type="button"
        class="now"
        aria-expanded={mediaOpen}
        aria-controls="media-popup"
        aria-label={nowPlaying ? `Now playing: ${trackText}. Open media controls` : trackText + '. Open media controls'}
        onClick={onMedia}
      >
        <span class="now__art" aria-hidden="true">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M9 18V5l10-2v13" />
            <circle cx="6" cy="18" r="3" />
            <circle cx="16" cy="16" r="3" />
          </svg>
        </span>
        <span class="now__label">Now playing</span>
        <span class="now__track">{trackText}</span>
      </button>

      <div class="meters" role="group" aria-label="System monitor">
        <Meter label="CPU" value={monitor?.cpu} />
        <Meter label="RAM" value={monitor?.ram.percent} />
      </div>
    </footer>
  );
}
