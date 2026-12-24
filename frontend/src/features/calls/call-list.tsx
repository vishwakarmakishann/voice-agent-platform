"use client";

import Link from "next/link";
import { useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button, Card, ErrorNotice, inputClass, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api, type CallSummary, unwrap } from "@/lib/api/client";
import type { paths } from "@/lib/api/schema";
import { formatDateTime, formatDuration, formatMs, humanize } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

type Query = NonNullable<paths["/api/calls"]["get"]["parameters"]["query"]>;
type Filters = Pick<Query, "status" | "channel" | "q" | "deleted">;

const STATUSES = ["pending", "in_progress", "completed", "failed", "abandoned"] as const;
const PAGE_SIZE = 25;

export function CallList() {
  const { isAdmin } = useAuth();
  const [filters, setFilters] = useState<Filters>({ deleted: "exclude" });
  const [search, setSearch] = useState("");
  const [extra, setExtra] = useState<{ items: CallSummary[]; cursor: string | null }>({
    items: [],
    cursor: null,
  });
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<Error>();

  const first = useAsync(async () => {
    const page = unwrap(await api.GET("/api/calls", { params: { query: { ...filters, limit: PAGE_SIZE } } }));
    setExtra({ items: [], cursor: page.next_cursor ?? null });
    return page.items;
  }, JSON.stringify(filters));

  async function loadMore() {
    if (!extra.cursor) return;
    setLoadingMore(true);
    setMoreError(undefined);
    try {
      const page = unwrap(
        await api.GET("/api/calls", {
          params: { query: { ...filters, limit: PAGE_SIZE, cursor: extra.cursor } },
        }),
      );
      setExtra((prev) => ({ items: [...prev.items, ...page.items], cursor: page.next_cursor ?? null }));
    } catch (err) {
      setMoreError(err instanceof Error ? err : new Error("Failed to load more calls"));
    } finally {
      setLoadingMore(false);
    }
  }

  const calls = [...(first.data ?? []), ...extra.items];

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Calls" description="Every call handled by the agent, newest first." />

      <form
        className="mb-4 flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setFilters((f) => ({ ...f, q: search.trim() || undefined }));
        }}
      >
        <label htmlFor="call-search" className="sr-only">
          Search
        </label>
        <input
          id="call-search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search summary, participant, room or ID"
          className={`${inputClass} max-w-xs`}
        />
        <label htmlFor="call-status" className="sr-only">
          Status
        </label>
        <select
          id="call-status"
          value={filters.status ?? ""}
          onChange={(e) =>
            setFilters((f) => ({ ...f, status: (e.target.value || undefined) as Filters["status"] }))
          }
          className={`${inputClass} w-auto`}
        >
          <option value="">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {humanize(s)}
            </option>
          ))}
        </select>
        {isAdmin && (
          <>
            <label htmlFor="call-deleted" className="sr-only">
              Deleted calls
            </label>
            <select
              id="call-deleted"
              value={filters.deleted}
              onChange={(e) => setFilters((f) => ({ ...f, deleted: e.target.value as Filters["deleted"] }))}
              className={`${inputClass} w-auto`}
            >
              <option value="exclude">Active calls</option>
              <option value="only">Deleted calls</option>
            </select>
          </>
        )}
        <Button type="submit" variant="secondary">
          Search
        </Button>
      </form>

      {first.error && <ErrorNotice error={first.error} onRetry={first.reload} />}
      {first.loading && !first.data ? (
        <Spinner />
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs font-medium tracking-wide text-slate-500 uppercase">
              <tr>
                <th className="px-4 py-2.5">Started</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Duration</th>
                <th className="px-4 py-2.5">Turns</th>
                <th className="px-4 py-2.5">Avg latency</th>
                <th className="px-4 py-2.5">Outcome</th>
                <th className="px-4 py-2.5">Summary</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {calls.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-slate-400">
                    No calls match these filters.
                  </td>
                </tr>
              )}
              {calls.map((call) => (
                <tr key={call.id} className="hover:bg-slate-50">
                  <td className="px-4 py-3 whitespace-nowrap">
                    <Link href={`/calls/${call.id}`} className="font-medium text-brand-700 hover:underline">
                      {formatDateTime(call.started_at ?? call.created_at)}
                    </Link>
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge value={call.status} />
                    {call.error_count > 0 && (
                      <span className="ml-2 text-xs text-red-700">{call.error_count} errors</span>
                    )}
                  </td>
                  <td className="px-4 py-3 tabular-nums">{formatDuration(call.duration_ms)}</td>
                  <td className="px-4 py-3 tabular-nums">{call.turn_count}</td>
                  <td className="px-4 py-3 tabular-nums">{formatMs(call.avg_e2e_latency_ms)}</td>
                  <td className="px-4 py-3">
                    <StatusBadge value={call.resolution} />
                  </td>
                  <td className="max-w-sm truncate px-4 py-3 text-slate-600" title={call.summary ?? undefined}>
                    {call.summary ?? <span className="text-slate-400">{humanize(call.analysis_status)}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {moreError && (
        <div className="mt-4">
          <ErrorNotice error={moreError} onRetry={loadMore} />
        </div>
      )}
      {extra.cursor && (
        <div className="mt-4 flex justify-center">
          <Button variant="secondary" onClick={loadMore} disabled={loadingMore}>
            {loadingMore ? "Loading…" : "Load more"}
          </Button>
        </div>
      )}
    </div>
  );
}
