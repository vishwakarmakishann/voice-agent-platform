"use client";

import { Plus, Wrench } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { SortHeader, useSort } from "@/components/sortable";
import {
  Badge,
  Card,
  EmptyState,
  ErrorNotice,
  linkRowClass,
  ListSkeleton,
  PageHeader,
  RowLink,
  SearchInput,
} from "@/components/ui";
import { api, type Tool, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

import { BuiltinTools } from "./builtin-tools";
import { changesData } from "./tool-draft";

type Column = "name" | "updated";

function sortValue(tool: Tool, column: Column): string {
  return column === "name" ? tool.name : tool.updated_at;
}

function matches(tool: Tool, query: string): boolean {
  const q = query.trim().toLowerCase();
  return tool.name.toLowerCase().includes(q) || tool.spec.description.toLowerCase().includes(q);
}

/** Where a tool goes: the database, or the HTTP method and host. */
function destination(tool: Tool): string {
  return tool.spec.kind === "database"
    ? `SQL · ${tool.spec.connection.database} on ${tool.spec.connection.host}`
    : `${tool.spec.method} ${new URL(tool.spec.url).host}`;
}

export function ToolList() {
  const { canManage } = useAuth();
  const [showArchived, setShowArchived] = useState(false);
  const [query, setQuery] = useState("");
  const tools = useAsync(
    async () => unwrap(await api.GET("/api/tools", { params: { query: { include_archived: showArchived } } })),
    `tools:${showArchived}`,
  );
  const all = tools.data ?? [];
  const { sorted, sort, toggle } = useSort<Tool, Column>(
    all.filter((tool) => matches(tool, query)),
    sortValue,
    { key: "name", direction: "asc" },
  );

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        title="Tools"
        description="APIs and databases your agents can use during a conversation. Choose which ones each agent uses on its settings."
        actions={
          canManage && (
            <Link
              href="/tools/new"
              className="inline-flex items-center gap-2 rounded-control bg-ink px-3.5 py-2 text-sm font-medium whitespace-nowrap text-on-ink hover:bg-ink-2"
            >
              <Plus className="size-4" aria-hidden /> New tool
            </Link>
          )
        }
      />

      <div className="mb-3 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <SearchInput value={query} onChange={setQuery} placeholder="Search tools" label="Search tools" />
        <div className="flex items-center justify-between gap-4 text-sm text-ink-3 lg:justify-end">
          <span>{tools.data ? `${sorted.length} ${sorted.length === 1 ? "tool" : "tools"}` : "\u00a0"}</span>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
            Show archived
          </label>
        </div>
      </div>

      {tools.error && <ErrorNotice error={tools.error} onRetry={tools.reload} />}
      <Card className="overflow-hidden">
        {tools.loading && !tools.data ? (
          <ListSkeleton />
        ) : all.length === 0 ? (
          <EmptyState icon={<Wrench className="size-8" aria-hidden />} title="No tools yet">
            {canManage ? "Add one to let agents look things up or take actions." : "Ask an owner or admin to add one."}
          </EmptyState>
        ) : sorted.length === 0 ? (
          <EmptyState title="No tools match your search" />
        ) : (
          <table className="data-table w-full text-sm">
            <thead className="border-b border-line text-left text-xs text-ink-3">
              <tr>
                <SortHeader label="Tool" column="name" sort={sort} onSort={toggle} />
                <th className="px-4 py-2 font-medium">Connects to</th>
                <SortHeader label="Last change" column="updated" sort={sort} onSort={toggle} />
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {sorted.map((tool) => (
                <tr key={tool.id} className={linkRowClass}>
                  <td className="px-4 py-3">
                    <span className="flex flex-wrap items-center gap-2">
                      <RowLink href={`/tools/${tool.id}`} className="font-mono font-medium text-ink">
                        {tool.name}
                      </RowLink>
                      {changesData(tool.spec) && <Badge tone="warn">Changes data</Badge>}
                      {tool.archived && <Badge>Archived</Badge>}
                    </span>
                    <p className="mt-0.5 line-clamp-1 text-xs text-ink-3">{tool.spec.description}</p>
                  </td>
                  <td className="px-4 py-3 text-ink-2" data-label="Connects to">
                    <span className="font-mono text-xs">{destination(tool)}</span>
                  </td>
                  <td className="px-4 py-3 text-ink-3" data-label="Last change">
                    {formatDateTime(tool.updated_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <div className="mt-6">
        <BuiltinTools />
      </div>
    </div>
  );
}
