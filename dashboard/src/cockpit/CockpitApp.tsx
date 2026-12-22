import { useCallback, useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { useWebSocket } from '../hooks/useWebSocket';
import type { CalendarEvent, Notification, PayrollChange } from '../types';
import {
  appOf,
  isPriority,
  sortByAttention,
  unreadInConversation,
  type GroupFilter,
} from './helpers';
import type { Screen } from './components/Dock';
import { Strip } from './components/Strip';
import { HomeScreen } from './components/HomeScreen';
import { TrafficScreen } from './components/TrafficScreen';
import { RoomsScreen } from './components/RoomsScreen';
import { roomGroupCounts, type RoomGroupCount } from '../utils/rooms';
import { targetConversationName } from '../utils/conversations';
import { PayrollScreen } from './components/PayrollScreen';
import { PayrollDetailScreen } from './components/PayrollDetailScreen';
import { groupPayroll, type PayrollGroup } from '../utils/payrollGroups';
import { CalendarScreen } from './components/CalendarScreen';
import { TodosModal } from './components/TodosModal';
import { StatusBar, type Condition } from './components/StatusBar';
import { MeetingMutePrompt } from './components/MeetingMutePrompt';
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
    tabs,
    notifications,
    chatEvents,
    monitorData,
    payrollChanges,
    olympusStatus,
    heraStatus,
    ackOlympus,
    todos,
    todoDone,
    todoAccept,
    todoDismiss,
    todoSnooze,
    todoAdd,
    spotifyData,
    calendarEvents,
    connected,
    unreadCounts,
    soundMuted,
    setEventSoundMuted,
    toggleSoundMuted,
    markRead,
    markAllRead,
    chatMarkRead,
    chatMarkAppRead,
    focusApp,
    goToWorkspace,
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
  const [mediaOpen, setMediaOpen] = useState(false);
  const [todosModal, setTodosModal] = useState<{ mode: 'add' } | { mode: 'detail'; todoId: number } | null>(null);
  const modalTodo = todosModal?.mode === 'detail' ? todos.find((t) => t.id === todosModal.todoId) ?? null : null;
  const pendingTodos = todos.filter((t) => t.state === 'pending').sort((a, b) => a.created_at - b.created_at || a.id - b.id);
  const [proposalSkipId, setProposalSkipId] = useState<number | null>(null);
  const proposal = !todosModal ? pendingTodos.find((t) => t.id !== proposalSkipId) ?? null : null;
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

  const [tickNow, setTickNow] = useState(() => Date.now());
  const [promptEvent, setPromptEvent] = useState<CalendarEvent | null>(null);
  const [meetingMuteUntil, setMeetingMuteUntil] = useState<number | null>(null);
  const promptedKeysRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    const interval = setInterval(() => setTickNow(Date.now()), 1000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    const next = calendarEvents
      .filter((event) => event.start * 1000 > tickNow)
      .sort((a, b) => a.start - b.start)[0];
    if (next) {
      const msLeft = next.start * 1000 - tickNow;
      const key = `${next.id}|${next.start}`;
      if (msLeft > 0 && msLeft <= 30000 && !promptedKeysRef.current.has(key)) {
        promptedKeysRef.current.add(key);
        setPromptEvent(next);
      }
    }
    if (promptEvent && tickNow >= promptEvent.start * 1000) {
      setPromptEvent(null);
    }
    if (meetingMuteUntil !== null && tickNow / 1000 >= meetingMuteUntil) {
      setEventSoundMuted(false);
      setMeetingMuteUntil(null);
    }
  }, [tickNow, calendarEvents, promptEvent, meetingMuteUntil, setEventSoundMuted]);

  const handleMuteForMeeting = () => {
    if (!promptEvent) return;
    setEventSoundMuted(true);
    setMeetingMuteUntil(promptEvent.end);
    setPromptEvent(null);
    showToast('Muted for this meeting');
  };

  const handleKeepSetting = () => setPromptEvent(null);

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
  const serverPrimaryUnread = unreadCounts?.primaryUnreadByApp
    ? Object.values(unreadCounts.primaryUnreadByApp).some((count) => count > 0)
    : false;
  const hasPinnedTodo = todos.some(
    (todo) => todo.state === 'open' && todo.attention_band === 'pinned'
  );
  const condition: Condition =
    priority.length > 0 || hasPinnedTodo
      ? 'red'
      : primaryUnread.length > 0 || serverPrimaryUnread
        ? 'warn'
        : 'ok';

  const chatApps = useMemo(() => apps.filter((app) => app.type === 'browser'), [apps]);
  const serverPrimary = unreadCounts?.primaryUnreadByApp ?? unreadCounts?.unreadByApp ?? null;
  const chatUnseen = serverPrimary
    ? chatApps.reduce((total, app) => total + (serverPrimary[app.id] ?? 0), 0)
    : unread.filter(
        (notification) =>
          !notification.room_scope &&
          chatApps.some((app) => app.id === notification.app_id)
      ).length;

  // The Rooms screen owns these groups exclusively: no other screen renders them.
  const roomServerCounts = unreadCounts?.unreadByRoom ?? null;
  const rooms = useMemo(
    () => roomGroupCounts(unread, apps, roomServerCounts),
    [unread, apps, roomServerCounts]
  );
  const roomCount = rooms.reduce((total, room) => total + room.count, 0);
  // One row per ticket: yuvohub and yuvo-web carry the same PRODUCT-####.
  const payrollGroups = useMemo(() => groupPayroll(payrollChanges), [payrollChanges]);
  const payrollCount = payrollGroups.length;
  const selectedGroup =
    selectedTicket === null ? null : payrollGroups.find((group) => group.key === selectedTicket) ?? null;
  const planCount = useMemo(() => {
    const now = Date.now() / 1000;
    return calendarEvents.filter((event) => event.end > now).length;
  }, [calendarEvents]);

  const markConversationRead = (notification: Notification): number => {
    const siblings = unreadInConversation(notifications, notification);
    for (const sibling of siblings) markRead(sibling.id);
    return siblings.length;
  };

  const handleOpen = async (notification: Notification) => {
    const appName = appOf(apps, notification.app_id)?.name ?? notification.app_name;
    const conversation =
      targetConversationName(notification.app_id, tabs, notification, chatEvents) ||
      undefined;
    showToast('Opening ' + appName);
    const success = await focusApp(
      notification.app_id,
      notification.notif_id ?? undefined,
      conversation
    );
    if (!success) {
      console.warn(`Focus failed for ${notification.app_id}; leaving unread`);
      showToast('Could not open ' + appName);
      return;
    }
    if (conversation) chatMarkRead(notification.app_id, conversation);
    const count = markConversationRead(notification);
    if (count > 1) showToast(`${count} messages marked read`);
  };

  const handleOpenApp = async (appId: string, notification?: Notification | null) => {
    if (notification) {
      await handleOpen(notification);
      return;
    }
    const appName = appOf(apps, appId)?.name ?? appId;
    const conversation =
      targetConversationName(appId, tabs, null, chatEvents) || undefined;
    showToast('Opening ' + appName);
    const success = await focusApp(appId, undefined, conversation);
    if (!success) {
      console.warn(`Focus failed for ${appId}; leaving unread`);
      showToast('Could not open ' + appName);
      return;
    }
    if (conversation) chatMarkRead(appId, conversation);
  };

  const handleMarkChannelRead = (appId: string, notification?: Notification | null) => {
    chatMarkAppRead(appId);
    if (notification) {
      const count = markConversationRead(notification);
      showToast(count > 1 ? `${count} messages marked read` : 'Marked read');
      return;
    }
    markAllRead(appId, '');
    showToast('Marked read');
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

  const handleSelectScreen = (next: Screen) => {
    setAppFilter(null);
    setMediaOpen(false);
    if (next !== 'payroll') setSelectedTicket(null);
    setScreen(next);
  };

  const handleAckOlympus = () => {
    ackOlympus();
    showToast('Payroll errors acknowledged');
  };

  // Opening the chat a todo came from marks its queued events read (the ask
  // is now in front of the user) but never completes the todo itself.
  const handleOpenTodoChat = async (todo: (typeof todos)[number]) => {
    showToast('Opening chat');
    const success = await focusApp(todo.app_id, undefined, todo.conversation || undefined);
    if (!success) {
      showToast('Could not open chat');
      return;
    }
    if (todo.conversation) chatMarkRead(todo.app_id, todo.conversation);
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
          events={calendarEvents}
          connected={connected}
          chatUnseen={chatUnseen}
          soundMuted={soundMuted}
          onWorkspace={goToWorkspace}
          onToggleSoundMute={toggleSoundMuted}
        />

        <main class="screens">
          {screen === 'home' && (
            <HomeScreen
              apps={apps}
              tabs={tabs}
              notifications={notifications}
              chatEvents={chatEvents}
              unreadCounts={unreadCounts}
              payrollGroups={payrollGroups}
              olympusStatus={olympusStatus}
              heraStatus={heraStatus}
              todos={todos}
              onOpenApp={handleOpenApp}
              onMarkChannelRead={handleMarkChannelRead}
              onOpenPullRequest={handleOpenPullRequest}
              onAckOlympus={handleAckOlympus}
              onOpenTodo={(todoId) => setTodosModal({ mode: 'detail', todoId })}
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
              />
            ) : (
              <PayrollScreen
                groups={payrollGroups}
                page={payrollPage}
                onPage={setPayrollPage}
                onSelect={handleSelectTicket}
              />
            ))}

        </main>

        {screen === 'home' && !todosModal && !proposal && (
          <button type="button" class="todos-fab" onClick={() => setTodosModal({ mode: 'add' })} aria-label="Add a todo">+</button>
        )}

        {todosModal && (todosModal.mode === 'add' || modalTodo) && (
          <TodosModal
            mode={todosModal.mode}
            todo={modalTodo}
            apps={apps}
            onClose={() => setTodosModal(null)}
            onOpenChat={handleOpenTodoChat}
            onDone={todoDone}
            onAccept={todoAccept}
            onDismiss={todoDismiss}
            onSnooze={todoSnooze}
            onAdd={(title, kind) => {
              todoAdd(title, kind);
              showToast('Todo added');
            }}
          />
        )}

        {proposal && (
          <TodosModal mode="propose" todo={proposal} apps={apps}
            onClose={() => setProposalSkipId(proposal.id)}
            onAccept={(id) => { todoAccept(id); showToast('Todo added'); }}
            onOpenChat={handleOpenTodoChat} onDone={todoDone} onDismiss={todoDismiss}
            onSnooze={todoSnooze} onAdd={(title, kind) => { todoAdd(title, kind); showToast('Todo added'); }} />
        )}

        {promptEvent && (
          <MeetingMutePrompt
            event={promptEvent}
            secondsLeft={Math.max(0, Math.round((promptEvent.start * 1000 - tickNow) / 1000))}
            soundMuted={soundMuted}
            onMuteForMeeting={handleMuteForMeeting}
            onKeepCurrentSetting={handleKeepSetting}
          />
        )}

        <MediaDrawer
          open={mediaOpen}
          spotify={spotifyData}
          onClose={() => setMediaOpen(false)}
          onCommand={spotifyCommand}
        />

        <Strip
          spotify={spotifyData}
          monitor={monitorData}
          mediaOpen={mediaOpen}
          onMedia={() => setMediaOpen((open) => !open)}
        />

        <Toast message={toast} />
      </div>
    </div>
  );
}
