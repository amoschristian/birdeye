import type { AppConfig, Notification } from '../../types';
import { messageText, notificationSender } from '../../utils/conversations';
import { formatRelativeTime } from '../../utils/time';
import { appOf, isPriority, pad } from '../helpers';
import { ChannelIcon } from './ChannelIcon';

interface Props {
  notification: Notification;
  /** 1-based position on the screen, shown as the row index. */
  index: number;
  apps: AppConfig[];
  onOpen: (notification: Notification) => void;
  onMarkRead: (id: number) => void;
  /** Half-width variant: no index column, sender and message stacked. */
  compact?: boolean;
}

export function NotificationRow({
  notification,
  index,
  apps,
  onOpen,
  onMarkRead,
  compact = false,
}: Props) {
  const app = appOf(apps, notification.app_id);
  const priority = isPriority(notification);
  const sender = notificationSender(notification) || app?.name || notification.app_name;

  if (compact) {
    return (
      <div class={'row row--compact' + (priority ? ' row--priority' : '')}>
        <button
          type="button"
          class="row__main"
          onClick={() => onOpen(notification)}
          aria-label={`${sender}: ${messageText(notification)}`}
        >
          <span class="row__icon">
            <ChannelIcon app={app} />
          </span>
          <span class="row__who">
            <span class="row__sender">{sender}</span>
            <span class="row__msg">{messageText(notification)}</span>
          </span>
          <span class="row__time">{formatRelativeTime(notification.created_at)}</span>
        </button>

        <button
          type="button"
          class="row__check"
          aria-label="Mark conversation as read"
          onClick={() => onMarkRead(notification.id)}
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <polyline points="20 6 9 17 4 12" />
          </svg>
        </button>
      </div>
    );
  }

  return (
    <div class={'row' + (priority ? ' row--priority' : '')}>
      <button
        type="button"
        class="row__main"
        onClick={() => onOpen(notification)}
        aria-label={`${notificationSender(notification) || notification.app_name}: ${messageText(notification)}`}
      >
        <span class="row__index">{pad(index)}</span>
        <span class="row__icon">
          <ChannelIcon app={app} />
        </span>
        <span class="row__who">
          <span class="row__sender">
            {notificationSender(notification) || app?.name || notification.app_name}
          </span>
          <span class="row__channel">{app?.name ?? notification.app_name}</span>
        </span>
        <span class="row__msg">{messageText(notification)}</span>
        <span class="row__time">{formatRelativeTime(notification.created_at)}</span>
      </button>

      <button
        type="button"
        class="row__check"
        aria-label="Mark conversation as read"
        onClick={() => onMarkRead(notification.id)}
      >
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <polyline points="20 6 9 17 4 12" />
        </svg>
      </button>
    </div>
  );
}
