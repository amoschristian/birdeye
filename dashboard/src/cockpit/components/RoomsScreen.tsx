import { useEffect, useRef } from 'preact/hooks';
import type { AppConfig, Notification } from '../../types';
import type { RoomGroupCount } from '../../utils/rooms';
import { sortByAttention } from '../helpers';
import { NotificationRow } from './NotificationRow';
import { Pager } from './Pager';

interface Props {
  rooms: RoomGroupCount[];
  unread: Notification[];
  apps: AppConfig[];
  page: number;
  onPage: (page: number) => void;
  onOpen: (notification: Notification) => void;
  onMarkRead: (id: number) => void;
  onMarkAll: (room: RoomGroupCount) => void;
  onEmpty: () => void;
}

const PER_COLUMN = 4;

/**
 * The CI/CD view: one column per configured room, both visible at once. Room
 * traffic never enters the Inbox board, so this screen is the only place it
 * appears and the counts here are the whole story.
 */
export function RoomsScreen({
  rooms,
  unread,
  apps,
  page,
  onPage,
  onOpen,
  onMarkRead,
  onMarkAll,
  onEmpty,
}: Props) {
  const columns = rooms.map((room) => ({
    room,
    rows: sortByAttention(
      unread.filter(
        (notification) =>
          notification.app_id === room.appId && notification.room_scope === room.key
      )
    ),
  }));

  const total = columns.reduce((sum, column) => sum + column.rows.length, 0);
  const pages = Math.max(1, ...columns.map((column) => Math.ceil(column.rows.length / PER_COLUMN)));
  const current = Math.max(0, Math.min(page, pages - 1));

  // Both columns empty means the screen has nothing left to show, so it closes
  // itself rather than leaving a dead screen open. The ref keeps a deliberate
  // open of an already-empty board from flashing open and shut.
  const hadRows = useRef(false);
  useEffect(() => {
    if (total > 0) hadRows.current = true;
    else if (hadRows.current) onEmpty();
  }, [total, onEmpty]);

  return (
    <section class="screen" aria-label="CI/CD">
      <header class="screen__head">
        <span class="screen__title">CI/CD</span>
        <span class="screen__count">{total} unread</span>

        <span class="spacer" />

        <Pager page={current} pages={pages} onChange={onPage} />
      </header>

      {columns.length === 0 ? (
        <div class="empty">No CI/CD rooms configured</div>
      ) : (
        <div class="split">
          {columns.map(({ room, rows }) => {
            const items = rows.slice(current * PER_COLUMN, current * PER_COLUMN + PER_COLUMN);

            return (
              <section class="split__col" key={room.id} aria-label={room.label}>
                <header class="split__head">
                  <span class="split__label">{room.label}</span>
                  <span class="split__count">{rows.length}</span>

                  <span class="spacer" />

                  <button
                    type="button"
                    class="split__mark"
                    disabled={rows.length === 0}
                    aria-label={`Mark ${room.label} read`}
                    onClick={() => onMarkAll(room)}
                  >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                      <polyline points="20 6 9 17 4 12" />
                    </svg>
                  </button>
                </header>

                <div class="split__rows">
                  {items.length === 0 ? (
                    <div class="empty">Nothing here</div>
                  ) : (
                    items.map((notification, index) => (
                      <NotificationRow
                        key={notification.id}
                        notification={notification}
                        index={current * PER_COLUMN + index + 1}
                        apps={apps}
                        onOpen={onOpen}
                        onMarkRead={onMarkRead}
                        compact
                      />
                    ))
                  )}
                </div>
              </section>
            );
          })}
        </div>
      )}
    </section>
  );
}
