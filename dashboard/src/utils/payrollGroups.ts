import type { PayrollChange } from '../types';

/**
 * A ticket can be open in more than one repository at once — a backend change
 * in yuvohub and the UI half in yuvo-web share the same PRODUCT-####. Dropping
 * three repos into one flat list hides that pairing, so the board is grouped by
 * ticket: one row per piece of work, with the repositories it touches.
 */
export interface PayrollGroup {
  /** Ticket key when the pull request names one, else repo#pr. */
  key: string;
  ticket: string | null;
  changes: PayrollChange[];
  /** The pull request the row opens: the backend one, else the newest. */
  primary: PayrollChange;
  title: string;
  seen: boolean;
  updated_on: string;
}

const TICKET = /\b([A-Z][A-Z0-9]{1,9}-\d+)\b/;

// The backend names the ticket; the frontend carries the same key. Opening the
// backend PR is the useful default when a row spans both.
const REPO_ORDER = ['yuvohub', 'yuvo-web', 'hreasily-yii'];

export function repoName(repo: string): string {
  return repo.split('/').pop() ?? repo;
}

function repoRank(change: PayrollChange): number {
  const rank = REPO_ORDER.indexOf(repoName(change.repo));
  return rank === -1 ? REPO_ORDER.length : rank;
}

function ticketOf(change: PayrollChange): string | null {
  const inTitle = change.title.match(TICKET);
  if (inTitle) return inTitle[1];
  const inBranch = change.source_branch.match(TICKET);
  return inBranch ? inBranch[1] : null;
}

function newestFirst(a: PayrollChange, b: PayrollChange): number {
  return a.updated_on < b.updated_on ? 1 : a.updated_on > b.updated_on ? -1 : 0;
}

export function groupPayroll(changes: PayrollChange[]): PayrollGroup[] {
  const buckets = new Map<string, PayrollChange[]>();
  for (const change of changes) {
    const key = ticketOf(change) ?? `${change.repo}#${change.pr_id}`;
    const bucket = buckets.get(key);
    if (bucket) bucket.push(change);
    else buckets.set(key, [change]);
  }

  const groups: PayrollGroup[] = [];
  for (const [key, members] of buckets) {
    const ordered = [...members].sort((a, b) => repoRank(a) - repoRank(b) || newestFirst(a, b));
    const primary = ordered[0];
    groups.push({
      key,
      ticket: ticketOf(primary),
      changes: ordered,
      primary,
      title: primary.title,
      seen: ordered.every((change) => change.seen),
      updated_on: ordered.map((change) => change.updated_on).sort().pop() ?? '',
    });
  }

  return groups.sort(
    (a, b) => Number(a.seen) - Number(b.seen) || newestFirst(a.primary, b.primary) || (a.key < b.key ? 1 : -1)
  );
}

export function unseenGroups(groups: PayrollGroup[]): PayrollGroup[] {
  return groups.filter((group) => !group.seen);
}

/**
 * Rows are added open, so anything else means the pull request was merged (or
 * dropped) since it entered the board.
 */
export function closedState(change: PayrollChange): string | null {
  return change.state && change.state !== 'OPEN' ? change.state : null;
}

/** Why the row is on the board, for the cases the rules did not decide. */
export function groupReason(group: PayrollGroup): string | null {
  const modelled = group.changes.find((change) => change.reason === 'jev' && change.jev_payroll !== null);
  return modelled ? `model ${(modelled.jev_payroll as number).toFixed(2)}` : null;
}
