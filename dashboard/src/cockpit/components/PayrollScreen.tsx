import type { PayrollGroup } from '../../utils/payrollGroups';
import { groupAuthors, groupReason, repoName } from '../../utils/payrollGroups';
import { formatRelativeTime } from '../../utils/time';
import { pageSlice } from '../helpers';
import { Pager } from './Pager';

interface Props {
  groups: PayrollGroup[];
  page: number;
  onPage: (page: number) => void;
  onSelect: (group: PayrollGroup) => void;
}

const PER_PAGE = 4;

/**
 * The payroll board: one row per ticket, with every repository that ticket is
 * open in, newest first. The list mirrors Argus's open pull requests, so a row
 * leaves the board when the pull request is merged, declined or reclassified —
 * not when the user reads it.
 */
export function PayrollScreen({ groups, page, onPage, onSelect }: Props) {
  const slice = pageSlice(groups, page, PER_PAGE);

  return (
    <section class="screen" aria-label="Argus changes">
      <header class="screen__head">
        <span class="screen__title">Argus changes</span>
        <span class="screen__count">
          {groups.length} ticket{groups.length === 1 ? '' : 's'}
        </span>

        <span class="spacer" />

        <Pager page={slice.page} pages={slice.pages} onChange={onPage} />
      </header>

      <div class="rows">
        {slice.items.length === 0 ? (
          <div class="empty">No Argus changes tracked yet</div>
        ) : (
          slice.items.map((group) => {
            const reason = groupReason(group);
            const authors = groupAuthors(group);
            const files = group.changes.reduce((total, change) => total + change.file_count, 0);
            const updated = Date.parse(group.updated_on) / 1000 || group.primary.created_at;

            return (
              <div class="row row--payroll" key={group.key}>
                <button
                  type="button"
                  class="row__main"
                  onClick={() => onSelect(group)}
                  aria-label={`${group.ticket ?? group.title}, ${group.changes.length} pull request${group.changes.length === 1 ? '' : 's'}`}
                >
                  <span class="pay__ticket">{group.ticket ?? '—'}</span>

                  <span class="pay__body">
                    <span class="pay__title">
                      {group.title}
                      {authors.length > 0 && (
                        <span class="pay__author"> · by {authors.join(', ')}</span>
                      )}
                    </span>
                    <span class="pay__chips">
                      {group.changes.map((change) => (
                        <span class="pay__chip" key={change.id}>
                          {repoName(change.repo)} <b>#{change.pr_id}</b>
                        </span>
                      ))}
                      {reason && <span class="pay__chip pay__chip--model">{reason}</span>}
                      <span class="pay__chip pay__chip--quiet">{files} files</span>
                    </span>
                  </span>

                  <span class="row__time">{formatRelativeTime(updated)}</span>
                </button>
              </div>
            );
          })
        )}
      </div>
    </section>
  );
}
