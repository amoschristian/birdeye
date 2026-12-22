import type { CalendarEvent } from '../../types';

interface Props {
  event: CalendarEvent;
  secondsLeft: number;
  soundMuted: boolean;
  onMuteForMeeting: () => void;
  onKeepCurrentSetting: () => void;
}

export function MeetingMutePrompt({ event, secondsLeft, soundMuted, onMuteForMeeting, onKeepCurrentSetting }: Props) {
  return (
    <div class="todos-backdrop">
      <div class="meeting-prompt" role="dialog" aria-modal="true" aria-labelledby="meeting-prompt-title">
        <div class="meeting-prompt__title" id="meeting-prompt-title">
          {event.summary} starts in {secondsLeft}s
        </div>
        <div class="meeting-prompt__line">{soundMuted ? 'Sound is currently muted.' : 'Sound is currently on.'}</div>
        <div class="meeting-prompt__actions">
          {soundMuted ? (
            <button type="button" class="ack-btn" onClick={onKeepCurrentSetting}>
              OK
            </button>
          ) : (
            <button type="button" class="ack-btn" onClick={onMuteForMeeting}>
              Mute for this meeting
            </button>
          )}
          <button type="button" class="ack-btn" onClick={onKeepCurrentSetting}>
            Keep current setting
          </button>
        </div>
      </div>
    </div>
  );
}
