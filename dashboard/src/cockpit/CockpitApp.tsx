import { useCallback, useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { useWebSocket } from '../hooks/useWebSocket';
import type { Notification } from '../types';
import {
  appOf,
  isPriority,
  sortByAttention,
  taskAttentionCount,
  todayKey,
  unreadInConversation,
  type GroupFilter,
  type ProcessSort,
} from './helpers';
import { Dock, type Screen } from './components/Dock';
import { HomeScreen } from './components/HomeScreen';
import { TrafficScreen } from './components/TrafficScreen';
import { RoomsScreen } from './components/RoomsScreen';
import { roomGroupCounts, type RoomGroupCount } from '../utils/rooms';
import { TasksScreen } from './components/TasksScreen';
import { ProcessesScreen } from './components/ProcessesScreen';
import { CalendarScreen } from './components/CalendarScreen';
import { TaskDetailScreen } from './components/TaskDetailScreen';
import { StatusBar, type Condition } from './components/StatusBar';
import { MediaDrawer } from './components/MediaDrawer';
import { Composer } from './components/Composer';
import { TimePicker } from './components/TimePicker';
import { Toast } from './components/Toast';

const KILL_ERRORS: Record<string, string> = {
  not_permitted: 'Not permitted',
  not_in_snapshot: 'Process no longer listed',
  invalid_pid: 'Invalid process',
  failed: 'Could not terminate',
};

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
    todos,
    todoReminders,
    monitorData,
    spotifyData,
    calendarEvents,
    soundMuted,
    toggleSoundMuted,
    markRead,
    markAllRead,
    focusApp,
    goToWorkspace,
    toggleTodo,
    addTodo,
    editTodo,
    setPriority,
    setDueDate,
    setNotes,
    setSchedule,
    addSubtask,
    toggleSubtask,
    deleteSubtask,
    deleteTodo,
    killProcess,
    spotifyCommand,
    processAck,
  } = useWebSocket(window.location.host);

  const [screen, setScreen] = useState<Screen>('home');
  const [filter, setFilter] = useState<GroupFilter>('all');
  const [appFilter, setAppFilter] = useState<string | null>(null);
  const [roomPage, setRoomPage] = useState(0);
  const [trafficPage, setTrafficPage] = useState(0);
  const [taskPage, setTaskPage] = useState(0);
  const [planPage, setPlanPage] = useState(0);
  const [procPage, setProcPage] = useState(0);
  const [sort, setSort] = useState<ProcessSort>('cpu');
  const [mediaOpen, setMediaOpen] = useState(false);
  const [armedPid, setArmedPid] = useState<number | null>(null);
  const [killedPids, setKilledPids] = useState<Set<number>>(new Set());
  const [composerOpen, setComposerOpen] = useState(false);
  const [selectedTaskId, setSelectedTaskId] = useState<number | null>(null);
  const [timePicker, setTimePicker] = useState<{ open: boolean; value: string }>({
    open: false,
    value: '',
  });
  const [toast, setToast] = useState<string | null>(null);

  const toastTimer = useRef<number | null>(null);
  const armTimer = useRef<number | null>(null);
  const seenReminders = useRef<Set<string>>(new Set());
  const scale = useViewportScale();

  const showToast = useCallback((message: string) => {
    setToast(message);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 1600);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimer.current) clearTimeout(toastTimer.current);
      if (armTimer.current) clearTimeout(armTimer.current);
    };
  }, []);

  useEffect(() => {
    if (!processAck) return;

    if (processAck.success) {
      setKilledPids((current) => new Set(current).add(processAck.pid));
      showToast('Process terminated');
    } else {
      showToast(KILL_ERRORS[processAck.error ?? ''] ?? 'Could not terminate');
    }
    setArmedPid(null);
  }, [processAck, showToast]);

  useEffect(() => {
    for (const reminder of todoReminders) {
      const key = reminder.id + ':' + (reminder.reminder_at ?? 0);
      if (seenReminders.current.has(key)) continue;
      seenReminders.current.add(key);
      showToast('Reminder · ' + reminder.text);
    }
  }, [todoReminders, showToast]);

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
  const taskAttention = useMemo(() => taskAttentionCount(todos), [todos]);
  const planCount = useMemo(() => {
    const now = Date.now() / 1000;
    return calendarEvents.filter((event) => event.end > now).length;
  }, [calendarEvents]);
  const processes = monitorData?.processes ?? [];
  const selectedTask =
    selectedTaskId === null ? null : todos.find((todo) => todo.id === selectedTaskId) ?? null;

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

  const handleKill = (pid: number) => {
    if (killedPids.has(pid)) return;

    if (armedPid !== pid) {
      setArmedPid(pid);
      if (armTimer.current) clearTimeout(armTimer.current);
      armTimer.current = window.setTimeout(() => {
        setArmedPid((current) => (current === pid ? null : current));
      }, 3000);
      return;
    }

    setArmedPid(null);
    killProcess(pid);
  };

  const applyTime = (time: string) => {
    if (!selectedTask) return;
    const date = selectedTask.due_date || selectedTask.scheduled_date || null;

    if (time) {
      setSchedule(selectedTask.id, date || todayKey(), time);
      showToast('Due time updated');
    } else {
      setSchedule(selectedTask.id, date, null);
      showToast('Due time cleared');
    }
    setTimePicker({ open: false, value: '' });
  };

  const submitComposer = (text: string) => {
    addTodo(text);
    setComposerOpen(false);
    showToast('Task added');
  };

  const handleSelectScreen = (next: Screen) => {
    if (next !== 'tasks' || screen === 'tasks') setSelectedTaskId(null);
    setAppFilter(null);
    setMediaOpen(false);
    setScreen(next);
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
              todos={todos}
              onOpenChannel={handleOpenChannel}
              onToggleTodo={toggleTodo}
              onOpenTask={(todo) => {
                setSelectedTaskId(todo.id);
                setScreen('tasks');
              }}
              onOpenTasks={() => {
                setSelectedTaskId(null);
                setScreen('tasks');
              }}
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

          {screen === 'tasks' &&
            (selectedTask ? (
              <TaskDetailScreen
                key={selectedTask.id}
                todo={selectedTask}
                onBack={() => setSelectedTaskId(null)}
                onText={editTodo}
                onPriority={setPriority}
                onDueDate={setDueDate}
                onNotes={setNotes}
                onSchedule={setSchedule}
                onOpenTime={(value) => setTimePicker({ open: true, value })}
                onAddSubtask={addSubtask}
                onToggleSubtask={toggleSubtask}
                onDeleteSubtask={deleteSubtask}
                onDelete={(id) => {
                  deleteTodo(id);
                  setSelectedTaskId(null);
                  showToast('Task archived');
                }}
              />
            ) : (
              <TasksScreen
                todos={todos}
                page={taskPage}
                onPage={setTaskPage}
                onToggle={toggleTodo}
                onAdd={() => setComposerOpen(true)}
                onSelect={(todo) => setSelectedTaskId(todo.id)}
              />
            ))}

          {screen === 'processes' && (
            <ProcessesScreen
              processes={processes}
              sort={sort}
              onSort={(next) => {
                setSort(next);
                setProcPage(0);
              }}
              page={procPage}
              onPage={setProcPage}
              armedPid={armedPid}
              killedPids={killedPids}
              onKill={handleKill}
            />
          )}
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
          taskCount={taskAttention}
          hasRooms={rooms.length > 0}
          roomCount={roomCount}
          muted={soundMuted}
          onToggleMute={toggleSoundMuted}
          spotify={spotifyData}
          mediaOpen={mediaOpen}
          onMedia={() => setMediaOpen((open) => !open)}
        />

        <Toast message={toast} />

        <Composer
          open={composerOpen}
          onClose={() => setComposerOpen(false)}
          onSubmit={submitComposer}
        />

        <TimePicker
          open={timePicker.open}
          value={timePicker.value}
          onClose={() => setTimePicker({ open: false, value: '' })}
          onSubmit={applyTime}
        />
      </div>
    </div>
  );
}
