import type { ErrorGroup, ErrorSummary, ErrorStatus } from '../../types';
import { formatRelativeTime } from '../../utils/time';
import {
  SEVERITY_ORDER,
  activeGroups,
  countFor,
  endpointLabel,
  peakDay,
  severityTotals,
  sourceLabel,
  sparkline,
  totalFor,
  trendPercent,
  type ErrorRange,
} from '../../utils/errors';

interface Props {
  groups: ErrorGroup[];
  summary: ErrorSummary | null;
  status: ErrorStatus | null;
  range: ErrorRange;
  onRange: (range: ErrorRange) => void;
  refreshing: boolean;
  onRefresh: () => void;
  onSelect: (group: ErrorGroup) => void;
}

const RANGE_LABEL: Record<ErrorRange, string> = { '24h': '24 hours', '7d': '7 days', '30d': '30 days' };
const RANGE_SHORT: Record<ErrorRange, string> = { '24h': '24H', '7d': '7D', '30d': '30D' };

/**
 * The error analytics board: analytics on the left, the group list on the
 * right. The list scrolls — there is no pager, so a new error never hides
 * behind a "next" tap on the panel.
 *
 * One row is one `endpoint + exception type` bucket, not one mail. The three
 * windows are carried in the same payload, so switching range is instant and
 * costs no round trip.
 */
export function ErrorsScreen({
  groups,
  summary,
  status,
  range,
  onRange,
  refreshing,
  onRefresh,
  onSelect,
}: Props) {
  const visible = activeGroups(groups, range);
  const total = totalFor(summary, range);
  const severity = severityTotals(summary, range);
  const groupsInWindow = summary?.groups?.[range] ?? visible.length;
  const busy = refreshing || (status?.syncing ?? false);

  const bars = sparkline(summary, range);
  const peak = Math.max(1, ...bars);
  const topDay = peakDay(summary, range);
  const rate = total / (range === '24h' ? 24 : range === '7d' ? 168 : 720);

  return (
    <section class="screen" aria-label="Error analytics">
      <header class="screen__head">
        <span class="screen__title">Errors</span>

        <span class="spacer" />

        <div class="seg" role="group" aria-label="Time range">
          {(['24h', '7d', '30d'] as ErrorRange[]).map((option) => (
            <button
              type="button"
              class={'seg__opt ' + (range === option ? 'is-active' : '')}
              key={option}
              onClick={() => onRange(option)}
            >
              {option}
            </button>
          ))}
        </div>

        <button
          type="button"
          class={'btn btn--sm btn--icon' + (busy ? ' is-busy' : '')}
          aria-label="Read mail now"
          title={status?.error ? `Last error: ${status.error}` : 'Read mail now'}
          disabled={busy}
          onClick={onRefresh}
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <polyline points="23 4 23 10 17 10" />
            <polyline points="1 20 1 14 7 14" />
            <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10" />
            <path d="M1 14l4.64 4.36A9 9 0 0 0 20.49 15" />
          </svg>
        </button>
      </header>

      <div class="err-layout">
        <aside class="err-side" aria-label="Summary">
          <div class="err-panel err-total">
            <span class="err-total__value">{total.toLocaleString()}</span>
            <span class="err-total__label">errors · {RANGE_SHORT[range]}</span>
            <span class="err-total__rate">
              {rate >= 10 ? Math.round(rate) : rate.toFixed(1)}/h
            </span>
          </div>

          <div class="err-panel">
            <span class="err-panel__title">Severity</span>
            <div class="sevbar" aria-hidden="true">
              {SEVERITY_ORDER.map((level) => {
                const count = severity[level];
                if (!count) return null;
                return (
                  <span
                    key={level}
                    class={'sevbar__seg sevbar__seg--' + level}
                    style={{ flexGrow: count }}
                    title={`${count} ${level}`}
                  />
                );
              })}
              {total === 0 && <span class="sevbar__seg sevbar__seg--empty" />}
            </div>

            <div class="sevlist">
              {SEVERITY_ORDER.map((level) => (
                <div class={'sevrow' + (severity[level] ? '' : ' is-zero')} key={level}>
                  <i class={'legend__dot legend__dot--' + level} aria-hidden="true" />
                  <span class="sevrow__label">{level}</span>
                  <b class="sevrow__count">{severity[level].toLocaleString()}</b>
                </div>
              ))}
            </div>
          </div>

          <div class="err-panel err-panel--spark">
            <span class="err-panel__title">Daily</span>
            <div class="spark spark--wide" aria-hidden="true">
              {bars.map((value, index) => (
                <i
                  key={index}
                  class={index === bars.length - 1 ? 'is-now' : ''}
                  style={{ height: `${Math.max(4, Math.round((value / peak) * 100))}%` }}
                />
              ))}
            </div>
            <span class="err-panel__note">
              {topDay
                ? `peak ${topDay.count.toLocaleString()} · ${new Date(topDay.day * 86400000).toLocaleDateString([], { month: 'short', day: 'numeric' })}`
                : 'no errors yet'}
            </span>
          </div>

          <div class="err-side__foot">
            <span>{groupsInWindow} groups</span>
            {status?.syncing ? (
              <span class="legend--sync">indexing mail…</span>
            ) : status?.last_poll_at ? (
              <span>read {formatRelativeTime(status.last_poll_at)}</span>
            ) : null}
          </div>
        </aside>

        <div class="err-list" role="list">
          {visible.length === 0 ? (
            <div class="empty">
              {busy ? 'Reading the error labels…' : `No errors in the last ${RANGE_LABEL[range]}`}
            </div>
          ) : (
            visible.map((group) => {
              const count = countFor(group, range);
              const delta = trendPercent(group, range);
              // Celery/logged errors have no request path; there the message
              // signature is the identity, so it takes the primary line instead
              // of a "(background)" label that says nothing.
              const background = group.endpoint.startsWith('(');
              const primary = background ? group.exception_type : endpointLabel(group);
              const secondary = background
                ? group.sample_culprit || 'logged error'
                : group.exception_type;

              return (
                <div class="row row--error" role="listitem" key={group.key}>
                  <button
                    type="button"
                    class="row__main err__main"
                    onClick={() => onSelect(group)}
                    aria-label={`${group.endpoint}, ${group.exception_type}, ${count} occurrences`}
                  >
                    <span class={'err__sev err__sev--' + group.severity} aria-hidden="true" />
                    <span class={'err__src err__src--' + group.source}>{sourceLabel(group.source)}</span>

                    <span class="err__body">
                      <span class="err__endpoint">{primary}</span>
                      <span class="err__meta">
                        {secondary}
                        {group.environments.length > 0 && (
                          <span class="err__envs">{group.environments.join(' · ')}</span>
                        )}
                      </span>
                    </span>

                    <span class="err__count">
                      <b>{count.toLocaleString()}</b>
                      <span>{RANGE_SHORT[range]}</span>
                    </span>

                    <span class={'err__trend' + (delta === null ? '' : delta > 0 ? ' is-up' : ' is-down')}>
                      {delta === null ? '—' : `${delta > 0 ? '+' : ''}${delta}%`}
                    </span>

                    <span class="row__time">{formatRelativeTime(group.last_seen)}</span>
                  </button>
                </div>
              );
            })
          )}
        </div>
      </div>
    </section>
  );
}
