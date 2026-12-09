import type { ErrorGroup, ErrorSeverity, ErrorSummary } from '../types';

export type ErrorRange = '24h' | '7d' | '30d';

export const RANGE_DAYS: Record<ErrorRange, number> = { '24h': 1, '7d': 7, '30d': 30 };

export const SEVERITY_ORDER: ErrorSeverity[] = ['critical', 'error', 'warning', 'info'];

export const SEVERITY_LABEL: Record<ErrorSeverity, string> = {
  critical: 'CRIT',
  error: 'ERROR',
  warning: 'WARN',
  info: 'INFO',
};

/** Occurrences of a group inside the selected window. */
export function countFor(group: ErrorGroup, range: ErrorRange): number {
  if (range === '24h') return group.count_24h;
  if (range === '7d') return group.count_7d;
  return group.count_30d;
}

/** Groups that actually happened in the window, loudest first. */
export function activeGroups(groups: ErrorGroup[], range: ErrorRange): ErrorGroup[] {
  return groups
    .filter((group) => countFor(group, range) > 0)
    .sort((a, b) => countFor(b, range) - countFor(a, range) || b.last_seen - a.last_seen);
}

/** Payroll errors for the home panel: active this week, busiest first. */
export function sortGroupsByCount7d(groups: ErrorGroup[]): ErrorGroup[] {
  return groups
    .filter((group) => group.count_7d > 0)
    .sort((a, b) => b.count_7d - a.count_7d || b.last_seen - a.last_seen);
}

export function severityTotals(
  summary: ErrorSummary | null,
  range: ErrorRange
): Record<ErrorSeverity, number> {
  const row = summary?.severity?.[range] ?? {};
  return {
    critical: row.critical ?? 0,
    error: row.error ?? 0,
    warning: row.warning ?? 0,
    info: row.info ?? 0,
  };
}

export function totalFor(summary: ErrorSummary | null, range: ErrorRange): number {
  return summary?.totals?.[range] ?? 0;
}

/**
 * Change against the immediately preceding window of the same length.
 *
 * The bundle carries 24h, 7d and 30d counts, so the previous 24h is the part of
 * the 7d count that is older than a day. For 30d there is nothing older stored,
 * and the caller gets null rather than a made-up trend.
 */
export function trendPercent(group: ErrorGroup, range: ErrorRange): number | null {
  if (range === '24h') {
    const previous = (group.count_7d - group.count_24h) / 6;
    return change(group.count_24h, previous);
  }
  if (range === '7d') {
    const previous = (group.count_30d - group.count_7d) / (23 / 7);
    return change(group.count_7d, previous);
  }
  return null;
}

function change(current: number, previous: number): number | null {
  if (previous <= 0.5) return null;
  return Math.round(((current - previous) / previous) * 100);
}

/** Where the error lives, short enough for one row on a 7-inch panel. */
export function endpointLabel(group: ErrorGroup): string {
  const endpoint = group.endpoint || '(no endpoint)';
  if (endpoint.startsWith('/')) return endpoint;
  // A Celery task is a dotted path; the last two segments identify it without
  // spending the row on the package prefix.
  const parts = endpoint.split('.');
  return parts.length > 2 ? '….' + parts.slice(-2).join('.') : endpoint;
}

export function endpointTail(group: ErrorGroup): string {
  const endpoint = group.endpoint || '';
  const cut = endpoint.lastIndexOf('/');
  return cut > 0 ? endpoint.slice(cut + 1) || endpoint : endpointLabel(group);
}

/** The daily histogram as a sparkline, oldest to newest, fixed at 30 slots. */
export function sparkline(summary: ErrorSummary | null, range: ErrorRange): number[] {
  const days = RANGE_DAYS[range];
  const today = Math.floor(Date.now() / 86400000);
  const buckets = new Map<number, number>();
  for (const point of summary?.daily ?? []) buckets.set(point.day, point.count);

  const values: number[] = [];
  for (let offset = days - 1; offset >= 0; offset -= 1) {
    values.push(buckets.get(today - offset) ?? 0);
  }
  return values;
}

/** The busiest day in the selected window, for the "peak" caption. */
export function peakDay(
  summary: ErrorSummary | null,
  range: ErrorRange
): { day: number; count: number } | null {
  const days = RANGE_DAYS[range];
  const today = Math.floor(Date.now() / 86400000);
  let best: { day: number; count: number } | null = null;
  for (const point of summary?.daily ?? []) {
    if (point.day < today - days + 1 || point.day > today) continue;
    if (!best || point.count > best.count) best = { day: point.day, count: point.count };
  }
  return best && best.count > 0 ? best : null;
}

export function sourceLabel(source: string): string {
  return source === 'sentry' ? 'SENTRY' : 'DJANGO';
}

export function parseTags(raw: string): [string, string][] {
  try {
    const value = JSON.parse(raw || '{}');
    if (value && typeof value === 'object') return Object.entries(value as Record<string, string>);
  } catch {
    // A malformed tag blob is not worth failing a detail screen over.
  }
  return [];
}
