import { describe, expect, it } from "vitest";

import { fillDays } from "../src/features/analytics/daily-calls";
import { errorOutcome, errorSourceLabel, groupRepeatedErrors } from "../src/lib/errors";
import { formatDuration, formatMs, formatTimeOfDay, humanize } from "../src/lib/format";
import { parseAppEvent } from "../src/lib/protocol";
import { slugify } from "../src/lib/slug";

const encode = (value: unknown) => new TextEncoder().encode(JSON.stringify(value));

describe("format", () => {
  it("formats durations and latencies", () => {
    expect(formatDuration(65_400)).toBe("1:05");
    expect(formatDuration(null)).toBe("—");
    expect(formatMs(742.4)).toBe("742 ms");
    expect(formatMs(1530)).toBe("1.53 s");
    expect(humanize("partially_resolved")).toBe("Partially resolved");
  });
});

describe("parseAppEvent", () => {
  it("accepts known v1 events", () => {
    const event = { v: 1, type: "tool_call", name: "end_call", arguments: {}, output: null, is_error: false };
    expect(parseAppEvent(encode(event))).toEqual(event);
  });

  it("rejects unknown versions, types and non-JSON payloads", () => {
    expect(parseAppEvent(encode({ v: 2, type: "tool_call" }))).toBeNull();
    expect(parseAppEvent(encode({ v: 1, type: "something" }))).toBeNull();
    expect(parseAppEvent(new TextEncoder().encode("not json"))).toBeNull();
  });
});

describe("fillDays", () => {
  it("fills days without calls with zero", () => {
    const days = fillDays(
      [{ day: "2026-12-02T00:00:00Z", count: 3 }],
      new Date("2026-12-01T10:00:00Z"),
      new Date("2026-12-04T00:00:00Z"),
    );
    expect(days).toEqual([
      { day: "2026-12-01", count: 0 },
      { day: "2026-12-02", count: 3 },
      { day: "2026-12-03", count: 0 },
    ]);
  });
});

describe("errors", () => {
  const stt = (id: number, recoverable: boolean) => ({ id, source: "stt", message: "failed to connect", recoverable });

  it("groups consecutive identical errors and keeps separate runs apart", () => {
    const groups = groupRepeatedErrors([stt(1, true), stt(2, false), { ...stt(3, true), source: "llm" }, stt(4, true)]);
    expect(groups.map((g) => [g.first.id, g.last.id, g.count])).toEqual([
      [1, 2, 2],
      [3, 3, 1],
      [4, 4, 1],
    ]);
  });

  it("labels sources and outcomes in plain words", () => {
    expect(errorSourceLabel("stt")).toBe("Speech recognition");
    expect(errorSourceLabel("tool_runner")).toBe("Tool runner");
    expect(errorOutcome(stt(1, true))).toBe("retried");
    expect(errorOutcome(stt(1, false))).toBe("gave up");
  });
});

describe("slugify", () => {
  it("suggests a valid organization short name", () => {
    expect(slugify("Acme Corp.")).toBe("acme-corp");
    expect(slugify("  Café & Co  ")).toBe("cafe-co");
    expect(slugify("---")).toBe("");
    expect(slugify("a".repeat(70))).toHaveLength(63);
    expect(slugify(`${"a".repeat(62)} b`)).toBe("a".repeat(62));
  });
});

describe("formatTimeOfDay", () => {
  it("shows the local time of day on a 24-hour clock with seconds", () => {
    expect(formatTimeOfDay(new Date(2026, 11, 26, 13, 16, 5).getTime())).toBe("13:16:05");
    expect(formatTimeOfDay(new Date(2026, 11, 26, 0, 7, 9).getTime())).toBe("00:07:09");
  });
});
