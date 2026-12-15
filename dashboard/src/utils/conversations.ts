import type { ChatEvent, Notification, TabState } from '../types';
import { parseGroupKey } from './groupKey';

/**
 * Chromium puts the notification's origin on the first line of the body
 * ("discord.com\n\nAlice: hi"). The server uses that line to attribute the
 * notification and then stores the body verbatim, so it has to come off before
 * the text is shown — otherwise every row repeats the site name.
 */
const ORIGIN_LINE = /^(?:[a-z0-9-]+\.)+[a-z]{2,6}$/;

export function stripOriginLine(body: string): string {
  const lines = body.split('\n');
  if (lines.length < 2) return body.trim();
  if (!ORIGIN_LINE.test(lines[0].trim())) return body.trim();
  return lines.slice(1).join('\n').trim();
}

/**
 * `summary` carries the notification title — for a room message that is
 * "Sender (#channel, Server)", for a DM it is the sender. The message itself
 * lives in `body`, so that is what a row leads with.
 */
export function messageText(notification: Notification): string {
  const body = stripOriginLine(notification.body || '');
  return body || notification.summary;
}

/** The person who sent it, when the summary names one. */
export function notificationSender(notification: Notification): string {
  return parseGroupKey(notification.app_id, notification.summary).sender || '';
}

/** The room, or the person for a DM. */
export function notificationLabel(notification: Notification): string {
  return parseGroupKey(notification.app_id, notification.summary).label;
}

const ISO_MARKS = /[\u2068\u2069]/g;
const THREAD_PREFIX = /^Thread\s+in:\s*/i;

function cleanSummary(value: string): string {
  return value.replace(ISO_MARKS, '').replace(/\s+/g, ' ').trim();
}

/**
 * The conversation a notification summary names, for focus navigation.
 *
 * Discord: "audrey (#💸-general, Text Channels)" -> "💸-general"; a DM summary
 * is just the person's name. Google Chat: "Thread in: Room" and
 * "Sender (Room)" -> "Room"; a bare room reaction summary is the room itself.
 */
export function conversationNameFromNotification(notification: Notification): string {
  const raw = cleanSummary((notification.summary || '').replace(THREAD_PREFIX, ''));
  if (!raw) return '';

  if (notification.app_id === 'discord-work') {
    const match = /^(.+?)\s*\(\s*#?([^,()]+)(?:,\s*[^)]*)?\)\s*$/.exec(raw);
    if (match) return match[2].trim();
    return raw;
  }

  // Google Chat: the trailing parenthesised segment is the room (same split
  // as parseGroupKey/room_scope); a bare room reaction is the room itself.
  const match = /^(.+?)\s*\(([^()]*)\)\s*$/.exec(raw);
  if (match) return match[2].trim();
  return raw;
}

/** Unread conversation in the freshest snapshot for this app, if any. */
export function snapshotUnreadConversation(tabs: TabState[], appId: string): string {
  const snapshots = tabs
    .filter((tab) => tab.app_id === appId && tab.chat_updated_at != null)
    .sort((a, b) => (b.chat_updated_at ?? 0) - (a.chat_updated_at ?? 0));
  for (const tab of snapshots) {
    const unread = (tab.conversations ?? [])
      .filter((entry) => entry.name && typeof entry.unread === 'number' && entry.unread > 0)
      .sort((a, b) => (b.ts ?? 0) - (a.ts ?? 0));
    if (unread.length > 0) return unread[0].name;
  }
  return '';
}

/** Newest unread queued-event conversation for this app, if any. */
export function newestUnreadEventConversation(
  events: ChatEvent[],
  appId: string
): string {
  const unread = events.filter(
    (event) =>
      event.app_id === appId &&
      event.read_at === null &&
      !!event.conversation &&
      !!event.conversation.trim()
  );
  if (unread.length === 0) return '';
  const nonMine = unread.filter((event) => !event.mine);
  const pool = nonMine.length > 0 ? nonMine : unread;
  pool.sort((a, b) => b.event_ts - a.event_ts);
  return pool[0].conversation.trim();
}

/**
 * Conversation to open when focusing a chat app: newest unread queued event
 * first, then unread snapshot conversation, then the notification summary.
 */
export function targetConversationName(
  appId: string,
  tabs: TabState[],
  notification?: Notification | null,
  chatEvents: ChatEvent[] = []
): string {
  const fromEvent = newestUnreadEventConversation(chatEvents, appId);
  if (fromEvent) return fromEvent;
  const fromSnapshot = snapshotUnreadConversation(tabs, appId);
  if (fromSnapshot) return fromSnapshot;
  if (notification) return conversationNameFromNotification(notification);
  return '';
}
