import { describe, expect, it } from "vitest";

import { fillDays } from "../src/features/analytics/daily-calls";
import { formatDuration, formatMs, humanize } from "../src/lib/format";
import { parseAppEvent } from "../src/lib/protocol";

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
