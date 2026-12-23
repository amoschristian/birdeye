import { useMemo, useRef, useState } from 'preact/hooks';
import type {
  AppConfig,
  ChatEvent,
  HeraStatus,
  Notification,
  OlympusStatus,
  PayrollChange,
  TabState,
  Todo,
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
  todos: Todo[];
  onOpenApp: (appId: string, notification?: Notification | null) => void;
  onMarkChannelRead: (appId: string, notification?: Notification | null) => void;
  onOpenPullRequest: (change: PayrollChange) => void;
  onAckOlympus: () => void;
  onOpenTodo: (todoId: number) => void;
  onAcceptTodo: (todoId: number) => void;
  onDismissTodo: (todoId: number) => void;
}

const ISO_MARKS = /[\u2068\u2069]/g;

function cleanText(value: string): string {
  return value.replace(ISO_MARKS, '').replace(/\s+/g, ' ').trim();
}

/** The owner's own sender names for an app (exact match, case-insensitive — mirrors the server). */
function isSelfSender(app: AppConfig, sender: string): boolean {
  const cleaned = cleanText(sender).toLowerCase();
  if (!cleaned) return false;
  return (app.selfSenders ?? []).some(
    (name) => cleanText(name).toLowerCase() === cleaned
  );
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

function snapshotPreview(tabs: TabState[], app: AppConfig): Preview | null {
  const appId = app.id;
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
    .filter(
      (entry) =>
        entry.snippet.length > 0 && !isSelfSender(app, entry.conversation.sender ?? '')
    );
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
  // Own messages never preview: if everything recent is mine, fall through to
  // the snapshot/notification previews instead of showing my own words back.
  const appEvents = events.filter(
    (event) =>
      event.app_id === appId && !event.mine && cleanText(event.snippet).length > 0
  );
  if (appEvents.length === 0) return null;

  const sorted = [...appEvents].sort((a, b) => b.event_ts - a.event_ts);
  const event = sorted[0];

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
  todos,
  onOpenApp,
  onMarkChannelRead,
  onOpenPullRequest,
  onAckOlympus,
  onOpenTodo,
  onAcceptTodo,
  onDismissTodo,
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
    const previewRow =
      primary.find(
        (notification) =>
          !isReactionOnly(notification) && !isSelfSender(app, notificationSender(notification))
      ) ?? null;
    const preview =
      chatEventPreview(chatEvents, app.id) ??
      snapshotPreview(tabs, app) ??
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
    .slice(0, 3);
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

  // Severity per source: alert = act now, warn = waiting on you, ok = calm,
  // muted = unreachable. Space and colour follow this, not the other way round.
  type Tone = 'alert' | 'warn' | 'ok' | 'muted';
  type SourceId = 'olympus' | 'hera' | 'argus';

  const olympusTone: Tone = !olympusAvailable
    ? 'muted'
    : olympusCounts.prod > 0
      ? 'alert'
      : olympusUnacked > 0
        ? 'warn'
        : 'ok';
  const heraStuck = heraStatus?.stuckCount ?? 0;
  const heraGaps = heraStatus?.handoffGaps ?? 0;
  const heraTone: Tone = !heraAvailable
    ? 'muted'
    : heraStuck > 0
      ? 'alert'
      : heraGaps > 0 || idleTickets.length > 0
        ? 'warn'
        : 'ok';
  const argusTone: Tone = awaitingCount > 0 ? 'warn' : 'ok';

  // Todos arrive score-sorted from the server and live in the right-hand
  // column below — no pulse tile or auto-opening detail region for them.
  const activeTodos = todos.filter((todo) => todo.state === 'open');
  // Sub-threshold pendings never auto-pop (proposal popup needs score
  // max(needs_check, needs_solution) * urgency / 2 >= 0.35 in CockpitApp),
  // so Home lists them here, actionable, instead of leaving them invisible.
  const pendingTodos = todos
    .filter(
      (todo) =>
        todo.state === 'pending' &&
        (Math.max(todo.needs_check ?? 0, todo.needs_solution ?? 0) * (todo.urgency ?? 0)) / 2 < 0.35
    )
    .sort((a, b) => a.created_at - b.created_at || a.id - b.id);

  // Only red states open the detail region by themselves; a tap opens any other.
  const autoFocus: SourceId | null =
    olympusTone === 'alert' ? 'olympus' : heraTone === 'alert' ? 'hera' : null;
  const [picked, setPicked] = useState<SourceId | null>(null);
  const focus: SourceId | null = picked ?? autoFocus;
  const toggle = (id: SourceId) => setPicked(focus === id ? null : id);

  const topError = prodErrors[0] ?? (olympusStatus?.unacked_items ?? [])[0] ?? null;
  const olympusLine = !olympusAvailable
    ? olympusStatus === null
      ? 'Checking…'
      : 'Offline'
    : topError
      ? `${topError.exception_type || 'Error'} · ${topError.endpoint || topError.exception_value || ''}`
      : 'No unacked payroll errors';
  const olympusSecondary = [
    olympusCounts.uat > 0 ? `UAT ${olympusCounts.uat}` : '',
    olympusCounts.rel > 0 ? `REL ${olympusCounts.rel}` : '',
  ]
    .filter(Boolean)
    .join(' · ');
  const heraLine = !heraAvailable
    ? heraStatus === null
      ? 'Checking…'
      : 'Offline'
    : [
        heraTotal > 0 ? `D${heraDay}/${heraTotal}` : '',
        `${heraStuck} stuck`,
        `${heraGaps} ${heraGaps === 1 ? 'gap' : 'gaps'}`,
      ]
        .filter(Boolean)
        .join(' · ');
  const newestGroup = payrollGroups[0] ?? null;
  const argusLine = newestGroup
    ? cleanText(newestGroup.title)
    : 'No open payroll changes';

  const tiles: {
    id: SourceId;
    name: string;
    value: string;
    tone: Tone;
    line: string;
    url?: string;
    onOpen?: () => void;
  }[] = [
    {
      id: 'olympus',
      name: 'Olympus',
      value: olympusAvailable ? String(olympusCounts.prod) : '–',
      tone: olympusTone,
      line: olympusLine,
      url: olympusUrl,
    },
    {
      id: 'argus',
      name: 'Argus',
      value: String(awaitingCount),
      tone: argusTone,
      line: argusLine,
      url: 'http://127.0.0.1:9735/',
    },
    {
      id: 'hera',
      name: 'Hera',
      value: heraAvailable ? String(heraStuck + heraGaps) : '–',
      tone: heraTone,
      line: heraLine,
      url: 'http://127.0.0.1:6006/',
    },
  ];
  const tileUnit: Record<SourceId, string> = {
    olympus: 'PROD',
    argus: 'review',
    hera: 'open',
  };

  return (
    <section class="screen" aria-label="Home">
      <div class={'home-board' + (focus ? ' has-focus' : '')}>
        <section class="pulse-row" aria-label="Status at a glance">
          {tiles.map((tile) => (
            <div
              key={tile.id}
              class={
                'pulse pulse--' + tile.tone + (focus === tile.id ? ' is-selected' : '')
              }
            >
              <button
                type="button"
                class="pulse__main"
                aria-pressed={focus === tile.id}
                aria-label={`${tile.name}: ${tile.value} ${tileUnit[tile.id]}. ${tile.line}`}
                onClick={() => toggle(tile.id)}
              >
                <span class="pulse__value mono">{tile.value}</span>
                <span class="pulse__text">
                  <span class="pulse__name">
                    {tile.name} <i>{tileUnit[tile.id]}</i>
                  </span>
                  <span class="pulse__line">{tile.line}</span>
                </span>
              </button>
              <button
                type="button"
                class="pulse__open"
                onClick={() => (tile.onOpen ? tile.onOpen() : openExternal(tile.url ?? ''))}
                aria-label={`Open ${tile.name}`}
                title={`Open ${tile.name}`}
              >
                ↗
              </button>
            </div>
          ))}
        </section>

        {focus && (
          <section class={'focus-region focus-region--' + focus} aria-label="Detail">
            {focus === 'olympus' && (
              <>
                <div class="focus-head">
                  <h2>Olympus · PROD payroll</h2>
                  {olympusSecondary && <span class="focus-sub">{olympusSecondary}</span>}
                  <button
                    type="button"
                    class="ack-btn focus-head__act"
                    onClick={onAckOlympus}
                    disabled={olympusUnacked === 0}
                    aria-label="Acknowledge all Olympus payroll errors"
                  >
                    Ack all
                  </button>
                </div>
                <ul class="focus-list">
                  {!olympusAvailable ? (
                    <li class="src-empty" title={olympusStatus?.error}>
                      Olympus unavailable
                    </li>
                  ) : prodErrors.length === 0 ? (
                    <li class="src-empty">No unacked PROD payroll errors</li>
                  ) : (
                    prodErrors.map((issue) => (
                      <li class="err-row" key={issue.issue_key}>
                        <div class="err-row__main">
                          <p class="err-row__type">
                            <span>{issue.exception_type || 'Error'}</span>
                            <span class="err-row__time">
                              {issue.last_seen ? formatRelativeTime(issue.last_seen) : '—'}
                            </span>
                          </p>
                          <p
                            class="err-row__detail"
                            title={[issue.endpoint, issue.culprit].filter(Boolean).join(' · ')}
                          >
                            {issue.endpoint || issue.exception_value || '—'}
                            {issue.culprit ? ` · ${issue.culprit}` : ''}
                          </p>
                        </div>
                      </li>
                    ))
                  )}
                </ul>
              </>
            )}

            {focus === 'argus' && (
              <>
                <div class="focus-head">
                  <h2>Argus · open payroll PRs</h2>
                  <span class="focus-sub">{awaitingCount} awaiting review</span>
                </div>
                <ul class="focus-list">
                  {payrollGroups.length === 0 ? (
                    <li class="src-empty">No Argus changes</li>
                  ) : (
                    payrollGroups.map((group) => {
                      const primary = group.primary;
                      const reviewed = isReviewed(primary);
                      const updated = updateTime(primary.updated_on, primary.created_at);
                      const author = primary.author || groupAuthors(group).join(', ');
                      const stateText = reviewed
                        ? primary.findings_count != null
                          ? `reviewed · ${primary.findings_count} ${
                              primary.findings_count === 1 ? 'finding' : 'findings'
                            }`
                          : 'reviewed'
                        : `awaiting · ${formatRelativeTime(updated)}`;
                      return (
                        <li key={group.key}>
                          <button
                            type="button"
                            class={'pr-row' + (reviewed ? ' pr-row--seen' : '')}
                            onClick={() => onOpenPullRequest(primary)}
                            aria-label={`Open PR ${primary.pr_id}, ${cleanText(group.title)}`}
                          >
                            <span class="pr-row__text">
                              <span class="pr-row__title">
                                <span>{cleanText(group.title)}</span>
                                <span class="pr-row__num">#{primary.pr_id}</span>
                              </span>
                              <span class="pr-row__meta">
                                {reviewed && <span class="pr-row__check" aria-hidden="true">✓ </span>}
                                {cleanText(author)} · {stateText}
                              </span>
                            </span>
                          </button>
                        </li>
                      );
                    })
                  )}
                </ul>
              </>
            )}

            {focus === 'hera' && (
              <>
                <div class="focus-head">
                  <h2>Hera · {heraStatus?.sprintName || 'Sprint'}</h2>
                  {heraTotal > 0 && (
                    <span class="focus-sub mono">
                      day {heraDay}/{heraTotal} · {heraPct}%
                    </span>
                  )}
                </div>
                {!heraAvailable ? (
                  <ul class="focus-list">
                    <li class="src-empty" title={heraStatus?.error}>
                      Hera unavailable
                    </li>
                  </ul>
                ) : (
                  <>
                    {heraTotal > 0 && (
                      <div
                        class="progress"
                        role="img"
                        aria-label={`Sprint is ${heraPct} percent elapsed, day ${heraDay} of ${heraTotal}`}
                      >
                        <span style={{ width: `${heraPct}%` }} />
                      </div>
                    )}
                    <ul class="focus-list">
                      {idleTickets.length === 0 ? (
                        <li class="src-empty">No idle tickets</li>
                      ) : (
                        idleTickets.map((ticket, index) => (
                          <li
                            class="hera-metric"
                            key={`${ticket.key}-${index}`}
                            aria-label={`Idle ${ticket.key}, ${ticket.idleDays} days in ${ticket.state}`}
                          >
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
              </>
            )}

          </section>
        )}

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

          <section class="home-todos" aria-labelledby="todos-h">
            <div class="sec-head">
              <h2 id="todos-h">Todos</h2>
              <p class="sec-total">
                <b>{activeTodos.length}</b> open
              </p>
            </div>

            {activeTodos.length === 0 && pendingTodos.length === 0 ? (
              <div class="empty">Nothing tracking</div>
            ) : (
              <ul class="home-todo-list">
                {activeTodos.map((todo) => (
                  <li key={todo.id}>
                    <button
                      type="button"
                      class={'home-todo-row home-todo-row--' + todo.attention_band}
                      onClick={() => onOpenTodo(todo.id)}
                      aria-label={`${todo.kind === 'solve' ? 'Solve' : 'Check'}: ${cleanText(todo.title)}`}
                    >
                      <span class={'todo-kind todo-kind--' + todo.kind}>
                        {todo.kind === 'solve' ? 'SOLVE' : 'CHECK'}
                      </span>
                      <span class="home-todo__body">
                        <span class="home-todo__title">{cleanText(todo.title)}</span>
                        <span class="home-todo__meta">
                          {todo.ticket_key || cleanText(todo.conversation) || 'Manual'} ·{' '}
                          {formatRelativeTime(todo.updated_at)}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
                {pendingTodos.length > 0 && (
                  <>
                    <li>
                      <div class="sec-head">
                        <h2>Pending</h2>
                        <p class="sec-total">
                          <b>{pendingTodos.length}</b> pending
                        </p>
                      </div>
                    </li>
                    {pendingTodos.map((todo) => (
                      <li key={todo.id}>
                        <div class={'home-todo-row home-todo-row--' + todo.attention_band}>
                          <button
                            type="button"
                            class="home-todo__main"
                            onClick={() => onOpenTodo(todo.id)}
                            aria-label={`${todo.kind === 'solve' ? 'Solve' : 'Check'}: ${cleanText(todo.title)}`}
                          >
                            <span class={'todo-kind todo-kind--' + todo.kind}>
                              {todo.kind === 'solve' ? 'SOLVE' : 'CHECK'}
                            </span>
                            <span class="home-todo__body">
                              <span class="home-todo__title">{cleanText(todo.title)}</span>
                              <span class="home-todo__meta">
                                Pending · {todo.ticket_key || cleanText(todo.conversation) || 'Manual'} ·{' '}
                                {formatRelativeTime(todo.updated_at)}
                              </span>
                            </span>
                          </button>
                          <button
                            type="button"
                            class="ack-btn"
                            onClick={() => onAcceptTodo(todo.id)}
                            aria-label={`Add todo: ${cleanText(todo.title)}`}
                          >
                            Add
                          </button>
                          <button
                            type="button"
                            class="ack-btn"
                            onClick={() => onDismissTodo(todo.id)}
                            aria-label={`Dismiss todo: ${cleanText(todo.title)}`}
                          >
                            Dismiss
                          </button>
                        </div>
                      </li>
                    ))}
                  </>
                )}
              </ul>
            )}
          </section>
        </div>
      </div>
    </section>
  );
}
