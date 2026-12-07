import type { AppConfig, Notification, PayrollChange } from '../../types';
import { buildAppInboxes } from '../../utils/appInbox';
import { appBrandColor } from '../../utils/appVisuals';
import { messageText, notificationLabel, notificationSender } from '../../utils/conversations';
import { formatRelativeTime } from '../../utils/time';
import { payrollReason, unseenPayroll } from '../helpers';
import { ChannelIcon } from './ChannelIcon';

interface Props {
  apps: AppConfig[];
  notifications: Notification[];
  payrollChanges: PayrollChange[];
  onOpenChannel: (appId: string) => void;
  onOpenPayroll: () => void;
  onOpenChange: (change: PayrollChange) => void;
}

export function HomeScreen({
  apps,
  notifications,
  payrollChanges,
  onOpenChannel,
  onOpenPayroll,
  onOpenChange,
}: Props) {
  const channels = buildAppInboxes(
    notifications,
    apps.filter((app) => app.id !== 'calendar')
  );

  // Unacknowledged changes first: they are the ones the panel exists for.
  const unseen = unseenPayroll(payrollChanges);
  const latest = unseen.length > 0 ? unseen : payrollChanges;
  const recent = latest.slice(0, 4);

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
            {recent.length === 0 ? (
              <div class="empty">No payroll changes</div>
            ) : (
              recent.map((change) => (
                <div class="aside__row" key={change.id}>
                  <button
                    type="button"
                    class="aside__main"
                    onClick={() => onOpenChange(change)}
                  >
                    <span class="aside__text">{change.title}</span>
                    <span class="pay__meta">
                      <b>#{change.pr_id}</b> {change.author} · {payrollReason(change)}
                    </span>
                  </button>
                </div>
              ))
            )}
          </div>
        </aside>
      </div>
    </section>
  );
}
