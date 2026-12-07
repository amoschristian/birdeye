import type { AppConfig, Notification } from '../types';
import { parseGroupKey } from '../utils/groupKey';

export type GroupFilter = 'all' | 'work' | 'personal';
export type ProcessSort = 'cpu' | 'mem';

export function pad(value: number): string {
  return String(value).padStart(2, '0');
}

export function clockTime(timestampSeconds: number): string {
  const date = new Date(timestampSeconds * 1000);
  return pad(date.getHours()) + ':' + pad(date.getMinutes());
}

export function mediaClock(milliseconds: number): string {
  const total = Math.max(0, Math.floor((milliseconds || 0) / 1000));
  return Math.floor(total / 60) + ':' + pad(total % 60);
}

export function formatBytes(value: number): string {
  if (!value) return '0';
  if (value >= 1073741824) return (value / 1073741824).toFixed(1) + 'G';
  if (value >= 1048576) return Math.round(value / 1048576) + 'M';
  return Math.round(value / 1024) + 'K';
}

export function formatRate(value: number): string {
  if (value >= 1048576) return (value / 1048576).toFixed(1) + 'M';
  if (value >= 1024) return Math.round(value / 1024) + 'K';
  return Math.round(value) + 'B';
}

export function isPriority(notification: Notification): boolean {
  return notification.attention_band === 'pinned' || notification.is_important;
}

export function sortByAttention(list: Notification[]): Notification[] {
  return [...list].sort(
    (a, b) => (b.attention_score || 0) - (a.attention_score || 0) || b.created_at - a.created_at
  );
}

export function appOf(apps: AppConfig[], appId: string): AppConfig | undefined {
  return apps.find((app) => app.id === appId);
}

export function groupOf(apps: AppConfig[], appId: string): string {
  return appOf(apps, appId)?.group ?? '';
}

/**
 * Room, or the person for a DM — opening one message means the whole
 * conversation was on screen, so its unread messages go together.
 */
function conversationKey(notification: Notification): string {
  // The server already resolved the room, which folds "Thread in: <room>" and
  // bare-room reactions into the same conversation as the room's messages.
  if (notification.room) {
    return `${notification.app_id}:room:${notification.room.toLowerCase()}`;
  }
  return parseGroupKey(notification.app_id, notification.summary).key;
}

export function unreadInConversation(
  notifications: Notification[],
  target: Notification
): Notification[] {
  const key = conversationKey(target);
  return notifications.filter(
    (notification) => !notification.is_read && conversationKey(notification) === key
  );
}

export function pageSlice<T>(items: T[], page: number, perPage = 4) {
  const pages = Math.max(1, Math.ceil(items.length / perPage));
  const current = Math.max(0, Math.min(page, pages - 1));
  return {
    page: current,
    pages,
    items: items.slice(current * perPage, current * perPage + perPage),
  };
}
