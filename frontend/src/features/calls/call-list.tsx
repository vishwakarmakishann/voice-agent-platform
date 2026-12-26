"use client";

import { RefreshCw, RotateCcw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button, Card, cx, EmptyState, ErrorNotice, inputClass, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api, type CallSummary, unwrap } from "@/lib/api/client";
import type { paths } from "@/lib/api/schema";
import { formatDateTime, formatDuration, formatMs, humanize } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

type Query = NonNullable<paths["/api/calls"]["get"]["parameters"]["query"]>;
type Filters = Pick<Query, "status" | "q" | "deleted" | "has_errors" | "agent_id"> & { from?: string; to?: string };

const STATUSES = ["pending", "in_progress", "completed", "failed", "abandoned"] as const;
const PAGE_SIZE = 25;

/** Local calendar dates from <input type="date"> as an ISO range [from 00:00, to + 1 day 00:00). */
function toQuery(filters: Filters, cursor?: string): Query {
  const { from, to, ...rest } = filters;
  const startOf = (day: string) => new Date(`${day}T00:00:00`);
  const query: Query = { ...rest, limit: PAGE_SIZE };
  if (from) query.created_from = startOf(from).toISOString();
  if (to) {
    const end = startOf(to);
    end.setDate(end.getDate() + 1);
    query.created_to = end.toISOString();
  }
  if (cursor) query.cursor = cursor;
  return query;
}

function Models({ call }: { call: CallSummary }) {
  const rows = [
    ["STT", call.stt_provider],
    ["LLM", call.llm_provider],
    ["TTS", call.tts_provider],
  ] as const;
  if (rows.every(([, provider]) => !provider)) return <span className="text-ink-4">—</span>;
  return (
    <div className="space-y-0.5 text-xs text-ink-3">
      {rows.map(([label, provider]) => (
        <div key={label}>
          {label} · <span className="text-ink-2">{provider ?? "—"}</span>
        </div>
      ))}
    </div>
  );
}

export function CallList() {
  const router = useRouter();
  const { canManage } = useAuth();
  const [filters, setFilters] = useState<Filters>({ deleted: "exclude" });
  const agents = useAsync(
    async () => unwrap(await api.GET("/api/agents", { params: { query: { include_archived: true } } })),
    "call-filter-agents",
  );
  const [search, setSearch] = useState("");
  const [more, setMore] = useState<{ items: CallSummary[]; cursor: string | null }>({ items: [], cursor: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [actionError, setActionError] = useState<Error>();

  const first = useAsync(async () => {
    const page = unwrap(await api.GET("/api/calls", { params: { query: toQuery(filters) } }));
    setMore({ items: [], cursor: page.next_cursor ?? null });
    return page.items;
  }, JSON.stringify(filters));

  async function loadMore() {
    if (!more.cursor) return;
    setLoadingMore(true);
    try {
      const page = unwrap(await api.GET("/api/calls", { params: { query: toQuery(filters, more.cursor) } }));
      setMore((prev) => ({ items: [...prev.items, ...page.items], cursor: page.next_cursor ?? null }));
    } catch (err) {
      setActionError(err instanceof Error ? err : new Error("Failed to load more calls"));
    } finally {
      setLoadingMore(false);
    }
  }

  async function toggleDeleted(call: CallSummary) {
    const restoring = Boolean(call.deleted_at);
    if (!restoring && !window.confirm("Delete this call? An admin can restore it from Deleted calls.")) return;
    setActionError(undefined);
    try {
      const path = { params: { path: { call_id: call.id } } };
      unwrap(
        restoring
          ? await api.POST("/api/calls/{call_id}/restore", path)
          : await api.DELETE("/api/calls/{call_id}", path),
      );
      first.reload();
    } catch (err) {
      setActionError(err instanceof Error ? err : new Error("Action failed"));
    }
  }

  const calls = [...(first.data ?? []), ...more.items];
  const filtered =
    Boolean(filters.status || filters.q || filters.has_errors || filters.agent_id || filters.from || filters.to) ||
    filters.deleted === "only";

  return (
    <div className="mx-auto max-w-7xl">
      <Card className="p-6 lg:p-8">
        <PageHeader
          eyebrow="Analysis"
          title="Calls"
          description="Every call the agent handled, with recordings, latency, tools and diagnostics."
          actions={
            <Button variant="secondary" onClick={first.reload} disabled={first.loading}>
              <RefreshCw className={cx("size-4", first.loading && "animate-spin")} aria-hidden /> Refresh
            </Button>
          }
        />

        <form
          className="mb-5 flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            setFilters((f) => ({ ...f, q: search.trim() || undefined }));
          }}
        >
          <div className="w-full sm:w-72">
            <label htmlFor="call-search" className="sr-only">Search</label>
            <input
              id="call-search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onBlur={() => setFilters((f) => ({ ...f, q: search.trim() || undefined }))}
              placeholder="Search summary, participant or call ID"
              className={inputClass}
            />
          </div>
          <div className="w-40">
          <label htmlFor="call-status" className="sr-only">Status</label>
          <select
            id="call-status"
            value={filters.status ?? ""}
            onChange={(e) => setFilters((f) => ({ ...f, status: (e.target.value || undefined) as Filters["status"] }))}
            className={inputClass}
          >
            <option value="">All statuses</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>{humanize(s)}</option>
            ))}
          </select>
          </div>
          {agents.data && agents.data.length > 1 && (
            <div className="w-44">
              <label htmlFor="call-agent" className="sr-only">Agent</label>
              <select
                id="call-agent"
                value={filters.agent_id ?? ""}
                onChange={(e) => setFilters((f) => ({ ...f, agent_id: e.target.value || undefined }))}
                className={inputClass}
              >
                <option value="">All agents</option>
                {agents.data.map((agent) => (
                  <option key={agent.id} value={agent.id}>{agent.name}</option>
                ))}
              </select>
            </div>
          )}
          <label className="flex items-center gap-2 rounded-control border border-line-strong px-3 py-2 text-sm text-ink-2">
            <input
              type="checkbox"
              checked={Boolean(filters.has_errors)}
              onChange={(e) => setFilters((f) => ({ ...f, has_errors: e.target.checked || undefined }))}
            />
            Has errors
          </label>
          {canManage && (
            <label className="flex items-center gap-2 rounded-control border border-line-strong px-3 py-2 text-sm text-ink-2">
              <input
                type="checkbox"
                checked={filters.deleted === "only"}
                onChange={(e) => setFilters((f) => ({ ...f, deleted: e.target.checked ? "only" : "exclude" }))}
              />
              Deleted calls
            </label>
          )}
          <label className="flex items-center gap-2 rounded-control border border-line-strong px-3 py-1.5 text-sm text-ink-3">
            From
            <input
              type="date"
              value={filters.from ?? ""}
              onChange={(e) => setFilters((f) => ({ ...f, from: e.target.value || undefined }))}
              className="bg-transparent text-ink focus:outline-none"
            />
          </label>
          <label className="flex items-center gap-2 rounded-control border border-line-strong px-3 py-1.5 text-sm text-ink-3">
            To
            <input
              type="date"
              value={filters.to ?? ""}
              onChange={(e) => setFilters((f) => ({ ...f, to: e.target.value || undefined }))}
              className="bg-transparent text-ink focus:outline-none"
            />
          </label>
          {filtered && (
            <Button
              variant="ghost"
              onClick={() => {
                setSearch("");
                setFilters({ deleted: "exclude" });
              }}
            >
              Clear
            </Button>
          )}
        </form>

        {(first.error || actionError) && (
          <div className="mb-4">
            <ErrorNotice error={(first.error ?? actionError) as Error} onRetry={first.error ? first.reload : undefined} />
          </div>
        )}

        {first.loading && !first.data ? (
          <Spinner />
        ) : calls.length === 0 ? (
          <EmptyState title={filtered ? "No calls match these filters" : "No calls yet"}>
            {!filtered && (
              <>
                Start one from the <Link href="/console" className="text-accent hover:underline">Voice Console</Link>.
              </>
            )}
          </EmptyState>
        ) : (
          <div className="overflow-x-auto rounded-card border border-line">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-line bg-subtle text-[11px] font-semibold tracking-[0.06em] text-ink-3 uppercase">
                <tr>
                  <th className="px-3 py-3">Status</th>
                  <th className="px-3 py-3">Call</th>
                  <th className="px-3 py-3">Started</th>
                  <th className="px-3 py-3 text-right">Duration</th>
                  <th className="px-3 py-3 text-right">Latency</th>
                  <th className="hidden px-3 py-3 xl:table-cell">Providers</th>
                  <th className="px-3 py-3 text-right">Turns</th>
                  <th className="px-3 py-3 text-right">Errors</th>
                  {canManage && <th className="px-3 py-3"><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {calls.map((call) => (
                  <tr
                    key={call.id}
                    onClick={() => router.push(`/calls/${call.id}`)}
                    className="cursor-pointer align-top hover:bg-subtle/70"
                  >
                    <td className="px-3 py-3.5"><StatusBadge value={call.status} /></td>
                    <td className="w-full max-w-0 min-w-56 px-3 py-3.5">
                      <Link
                        href={`/calls/${call.id}`}
                        onClick={(e) => e.stopPropagation()}
                        className="font-mono text-[13px] font-semibold text-ink hover:text-accent"
                      >
                        {call.id.slice(0, 8)}
                      </Link>
                      {call.agent_name && <span className="ml-2 text-xs text-ink-3">{call.agent_name}</span>}
                      <p className="mt-0.5 truncate text-ink-3" title={call.summary ?? undefined}>
                        {call.summary ?? (call.analysis_status === "completed" ? "—" : `Analysis ${humanize(call.analysis_status).toLowerCase()}`)}
                      </p>
                      {(call.resolution || call.end_reason) && (
                        <div className="mt-1.5 flex flex-wrap gap-1.5">
                          {call.resolution && <StatusBadge value={call.resolution} />}
                          {call.end_reason && (
                            <span className="rounded-full bg-subtle px-2 py-0.5 text-xs text-ink-3">{humanize(call.end_reason)}</span>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-3.5 whitespace-nowrap text-ink-2">{formatDateTime(call.started_at ?? call.created_at)}</td>
                    <td className="px-3 py-3.5 text-right tabular-nums">{formatDuration(call.duration_ms)}</td>
                    <td className="px-3 py-3.5 text-right whitespace-nowrap tabular-nums">{formatMs(call.avg_e2e_latency_ms)}</td>
                    <td className="hidden px-3 py-3.5 whitespace-nowrap xl:table-cell"><Models call={call} /></td>
                    <td className="px-3 py-3.5 text-right tabular-nums">{call.turn_count}</td>
                    <td className={cx("px-3 py-3.5 text-right tabular-nums", call.error_count > 0 && "font-semibold text-bad")}>
                      {call.error_count}
                    </td>
                    {canManage && (
                      <td className="px-3 py-3.5 text-right">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            void toggleDeleted(call);
                          }}
                          aria-label={call.deleted_at ? "Restore call" : "Delete call"}
                          title={call.deleted_at ? "Restore" : "Delete"}
                          className="rounded-control border border-line p-1.5 text-ink-3 hover:bg-hover hover:text-ink"
                        >
                          {call.deleted_at ? <RotateCcw className="size-4" /> : <Trash2 className="size-4" />}
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {more.cursor && (
          <div className="mt-5 flex justify-center">
            <Button variant="secondary" onClick={loadMore} disabled={loadingMore}>
              {loadingMore ? "Loading…" : "Load more"}
            </Button>
          </div>
        )}
      </Card>
    </div>
  );
}
