import { useCallback, useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { useWebSocket } from '../hooks/useWebSocket';
import type { ErrorEvent, ErrorGroup, Notification, PayrollChange } from '../types';
import {
  appOf,
  isPriority,
  sortByAttention,
  unreadInConversation,
  type GroupFilter,
} from './helpers';
import { Dock, type Screen } from './components/Dock';
import { HomeScreen } from './components/HomeScreen';
import { TrafficScreen } from './components/TrafficScreen';
import { RoomsScreen } from './components/RoomsScreen';
import { roomGroupCounts, type RoomGroupCount } from '../utils/rooms';
import { PayrollScreen } from './components/PayrollScreen';
import { PayrollDetailScreen } from './components/PayrollDetailScreen';
import { groupPayroll, unseenGroups, type PayrollGroup } from '../utils/payrollGroups';
import { ErrorsScreen } from './components/ErrorsScreen';
import { ErrorDetailScreen } from './components/ErrorDetailScreen';
import { ErrorEventScreen } from './components/ErrorEventScreen';
import { RANGE_DAYS, severityTotals, type ErrorRange } from '../utils/errors';
import { CalendarScreen } from './components/CalendarScreen';
import { StatusBar, type Condition } from './components/StatusBar';
import { MediaDrawer } from './components/MediaDrawer';
import { Toast } from './components/Toast';

function useViewportScale() {
  const [scale, setScale] = useState(1);

  useEffect(() => {
    const fit = () => setScale(Math.min(1, window.innerWidth / 1024, window.innerHeight / 600));
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, []);

  return scale;
}

export function CockpitApp() {
  const {
    apps,
    notifications,
    payrollChanges,
    payrollRefreshing,
    payrollRefresh,
    refreshPayroll,
    errorGroups,
    errorSummary,
    errorStatus,
    errorsRefreshing,
    errorsRefresh,
    refreshErrors,
    errorEvents,
    requestErrorGroup,
    monitorData,
    spotifyData,
    calendarEvents,
    soundMuted,
    toggleSoundMuted,
    markRead,
    markAllRead,
    focusApp,
    goToWorkspace,
    ackPayroll,
    ackAllPayroll,
    openPayroll,
    spotifyCommand,
  } = useWebSocket(window.location.host);

  const [screen, setScreen] = useState<Screen>('home');
  const [filter, setFilter] = useState<GroupFilter>('all');
  const [appFilter, setAppFilter] = useState<string | null>(null);
  const [roomPage, setRoomPage] = useState(0);
  const [trafficPage, setTrafficPage] = useState(0);
  const [payrollPage, setPayrollPage] = useState(0);
  const [selectedTicket, setSelectedTicket] = useState<string | null>(null);
  const [planPage, setPlanPage] = useState(0);
  const [errorRange, setErrorRange] = useState<ErrorRange>('30d');
  const [selectedErrorGroup, setSelectedErrorGroup] = useState<ErrorGroup | null>(null);
  const [selectedErrorEvent, setSelectedErrorEvent] = useState<ErrorEvent | null>(null);
  const [mediaOpen, setMediaOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const toastTimer = useRef<number | null>(null);
  const scale = useViewportScale();

  const showToast = useCallback((message: string) => {
    setToast(message);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 1600);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimer.current) clearTimeout(toastTimer.current);
    };
  }, []);

  useEffect(() => {
    if (!payrollRefresh) return;
    const { updated } = payrollRefresh;
    showToast(
      updated === 0
        ? 'Payroll board is up to date'
        : `${updated} payroll change${updated === 1 ? '' : 's'} found`
    );
  }, [payrollRefresh, showToast]);

  useEffect(() => {
    if (!errorsRefresh) return;
    const { updated } = errorsRefresh;
    showToast(
      updated === 0
        ? 'No new error mail'
        : `${updated} new error${updated === 1 ? '' : 's'} read`
    );
  }, [errorsRefresh, showToast]);

  const unread = useMemo(
    () => notifications.filter((notification) => !notification.is_read),
    [notifications]
  );
  const priority = useMemo(() => sortByAttention(unread).filter(isPriority), [unread]);
  const ranked = useMemo(() => sortByAttention(unread), [unread]);
  // Rooms are a separate source: they never light the panel or the Inbox count.
  const primaryUnread = useMemo(
    () => unread.filter((notification) => !notification.room_scope),
    [unread]
  );
  const condition: Condition =
    priority.length > 0 ? 'red' : primaryUnread.length > 0 ? 'warn' : 'ok';

  // The Rooms screen owns these groups exclusively: no other screen renders them.
  const rooms = useMemo(() => roomGroupCounts(unread, apps), [unread, apps]);
  const roomCount = rooms.reduce((total, room) => total + room.count, 0);
  // One row per ticket: yuvohub and yuvo-web carry the same PRODUCT-####.
  const payrollGroups = useMemo(() => groupPayroll(payrollChanges), [payrollChanges]);
  const payrollCount = useMemo(() => unseenGroups(payrollGroups).length, [payrollGroups]);
  // The home panel is payroll-scoped; the Errors screen keeps the full board.
  const payrollErrorGroups = useMemo(
    () => errorGroups.filter((group) => group.payroll),
    [errorGroups]
  );
  const selectedGroup =
    selectedTicket === null ? null : payrollGroups.find((group) => group.key === selectedTicket) ?? null;
  const planCount = useMemo(() => {
    const now = Date.now() / 1000;
    return calendarEvents.filter((event) => event.end > now).length;
  }, [calendarEvents]);
  // Criticals in the last day are the only errors worth a dock badge; a warning
  // that fires hourly is noise, not attention.
  const errorCount = useMemo(
    () => severityTotals(errorSummary, '24h').critical,
    [errorSummary]
  );

  const markConversationRead = (notification: Notification): number => {
    const siblings = unreadInConversation(notifications, notification);
    for (const sibling of siblings) markRead(sibling.id);
    return siblings.length;
  };

  const handleOpen = (notification: Notification) => {
    focusApp(notification.app_id, notification.notif_id ?? undefined);
    markConversationRead(notification);
    showToast('Opening ' + (appOf(apps, notification.app_id)?.name ?? notification.app_name));
  };

  const handleMarkRead = (id: number) => {
    const notification = notifications.find((candidate) => candidate.id === id);
    if (!notification) return;

    const count = markConversationRead(notification);
    showToast(count > 1 ? `${count} messages marked read` : 'Marked read');
  };

  const handleMarkAll = () => {
    // Room rows are never on this board, so "all" means primary everywhere.
    if (appFilter) {
      markAllRead(appFilter, '');
    } else if (filter === 'all') {
      markAllRead(undefined, '');
    } else {
      for (const app of apps) {
        if (app.group === filter) markAllRead(app.id, '');
      }
    }
    showToast('All marked read');
  };

  const handleMarkAllRoom = (room: RoomGroupCount) => {
    markAllRead(room.appId, room.key);
    showToast(`All ${room.label} marked read`);
  };

  // Closing a screen returns to Home and clears the filter it was opened with,
  // so opening the same channel again starts from the whole board.
  const handleScreenEmpty = useCallback(() => {
    setAppFilter(null);
    setRoomPage(0);
    setScreen('home');
  }, []);

  const handleOpenChannel = (appId: string) => {
    // A card is the app's primary channel, never a room.
    setAppFilter(appId);
    setFilter('all');
    setTrafficPage(0);
    setScreen('traffic');
  };

  // A ticket usually spans two repositories, so the row opens the ticket and
  // the detail screen opens whichever pull request the user picks.
  const handleSelectTicket = (group: PayrollGroup) => {
    setSelectedTicket(group.key);
    setScreen('payroll');
  };

  const handleOpenPullRequest = (change: PayrollChange) => {
    openPayroll(change.url);
    showToast(`Opening ${change.repo.split('/').pop()} #${change.pr_id}`);
  };

  const handleAckPayroll = (group: PayrollGroup) => {
    for (const change of group.changes) ackPayroll(change.id);
    showToast(`Acknowledged ${group.ticket ?? 'change'}`);
  };

  const handleAckPullRequest = (id: number) => {
    ackPayroll(id);
    showToast('Acknowledged');
  };

  const handleAckAllPayroll = () => {
    ackAllPayroll();
    showToast('All changes acknowledged');
  };

  const handleSelectScreen = (next: Screen) => {
    setAppFilter(null);
    setMediaOpen(false);
    if (next !== 'payroll') setSelectedTicket(null);
    if (next !== 'errors') {
      setSelectedErrorGroup(null);
      setSelectedErrorEvent(null);
    }
    setScreen(next);
  };

  const handleErrorRange = (next: ErrorRange) => {
    setErrorRange(next);
    if (selectedErrorGroup) {
      requestErrorGroup(selectedErrorGroup.key, RANGE_DAYS[next]);
    }
  };

  // Opening a group asks the server for its occurrences inside the current
  // window: the bundle carries the counts, not thousands of rows.
  const handleSelectErrorGroup = (group: ErrorGroup) => {
    setSelectedErrorGroup(group);
    setSelectedErrorEvent(null);
    requestErrorGroup(group.key, RANGE_DAYS[errorRange]);
  };

  const handleCloseErrorGroup = () => {
    setSelectedErrorGroup(null);
    setSelectedErrorEvent(null);
  };

  // A payroll error on the home panel opens the same detail the Errors board
  // uses: the board is the canonical view, home is a shortcut into it.
  const handleHomeError = (group: ErrorGroup) => {
    setScreen('errors');
    handleSelectErrorGroup(group);
  };

  return (
    <div class="viewport">
      <div
        class={
          'console' +
          (condition === 'warn' ? ' is-warn' : condition === 'ok' ? ' is-ok' : '')
        }
        style={{ transform: `scale(${scale})` }}
      >
        <StatusBar
          monitor={monitorData}
          events={calendarEvents}
          onWorkspace={goToWorkspace}
        />

        <main class="screens">
          {screen === 'home' && (
            <HomeScreen
              apps={apps}
              notifications={notifications}
              payrollGroups={payrollGroups}
              payrollErrors={payrollErrorGroups}
              onOpenChannel={handleOpenChannel}
              onOpenPayroll={() => setScreen('payroll')}
              onOpenChange={handleSelectTicket}
              onOpenErrors={() => setScreen('errors')}
              onOpenError={handleHomeError}
            />
          )}

          {screen === 'traffic' && (
            <TrafficScreen
              unread={ranked}
              apps={apps}
              filter={filter}
              onFilter={(next) => {
                setFilter(next);
                setTrafficPage(0);
              }}
              appFilter={appFilter}
              onClearApp={() => setAppFilter(null)}
              page={trafficPage}
              onPage={setTrafficPage}
              onOpen={handleOpen}
              onMarkRead={handleMarkRead}
              onMarkAll={handleMarkAll}
              onEmpty={handleScreenEmpty}
            />
          )}

          {screen === 'rooms' && (
            <RoomsScreen
              rooms={rooms}
              unread={ranked}
              apps={apps}
              page={roomPage}
              onPage={setRoomPage}
              onOpen={handleOpen}
              onMarkRead={handleMarkRead}
              onMarkAll={handleMarkAllRoom}
              onEmpty={handleScreenEmpty}
            />
          )}

          {screen === 'plan' && (
            <CalendarScreen events={calendarEvents} page={planPage} onPage={setPlanPage} />
          )}

          {screen === 'payroll' &&
            (selectedGroup ? (
              <PayrollDetailScreen
                key={selectedGroup.key}
                group={selectedGroup}
                onBack={() => setSelectedTicket(null)}
                onOpen={handleOpenPullRequest}
                onAck={(group) => {
                  handleAckPayroll(group);
                  setSelectedTicket(null);
                }}
                onAckOne={handleAckPullRequest}
              />
            ) : (
              <PayrollScreen
                groups={payrollGroups}
                page={payrollPage}
                onPage={setPayrollPage}
                refreshing={payrollRefreshing}
                onRefresh={refreshPayroll}
                onSelect={handleSelectTicket}
                onAck={handleAckPayroll}
                onAckAll={handleAckAllPayroll}
              />
            ))}

          {screen === 'errors' &&
            (selectedErrorEvent ? (
              <ErrorEventScreen
                key={selectedErrorEvent.id}
                event={selectedErrorEvent}
                onBack={() => setSelectedErrorEvent(null)}
              />
            ) : selectedErrorGroup ? (
              <ErrorDetailScreen
                key={selectedErrorGroup.key}
                group={selectedErrorGroup}
                events={errorEvents[selectedErrorGroup.key] ?? null}
                range={errorRange}
                onBack={handleCloseErrorGroup}
                onSelectEvent={setSelectedErrorEvent}
              />
            ) : (
              <ErrorsScreen
                groups={errorGroups}
                summary={errorSummary}
                status={errorStatus}
                range={errorRange}
                onRange={handleErrorRange}
                refreshing={errorsRefreshing}
                onRefresh={refreshErrors}
                onSelect={handleSelectErrorGroup}
              />
            ))}
        </main>

        <MediaDrawer
          open={mediaOpen}
          spotify={spotifyData}
          onClose={() => setMediaOpen(false)}
          onCommand={spotifyCommand}
        />

        <Dock
          screen={screen}
          onSelect={handleSelectScreen}
          planCount={planCount}
          payrollCount={payrollCount}
          errorCount={errorCount}
          hasRooms={rooms.length > 0}
          roomCount={roomCount}
          muted={soundMuted}
          onToggleMute={toggleSoundMuted}
          spotify={spotifyData}
          mediaOpen={mediaOpen}
          onMedia={() => setMediaOpen((open) => !open)}
        />

        <Toast message={toast} />
      </div>
    </div>
  );
}
