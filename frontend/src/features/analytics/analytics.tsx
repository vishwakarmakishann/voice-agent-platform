"use client";

import { useMemo, useState } from "react";

import { Card, CardHeader, cx, ErrorNotice, PageHeader, Spinner } from "@/components/ui";
import { api, type Stats, unwrap } from "@/lib/api/client";
import { formatDuration, formatMs, formatNumber, humanize } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

import { type DayCount, fillDays } from "./daily-calls";

// Chart colors follow the dataviz reference palette: one sequential hue (blue 500) for single-series
// marks, recessive chrome, text in text inks only. Status colors are never used for chart series.
// Theme tokens (globals.css): one hue for the series, a quiet baseline.
const MARK = "var(--color-chart)";
const BASELINE = "var(--color-chart-baseline)";

const RANGES = [7, 30, 90] as const;

const LATENCY_STAGES: [keyof Stats["latency"] & string, string][] = [
  ["transcription_delay_ms", "Speech-to-text"],
  ["end_of_turn_delay_ms", "End-of-turn detection"],
  ["llm_ttft_ms", "LLM first token"],
  ["tts_ttfb_ms", "TTS first audio"],
  ["e2e_latency_ms", "End-to-end response"],
];

export function Analytics() {
  const [days, setDays] = useState<(typeof RANGES)[number]>(7);
  const range = useMemo(() => {
    const to = new Date();
    return { from: new Date(to.getTime() - days * 86_400_000), to };
  }, [days]);

  const stats = useAsync(
    async () =>
      unwrap(
        await api.GET("/api/stats", {
          params: {
            query: { created_from: range.from.toISOString(), created_to: range.to.toISOString() },
          },
        }),
      ),
    range.from.toISOString(),
  );

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader
        title="Analytics"
        actionsBelow
        description="Volume, outcomes and latency for calls started in the selected period."
        actions={
          <div role="group" aria-label="Time range" className="flex w-full rounded-md border border-line-strong lg:inline-flex lg:w-auto">
            {RANGES.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={days === value}
                onClick={() => setDays(value)}
                className={cx(
                  "flex-1 px-3 py-2 text-sm font-medium first:rounded-l-md last:rounded-r-md lg:flex-none lg:py-1.5",
                  days === value ? "bg-ink text-on-ink" : "bg-surface text-ink-2 hover:bg-hover",
                )}
              >
                {value} days
              </button>
            ))}
          </div>
        }
      />
      {stats.error && <ErrorNotice error={stats.error} onRetry={stats.reload} />}
      {stats.loading && !stats.data && <Spinner />}
      {stats.data && <Dashboard stats={stats.data} from={range.from} to={range.to} />}
    </div>
  );
}

function Dashboard({ stats, from, to }: { stats: Stats; from: Date; to: Date }) {
  const byStatus = stats.calls_by_status;
  const total = Object.values(byStatus).reduce((sum, n) => sum + n, 0);
  const unsuccessful = (byStatus.failed ?? 0) + (byStatus.abandoned ?? 0);
  const perDay = fillDays(
    stats.calls_per_day.map((d) => ({ day: d.day, count: d.count })),
    from,
    to,
  );

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
        <StatTile label="Calls" value={formatNumber(total)} />
        <StatTile label="Completed" value={formatNumber(byStatus.completed ?? 0)} />
        <StatTile
          label="Failed or abandoned"
          value={formatNumber(unsuccessful)}
          note={total ? `${Math.round((unsuccessful / total) * 100)}% of calls` : undefined}
        />
        <StatTile label="Average duration" value={formatDuration(stats.avg_duration_ms)} note="Completed calls" />
      </div>

      <Card>
        <CardHeader title="Calls per day (UTC)" />
        <div className="px-5 py-4">
          <DailyColumns data={perDay} />
        </div>
      </Card>

      <Card>
        <CardHeader title="Latency by pipeline stage" />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-line text-xs text-ink-3">
              <tr>
                <th className="px-5 py-2 text-left font-medium">Stage</th>
                <th className="px-5 py-2 text-right font-medium">Median (p50)</th>
                <th className="px-5 py-2 text-right font-medium">p95</th>
                <th className="px-5 py-2 text-right font-medium max-lg:hidden">Average</th>
                <th className="px-5 py-2 text-right font-medium max-lg:hidden">Samples</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums">
              {LATENCY_STAGES.map(([key, label]) => {
                const stat = stats.latency[key];
                return (
                  <tr key={key}>
                    <td className="px-5 py-2.5 text-ink-2">{label}</td>
                    <td className="px-5 py-2.5 text-right font-medium text-ink">{formatMs(stat?.p50)}</td>
                    <td className="px-5 py-2.5 text-right text-ink-2">{formatMs(stat?.p95)}</td>
                    {/* Phones: median and p95 only. */}
                    <td className="px-5 py-2.5 text-right text-ink-2 max-lg:hidden">{formatMs(stat?.avg)}</td>
                    <td className="px-5 py-2.5 text-right text-ink-3 max-lg:hidden">{formatNumber(stat?.samples)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        <Breakdown title="Resolution" counts={stats.resolution} order={["resolved", "partially_resolved", "unresolved"]} />
        <Breakdown title="Caller satisfaction" counts={stats.satisfaction} order={["satisfied", "neutral", "dissatisfied"]} />
        <Breakdown title="Caller sentiment" counts={stats.sentiment} order={["positive", "neutral", "negative"]} />
      </div>
    </div>
  );
}

function StatTile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <Card className="px-4 py-3 lg:px-5 lg:py-4">
      <p className="text-sm text-ink-3">{label}</p>
      <p className="mt-1 text-xl font-semibold text-ink tabular-nums lg:text-2xl">{value}</p>
      {note && <p className="mt-0.5 text-xs text-ink-3">{note}</p>}
    </Card>
  );
}

/** Single-series column chart: one hue, ≤24px columns, 4px rounded tops, hover/focus/tap readout. */
function DailyColumns({ data }: { data: DayCount[] }) {
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(1, ...data.map((d) => d.count));
  const label = (d: DayCount) =>
    new Date(`${d.day}T00:00:00Z`).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
  const labelEvery = Math.ceil(data.length / 10);
  const focused = active === null ? null : data[active];

  return (
    <div>
      <p className="mb-2 h-5 text-sm text-ink-2" aria-live="polite">
        {focused ? (
          <>
            <strong className="text-ink">{formatNumber(focused.count)}</strong> calls on {label(focused)}
          </>
        ) : (
          <span className="text-ink-4">Tap or point at a column for its value</span>
        )}
      </p>
      <div className="flex h-40 items-end gap-0.5 border-b" style={{ borderColor: BASELINE }}>
        {data.map((d, i) => (
          <button
            key={d.day}
            type="button"
            aria-label={`${label(d)}: ${d.count} calls`}
            onMouseEnter={() => setActive(i)}
            onMouseLeave={() => setActive(null)}
            onFocus={() => setActive(i)}
            // Safari does not focus buttons on tap: a tap selects the column itself.
            onClick={() => setActive(i)}
            onBlur={() => setActive(null)}
            className="flex h-full flex-1 items-end justify-center focus-visible:outline-2 focus-visible:outline-accent"
          >
            <span
              className="block w-full max-w-6 rounded-t"
              style={{
                height: d.count ? `${Math.max((d.count / max) * 100, 2)}%` : 0,
                backgroundColor: MARK,
                opacity: active === null || active === i ? 1 : 0.55,
              }}
            />
          </button>
        ))}
      </div>
      <div className="mt-1 flex gap-0.5 text-[11px] text-ink-3">
        {data.map((d, i) => (
          <span key={d.day} className="flex-1 text-center">
            {i % labelEvery === 0 ? label(d) : ""}
          </span>
        ))}
      </div>
      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-ink-3">Show as table</summary>
        <table className="mt-2 text-sm tabular-nums">
          <tbody>
            {data.map((d) => (
              <tr key={d.day}>
                <td className="pr-6 text-ink-2">{label(d)}</td>
                <td className="text-right text-ink">{d.count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}

/** Counts per category as one-hue horizontal bars with the value at the tip. */
function Breakdown({ title, counts, order }: { title: string; counts: Record<string, number>; order: string[] }) {
  const total = order.reduce((sum, key) => sum + (counts[key] ?? 0), 0);
  return (
    <Card>
      <CardHeader title={title} />
      <div className="space-y-3 px-5 py-4">
        {total === 0 ? (
          <p className="text-sm text-ink-4">No analyzed calls in this period.</p>
        ) : (
          order.map((key) => {
            const count = counts[key] ?? 0;
            const share = count / total;
            return (
              <div key={key}>
                <div className="mb-1 flex justify-between text-sm">
                  <span className="text-ink-2">{humanize(key)}</span>
                  <span className="text-ink tabular-nums">
                    {count} <span className="text-ink-3">({Math.round(share * 100)}%)</span>
                  </span>
                </div>
                <div className="h-3 rounded-r" aria-hidden>
                  <div
                    className="h-full rounded-r"
                    style={{ width: count ? `${Math.max(share * 100, 1)}%` : 0, backgroundColor: MARK }}
                  />
                </div>
              </div>
            );
          })
        )}
      </div>
    </Card>
  );
}
