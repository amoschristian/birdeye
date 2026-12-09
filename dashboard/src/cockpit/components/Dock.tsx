import type { SpotifyState } from '../../types';
import { Marquee } from './Marquee';
import { SpotifyArt } from './SpotifyArt';

export type Screen = 'home' | 'traffic' | 'rooms' | 'plan' | 'payroll' | 'errors';

interface Props {
  screen: Screen;
  onSelect: (screen: Screen) => void;
  planCount: number;
  payrollCount: number;
  errorCount: number;
  hasRooms: boolean;
  roomCount: number;
  muted: boolean;
  onToggleMute: () => void;
  spotify: SpotifyState | null;
  mediaOpen: boolean;
  onMedia: () => void;
}

export function Dock({
  screen,
  onSelect,
  planCount,
  payrollCount,
  errorCount,
  hasRooms,
  roomCount,
  muted,
  onToggleMute,
  spotify,
  mediaOpen,
  onMedia,
}: Props) {
  const nowPlaying = spotify && spotify.available && spotify.title ? spotify : null;
  const nowLabel = nowPlaying
    ? [nowPlaying.artist, nowPlaying.title].filter(Boolean).join(' — ')
    : '';

  return (
    <nav class="dock" aria-label="Screens">
      <button
        type="button"
        class={'dock__btn ' + (screen === 'home' ? 'is-active' : '')}
        onClick={() => onSelect('home')}
      >
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M3 10.5 12 3l9 7.5" />
          <path d="M5 9.5V21h14V9.5" />
        </svg>
        <span class="dock__label">Home</span>
      </button>

      {hasRooms && (
        <button
          type="button"
          class={'dock__btn ' + (screen === 'rooms' ? 'is-active' : '')}
          onClick={() => onSelect('rooms')}
        >
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <polygon points="12 2 2 7 12 12 22 7 12 2" />
            <polyline points="2 17 12 22 22 17" />
            <polyline points="2 12 12 17 22 12" />
          </svg>
          <span class="dock__label">
            CI/CD {roomCount > 0 && <span class="dock__count">{roomCount}</span>}
          </span>
        </button>
      )}

      <button
        type="button"
        class={'dock__btn ' + (screen === 'plan' ? 'is-active' : '')}
        onClick={() => onSelect('plan')}
      >
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
          <line x1="16" y1="2" x2="16" y2="6" />
          <line x1="8" y1="2" x2="8" y2="6" />
          <line x1="3" y1="10" x2="21" y2="10" />
        </svg>
        <span class="dock__label">
          Flight plan {planCount > 0 && <span class="dock__count">{planCount}</span>}
        </span>
      </button>

      <button
        type="button"
        class={'dock__btn ' + (screen === 'payroll' ? 'is-active' : '')}
        onClick={() => onSelect('payroll')}
      >
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <circle cx="6" cy="6" r="2.5" />
          <circle cx="6" cy="18" r="2.5" />
          <circle cx="18" cy="12" r="2.5" />
          <path d="M6 8.5v7" />
          <path d="M8.5 6h4a3 3 0 0 1 3 3v.5" />
          <path d="M8.5 18h4a3 3 0 0 0 3-3v-.5" />
        </svg>
        <span class="dock__label">
          Payroll {payrollCount > 0 && <span class="dock__count">{payrollCount}</span>}
        </span>
      </button>

      <button
        type="button"
        class={'dock__btn ' + (screen === 'errors' ? 'is-active' : '')}
        onClick={() => onSelect('errors')}
      >
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
          <line x1="12" y1="9" x2="12" y2="13" />
          <line x1="12" y1="17" x2="12.01" y2="17" />
        </svg>
        <span class="dock__label">
          Errors {errorCount > 0 && <span class="dock__count dock__count--alert">{errorCount}</span>}
        </span>
      </button>

      <button
        type="button"
        class={'dock__btn dock__media ' + (mediaOpen ? 'is-open' : '')}
        aria-expanded={mediaOpen}
        aria-controls="media-popup"
        onClick={onMedia}
      >
        <span class="dock__thumb">
          <SpotifyArt url={nowPlaying ? nowPlaying.artUrl : ''} size="thumb" />
        </span>
        <span class="dock__label dock__label--track">
          {nowLabel ? <Marquee text={nowLabel} /> : 'Media'}
        </span>
      </button>

      <button
        type="button"
        class={'dock__mute ' + (muted ? 'is-muted' : '')}
        aria-pressed={muted}
        onClick={onToggleMute}
      >
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
          <line x1="22" y1="9" x2="16" y2="15" />
          <line x1="16" y1="9" x2="22" y2="15" />
        </svg>
        <span>{muted ? 'Muted' : 'Mute'}</span>
      </button>
    </nav>
  );
}
