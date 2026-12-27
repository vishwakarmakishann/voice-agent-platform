/** Date ranges for Analytics, and how a number changed against the period before. */

const DAY_MS = 86_400_000;

export type Range = { from: Date; to: Date };

/** The last `days` days, up to now. */
export function lastDays(days: number, now: Date = new Date()): Range {
  return { from: new Date(now.getTime() - days * DAY_MS), to: now };
}

/** Local calendar days from <input type="date"> (YYYY-MM-DD), both included. Null if invalid. */
export function calendarRange(from: string, to: string): Range | null {
  if (!from || !to) return null;
  const start = new Date(`${from}T00:00:00`);
  const end = new Date(`${to}T00:00:00`);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || end < start) return null;
  end.setDate(end.getDate() + 1); // through the end of the last day
  return { from: start, to: end };
}

/** The period of the same length just before `range`. */
export function previousPeriod(range: Range): Range {
  const length = range.to.getTime() - range.from.getTime();
  return { from: new Date(range.from.getTime() - length), to: range.from };
}

/** A relative change as text, e.g. "+12%", "−5%", "no change"; null when there is no basis. */
export function percentChange(current: number | null | undefined, previous: number | null | undefined): string | null {
  if (current == null || previous == null || previous === 0) return null;
  const change = Math.round(((current - previous) / previous) * 100);
  if (change === 0) return "no change";
  return change > 0 ? `+${change}%` : `−${Math.abs(change)}%`;
}

/** A change of a share in percentage points, e.g. "+3 pts"; null when there is no basis. */
export function pointChange(current: number | null, previous: number | null): string | null {
  if (current == null || previous == null) return null;
  const change = Math.round((current - previous) * 100);
  if (change === 0) return "no change";
  return change > 0 ? `+${change} pts` : `−${Math.abs(change)} pts`;
}
