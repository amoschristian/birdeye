import type { PayrollChange } from '../../types';
import { groupAuthors, repoName, type PayrollGroup } from '../../utils/payrollGroups';
import { formatRelativeTime } from '../../utils/time';

interface Props {
  group: PayrollGroup;
  onBack: () => void;
  onOpen: (change: PayrollChange) => void;
}

/**
 * One ticket, one row per repository. A ticket usually spans yuvohub and
 * yuvo-web, so the board cannot decide for the user which half to open — this
 * is where both halves are offered, each as its own tap target.
 */
export function PayrollDetailScreen({ group, onBack, onOpen }: Props) {
  const updated = Date.parse(group.updated_on) / 1000 || group.primary.created_at;
  const authors = groupAuthors(group);

  return (
    <section class="screen" aria-label={`${group.ticket ?? 'Argus change'} detail`}>
      <header class="screen__head">
        <button type="button" class="btn btn--sm" onClick={onBack}>
          ‹ Back
        </button>
        <span class="screen__title">{group.ticket ?? 'Change'}</span>
        <span class="screen__count">{group.changes.length} pull request{group.changes.length === 1 ? '' : 's'}</span>

        <span class="spacer" />
      </header>

      <div class="detail-head">
        <span class="detail-head__title">{group.title}</span>
        <span class="detail-head__meta">
          {authors.length > 0 ? `by ${authors.join(', ')} · ` : ''}
          updated {formatRelativeTime(updated)}
        </span>
      </div>

      <div class="rows">
        {group.changes.map((change) => (
          <div class="row row--payroll" key={change.id}>
            <button
              type="button"
              class="row__main"
              onClick={() => onOpen(change)}
              aria-label={`Open ${repoName(change.repo)} pull request ${change.pr_id} on the main screen`}
            >
              <span class="pay__ticket">{repoName(change.repo)}</span>

              <span class="pay__body">
                <span class="pay__title">
                  #{change.pr_id} · {change.source_branch} → {change.destination_branch}
                  {change.author && (
                    <span class="pay__author"> · by {change.author}</span>
                  )}
                </span>
                <span class="pay__chips">
                  <span class="pay__chip">{change.file_count} files</span>
                  {change.reason === 'jev' && change.jev_payroll !== null && (
                    <span class="pay__chip pay__chip--model">
                      model {change.jev_payroll.toFixed(2)}
                    </span>
                  )}
                  {change.matched_paths[0] && (
                    <span class="pay__chip pay__chip--quiet pay__chip--path">
                      {change.matched_paths[0]}
                    </span>
                  )}
                  {change.matched_paths.length === 0 && change.matched_terms.length > 0 && (
                    <span class="pay__chip pay__chip--quiet">{change.matched_terms.join(', ')}</span>
                  )}
                </span>
              </span>

              <span class="row__time">Open ›</span>
            </button>
          </div>
        ))}
      </div>
    </section>
  );
}
