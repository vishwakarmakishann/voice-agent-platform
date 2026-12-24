export type DayCount = { day: string; count: number };

/** One entry per UTC day in [from, to), with 0 for days that had no calls. */
export function fillDays(counts: DayCount[], from: Date, to: Date): DayCount[] {
  const byDay = new Map(counts.map((c) => [c.day.slice(0, 10), c.count]));
  const days: DayCount[] = [];
  const cursor = new Date(Date.UTC(from.getUTCFullYear(), from.getUTCMonth(), from.getUTCDate()));
  while (cursor < to) {
    const key = cursor.toISOString().slice(0, 10);
    days.push({ day: key, count: byDay.get(key) ?? 0 });
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  return days;
}
