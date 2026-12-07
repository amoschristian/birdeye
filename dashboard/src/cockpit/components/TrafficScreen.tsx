import { useEffect } from 'preact/hooks';
import type { AppConfig, Notification } from '../../types';
import { appOf, groupOf, pageSlice, type GroupFilter } from '../helpers';
import { ChannelIcon } from './ChannelIcon';
import { NotificationRow } from './NotificationRow';
import { Pager } from './Pager';

interface Props {
  unread: Notification[];
  apps: AppConfig[];
  filter: GroupFilter;
  onFilter: (filter: GroupFilter) => void;
  appFilter: string | null;
  onClearApp: () => void;
  page: number;
  onPage: (page: number) => void;
  onOpen: (notification: Notification) => void;
  onMarkRead: (id: number) => void;
  onMarkAll: () => void;
  onEmpty: () => void;
}

export function TrafficScreen({
  unread,
  apps,
  filter,
  onFilter,
  appFilter,
  onClearApp,
  page,
  onPage,
  onOpen,
  onMarkRead,
  onMarkAll,
  onEmpty,
}: Props) {
  // Room traffic is not this board's business — it lives on the Rooms screen,
  // so the Inbox stays the inbox and nothing else.
  const board = unread.filter((notification) => !notification.room_scope);
  const work = board.filter((notification) => groupOf(apps, notification.app_id) === 'work').length;
  const personal = board.filter(
    (notification) => groupOf(apps, notification.app_id) === 'personal'
  ).length;

  const filtered = appFilter
    ? board.filter((notification) => notification.app_id === appFilter)
    : filter === 'all'
      ? board
      : board.filter((notification) => groupOf(apps, notification.app_id) === filter);

  const slice = pageSlice(filtered, page, 4);
  const activeApp = appFilter ? appOf(apps, appFilter) : undefined;

  // Clearing the last row means the board has nothing left to show, so it
  // closes itself instead of leaving a dead screen open. A group filter with
  // nothing in it stays open — the user can switch back to All from there.
  useEffect(() => {
    if (board.length === 0 || (appFilter && filtered.length === 0)) onEmpty();
  }, [board.length, appFilter, filtered.length, onEmpty]);

  return (
    <section class="screen" aria-label="Traffic">
      <header class="screen__head">
        <span class="screen__title">Traffic</span>
        <span class="screen__count">{filtered.length} unread</span>

        <span class="spacer" />

        {appFilter ? (
          <button type="button" class="app-chip" onClick={onClearApp}>
            <ChannelIcon app={activeApp} />
            <span>{activeApp?.name ?? 'Channel'}</span>
            <span class="app-chip__x">×</span>
          </button>
        ) : (
          <div class="seg" role="group" aria-label="Filter by group">
            <button
              type="button"
              class={'seg__opt ' + (filter === 'all' ? 'is-active' : '')}
              onClick={() => onFilter('all')}
            >
              All <b>{board.length}</b>
            </button>
            <button
              type="button"
              class={'seg__opt ' + (filter === 'work' ? 'is-active' : '')}
              onClick={() => onFilter('work')}
            >
              Work <b>{work}</b>
            </button>
            <button
              type="button"
              class={'seg__opt ' + (filter === 'personal' ? 'is-active' : '')}
              onClick={() => onFilter('personal')}
            >
              Personal <b>{personal}</b>
            </button>
          </div>
        )}

        <Pager page={slice.page} pages={slice.pages} onChange={onPage} />

        <button
          type="button"
          class="btn btn--sm"
          disabled={filtered.length === 0}
          onClick={onMarkAll}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <polyline points="20 6 9 17 4 12" />
          </svg>
          {appFilter || filter === 'all' ? 'Mark all read' : `Mark ${filter} read`}
        </button>
      </header>

      <div class="rows">
        {slice.items.length === 0 ? (
          <div class="empty">No unread traffic</div>
        ) : (
          slice.items.map((notification, index) => (
            <NotificationRow
              key={notification.id}
              notification={notification}
              index={slice.page * 4 + index + 1}
              apps={apps}
              onOpen={onOpen}
              onMarkRead={onMarkRead}
            />
          ))
        )}
      </div>
    </section>
  );
}
