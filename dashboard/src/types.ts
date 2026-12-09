export interface TabState {
  tab_id: number;
  window_id: number;
  app_id: string;
  app_name: string;
  unread: number;
  last_message: string | null;
  last_time: number;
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
  unread: number; // populated from SQLite, not from TabState
  roomGroups?: RoomGroupConfig[];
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

export interface ServerStateMessage {
  type: 'state';
  tabs: TabState[];
  notifications: Notification[];
  apps: AppConfig[];
}

export interface ServerTabsMessage {
  type: 'tabs';
  tabs: TabState[];
  apps: AppConfig[];
}

export interface ServerNotificationMessage {
  type: 'notification';
  notification: Notification;
}

export interface ServerNotificationReadMessage {
  type: 'notification_read';
  id: number;
}

export interface ServerNotificationDeletedMessage {
  type: 'notification_deleted';
  id: number;
}

export interface ServerFocusAckMessage {
  type: 'focus_ack';
  appId: string;
  success: boolean;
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
  | ServerPayrollRefreshedMessage
  | ServerErrorsMessage
  | ServerErrorsRefreshedMessage
  | ServerErrorGroupMessage;

export interface ClientFocusAction {
  action: 'focus';
  appId: string;
  notifId?: number;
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

export interface ClientMarkAllReadAction {
  action: 'mark_all_read';
  appId?: string;
  /** Room group inside the app; "" is its primary view, omitted is the whole app. */
  scope?: string;
}

export interface ServerWorkspaceAckMessage {
  type: 'workspace_ack';
  workspace: number;
  success: boolean;
}

export type ClientMessage = ClientFocusAction | ClientMarkReadAction | ClientNotificationDeleteAction | ClientClearReadAction | ClientMarkAllReadAction | ClientSwitchWorkspaceAction | ClientSpotifyAction | ClientPayrollRefreshAction | ClientPayrollAckAction | ClientPayrollAckAllAction | ClientPayrollOpenAction | ClientErrorsRefreshAction | ClientErrorGroupAction;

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

export interface ClientErrorGroupAction {
  action: 'error_group';
  key: string;
  days: number;
}

// ── Calendar types ────────────────────────────────────────────────

export interface CalendarEvent {
  id: string;
  summary: string;
  start: number;
  end: number;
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
  seen: boolean;
  created_at: number;
}

export interface ServerPayrollChangesMessage {
  type: 'payroll_changes';
  changes: PayrollChange[];
}

export interface ServerPayrollRefreshedMessage {
  type: 'payroll_refreshed';
  updated: number;
}

export interface ClientPayrollRefreshAction {
  action: 'payroll_refresh';
}

export interface ClientPayrollAckAction {
  action: 'payroll_ack';
  id: number;
}

export interface ClientPayrollAckAllAction {
  action: 'payroll_ack_all';
}

export interface ClientPayrollOpenAction {
  action: 'payroll_open';
  url: string;
}

// ── Error analytics ───────────────────────────────────────────────

export type ErrorSeverity = 'critical' | 'error' | 'warning' | 'info';

/** One `source|endpoint|exception` bucket, with counts per lookback window. */
export interface ErrorGroup {
  key: string;
  source: 'django' | 'sentry';
  endpoint: string;
  exception_type: string;
  severity: ErrorSeverity;
  payroll: boolean;
  count_24h: number;
  count_7d: number;
  count_30d: number;
  first_seen: number;
  last_seen: number;
  environments: string[];
  short_ids: string[];
  sample_value: string;
  sample_culprit: string;
}

export interface ErrorSummary {
  totals: Record<'24h' | '7d' | '30d', number>;
  severity: Record<'24h' | '7d' | '30d', Partial<Record<ErrorSeverity, number>>>;
  daily: { day: number; count: number }[];
  groups: Record<'24h' | '7d' | '30d', number>;
}

export interface ErrorStatus {
  syncing: boolean;
  last_poll_at: number;
  last_new: number;
  error: string;
  range_days: number;
}

export interface ErrorEvent {
  id: number;
  source: 'django' | 'sentry';
  occurred_at: number;
  received_at: number;
  environment: string;
  endpoint: string;
  http_method: string;
  exception_type: string;
  exception_value: string;
  severity: ErrorSeverity;
  short_id: string;
  issue_url: string;
  culprit: string;
  traceback: string;
  request_url: string;
  tags: string; // JSON object as stored
}

export interface ServerErrorsMessage {
  type: 'errors';
  groups: ErrorGroup[];
  summary: ErrorSummary;
  status: ErrorStatus;
}

export interface ServerErrorsRefreshedMessage {
  type: 'errors_refreshed';
  new: number;
}

export interface ServerErrorGroupMessage {
  type: 'error_group';
  key: string;
  days: number;
  events: ErrorEvent[];
}

export interface ClientErrorsRefreshAction {
  action: 'errors_refresh';
}
