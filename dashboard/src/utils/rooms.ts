import type { AppConfig, Notification, RoomGroupConfig } from '../types';

export function roomGroupsOf(app?: AppConfig): RoomGroupConfig[] {
  return app?.roomGroups ?? [];
}

export function roomGroupLabel(app: AppConfig | undefined, key: string): string {
  return roomGroupsOf(app).find((group) => group.key === key)?.label ?? key;
}

export interface RoomGroupCount {
  /** Unique across apps: one app may reuse a key another app uses. */
  id: string;
  appId: string;
  appName: string;
  key: string;
  label: string;
  count: number;
}

/** Every configured room group with its unread count, zero-count included —
 * an empty room still needs a door so it can be checked and cleared. */
export function roomGroupCounts(
  notifications: Notification[],
  apps: AppConfig[],
  serverCounts?: Record<string, number> | null
): RoomGroupCount[] {
  const counts = new Map<string, number>();
  for (const notification of notifications) {
    if (notification.is_read || !notification.room_scope) continue;
    const key = `${notification.app_id}:${notification.room_scope}`;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }

  const rows: RoomGroupCount[] = [];
  for (const app of apps) {
    for (const group of roomGroupsOf(app)) {
      const id = `${app.id}:${group.key}`;
      const serverCount = serverCounts?.[id];
      rows.push({
        id,
        appId: app.id,
        appName: app.name,
        key: group.key,
        label: group.label,
        count: typeof serverCount === 'number' ? serverCount : (counts.get(id) ?? 0),
      });
    }
  }
  return rows;
}
