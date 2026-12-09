import type { ErrorEvent } from '../../types';
import { parseTags, sourceLabel } from '../../utils/errors';

interface Props {
  event: ErrorEvent;
  onBack: () => void;
}

function when(seconds: number): string {
  return new Date(seconds * 1000).toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/**
 * One occurrence as it was mailed: the exception, the request that produced it,
 * the stack, and the tags the relay or Sentry attached. This is the "what
 * actually happened" end of the board — nothing here is aggregated.
 */
export function ErrorEventScreen({ event, onBack }: Props) {
  const tags = parseTags(event.tags);

  return (
    <section class="screen" aria-label="Error occurrence">
      <header class="screen__head">
        <button type="button" class="btn btn--sm" onClick={onBack}>
          ‹ Back
        </button>
        <span class="screen__title">{event.exception_type}</span>
        <span class="screen__sub">{when(event.received_at)}</span>

        <span class="spacer" />

        <span class={'err__sev-chip err__sev-chip--' + event.severity}>{event.severity}</span>
        <span class={'err__src err__src--' + event.source}>{sourceLabel(event.source)}</span>
      </header>

      <div class="plain">
        <div class="fact">
          <span class="fact__label">Message</span>
          <span class="fact__value">{event.exception_value || '—'}</span>
        </div>

        <div class="fact-row">
          <div class="fact">
            <span class="fact__label">Endpoint</span>
            <span class="fact__value fact__value--mono">{event.endpoint || '—'}</span>
          </div>
          <div class="fact">
            <span class="fact__label">Environment</span>
            <span class="fact__value fact__value--mono">{event.environment || '—'}</span>
          </div>
          <div class="fact">
            <span class="fact__label">Method</span>
            <span class="fact__value fact__value--mono">{event.http_method || '—'}</span>
          </div>
          {event.short_id && (
            <div class="fact">
              <span class="fact__label">Sentry issue</span>
              <span class="fact__value fact__value--mono">{event.short_id}</span>
            </div>
          )}
        </div>

        {event.culprit && (
          <div class="fact">
            <span class="fact__label">Culprit</span>
            <span class="fact__value fact__value--mono">{event.culprit}</span>
          </div>
        )}

        {event.request_url && (
          <div class="fact">
            <span class="fact__label">Request</span>
            <span class="fact__value fact__value--mono fact__value--wrap">{event.request_url}</span>
          </div>
        )}

        {event.traceback ? (
          <div class="fact fact--stack">
            <span class="fact__label">Stack</span>
            <pre class="stack">{event.traceback}</pre>
          </div>
        ) : (
          <div class="fact">
            <span class="fact__label">Stack</span>
            <span class="fact__value fact__value--muted">No traceback in this mail</span>
          </div>
        )}

        {tags.length > 0 && (
          <div class="fact">
            <span class="fact__label">Tags</span>
            <span class="taglist">
              {tags.map(([key, value]) => (
                <span class="tag" key={key}>
                  <b>{key}</b>
                  {value}
                </span>
              ))}
            </span>
          </div>
        )}
      </div>
    </section>
  );
}
