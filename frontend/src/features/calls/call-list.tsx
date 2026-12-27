"use client";

import { RefreshCw, RotateCcw, SlidersHorizontal, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { useConfirm } from "@/components/confirm";
import { Sheet } from "@/components/sheet";
import { useToast } from "@/components/toast";
import {
  Button,
  Card,
  cx,
  EmptyState,
  ErrorNotice,
  inputClass,
  linkRowClass,
  ListSkeleton,
  PageHeader,
  RowLink,
  StatusBadge,
} from "@/components/ui";
import { api, type CallSummary, unwrap } from "@/lib/api/client";
import type { paths } from "@/lib/api/schema";
import { formatDateTime, formatDuration, formatMs, humanize } from "@/lib/format";
import { useAsync } from "@/lib/use-async";
import { DESKTOP_QUERY, useMediaQuery } from "@/lib/use-media-query";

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

function CallCard({
  call,
  canManage,
  onToggleDeleted,
}: {
  call: CallSummary;
  canManage: boolean;
  onToggleDeleted: () => void;
}) {
  return (
    <div className="relative rounded-card border border-line bg-surface p-4 shadow-card active:bg-subtle">
      <div className="flex items-center justify-between gap-2">
        <StatusBadge value={call.status} />
        <span className="text-xs text-ink-3">{formatDateTime(call.started_at ?? call.created_at)}</span>
      </div>
      <Link
        href={`/calls/${call.id}`}
        className="mt-2 block text-[15px] leading-snug text-ink after:absolute after:inset-0"
      >
        <span className="line-clamp-2">
          {call.summary ?? (call.analysis_status === "completed" ? "No summary" : `Analysis ${humanize(call.analysis_status).toLowerCase()}`)}
        </span>
      </Link>
      <p className="mt-1.5 text-xs text-ink-3">
        {[call.agent_name, formatDuration(call.duration_ms), `${call.turn_count} ${call.turn_count === 1 ? "turn" : "turns"}`, call.avg_e2e_latency_ms != null && `${formatMs(call.avg_e2e_latency_ms)} avg`]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {(call.resolution || call.end_reason || call.error_count > 0 || canManage) && (
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
          {call.resolution && <StatusBadge value={call.resolution} />}
          {call.end_reason && (
            <span className="rounded-full bg-subtle px-2 py-0.5 text-xs text-ink-3">{humanize(call.end_reason)}</span>
          )}
          {call.error_count > 0 && (
            <span className="rounded-full bg-bad-subtle px-2 py-0.5 text-xs font-medium text-bad">
              {call.error_count} {call.error_count === 1 ? "error" : "errors"}
            </span>
          )}
          {canManage && (
            // Above the card's link, so tapping it does not open the call.
            <button
              type="button"
              onClick={onToggleDeleted}
              aria-label={call.deleted_at ? "Restore call" : "Delete call"}
              className="relative z-10 ml-auto flex size-9 items-center justify-center rounded-full text-ink-3 hover:bg-hover"
            >
              {call.deleted_at ? <RotateCcw className="size-4" /> : <Trash2 className="size-4" />}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function CallList() {
  const confirm = useConfirm();
  const toast = useToast();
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

  async function setDeleted(call: CallSummary, deleted: boolean) {
    const path = { params: { path: { call_id: call.id } } };
    unwrap(deleted ? await api.DELETE("/api/calls/{call_id}", path) : await api.POST("/api/calls/{call_id}/restore", path));
    first.reload();
  }

  function onFailure(err: unknown) {
    toast({ message: err instanceof Error ? err.message : "Action failed", tone: "error" });
  }

  async function toggleDeleted(call: CallSummary) {
    const deleting = !call.deleted_at;
    if (
      deleting &&
      !(await confirm({
        title: "Delete this call?",
        description: "It disappears from Call History. An admin can restore it from Deleted calls.",
        confirmLabel: "Delete call",
        destructive: true,
      }))
    ) {
      return;
    }
    try {
      await setDeleted(call, deleting);
      toast(
        deleting
          ? {
              message: "Call deleted",
              action: { label: "Undo", onClick: () => void setDeleted(call, false).catch(onFailure) },
            }
          : { message: "Call restored" },
      );
    } catch (err) {
      onFailure(err);
    }
  }

  const wide = useMediaQuery(DESKTOP_QUERY);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const clearFilters = () => {
    setSearch("");
    setFilters({ deleted: "exclude" });
  };
  const activeFilters = [
    filters.status,
    filters.agent_id,
    filters.has_errors,
    filters.deleted === "only",
    filters.from,
    filters.to,
  ].filter(Boolean).length;
  // Inline on wide screens; in a sheet on phones.
  const filterFields = (
    <>
            <div className="w-full lg:w-40">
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
              <div className="w-full lg:w-44">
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
    </>
  );

  const calls = [...(first.data ?? []), ...more.items];
  const filtered =
    Boolean(filters.status || filters.q || filters.has_errors || filters.agent_id || filters.from || filters.to) ||
    filters.deleted === "only";

  return (
    <div className="mx-auto max-w-7xl">
      <div>
        <PageHeader
          title="Calls"
          description="Every call the agent handled, with recordings, latency, tools and diagnostics."
          actions={
            <Button variant="secondary" onClick={first.reload} disabled={first.loading} aria-label="Refresh">
              <RefreshCw className={cx("size-4", first.loading && "animate-spin")} aria-hidden />
              <span className="max-lg:hidden">Refresh</span>
            </Button>
          }
        />

        <form
          className="mb-3 flex items-center gap-2 lg:flex-wrap"
          onSubmit={(e) => {
            e.preventDefault();
            setFilters((f) => ({ ...f, q: search.trim() || undefined }));
          }}
        >
          <div className="min-w-0 flex-1 lg:w-72 lg:flex-none">
            <label htmlFor="call-search" className="sr-only">Search</label>
            <input
              id="call-search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onBlur={() => setFilters((f) => ({ ...f, q: search.trim() || undefined }))}
              placeholder="Search calls"
              enterKeyHint="search"
              className={inputClass}
            />
          </div>
          {wide && filterFields}
          {!wide && (
            <Button variant="secondary" onClick={() => setFiltersOpen(true)} className="shrink-0">
              <SlidersHorizontal className="size-4" aria-hidden />
              Filters{activeFilters > 0 && ` (${activeFilters})`}
            </Button>
          )}
          {wide && filtered && (
            <Button variant="ghost" onClick={clearFilters}>
              Clear
            </Button>
          )}
        </form>
        {!wide && (
          <Sheet
            open={filtersOpen}
            title="Filter calls"
            onClose={() => setFiltersOpen(false)}
            footer={
              <div className="flex gap-2">
                <Button variant="secondary" onClick={clearFilters} disabled={!filtered} className="flex-1">
                  Clear
                </Button>
                <Button onClick={() => setFiltersOpen(false)} className="flex-1">
                  Show calls
                </Button>
              </div>
            }
          >
            <div className="flex flex-col gap-3">{filterFields}</div>
          </Sheet>
        )}

        {(first.error || actionError) && (
          <div className="mb-4">
            <ErrorNotice error={(first.error ?? actionError) as Error} onRetry={first.error ? first.reload : undefined} />
          </div>
        )}

        {first.loading && !first.data ? (
          <Card>
            <ListSkeleton rows={6} />
          </Card>
        ) : calls.length === 0 ? (
          <EmptyState title={filtered ? "No calls match these filters" : "No calls yet"}>
            {!filtered && (
              <>
                Start one from the <Link href="/console" className="text-accent hover:underline">Voice Console</Link>.
              </>
            )}
          </EmptyState>
        ) : !wide ? (
          <ul className="space-y-2.5">
            {calls.map((call) => (
              <li key={call.id}>
                <CallCard call={call} canManage={canManage} onToggleDeleted={() => void toggleDeleted(call)} />
              </li>
            ))}
          </ul>
        ) : (
          <div className="overflow-x-auto rounded-card border border-line bg-surface shadow-card">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-line text-xs text-ink-3">
                <tr>
                  <th className="px-3 py-2.5 font-medium">Status</th>
                  <th className="px-3 py-2.5 font-medium">Call</th>
                  <th className="px-3 py-2.5 font-medium">Started</th>
                  <th className="px-3 py-2.5 text-right font-medium">Duration</th>
                  <th className="px-3 py-2.5 text-right font-medium">Latency</th>
                  <th className="hidden px-3 py-2.5 font-medium xl:table-cell">Providers</th>
                  <th className="px-3 py-2.5 text-right font-medium">Turns</th>
                  <th className="px-3 py-2.5 text-right font-medium">Errors</th>
                  {canManage && <th className="px-3 py-2.5"><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {calls.map((call) => (
                  <tr key={call.id} className={cx(linkRowClass, "align-top")}>
                    <td className="px-3 py-3.5"><StatusBadge value={call.status} /></td>
                    <td className="w-full max-w-0 min-w-56 px-3 py-3.5">
                      <RowLink href={`/calls/${call.id}`} className="font-mono text-[13px] font-semibold text-ink">
                        {call.id.slice(0, 8)}
                      </RowLink>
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
                          onClick={() => void toggleDeleted(call)}
                          aria-label={call.deleted_at ? "Restore call" : "Delete call"}
                          title={call.deleted_at ? "Restore" : "Delete"}
                          className="relative z-10 rounded-control p-1.5 text-ink-3 hover:bg-hover hover:text-ink"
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
      </div>
    </div>
  );
}
