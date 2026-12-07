import type { PayrollGroup } from '../../utils/payrollGroups';
import { closedState, groupReason, repoName } from '../../utils/payrollGroups';
import { formatRelativeTime } from '../../utils/time';
import { pageSlice } from '../helpers';
import { Pager } from './Pager';

interface Props {
  groups: PayrollGroup[];
  page: number;
  onPage: (page: number) => void;
  refreshing: boolean;
  onRefresh: () => void;
  onSelect: (group: PayrollGroup) => void;
  onAck: (group: PayrollGroup) => void;
  onAckAll: () => void;
}

const PER_PAGE = 4;

/**
 * The payroll board: one row per ticket, with every repository that ticket is
 * open in, newest and unacknowledged first. A row leaves the top half only when
 * the user acknowledges it, so a change cannot scroll away unseen.
 */
export function PayrollScreen({ groups, page, onPage, refreshing, onRefresh, onSelect, onAck, onAckAll }: Props) {
  const unseen = groups.filter((group) => !group.seen);
  const slice = pageSlice(groups, page, PER_PAGE);

  // Acknowledging the last row is a normal state, not an empty board: the
  // history stays, so this screen never closes itself.
  const seenAll = groups.length > 0 && unseen.length === 0;

  return (
    <section class="screen" aria-label="Payroll changes">
      <header class="screen__head">
        <span class="screen__title">Payroll changes</span>
        <span class="screen__count">
          {unseen.length} new · {groups.length} ticket{groups.length === 1 ? '' : 's'}
        </span>

        <span class="spacer" />

        <Pager page={slice.page} pages={slice.pages} onChange={onPage} />

        <button
          type="button"
          class={'btn btn--sm btn--icon' + (refreshing ? ' is-busy' : '')}
          aria-label="Check Bitbucket now"
          title="Check Bitbucket now"
          disabled={refreshing}
          onClick={onRefresh}
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <polyline points="23 4 23 10 17 10" />
            <polyline points="1 20 1 14 7 14" />
            <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10" />
            <path d="M1 14l4.64 4.36A9 9 0 0 0 20.49 15" />
          </svg>
        </button>

        <button type="button" class="btn btn--sm" disabled={seenAll} onClick={onAckAll}>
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
          slice.items.map((group) => {
            const reason = groupReason(group);
            const files = group.changes.reduce((total, change) => total + change.file_count, 0);
            const updated = Date.parse(group.updated_on) / 1000 || group.primary.created_at;

            return (
              <div
                class={'row row--payroll' + (group.seen ? ' is-read' : ' row--priority')}
                key={group.key}
              >
                <button
                  type="button"
                  class="row__main"
                  onClick={() => onSelect(group)}
                  aria-label={`${group.ticket ?? group.title}, ${group.changes.length} pull request${group.changes.length === 1 ? '' : 's'}`}
                >
                  <span class="pay__ticket">{group.ticket ?? '—'}</span>

                  <span class="pay__body">
                    <span class="pay__title">{group.title}</span>
                    <span class="pay__chips">
                      {group.changes.map((change) => (
                        <span class="pay__chip" key={change.id}>
                          {repoName(change.repo)} <b>#{change.pr_id}</b>
                        </span>
                      ))}
                      {group.changes.map((change) => {
                        const closed = closedState(change);
                        return closed ? (
                          <span class="pay__chip pay__chip--closed" key={change.id + '-state'}>
                            {closed}
                          </span>
                        ) : null;
                      })}
                      {reason && <span class="pay__chip pay__chip--model">{reason}</span>}
                      <span class="pay__chip pay__chip--quiet">{files} files</span>
                    </span>
                  </span>

                  <span class="row__time">{formatRelativeTime(updated)}</span>
                </button>

                <button
                  type="button"
                  class="row__check"
                  aria-label={`Acknowledge ${group.ticket ?? group.title}`}
                  disabled={group.seen}
                  onClick={() => onAck(group)}
                >
                  <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                </button>
              </div>
            );
          })
        )}
      </div>
    </section>
  );
}
