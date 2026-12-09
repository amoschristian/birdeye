import type { ErrorEvent, ErrorGroup } from '../../types';
import { formatRelativeTime } from '../../utils/time';
import { countFor, endpointLabel, sourceLabel, type ErrorRange } from '../../utils/errors';

interface Props {
  group: ErrorGroup;
  events: ErrorEvent[] | null;
  range: ErrorRange;
  onBack: () => void;
  onSelectEvent: (event: ErrorEvent) => void;
}

/**
 * One group: every occurrence inside the selected window, newest first. The
 * list scrolls instead of paging — the whole window is already in memory.
 * Each row is the real mail, so the detail under a row is the error as it
 * actually happened, not the group's sample.
 */
export function ErrorDetailScreen({ group, events, range, onBack, onSelectEvent }: Props) {
  const count = countFor(group, range);
  const background = group.endpoint.startsWith('(');
  // Title and meta must not repeat the same sentence: for a logged error the
  // signature *is* the message.
  const meta = [
    group.sample_value && group.sample_value !== group.exception_type ? group.sample_value : '',
    group.sample_culprit || '',
    group.environments.join(', '),
  ].filter(Boolean) as string[];

  return (
    <section class="screen" aria-label={`${group.exception_type} at ${group.endpoint}`}>
      <header class="screen__head">
        <button type="button" class="btn btn--sm" onClick={onBack}>
          ‹ Back
        </button>
        <span class="screen__title">
          {background ? group.exception_type : endpointLabel(group)}
        </span>
        <span class="screen__count">{count.toLocaleString()} in {range}</span>

        <span class="spacer" />

        <span class={'err__sev-chip err__sev-chip--' + group.severity}>{group.severity}</span>
        <span class={'err__src err__src--' + group.source}>{sourceLabel(group.source)}</span>
      </header>

      <div class={'detail-head detail-head--' + group.severity}>
        <span class="detail-head__title">
          {background ? group.sample_culprit || group.exception_type : group.exception_type}
        </span>
        <span class="detail-head__meta">
          {meta.length > 0 ? meta.join(' · ') : 'no request'}
        </span>
      </div>

      <div class="err-list" role="list">
        {!events ? (
          <div class="empty">Loading occurrences…</div>
        ) : events.length === 0 ? (
          <div class="empty">No occurrences stored in this window</div>
        ) : (
          events.map((event) => (
            <div class="row row--error row--occurrence" role="listitem" key={event.id}>
              <button
                type="button"
                class="row__main err__occ"
                onClick={() => onSelectEvent(event)}
                aria-label={`Occurrence at ${new Date(event.received_at * 1000).toLocaleString()}`}
              >
                <span class={'err__sev err__sev--' + event.severity} aria-hidden="true" />
                <span class="row__time err__occ-time">{formatRelativeTime(event.received_at)}</span>
                <span class="err__env">{event.environment || '—'}</span>
                <span class="err__occ-value">{event.exception_value || event.exception_type}</span>
                <span class="err__chevron" aria-hidden="true">›</span>
              </button>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
