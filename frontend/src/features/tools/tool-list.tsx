"use client";

import { Wrench } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Badge, Card, CardHeader, EmptyState, ErrorNotice, PageHeader, Spinner } from "@/components/ui";
import { api, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

import { BuiltinTools } from "./builtin-tools";
import { changesData } from "./tool-draft";

export function ToolList() {
  const { canManage } = useAuth();
  const [showArchived, setShowArchived] = useState(false);
  const tools = useAsync(
    async () => unwrap(await api.GET("/api/tools", { params: { query: { include_archived: showArchived } } })),
    `tools:${showArchived}`,
  );

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <PageHeader
        eyebrow="Agent"
        title="Tools"
        description="APIs and databases your agents can use during a conversation. Choose which ones each agent uses on its settings."
        actions={
          canManage && (
            <Link
              href="/tools/new"
              className="inline-flex items-center rounded-control bg-ink px-3.5 py-2 text-sm font-medium whitespace-nowrap text-white hover:bg-ink-2"
            >
              New tool
            </Link>
          )
        }
      />
      <Card className="overflow-x-auto">
        <CardHeader
          title="Your tools"
          action={
            <label className="flex items-center gap-2 text-xs text-ink-3">
              <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
              Show archived
            </label>
          }
        />
        {tools.error && <ErrorNotice error={tools.error} onRetry={tools.reload} />}
        {tools.loading && !tools.data ? (
          <div className="px-5">
            <Spinner />
          </div>
        ) : tools.data?.length === 0 ? (
          <EmptyState icon={<Wrench className="size-8" aria-hidden />} title="No tools yet">
            {canManage ? "Add one to let agents look things up or take actions." : "Ask an owner or admin to add one."}
          </EmptyState>
        ) : (
          <table className="data-table w-full text-sm">
            <thead className="border-b border-line bg-subtle text-left text-xs text-ink-3">
              <tr>
                <th className="px-4 py-2.5 font-medium">Tool</th>
                <th className="px-4 py-2.5 font-medium">Calls</th>
                <th className="px-4 py-2.5 font-medium">Last change</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {tools.data?.map((tool) => (
                <tr key={tool.id}>
                  <td className="px-4 py-3">
                    <Link href={`/tools/${tool.id}`} className="font-mono font-medium text-ink hover:text-accent">
                      {tool.name}
                    </Link>
                    <p className="mt-0.5 line-clamp-1 text-xs text-ink-3">{tool.spec.description}</p>
                    {(tool.archived || changesData(tool.spec)) && (
                      <div className="mt-1 flex flex-wrap gap-1">
                        {changesData(tool.spec) && <Badge tone="warn">Changes data</Badge>}
                        {tool.archived && <Badge>Archived</Badge>}
                      </div>
                    )}
                  </td>
                  <td className="max-w-xs px-4 py-3 text-ink-2" data-label="Calls">
                    <span className="font-mono text-xs">
                      {tool.spec.kind === "database"
                        ? `SQL · ${tool.spec.connection.database} on ${tool.spec.connection.host}`
                        : `${tool.spec.method} ${new URL(tool.spec.url).host}`}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-ink-2" data-label="Last change">
                    {formatDateTime(tool.updated_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <BuiltinTools />
    </div>
  );
}
