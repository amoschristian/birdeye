import { useState, useEffect, useRef, useCallback } from 'preact/hooks';
import type {
  AppConfig, TabState, Notification, ChatEvent, MonitorData, SpotifyState,
  CalendarEvent, PayrollChange, ServerMessage, ClientMessage,
  SpotifyLoopMode, OlympusStatus, HeraStatus, UnreadCounts, Todo,
} from '../types';
import { useSound } from './useSound';

export type SpotifyCommand =
  | { command: 'play_pause' | 'next' | 'previous' }
  | { command: 'shuffle'; value: boolean }
  | { command: 'loop'; value: SpotifyLoopMode };


interface UseWebSocketReturn {
  apps: AppConfig[];
  tabs: TabState[];
  notifications: Notification[];
  chatEvents: ChatEvent[];
  monitorData: MonitorData | null;
  spotifyData: SpotifyState | null;
  calendarEvents: CalendarEvent[];
  connected: boolean;
  unreadCounts: UnreadCounts | null;
  soundMuted: boolean;
  manualSoundMuted: boolean;
  toggleSoundMuted: () => void;
  setEventSoundMuted: (muted: boolean) => void;
  markRead: (id: number) => void;
  deleteNotification: (id: number) => void;
  markAllRead: (appId?: string, scope?: string | null) => void;
  clearRead: () => void;
  chatMarkRead: (appId: string, conversation: string) => void;
  chatMarkAppRead: (appId: string) => void;
  focusApp: (appId: string, notifId?: number, conversation?: string) => Promise<boolean>;
  spotifyCommand: (command: SpotifyCommand) => void;
  switchWorkspace: () => void;
  goToWorkspace: (workspace: number) => void;
  payrollChanges: PayrollChange[];
  openPayroll: (url: string) => void;
  olympusStatus: OlympusStatus | null;
  heraStatus: HeraStatus | null;
  ackOlympus: () => void;
  todos: Todo[];
  todoDone: (id: number) => void;
  todoAccept: (id: number) => void;
  todoDismiss: (id: number) => void;
  todoSnooze: (id: number) => void;
  todoAdd: (title: string, kind: 'check' | 'solve') => void;
}

interface PendingFocus {
  appId: string;
  resolve: (ok: boolean) => void;
  timer: number;
}

function calcUnreadCounts(notifications: Notification[]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const n of notifications) {
    if (!n.is_read) {
      counts[n.app_id] = (counts[n.app_id] || 0) + 1;
    }
  }
  return counts;
}

export function useWebSocket(host: string): UseWebSocketReturn {
  const [apps, setApps] = useState<AppConfig[]>([]);
  const [tabs, setTabs] = useState<TabState[]>([]);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [chatEvents, setChatEvents] = useState<ChatEvent[]>([]);
  const [monitorData, setMonitorData] = useState<MonitorData | null>(null);
  const [spotifyData, setSpotifyData] = useState<SpotifyState | null>(null);
  const [calendarEvents, setCalendarEvents] = useState<CalendarEvent[]>([]);
  const [payrollChanges, setPayrollChanges] = useState<PayrollChange[]>([]);
  const [olympusStatus, setOlympusStatus] = useState<OlympusStatus | null>(null);
  const [heraStatus, setHeraStatus] = useState<HeraStatus | null>(null);
  const [todos, setTodos] = useState<Todo[]>([]);
  const [connected, setConnected] = useState(false);
  const [unreadCounts, setUnreadCounts] = useState<UnreadCounts | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const retryRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryCountRef = useRef(0);
  const appsRef = useRef<AppConfig[]>([]);
  const pendingFocusRef = useRef<PendingFocus[]>([]);

  const {
    play: playSound,
    muted: soundMuted,
    manualMuted: manualSoundMuted,
    toggleMuted: toggleSoundMuted,
    setEventMuted: setEventSoundMuted,
  } = useSound();

  // Keep ref in sync with apps state
  useEffect(() => {
    appsRef.current = apps;
  }, [apps]);

  // Prefer server unreadByApp; fall back to counting unread notification rows.
  useEffect(() => {
    const local = calcUnreadCounts(notifications);
    setApps((prev) =>
      prev.map((a) => ({
        ...a,
        unread: unreadCounts
          ? (unreadCounts.unreadByApp[a.id] ?? 0)
          : (local[a.id] || 0),
      }))
    );
  }, [notifications, unreadCounts]);

  const applyUnread = useCallback((data: Partial<UnreadCounts>) => {
    if (!data || !data.unreadByApp || typeof data.unreadByApp !== 'object') return;
    setUnreadCounts({
      unreadByApp: data.unreadByApp,
      primaryUnreadByApp: data.primaryUnreadByApp ?? data.unreadByApp,
      unreadByRoom: data.unreadByRoom ?? {},
    });
  }, []);

  const resolvePendingFocus = useCallback((appId: string, success: boolean) => {
    const remaining: PendingFocus[] = [];
    for (const pending of pendingFocusRef.current) {
      if (pending.appId === appId) {
        clearTimeout(pending.timer);
        pending.resolve(success);
      } else {
        remaining.push(pending);
      }
    }
    pendingFocusRef.current = remaining;
  }, []);

  const failPendingFocus = useCallback(() => {
    const pending = pendingFocusRef.current;
    pendingFocusRef.current = [];
    for (const entry of pending) {
      clearTimeout(entry.timer);
      entry.resolve(false);
    }
  }, []);

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN ||
        wsRef.current?.readyState === WebSocket.CONNECTING) return;

    const ws = new WebSocket(`ws://${host}/ws/dashboard`);

    ws.onopen = () => {
      setConnected(true);
      retryCountRef.current = 0;
    };

    ws.onmessage = (event) => {
      try {
        const data: ServerMessage = JSON.parse(event.data);

        if (data.type === 'state') {
          setApps(data.apps.map((a) => ({ ...a, unread: 0 })));
          setTabs(data.tabs);
          setNotifications(data.notifications);
          setChatEvents(data.chat_events ?? []);
          applyUnread(data);
        } else if (data.type === 'tabs') {
          setApps((prev) => {
            const incoming = data.apps;
            return incoming.map((a) => {
              const existing = prev.find((p) => p.id === a.id);
              return { ...a, unread: existing?.unread || 0 };
            });
          });
          setTabs(data.tabs);
          applyUnread(data);
        } else if (data.type === 'notification') {
          setNotifications((prev) => [data.notification, ...prev].slice(0, 200));
          applyUnread(data);
          // A deploy/test room is read on the user's schedule, so it never
          // chimes — the split would be cosmetic otherwise.
          if (!data.notification.room_scope) {
            const app = appsRef.current.find((a) => a.id === data.notification.app_id);
            playSound(app?.sound || 'default');
          }
        } else if (data.type === 'notification_read') {
          setNotifications((prev) =>
            prev.map((n) => (n.id === data.id ? { ...n, is_read: true } : n))
          );
          applyUnread(data);
        } else if (data.type === 'notification_deleted') {
          setNotifications((prev) => prev.filter((n) => n.id !== data.id));
          applyUnread(data);
        } else if (data.type === 'focus_ack') {
          resolvePendingFocus(data.appId, data.success);
          console.log(`Focus ${data.appId}: ${data.success ? '✓' : '✗'}${data.reason ? ` (${data.reason})` : ''}`);
        } else if (data.type === 'monitor') {
          setMonitorData({
            cpu: data.cpu,
            ram: data.ram,
            disk: data.disk,
            net: data.net,
            ts: data.ts,
          });
        } else if (data.type === 'spotify') {
          setSpotifyData({
            available: data.available,
            playing: data.playing,
            title: data.title,
            artist: data.artist,
            album: data.album,
            artUrl: data.artUrl,
            duration: data.duration,
            position: data.position,
            shuffle: data.shuffle,
            loop: data.loop,
          });
        } else if (data.type === 'calendar') {
          setCalendarEvents(data.events);
        } else if (data.type === 'payroll_changes') {
          setPayrollChanges(data.changes);
        } else if (data.type === 'olympus_status') {
          setOlympusStatus({
            available: data.available,
            url: data.url,
            range: data.range,
            issues: data.issues,
            occurrences: data.occurrences,
            events: data.events,
            by_severity: data.by_severity,
            unacked_issues: data.unacked_issues,
            unacked_occurrences: data.unacked_occurrences,
            unacked_by_env: data.unacked_by_env,
            unacked_items: data.unacked_items,
            payroll: data.payroll,
            top_issue: data.top_issue,
            last_seen: data.last_seen,
            checked_at: data.checked_at,
            error: data.error,
          });
        } else if (data.type === 'hera_status') {
          setHeraStatus({
            available: data.available,
            sprintName: data.sprintName,
            sprintDay: data.sprintDay,
            sprintTotal: data.sprintTotal,
            stuckCount: data.stuckCount,
            handoffGaps: data.handoffGaps,
            idleTickets: data.idleTickets ?? [],
            error: data.error,
          });
        } else if (data.type === 'todos') {
          setTodos(data.todos);
        }
      } catch {
        // ignore malformed messages
      }
    };

    ws.onclose = () => {
      setConnected(false);
      failPendingFocus();
      wsRef.current = null;
      scheduleRetry();
    };

    ws.onerror = () => ws.close();
    wsRef.current = ws;
  }, [host, applyUnread, resolvePendingFocus, failPendingFocus]);

  const scheduleRetry = useCallback(() => {
    if (retryRef.current) return;
    const delay = Math.min(2000 * Math.pow(2, retryCountRef.current), 30000);
    retryCountRef.current++;
    retryRef.current = setTimeout(() => {
      retryRef.current = null;
      connect();
    }, delay);
  }, [connect]);

  useEffect(() => {
    connect();
    return () => {
      if (retryRef.current) clearTimeout(retryRef.current);
      wsRef.current?.close();
    };
  }, [connect]);

  const sendMessage = useCallback((msg: ClientMessage) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(msg));
    }
  }, []);

  const isOpen = useCallback(() => wsRef.current?.readyState === WebSocket.OPEN, []);

  useEffect(() => {
    if (!connected || !isOpen()) return;
    sendMessage({ action: 'sound_muted', muted: soundMuted });
  }, [soundMuted, connected, sendMessage, isOpen]);

  const markRead = useCallback((id: number) => {
    if (!isOpen()) return;
    sendMessage({ action: 'mark_read', id });
    // Optimistically mark as read in local state
    setNotifications((prev) =>
      prev.map((n) => (n.id === id ? { ...n, is_read: true } : n))
    );
  }, [sendMessage, isOpen]);

  const deleteNotification = useCallback((id: number) => {
    if (!isOpen()) return;
    sendMessage({ action: 'notification_delete', id });
    // Optimistically drop it; the server echo confirms.
    setNotifications((prev) => prev.filter((n) => n.id !== id));
  }, [sendMessage, isOpen]);

  const clearRead = useCallback(() => {
    if (!isOpen()) return;
    sendMessage({ action: 'clear_read' });
    // Optimistically remove read notifications
    setNotifications((prev) => prev.filter((n) => !n.is_read));
  }, [sendMessage, isOpen]);

  const markAllRead = useCallback((appId?: string, scope?: string | null) => {
    if (!isOpen()) return;
    // Omitting scope marks everything; "" marks the primary view only, which
    // is what the main board clears so room traffic is not swept away unseen.
    const scoped = scope !== undefined;
    sendMessage({
      action: 'mark_all_read',
      appId,
      ...(scoped ? { scope: scope ?? '' } : {}),
    });
    // Optimistically mark the same rows read
    setNotifications((prev) =>
      prev.map((n) => {
        if (n.is_read) return n;
        if (appId && n.app_id !== appId) return n;
        if (scoped && (n.room_scope ?? '') !== (scope ?? '')) return n;
        return { ...n, is_read: true };
      })
    );
  }, [sendMessage, isOpen]);

  const chatMarkRead = useCallback((appId: string, conversation: string) => {
    const target = conversation.trim();
    if (!isOpen() || !appId || !target) return;
    sendMessage({ action: 'chat_mark_read', appId, conversation: target });
  }, [sendMessage, isOpen]);

  const chatMarkAppRead = useCallback((appId: string) => {
    if (!isOpen() || !appId) return;
    sendMessage({ action: 'chat_mark_app_read', appId });
  }, [sendMessage, isOpen]);

  const switchWorkspace = useCallback(() => {
    sendMessage({ action: 'switch_workspace', next: true });
  }, [sendMessage]);

  const goToWorkspace = useCallback((workspace: number) => {
    sendMessage({ action: 'switch_workspace', workspace });
  }, [sendMessage]);

  const focusApp = useCallback((appId: string, notifId?: number, conversation?: string): Promise<boolean> => {
    return new Promise((resolve) => {
      if (!isOpen()) {
        resolve(false);
        return;
      }
      sendMessage({
        action: 'focus',
        appId,
        ...(notifId ? { notifId } : {}),
        ...(conversation ? { conversation } : {}),
      });
      const timer = window.setTimeout(() => {
        pendingFocusRef.current = pendingFocusRef.current.filter(
          (entry) => entry.timer !== timer
        );
        resolve(false);
      }, 4000);
      pendingFocusRef.current.push({ appId, resolve, timer });
    });
  }, [sendMessage, isOpen]);

  const spotifyCommand = useCallback((command: SpotifyCommand) => {
    sendMessage({ action: 'spotify', ...command });
  }, [sendMessage]);

  const openPayroll = useCallback((url: string) => {
    sendMessage({ action: 'payroll_open', url });
  }, [sendMessage]);

  const ackOlympus = useCallback(() => {
    sendMessage({ action: 'olympus_ack' });
  }, [sendMessage]);

  const todoDone = useCallback((id: number) => {
    sendMessage({ action: 'todo_done', id });
  }, [sendMessage]);

  const todoAccept = useCallback((id: number) => {
    sendMessage({ action: 'todo_accept', id });
  }, [sendMessage]);

  const todoDismiss = useCallback((id: number) => {
    sendMessage({ action: 'todo_dismiss', id });
  }, [sendMessage]);

  const todoSnooze = useCallback((id: number) => {
    sendMessage({ action: 'todo_snooze', id });
  }, [sendMessage]);

  const todoAdd = useCallback((title: string, kind: 'check' | 'solve') => {
    sendMessage({ action: 'todo_add', title, kind });
  }, [sendMessage]);

  return { apps, tabs, notifications, chatEvents, payrollChanges, monitorData, spotifyData, calendarEvents, connected, unreadCounts, soundMuted, manualSoundMuted, toggleSoundMuted, setEventSoundMuted, markRead, deleteNotification, markAllRead, clearRead, chatMarkRead, chatMarkAppRead, focusApp, spotifyCommand, switchWorkspace, goToWorkspace, openPayroll, olympusStatus, heraStatus, ackOlympus, todos, todoDone, todoAccept, todoDismiss, todoSnooze, todoAdd };
}
