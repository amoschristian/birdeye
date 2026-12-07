import type { PayrollChange } from '../../types';
import { formatRelativeTime } from '../../utils/time';
import { pageSlice, payrollReason } from '../helpers';
import { Pager } from './Pager';

interface Props {
  changes: PayrollChange[];
  page: number;
  onPage: (page: number) => void;
  onOpen: (change: PayrollChange) => void;
  onAck: (id: number) => void;
  onAckAll: () => void;
}

const PER_PAGE = 4;

/**
 * The payroll board: every pull request the tracker matched, newest first,
 * unacknowledged before acknowledged. A row leaves the top half only when
 * the user acknowledges it, so a merged change cannot scroll away unseen.
 */
export function PayrollScreen({ changes, page, onPage, onOpen, onAck, onAckAll }: Props) {
  const unseen = changes.filter((change) => !change.seen);
  const slice = pageSlice(changes, page, PER_PAGE);

  // Acknowledging the last unread row is a normal state, not an empty board:
  // the history stays, so this screen never closes itself.
  const seenAll = changes.length > 0 && unseen.length === 0;

  return (
    <section class="screen" aria-label="Payroll changes">
      <header class="screen__head">
        <span class="screen__title">Payroll changes</span>
        <span class="screen__count">
          {unseen.length} new · {changes.length} tracked
        </span>

        <span class="spacer" />

        <Pager page={slice.page} pages={slice.pages} onChange={onPage} />

        <button
          type="button"
          class="btn btn--sm"
          disabled={seenAll}
          onClick={onAckAll}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <polyline points="20 6 9 17 4 12" />
          </svg>
          Ack all
        </button>
      </header>

      <div class="rows">
        {slice.items.length === 0 ? (
          <div class="empty">No payroll changes tracked yet</div>
        ) : (
          slice.items.map((change) => (
            <div
              class={'row row--payroll' + (change.seen ? ' is-read' : ' row--priority')}
              key={change.id}
            >
              <button
                type="button"
                class="row__main"
                onClick={() => onOpen(change)}
                aria-label={`Open pull request ${change.pr_id}: ${change.title}`}
              >
                <span class="pay__body">
                  <span class="pay__title">{change.title}</span>
                  <span class="pay__meta">
                    <b>#{change.pr_id}</b> {change.author} · {change.source_branch} →{' '}
                    {change.destination_branch || 'release'} · {payrollReason(change)}
                  </span>
                </span>

                <span class="row__time">{formatRelativeTime(change.created_at)}</span>
              </button>

              <button
                type="button"
                class="row__check"
                aria-label={`Acknowledge ${change.title}`}
                disabled={change.seen}
                onClick={() => onAck(change.id)}
              >
                <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <polyline points="20 6 9 17 4 12" />
                </svg>
              </button>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
