import type { AppConfig, ErrorGroup, Notification } from '../../types';
import { buildAppInboxes } from '../../utils/appInbox';
import { appBrandColor } from '../../utils/appVisuals';
import { messageText, notificationLabel, notificationSender } from '../../utils/conversations';
import { formatRelativeTime } from '../../utils/time';
import { repoName, unseenGroups, type PayrollGroup } from '../../utils/payrollGroups';
import { sortGroupsByCount7d } from '../../utils/errors';
import { ChannelIcon } from './ChannelIcon';

interface Props {
  apps: AppConfig[];
  notifications: Notification[];
  payrollGroups: PayrollGroup[];
  /** Payroll-scoped error groups only; the Errors screen keeps the full board. */
  payrollErrors: ErrorGroup[];
  onOpenChannel: (appId: string) => void;
  onOpenPayroll: () => void;
  onOpenChange: (group: PayrollGroup) => void;
  onOpenErrors: () => void;
  onOpenError: (group: ErrorGroup) => void;
}

/**
 * Half channels, half payroll: the two conversations the user actually works
 * in on the left, and on the right everything that can ship a payroll change —
 * open pull requests above, payroll errors below.
 */
export function HomeScreen({
  apps,
  notifications,
  payrollGroups,
  payrollErrors,
  onOpenChannel,
  onOpenPayroll,
  onOpenChange,
  onOpenErrors,
  onOpenError,
}: Props) {
  const channels = buildAppInboxes(
    notifications,
    apps.filter((app) => app.id !== 'calendar')
  );

  // Unacknowledged tickets first: they are the ones the panel exists for.
  const unseen = unseenGroups(payrollGroups);
  const latest = unseen.length > 0 ? unseen : payrollGroups;

  // All payroll errors active this week; the panel scrolls.
  const errors = sortGroupsByCount7d(payrollErrors);

  const isPayrollPath = (value: string) =>
    /payroll|payslip|payitem|pay_item|pay-item/i.test(value);

  // A frontend payroll error's endpoint is the static transaction, not the
  // module it happened in — show the file, not "/frontend-static".
  const primaryLabel = (group: ErrorGroup) => {
    if (group.endpoint.startsWith('(')) return group.exception_type;
    if (isPayrollPath(group.endpoint)) return group.endpoint;
    const file = group.sample_culprit.split('/').pop();
    return file || group.endpoint;
  };

  const secondaryLabel = (group: ErrorGroup) => {
    if (group.endpoint.startsWith('(')) return group.sample_culprit || 'logged error';
    return group.exception_type;
  };

  return (
    <section class="screen" aria-label="Home">
      <div class="home">
        <div class="channels">
          {channels.map((inbox) => {
            const app = apps.find((candidate) => candidate.id === inbox.appId);
            if (!app) return null;

            const latestMessage = inbox.unread[0] ?? null;
            // Room traffic is not this card's business — it lives in the Inbox.
            const quiet = inbox.unreadCount === 0;
            const important = inbox.importantCount > 0;
            const sender = latestMessage ? notificationSender(latestMessage) : '';
            const room = latestMessage ? notificationLabel(latestMessage) : '';
            const where = sender && sender !== room ? `${sender} / ${room}` : room;
            const brand = appBrandColor(app.id);

            return (
              <button
                type="button"
                class={
                  'channel' +
                  (quiet ? ' channel--quiet' : '') +
                  (important ? ' channel--alert' : '')
                }
                key={app.id}
                disabled={quiet}
                onClick={() => onOpenChannel(app.id)}
                aria-label={`${app.name}, ${inbox.unreadCount} unread${
                  important ? `, ${inbox.importantCount} important` : ''
                }`}
              >
                <span
                  class="channel__edge"
                  style={{ backgroundColor: important ? 'var(--alert)' : brand }}
                />

                <span class="channel__head">
                  <span class="channel__icon">
                    <ChannelIcon app={app} />
                  </span>
                  <span class="channel__name">{app.name}</span>
                  <span class="channel__time">
                    {latestMessage ? formatRelativeTime(latestMessage.created_at) : '—'}
                  </span>
                </span>

                <span class="channel__body">
                  <span class="channel__figure">
                    <span class="channel__count">{quiet ? '—' : inbox.unreadCount}</span>
                    <span class="channel__unit">{quiet ? 'clear' : 'unread'}</span>
                  </span>

                  <span class="channel__preview">
                    <span class="channel__where">
                      {latestMessage ? where || app.name : 'No messages'}
                    </span>
                    <span class="channel__msg">
                      {latestMessage ? messageText(latestMessage) : 'All quiet'}
                    </span>
                  </span>
                </span>

                <span class="channel__foot">
                  {important ? (
                    <span class="channel__flag">▲ {inbox.importantCount} important</span>
                  ) : (
                    <span class="channel__flag channel__flag--muted">
                      {quiet ? '0 unread' : `${inbox.unreadCount} new`}
                    </span>
                  )}
                  {!quiet && <span class="channel__open">Open ›</span>}
                </span>
              </button>
            );
          })}
        </div>

        <div class="home__side">
          <aside class="aside" aria-label="Payroll changes">
            <header class="aside__head">
              <span class="aside__lamp" />
              <span class="aside__title">Payroll</span>
              <span class="aside__count">{unseen.length}</span>
              <span class="spacer" />
              <button type="button" class="aside__all" onClick={onOpenPayroll}>
                All changes ›
              </button>
            </header>

            <div class="aside__list">
              {latest.length === 0 ? (
                <div class="empty">No payroll changes</div>
              ) : (
                latest.map((group) => (
                  <div class="aside__row" key={group.key}>
                    <button
                      type="button"
                      class="aside__main"
                      onClick={() => onOpenChange(group)}
                    >
                      <span class="aside__text">{group.title}</span>
                      <span class="pay__chips">
                        {group.changes.map((change) => (
                          <span class="pay__chip" key={change.id}>
                            {repoName(change.repo)} <b>#{change.pr_id}</b>
                          </span>
                        ))}
                      </span>
                    </button>
                  </div>
                ))
              )}
            </div>
          </aside>

          <aside class="aside aside--errors" aria-label="Payroll errors">
            <header class="aside__head">
              <span class="aside__lamp aside__lamp--alert" />
              <span class="aside__title">Payroll errors</span>
              <span class="aside__count">{errors.length}</span>
              <span class="spacer" />
              <button type="button" class="aside__all" onClick={onOpenErrors}>
                All errors ›
              </button>
            </header>

            <div class="aside__list">
              {errors.length === 0 ? (
                <div class="empty">No payroll errors</div>
              ) : (
                errors.map((group) => (
                  <div class="aside__row" key={group.key}>
                    <button
                      type="button"
                      class="aserr"
                      onClick={() => onOpenError(group)}
                      aria-label={`${group.endpoint}, ${group.exception_type}, ${group.count_7d} occurrences`}
                    >
                      <span class={'aserr__sev aserr__sev--' + group.severity} aria-hidden="true" />
                      <span class="aserr__body">
                        <span class="aserr__endpoint">{primaryLabel(group)}</span>
                        <span class="aserr__type">
                          {secondaryLabel(group)}
                          {group.environments.length > 0 && ` · ${group.environments.join(' · ')}`}
                        </span>
                      </span>
                      <span class="aserr__count">{group.count_7d}</span>
                    </button>
                  </div>
                ))
              )}
            </div>
          </aside>
        </div>
      </div>
    </section>
  );
}
