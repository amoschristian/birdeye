import { useState, useEffect, useRef, useCallback } from 'preact/hooks';
import type {
  AppConfig, TabState, Notification, MonitorData, SpotifyState,
  CalendarEvent, PayrollChange, ServerMessage, ClientMessage,
  SpotifyLoopMode, ErrorGroup, ErrorSummary, ErrorStatus, ErrorEvent,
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
  monitorData: MonitorData | null;
  spotifyData: SpotifyState | null;
  calendarEvents: CalendarEvent[];
  connected: boolean;
  soundMuted: boolean;
  manualSoundMuted: boolean;
  toggleSoundMuted: () => void;
  setEventSoundMuted: (muted: boolean) => void;
  markRead: (id: number) => void;
  deleteNotification: (id: number) => void;
  markAllRead: (appId?: string, scope?: string | null) => void;
  clearRead: () => void;
  focusApp: (appId: string, notifId?: number) => void;
  spotifyCommand: (command: SpotifyCommand) => void;
  switchWorkspace: () => void;
  goToWorkspace: (workspace: number) => void;
  payrollChanges: PayrollChange[];
  payrollRefreshing: boolean;
  /** The last manual refresh's result; `at` makes repeats distinguishable. */
  payrollRefresh: { updated: number; at: number } | null;
  refreshPayroll: () => void;
  ackPayroll: (id: number) => void;
  ackAllPayroll: () => void;
  openPayroll: (url: string) => void;
  errorGroups: ErrorGroup[];
  errorSummary: ErrorSummary | null;
  errorStatus: ErrorStatus | null;
  errorsRefreshing: boolean;
  /** The last manual refresh's result; `at` makes repeats distinguishable. */
  errorsRefresh: { updated: number; at: number } | null;
  refreshErrors: () => void;
  /** Occurrences of one group, keyed by group key; filled by requestErrorGroup. */
  errorEvents: Record<string, ErrorEvent[]>;
  requestErrorGroup: (key: string, days: number) => void;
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
  const [monitorData, setMonitorData] = useState<MonitorData | null>(null);
  const [spotifyData, setSpotifyData] = useState<SpotifyState | null>(null);
  const [calendarEvents, setCalendarEvents] = useState<CalendarEvent[]>([]);
  const [payrollChanges, setPayrollChanges] = useState<PayrollChange[]>([]);
  const [payrollRefreshing, setPayrollRefreshing] = useState(false);
  const [payrollRefresh, setPayrollRefresh] =
    useState<{ updated: number; at: number } | null>(null);
  const [errorGroups, setErrorGroups] = useState<ErrorGroup[]>([]);
  const [errorSummary, setErrorSummary] = useState<ErrorSummary | null>(null);
  const [errorStatus, setErrorStatus] = useState<ErrorStatus | null>(null);
  const [errorsRefreshing, setErrorsRefreshing] = useState(false);
  const [errorsRefresh, setErrorsRefresh] =
    useState<{ updated: number; at: number } | null>(null);
  const [errorEvents, setErrorEvents] = useState<Record<string, ErrorEvent[]>>({});
  const [connected, setConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const retryRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryCountRef = useRef(0);
  const appsRef = useRef<AppConfig[]>([]);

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

  // Recalculate unread counts whenever notifications change
  useEffect(() => {
    const counts = calcUnreadCounts(notifications);
    setApps((prev) => prev.map((a) => ({ ...a, unread: counts[a.id] || 0 })));
  }, [notifications]);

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
        } else if (data.type === 'tabs') {
          setApps((prev) => {
            const incoming = data.apps;
            return incoming.map((a) => {
              const existing = prev.find((p) => p.id === a.id);
              return { ...a, unread: existing?.unread || 0 };
            });
          });
          setTabs(data.tabs);
        } else if (data.type === 'notification') {
          setNotifications((prev) => [data.notification, ...prev].slice(0, 200));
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
        } else if (data.type === 'notification_deleted') {
          setNotifications((prev) => prev.filter((n) => n.id !== data.id));
        } else if (data.type === 'focus_ack') {
          console.log(`Focus ${data.appId}: ${data.success ? '✓' : '✗'}`);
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
        } else if (data.type === 'payroll_refreshed') {
          setPayrollRefreshing(false);
          setPayrollRefresh({ updated: data.updated, at: Date.now() });
        } else if (data.type === 'errors') {
          setErrorGroups(data.groups);
          setErrorSummary(data.summary);
          setErrorStatus(data.status);
          setErrorsRefreshing(data.status.syncing);
        } else if (data.type === 'errors_refreshed') {
          setErrorsRefreshing(false);
          setErrorsRefresh({ updated: data.new, at: Date.now() });
        } else if (data.type === 'error_group') {
          setErrorEvents((prev) => ({ ...prev, [data.key]: data.events }));
        }
      } catch {
        // ignore malformed messages
      }
    };

    ws.onclose = () => {
      setConnected(false);
      wsRef.current = null;
      scheduleRetry();
    };

    ws.onerror = () => ws.close();
    wsRef.current = ws;
  }, [host]);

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

  const markRead = useCallback((id: number) => {
    sendMessage({ action: 'mark_read', id });
    // Optimistically mark as read in local state
    setNotifications((prev) =>
      prev.map((n) => (n.id === id ? { ...n, is_read: true } : n))
    );
  }, [sendMessage]);

  const deleteNotification = useCallback((id: number) => {
    sendMessage({ action: 'notification_delete', id });
    // Optimistically drop it; the server echo confirms.
    setNotifications((prev) => prev.filter((n) => n.id !== id));
  }, [sendMessage]);

  const clearRead = useCallback(() => {
    sendMessage({ action: 'clear_read' });
    // Optimistically remove read notifications
    setNotifications((prev) => prev.filter((n) => !n.is_read));
  }, [sendMessage]);

  const markAllRead = useCallback((appId?: string, scope?: string | null) => {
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
  }, [sendMessage]);

  const switchWorkspace = useCallback(() => {
    sendMessage({ action: 'switch_workspace', next: true });
  }, [sendMessage]);

  const goToWorkspace = useCallback((workspace: number) => {
    sendMessage({ action: 'switch_workspace', workspace });
  }, [sendMessage]);

  const focusApp = useCallback((appId: string, notifId?: number) => {
    sendMessage({ action: 'focus', appId, ...(notifId ? { notifId } : {}) });
  }, [sendMessage]);

  const spotifyCommand = useCallback((command: SpotifyCommand) => {
    sendMessage({ action: 'spotify', ...command });
  }, [sendMessage]);

  const refreshPayroll = useCallback(() => {
    setPayrollRefreshing(true);
    sendMessage({ action: 'payroll_refresh' });
  }, [sendMessage]);

  const ackPayroll = useCallback((id: number) => {
    sendMessage({ action: 'payroll_ack', id });
    setPayrollChanges((prev) => prev.map((change) => (change.id === id ? { ...change, seen: true } : change)));
  }, [sendMessage]);

  const ackAllPayroll = useCallback(() => {
    sendMessage({ action: 'payroll_ack_all' });
    setPayrollChanges((prev) => prev.map((change) => ({ ...change, seen: true })));
  }, [sendMessage]);

  const openPayroll = useCallback((url: string) => {
    sendMessage({ action: 'payroll_open', url });
  }, [sendMessage]);

  const refreshErrors = useCallback(() => {
    setErrorsRefreshing(true);
    sendMessage({ action: 'errors_refresh' });
  }, [sendMessage]);

  const requestErrorGroup = useCallback((key: string, days: number) => {
    // Drop the previous window's rows so the detail cannot show one range
    // under another range's header while the answer is in flight.
    setErrorEvents((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
    sendMessage({ action: 'error_group', key, days });
  }, [sendMessage]);

  return { apps, tabs, notifications, payrollChanges, payrollRefreshing, payrollRefresh, refreshPayroll, monitorData, spotifyData, calendarEvents, connected, soundMuted, manualSoundMuted, toggleSoundMuted, setEventSoundMuted, markRead, deleteNotification, markAllRead, clearRead, focusApp, spotifyCommand, switchWorkspace, goToWorkspace, ackPayroll, ackAllPayroll, openPayroll, errorGroups, errorSummary, errorStatus, errorsRefreshing, errorsRefresh, refreshErrors, errorEvents, requestErrorGroup };
}
