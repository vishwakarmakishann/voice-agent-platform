import { describe, expect, it } from "vitest";

import { calendarRange, lastDays, percentChange, pointChange, previousPeriod } from "../src/features/analytics/period";

describe("periods", () => {
  it("compares with the period of the same length just before", () => {
    const range = lastDays(7, new Date("2026-12-27T12:00:00Z"));
    const previous = previousPeriod(range);
    expect(previous.to).toEqual(range.from);
    expect(range.to.getTime() - range.from.getTime()).toBe(previous.to.getTime() - previous.from.getTime());
  });

  it("includes the whole last day of a calendar range and refuses reversed ones", () => {
    const range = calendarRange("2026-12-01", "2026-12-03");
    expect(range && (range.to.getTime() - range.from.getTime()) / 86_400_000).toBe(3);
    expect(calendarRange("2026-12-05", "2026-12-01")).toBeNull();
    expect(calendarRange("", "2026-12-01")).toBeNull();
  });
});

describe("changes", () => {
  it("describes relative changes", () => {
    expect(percentChange(112, 100)).toBe("+12%");
    expect(percentChange(95, 100)).toBe("−5%");
    expect(percentChange(100, 100)).toBe("no change");
    expect(percentChange(5, 0)).toBeNull();
    expect(percentChange(null, 4)).toBeNull();
  });

  it("describes share changes in points", () => {
    expect(pointChange(0.13, 0.1)).toBe("+3 pts");
    expect(pointChange(0.1, 0.13)).toBe("−3 pts");
    expect(pointChange(null, 0.1)).toBeNull();
  });
});
