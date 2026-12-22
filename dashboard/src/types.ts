export interface ChatConversation {
  name: string;
  unread: number | null;
  snippet?: string;
  sender?: string;
  ts?: number;
}

export interface TabState {
  tab_id: number;
  window_id: number;
  app_id: string;
  app_name: string;
  unread: number;
  title?: string;
  last_message: string | null;
  last_time: number;
  unread_title?: number | null;
  conversations?: ChatConversation[];
  chat_updated_at?: number | null;
}

export interface ChatEvent {
  id: number;
  app_id: string;
  conversation: string;
  sender: string;
  snippet: string;
  event_ts: number; // message time in milliseconds
  received_at: number; // epoch seconds
  kind: 'message' | 'reaction' | string;
  mine: boolean;
  read_at: number | null;
}

export interface UnreadCounts {
  unreadByApp: Record<string, number>;
  primaryUnreadByApp?: Record<string, number>;
  unreadByRoom?: Record<string, number>;
}

/** Rooms of an app that get their own view instead of its primary channel. */
export interface RoomGroupConfig {
  key: string;
  label: string;
  rooms: string[];
}

export interface AppConfig {
  id: string;
  name: string;
  type: 'browser' | 'native';
  group: string;
  icon: string;
  sound: string;
  enabled: boolean;
  unread: number; // server unreadByApp when present, else local unread-row count
  roomGroups?: RoomGroupConfig[];
  selfSenders?: string[]; // owner's own sender names, for filtering own messages out of previews
}

export interface Notification {
  id: number;
  app_id: string;
  app_name: string;
  summary: string;
  body: string;
  is_read: boolean;
  created_at: number;
  notif_id: number | null;
  x_shell_sender: string;
  is_important: boolean;
  // Decision facts as stored, plus the band/score derived from them on the
  // server. Null probabilities mean unclassified — the legacy rule decided.
  needs_me: number | null;
  urgency: number | null;
  jev_model: string | null;
  decided_at: number | null;
  attention_score: number;
  attention_band: 'pinned' | 'top' | 'current' | 'unclassified' | 'quiet';
  // Room the notification came from, and the configured group it belongs to
  // (null for the app's primary view). Derived server-side from the summary.
  room?: string;
  room_scope?: string | null;
}

export interface ServerStateMessage extends UnreadCounts {
  type: 'state';
  tabs: TabState[];
  notifications: Notification[];
  apps: AppConfig[];
  chat_events?: ChatEvent[];
}

export interface ServerTabsMessage extends UnreadCounts {
  type: 'tabs';
  tabs: TabState[];
  apps: AppConfig[];
}

export interface ServerNotificationMessage extends Partial<UnreadCounts> {
  type: 'notification';
  notification: Notification;
}

export interface ServerNotificationReadMessage extends Partial<UnreadCounts> {
  type: 'notification_read';
  id: number;
}

export interface ServerNotificationDeletedMessage extends Partial<UnreadCounts> {
  type: 'notification_deleted';
  id: number;
}

export interface ServerFocusAckMessage {
  type: 'focus_ack';
  appId: string;
  success: boolean;
  reason?: string;
}

export type ServerMessage =
  | ServerStateMessage
  | ServerTabsMessage
  | ServerNotificationMessage
  | ServerNotificationReadMessage
  | ServerNotificationDeletedMessage
  | ServerFocusAckMessage
  | ServerMonitorMessage
  | ServerSpotifyMessage
  | ServerCalendarMessage
  | ServerPayrollChangesMessage
  | ServerOlympusMessage
  | ServerHeraMessage
  | ServerTodosMessage;

export interface ClientFocusAction {
  action: 'focus';
  appId: string;
  notifId?: number;
  conversation?: string;
}

export interface ClientMarkReadAction {
  action: 'mark_read';
  id: number;
}

export interface ClientNotificationDeleteAction {
  action: 'notification_delete';
  id: number;
}

export interface ClientClearReadAction {
  action: 'clear_read';
}

export interface ClientSoundMutedAction {
  action: 'sound_muted';
  muted: boolean;
}

export interface ClientMarkAllReadAction {
  action: 'mark_all_read';
  appId?: string;
  /** Room group inside the app; "" is its primary view, omitted is the whole app. */
  scope?: string;
}

export interface ClientChatMarkAppReadAction {
  action: 'chat_mark_app_read';
  appId: string;
}

export interface ClientChatMarkReadAction {
  action: 'chat_mark_read';
  appId: string;
  conversation: string;
}

export interface ServerWorkspaceAckMessage {
  type: 'workspace_ack';
  workspace: number;
  success: boolean;
}

export type ClientMessage = ClientFocusAction | ClientMarkReadAction | ClientNotificationDeleteAction | ClientClearReadAction | ClientSoundMutedAction | ClientMarkAllReadAction | ClientChatMarkReadAction | ClientChatMarkAppReadAction | ClientSwitchWorkspaceAction | ClientSpotifyAction | ClientPayrollOpenAction | ClientOlympusAckAction | ClientTodoAction | ClientTodoAddAction;

// ── Monitor types ─────────────────────────────────────────────────

export interface MonitorData {
  cpu: number;
  ram: {
    used: number;
    total: number;
    percent: number;
  };
  disk: {
    used: number;
    total: number;
    percent: number;
  };
  net: {
    dl: number;
    ul: number;
  };
  ts: number;
}

export interface ServerMonitorMessage {
  type: 'monitor';
  cpu: number;
  ram: { used: number; total: number; percent: number };
  disk: { used: number; total: number; percent: number };
  net: { dl: number; ul: number };
  ts: number;
}

// ── Spotify types ─────────────────────────────────────────────────

export type SpotifyLoopMode = 'None' | 'Track' | 'Playlist';

export interface SpotifyState {
  available: boolean;
  playing: boolean;
  title: string;
  artist: string;
  album: string;
  artUrl: string;
  duration: number;
  position: number;
  shuffle: boolean;
  loop: SpotifyLoopMode;
}

export interface ServerSpotifyMessage {
  type: 'spotify';
  available: boolean;
  playing: boolean;
  title: string;
  artist: string;
  album: string;
  artUrl: string;
  duration: number;
  position: number;
  shuffle: boolean;
  loop: SpotifyLoopMode;
}

export interface ClientSwitchWorkspaceAction {
  action: 'switch_workspace';
  workspace?: number;
  next?: boolean;
}

export interface ClientSpotifyAction {
  action: 'spotify';
  command: 'play_pause' | 'next' | 'previous' | 'seek' | 'shuffle' | 'loop';
  position_ms?: number;
  value?: boolean | SpotifyLoopMode;
}

export interface ClientOlympusAckAction {
  action: 'olympus_ack';
}

// ── Calendar types ────────────────────────────────────────────────

export interface CalendarEvent {
  id: string;
  summary: string;
  start: number;
  end: number;
  location?: string;
  description?: string;
}

export interface ServerCalendarMessage {
  type: 'calendar';
  events: CalendarEvent[];
}

// ── Payroll changes ───────────────────────────────────────────────

/**
 * One pull request the server decided is payroll, with the evidence it
 * matched on so the panel can say why the row is there.
 */
export interface PayrollChange {
  id: number;
  repo: string;
  pr_id: number;
  title: string;
  author: string;
  source_branch: string;
  destination_branch: string;
  url: string;
  updated_on: string; // ISO timestamp, sortable
  file_count: number;
  matched_paths: string[];
  matched_terms: string[];
  reason: 'path' | 'summary' | 'jev' | '';
  jev_payroll: number | null;
  created_at: number;
  // Review metadata mirrored from Argus; missing fields fall back to the
  // awaiting-review rendering.
  review_status?: string;
  findings_count?: number | null;
  reviewed_at?: string | null;
  seen?: boolean;
}

export interface ServerPayrollChangesMessage {
  type: 'payroll_changes';
  changes: PayrollChange[];
}

export interface ClientPayrollOpenAction {
  action: 'payroll_open';
  url: string;
}

// ── Olympus payroll errors ────────────────────────────────────────

/** The most recent active issue, for the widget's one-line summary. */
export interface OlympusTopIssue {
  endpoint: string;
  exception_type: string;
  severity: string;
  occurrences: number;
  last_seen: number;
  /** Environments Olympus saw the issue in, e.g. ["uat"]. */
  environments: string[];
}

/** One unacknowledged payroll issue, for the per-row list on Home. */
export interface OlympusUnackedItem {
  issue_key: string;
  exception_type: string;
  exception_value: string;
  endpoint: string;
  culprit: string;
  environments: string[];
  occurrences: number;
  last_seen: number | null;
  payroll: boolean;
}

/** Compact status polled from Olympus; `available` is false when it is down. */
export interface OlympusStatus {
  available: boolean;
  url: string;
  range: string;
  issues: number;
  occurrences: number;
  events: number;
  by_severity: Record<string, number>;
  /** Issues whose issue_key is not in the server's ack table. */
  unacked_issues: number;
  unacked_occurrences: number;
  unacked_by_env?: { prod: number; uat: number; rel: number };
  unacked_items?: OlympusUnackedItem[];
  payroll?: boolean;
  top_issue: OlympusTopIssue | null;
  last_seen: number | null;
  checked_at: number;
  error: string;
}

export type ServerOlympusMessage = OlympusStatus & { type: 'olympus_status' };

// ── Hera sprint signals ───────────────────────────────────────────

export interface HeraIdleTicket {
  key: string;
  state: string;
  idleDays: number;
}

export interface HeraStatus {
  available: boolean;
  sprintName: string;
  sprintDay: number;
  sprintTotal: number;
  stuckCount: number;
  handoffGaps: number;
  idleTickets: HeraIdleTicket[];
  error: string;
}

export type ServerHeraMessage = HeraStatus & { type: 'hera_status' };

// ── Assistant todos ───────────────────────────────────────────────

/** One ask Jev judged worth tracking, from a chat burst or a Jira mention. */
export interface Todo {
  id: number;
  kind: 'check' | 'solve';
  title: string;
  snippet: string;
  source_type: 'chat' | 'jira_comment' | string;
  source_ref: string;
  app_id: string;
  conversation: string;
  sender: string;
  ticket_key: string;
  url: string;
  needs_check: number | null;
  needs_solution: number | null;
  urgency: number | null;
  jev_model: string | null;
  mentions_me: boolean;
  state: 'open' | 'pending' | 'done' | 'dismissed' | 'snoozed';
  snooze_until: number | null;
  created_at: number;
  updated_at: number;
  acted_at: number | null;
  // Priority derived server-side from the stored probabilities.
  attention_score: number;
  attention_band: 'pinned' | 'top' | 'current' | 'quiet';
}

export interface ServerTodosMessage {
  type: 'todos';
  todos: Todo[];
}

export interface ClientTodoAction {
  action: 'todo_done' | 'todo_dismiss' | 'todo_snooze' | 'todo_accept';
  id: number;
}

export interface ClientTodoAddAction {
  action: 'todo_add';
  title: string;
  kind: 'check' | 'solve';
}
