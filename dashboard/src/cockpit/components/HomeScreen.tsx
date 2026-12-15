import { useMemo, useRef, useState } from 'preact/hooks';
import type {
  AppConfig,
  ChatEvent,
  HeraStatus,
  Notification,
  OlympusStatus,
  PayrollChange,
  TabState,
  UnreadCounts,
} from '../../types';
import { buildAppInboxes } from '../../utils/appInbox';
import { messageText, notificationLabel, notificationSender } from '../../utils/conversations';
import { formatRelativeTime } from '../../utils/time';
import { groupAuthors, type PayrollGroup } from '../../utils/payrollGroups';

interface Props {
  apps: AppConfig[];
  tabs: TabState[];
  notifications: Notification[];
  chatEvents: ChatEvent[];
  unreadCounts: UnreadCounts | null;
  payrollGroups: PayrollGroup[];
  olympusStatus: OlympusStatus | null;
  heraStatus: HeraStatus | null;
  onOpenApp: (appId: string, notification?: Notification | null) => void;
  onMarkChannelRead: (appId: string, notification?: Notification | null) => void;
  onOpenPullRequest: (change: PayrollChange) => void;
  onAckOlympus: () => void;
}

const ISO_MARKS = /[\u2068\u2069]/g;

function cleanText(value: string): string {
  return value.replace(ISO_MARKS, '').replace(/\s+/g, ' ').trim();
}

function openExternal(url: string) {
  window.open(url, '_blank', 'noopener,noreferrer');
}

function isReviewed(change: PayrollChange): boolean {
  const status = (change.review_status ?? '').toLowerCase();
  return status === 'done' || status === 'reviewed' || status === 'complete' || Boolean(change.reviewed_at);
}

function updateTime(iso: string, fallbackSeconds: number): number {
  const parsed = Date.parse(iso);
  return Number.isFinite(parsed) ? parsed / 1000 : fallbackSeconds;
}

/** Conversation timestamps arrive from the extension in milliseconds. */
function toSeconds(ts: number): number {
  return ts > 1e12 ? ts / 1000 : ts;
}

interface Preview {
  text: string;
  ts: number;
}

function snapshotPreview(tabs: TabState[], appId: string): Preview | null {
  const snapshots = tabs
    .filter((tab) => tab.app_id === appId && tab.chat_updated_at != null)
    .sort((a, b) => (b.chat_updated_at ?? 0) - (a.chat_updated_at ?? 0));
  const tab = snapshots[0];
  if (!tab) return null;

  const withSnippet = (tab.conversations ?? [])
    .map((conversation) => ({
      conversation,
      snippet: cleanText(conversation.snippet ?? ''),
    }))
    .filter((entry) => entry.snippet.length > 0);
  if (withSnippet.length === 0) return null;

  const freshest = [...withSnippet].sort((a, b) => {
    const aTs = typeof a.conversation.ts === 'number' ? toSeconds(a.conversation.ts) : -Infinity;
    const bTs = typeof b.conversation.ts === 'number' ? toSeconds(b.conversation.ts) : -Infinity;
    return bTs - aTs;
  })[0];
  const conversation = freshest.conversation;
  const sender = cleanText(conversation.sender ?? '');
  const channel = cleanText(conversation.name);
  const where = sender ? `${sender} · ${channel}` : channel;
  const text = where ? `${where} — ${freshest.snippet}` : freshest.snippet;
  const ts =
    typeof conversation.ts === 'number'
      ? toSeconds(conversation.ts)
      : (tab.chat_updated_at ?? tab.last_time);
  return { text, ts };
}

function chatEventPreview(events: ChatEvent[], appId: string): Preview | null {
  const appEvents = events.filter(
    (event) => event.app_id === appId && cleanText(event.snippet).length > 0
  );
  if (appEvents.length === 0) return null;

  const sorted = [...appEvents].sort((a, b) => b.event_ts - a.event_ts);
  const event = sorted.find((candidate) => !candidate.mine) ?? sorted[0];

  const snippet = cleanText(event.snippet);
  const sender = cleanText(event.sender);
  const conversation = cleanText(event.conversation);
  const where =
    sender && sender !== conversation && conversation
      ? `${sender} · ${conversation}`
      : conversation || sender;
  const text = where ? `${where} — ${snippet}` : snippet;
  return { text, ts: toSeconds(event.event_ts) };
}

function isReactionOnly(notification: Notification): boolean {
  return /reacted|reaction/i.test(`${notification.summary}\n${notification.body}`);
}

function notificationPreview(notification: Notification): Preview {
  const text = cleanText(messageText(notification));
  const sender = cleanText(notificationSender(notification));
  const label = cleanText(notificationLabel(notification));
  const where = sender && sender !== label ? `${sender} · ${label}` : label;
  return {
    text: where ? `${where} — ${text}` : text,
    ts: notification.created_at,
  };
}

interface ChannelRowProps {
  app: AppConfig;
  unreadCount: number;
  roomCount: number;
  preview: Preview | null;
  onOpen: () => void;
  onMarkRead: () => void;
}

function ChannelRow({
  app,
  unreadCount,
  roomCount,
  preview,
  onOpen,
  onMarkRead,
}: ChannelRowProps) {
  const [dx, setDx] = useState(0);
  const dragRef = useRef<{
    startX: number;
    startY: number;
    active: boolean;
    moved: boolean;
  } | null>(null);
  const swallowClickRef = useRef(false);

  const quiet = unreadCount === 0;
  const relative = preview ? formatRelativeTime(preview.ts) : '—';
  const snippet = preview ? preview.text : 'No messages';

  const edgeClass =
    app.id === 'discord-work'
      ? 'chan-edge--discord'
      : app.id === 'google-chat'
        ? 'chan-edge--chat'
        : '';

  const handlePointerDown = (event: PointerEvent) => {
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    dragRef.current = {
      startX: event.clientX,
      startY: event.clientY,
      active: true,
      moved: false,
    };
  };

  const handlePointerMove = (event: PointerEvent) => {
    const drag = dragRef.current;
    if (!drag || !drag.active) return;
    const mx = event.clientX - drag.startX;
    const my = event.clientY - drag.startY;
    if (!drag.moved) {
      if (Math.abs(mx) < 8 && Math.abs(my) < 8) return;
      if (Math.abs(my) > Math.abs(mx)) {
        drag.active = false;
        return;
      }
      drag.moved = true;
      try {
        (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
      } catch {
        // Pointer capture is a nicety; drag still works without it.
      }
    }
    setDx(Math.max(-128, Math.min(0, mx)));
  };

  const finishDrag = (event: PointerEvent, cancelled: boolean) => {
    const drag = dragRef.current;
    dragRef.current = null;
    setDx(0);
    if (!drag || !drag.moved) return;
    swallowClickRef.current = true;
    window.setTimeout(() => {
      swallowClickRef.current = false;
    }, 250);
    if (!cancelled && event.clientX - drag.startX <= -80 && unreadCount > 0) {
      onMarkRead();
    }
  };

  const handleMainClick = (event: Event) => {
    if (swallowClickRef.current) {
      event.preventDefault();
      return;
    }
    onOpen();
  };

  return (
    <li>
      <div
        class={'chan-row' + (quiet ? ' is-quiet' : '') + (dx < 0 ? ' is-swiping' : '')}
        style={dx !== 0 ? { transform: `translateX(${dx}px)` } : undefined}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={(event) => finishDrag(event, false)}
        onPointerCancel={(event) => finishDrag(event, true)}
      >
        <button
          type="button"
          class="chan-main"
          onClick={handleMainClick}
          aria-label={`${app.name}, ${unreadCount} unread${
            roomCount > 0 ? `, ${roomCount} in rooms` : ''
          }. ${snippet}. ${
            preview ? (relative === 'now' ? 'just now' : `${relative} ago`) : 'No messages'
          }.`}
        >
          <span class={'chan-edge ' + edgeClass} aria-hidden="true" />
          <span class="chan-body">
            <span class="chan-top">
              <span class="chan-name">{app.name}</span>
              {roomCount > 0 && <span class="chan-rooms">{roomCount} in rooms</span>}
              <span class="chan-time">{relative}</span>
            </span>
            <span class="chan-snippet">{snippet}</span>
          </span>
          <span class={'chan-count' + (quiet ? ' is-quiet' : '')} aria-hidden="true">
            {unreadCount}
          </span>
        </button>
        {unreadCount > 0 && (
          <button
            type="button"
            class="chan-check"
            onClick={onMarkRead}
            aria-label={`Mark ${app.name} read`}
            title="Mark read"
          >
            ✓
          </button>
        )}
      </div>
    </li>
  );
}

export function HomeScreen({
  apps,
  tabs,
  notifications,
  chatEvents,
  unreadCounts,
  payrollGroups,
  olympusStatus,
  heraStatus,
  onOpenApp,
  onMarkChannelRead,
  onOpenPullRequest,
  onAckOlympus,
}: Props) {
  const channelApps = useMemo(
    () => apps.filter((app) => app.id !== 'calendar'),
    [apps]
  );

  const inboxes = useMemo(
    () =>
      buildAppInboxes(
        notifications,
        channelApps,
        unreadCounts?.primaryUnreadByApp ?? null
      ),
    [notifications, channelApps, unreadCounts]
  );

  const channelData = inboxes.map((inbox) => {
    const app = channelApps.find((candidate) => candidate.id === inbox.appId);
    if (!app) return null;
    const primary = notifications
      .filter((notification) => notification.app_id === app.id && !notification.room_scope)
      .sort((a, b) => b.created_at - a.created_at);
    const newestRow = primary[0] ?? null;
    const previewRow = primary.find((notification) => !isReactionOnly(notification)) ?? newestRow;
    const preview =
      chatEventPreview(chatEvents, app.id) ??
      snapshotPreview(tabs, app.id) ??
      (previewRow ? notificationPreview(previewRow) : null);
    const newestUnread = [...inbox.unread].sort((a, b) => b.created_at - a.created_at)[0] ?? null;
    const roomCount = Object.entries(unreadCounts?.unreadByRoom ?? {})
      .filter(([key]) => key.startsWith(`${app.id}:`))
      .reduce((total, [, count]) => total + count, 0);
    return {
      app,
      inbox,
      preview,
      target: newestUnread ?? newestRow,
      markTarget: newestUnread,
      roomCount,
    };
  }).filter((entry): entry is NonNullable<typeof entry> => entry !== null);

  const totalChatUnread = channelData.reduce((total, entry) => total + entry.inbox.unreadCount, 0);

  // Olympus
  const olympusAvailable = olympusStatus?.available ?? false;
  const olympusCounts = olympusStatus?.unacked_by_env ?? {
    prod: olympusStatus?.unacked_issues ?? 0,
    uat: 0,
    rel: 0,
  };
  const prodErrors = (olympusStatus?.unacked_items ?? [])
    .filter(
      (item) =>
        item.payroll !== false && (item.environments ?? []).includes('prod')
    )
    .sort((a, b) => (b.last_seen ?? 0) - (a.last_seen ?? 0))
    .slice(0, 2);
  const olympusUrl = olympusStatus?.url || 'http://127.0.0.1:9733/';
  const olympusUnacked = olympusStatus?.unacked_issues ?? 0;

  // Argus
  const awaitingCount = payrollGroups.filter((group) => !isReviewed(group.primary)).length;

  // Hera
  const heraAvailable = heraStatus?.available ?? false;
  const heraOpen = (heraStatus?.stuckCount ?? 0) + (heraStatus?.handoffGaps ?? 0);
  const heraDay = heraStatus?.sprintDay ?? 0;
  const heraTotal = heraStatus?.sprintTotal ?? 0;
  const heraPct =
    heraTotal > 0 ? Math.max(0, Math.min(100, Math.round((heraDay / heraTotal) * 100))) : 0;
  const idleTickets = heraStatus?.idleTickets ?? [];

  return (
    <section class="screen" aria-label="Home">
      <div class="home-board">
        <section class="home-sources" aria-label="Status at a glance">
          <article class="src-card" aria-labelledby="olympus-h">
            <div class="src-head">
              <h2 class="src-name" id="olympus-h">Olympus</h2>
              {olympusAvailable && (
                <span class="src-chip">
                  <b>{olympusUnacked}</b> unacked
                </span>
              )}
              <button
                type="button"
                class="btn-consistent"
                onClick={() => openExternal(olympusUrl)}
                aria-label="Open Olympus"
                title="Open Olympus"
              >
                Open <span class="btn-consistent__arrow" aria-hidden="true">↗</span>
              </button>
            </div>

            {olympusStatus === null ? (
              <div class="src-empty">Checking…</div>
            ) : !olympusAvailable ? (
              <div class="src-empty" title={olympusStatus.error}>
                Olympus unavailable
              </div>
            ) : (
              <>
                <p class="src-counts">
                  <span class="src-counts__prod">
                    PROD payroll unacked <b>{olympusCounts.prod}</b>
                  </span>
                  <span class="src-counts__sep" aria-hidden="true">·</span>
                  <span>
                    UAT <b>{olympusCounts.uat}</b>
                  </span>
                  <span class="src-counts__sep" aria-hidden="true">·</span>
                  <span>
                    REL <b>{olympusCounts.rel}</b>
                  </span>
                </p>

                <ul class="src-errors">
                  {prodErrors.length === 0 ? (
                    <li class="src-empty src-empty--inline">No unacked PROD payroll errors</li>
                  ) : (
                    prodErrors.map((issue) => {
                      const relative = issue.last_seen
                        ? formatRelativeTime(issue.last_seen)
                        : '—';
                      return (
                        <li class="err-row" key={issue.issue_key}>
                          <div class="err-row__main">
                            <p class="err-row__type">
                              <span>{issue.exception_type || 'Error'}</span>
                              <span class="err-row__time">{relative}</span>
                            </p>
                            <p
                              class="err-row__detail"
                              title={[issue.endpoint, issue.culprit].filter(Boolean).join(' · ')}
                            >
                              {issue.endpoint || issue.exception_value || '—'}
                              {issue.culprit ? ` · ${issue.culprit}` : ''}
                            </p>
                          </div>
                          <button
                            type="button"
                            class="ack-btn"
                            onClick={onAckOlympus}
                            aria-label={`Acknowledge ${issue.exception_type} on ${issue.endpoint}`}
                          >
                            Ack
                          </button>
                        </li>
                      );
                    })
                  )}
                </ul>

                <div class="src-foot">
                  <p class="src-note">new PROD payroll arrival = one chime</p>
                  <button
                    type="button"
                    class="ack-btn"
                    onClick={onAckOlympus}
                    disabled={olympusUnacked === 0}
                    aria-label="Ack all Olympus payroll errors"
                  >
                    Ack all
                  </button>
                </div>
              </>
            )}
          </article>

          <article class="src-card" aria-labelledby="argus-h">
            <div class="src-head">
              <h2 class="src-name" id="argus-h">Argus</h2>
              <span class="src-chip src-chip--amber">
                <b>{awaitingCount}</b> awaiting review
              </span>
              <button
                type="button"
                class="btn-consistent"
                onClick={() => openExternal('http://127.0.0.1:9735/')}
                aria-label="Open Argus"
                title="Open Argus"
              >
                Open <span class="btn-consistent__arrow" aria-hidden="true">↗</span>
              </button>
            </div>

            <ul class="argus-list">
              {payrollGroups.length === 0 ? (
                <li class="src-empty">No Argus changes</li>
              ) : (
                payrollGroups.map((group) => {
                  const primary = group.primary;
                  const reviewed = isReviewed(primary);
                  const updated = updateTime(primary.updated_on, primary.created_at);
                  const author = primary.author || groupAuthors(group).join(', ');
                  const files = primary.file_count;
                  const base = primary.destination_branch || 'main';
                  const stateText = reviewed
                    ? primary.findings_count != null
                      ? `reviewed · ${primary.findings_count} ${
                          primary.findings_count === 1 ? 'finding' : 'findings'
                        }`
                      : 'reviewed'
                    : `awaiting review · ${formatRelativeTime(updated)}`;
                  return (
                    <li
                      class={'pr-row' + (reviewed ? ' pr-row--seen' : '')}
                      key={group.key}
                    >
                      <div class="pr-row__text">
                        <p class="pr-row__title">
                          <span>{cleanText(group.title)}</span>
                          <span class="pr-row__num">#{primary.pr_id}</span>
                        </p>
                        <p class="pr-row__meta">
                          {cleanText(author)} · {files} files → {base}
                        </p>
                        <p class="pr-row__state">
                          {reviewed && (
                            <span class="pr-row__check" aria-hidden="true">✓</span>
                          )}
                          {stateText}
                        </p>
                      </div>
                      <button
                        type="button"
                        class="pr-open"
                        onClick={() => onOpenPullRequest(primary)}
                        aria-label={`Open PR ${primary.pr_id}, ${cleanText(group.title)}`}
                      >
                        Open PR
                      </button>
                    </li>
                  );
                })
              )}
            </ul>
          </article>

          <article class="src-card" aria-labelledby="hera-h">
            <div class="src-head">
              <h2 class="src-name" id="hera-h">Hera</h2>
              {heraAvailable && (
                <span class="src-chip">
                  <b>{heraOpen}</b> open
                </span>
              )}
              <button
                type="button"
                class="btn-consistent"
                onClick={() => openExternal('http://127.0.0.1:6006/')}
                aria-label="Open Hera"
                title="Open Hera"
              >
                Open <span class="btn-consistent__arrow" aria-hidden="true">↗</span>
              </button>
            </div>

            {heraStatus === null ? (
              <div class="src-empty">Checking…</div>
            ) : !heraAvailable ? (
              <div class="src-empty" title={heraStatus.error}>
                Hera unavailable
              </div>
            ) : (
              <>
                <div class="sprint-block">
                  <p class="sprint-line">
                    <span>
                      {heraStatus.sprintName || 'Sprint'}
                      {heraTotal > 0 ? ` · day ${heraDay}/${heraTotal}` : ''}
                    </span>
                    {heraTotal > 0 && (
                      <span class="sprint-pct mono">{heraPct}%</span>
                    )}
                  </p>
                  <div
                    class="progress"
                    role="img"
                    aria-label={`${heraStatus.sprintName || 'Sprint'} is ${heraPct} percent elapsed, day ${heraDay} of ${heraTotal}`}
                  >
                    <span style={{ width: `${heraPct}%` }} />
                  </div>
                </div>

                <ul class="hera-metrics">
                  <li class="hera-metric">
                    <span class="hera-metric__label">Stuck</span>
                    <span class="hera-metric__value">{heraStatus.stuckCount}</span>
                  </li>
                  <li class="hera-metric">
                    <span class="hera-metric__label">Handoff gaps</span>
                    <span class="hera-metric__value">{heraStatus.handoffGaps}</span>
                  </li>
                  {idleTickets.length === 0 ? (
                    <li class="hera-metric">
                      <span class="hera-metric__label">Idle</span>
                      <span class="hera-metric__value">0</span>
                    </li>
                  ) : (
                    idleTickets.map((ticket, index) => (
                      <li
                        class="hera-metric"
                        key={`${ticket.key}-${index}`}
                        aria-label={`Idle ${ticket.key}, ${ticket.idleDays} days in ${ticket.state}`}
                      >
                        <span class="hera-metric__label">
                          {index === 0 ? 'Idle' : ''}
                        </span>
                        <span class="hera-metric__ticket">{ticket.key}</span>
                        <span class="hera-metric__note">
                          {ticket.idleDays}d in {ticket.state}
                        </span>
                      </li>
                    ))
                  )}
                </ul>
              </>
            )}
          </article>
        </section>

        <div class="home-split">
          <section
            class="home-chat"
            id="chat-notifications"
            aria-labelledby="chat-h"
          >
            <div class="sec-head">
              <h2 id="chat-h">Chats</h2>
              <p class="sec-total">
                <b>{totalChatUnread}</b> unread
              </p>
            </div>

            <ul class="chat-channels">
              {channelData.map((entry) => (
                <ChannelRow
                  key={entry.app.id}
                  app={entry.app}
                  unreadCount={entry.inbox.unreadCount}
                  roomCount={entry.roomCount}
                  preview={entry.preview}
                  onOpen={() => onOpenApp(entry.app.id, entry.target)}
                  onMarkRead={() => onMarkChannelRead(entry.app.id, entry.markTarget)}
                />
              ))}
            </ul>
          </section>
        </div>
      </div>
    </section>
  );
}
