import type { AppConfig, Notification, OlympusStatus } from '../../types';
import { buildAppInboxes } from '../../utils/appInbox';
import { appBrandColor } from '../../utils/appVisuals';
import { messageText, notificationLabel, notificationSender } from '../../utils/conversations';
import { formatRelativeTime } from '../../utils/time';
import { groupAuthors, repoName, type PayrollGroup } from '../../utils/payrollGroups';
import { ChannelIcon } from './ChannelIcon';
import { OlympusWidget } from './OlympusWidget';

interface Props {
  apps: AppConfig[];
  notifications: Notification[];
  payrollGroups: PayrollGroup[];
  olympusStatus: OlympusStatus | null;
  onOpenChannel: (appId: string) => void;
  onOpenPayroll: () => void;
  onOpenChange: (group: PayrollGroup) => void;
  onAckOlympus: () => void;
}

/**
 * Half channels, half payroll: the two conversations the user actually works
 * in on the left, and on the right open payroll changes above the compact
 * Olympus error widget.
 */
export function HomeScreen({
  apps,
  notifications,
  payrollGroups,
  olympusStatus,
  onOpenChannel,
  onOpenPayroll,
  onOpenChange,
  onAckOlympus,
}: Props) {
  const channels = buildAppInboxes(
    notifications,
    apps.filter((app) => app.id !== 'calendar')
  );

  // Newest first: the group sort already puts the most recent ticket on top.
  const latest = payrollGroups;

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
          <aside class="aside" aria-label="Argus changes">
            <header class="aside__head">
              <span class="aside__lamp" />
              <span class="aside__title">Argus</span>
              <span class="aside__count">{payrollGroups.length}</span>
              <span class="spacer" />
              <button type="button" class="aside__all" onClick={onOpenPayroll}>
                All changes ›
              </button>
            </header>

            <div class="aside__list">
              {latest.length === 0 ? (
                <div class="empty">No Argus changes</div>
              ) : (
                latest.map((group) => {
                  const authors = groupAuthors(group);
                  return (
                    <div class="aside__row" key={group.key}>
                      <button
                        type="button"
                        class="aside__main"
                        onClick={() => onOpenChange(group)}
                      >
                        <span class="aside__text">{group.title}</span>
                        {authors.length > 0 && (
                          <span class="pay__author">by {authors.join(', ')}</span>
                        )}
                        <span class="pay__chips">
                          {group.changes.map((change) => (
                            <span class="pay__chip" key={change.id}>
                              {repoName(change.repo)} <b>#{change.pr_id}</b>
                            </span>
                          ))}
                        </span>
                      </button>
                    </div>
                  );
                })
              )}
            </div>
          </aside>

          <OlympusWidget status={olympusStatus} onAck={onAckOlympus} />
        </div>
      </div>
    </section>
  );
}
