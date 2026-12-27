"use client";

import { Bot, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Dialog } from "@/components/dialog";
import { SortHeader, useSort } from "@/components/sortable";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNotice,
  inputClass,
  linkRowClass,
  ListSkeleton,
  PageHeader,
  RowLink,
  SearchInput,
} from "@/components/ui";
import { type AgentSummary, api, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

type Column = "name" | "published" | "updated";

function sortValue(agent: AgentSummary, column: Column): string | number | null {
  if (column === "name") return agent.name;
  if (column === "published") return agent.published_at ?? null;
  return agent.updated_at;
}

function matches(agent: AgentSummary, query: string): boolean {
  return agent.name.toLowerCase().includes(query.trim().toLowerCase());
}

export function AgentList() {
  const { canManage } = useAuth();
  const [showArchived, setShowArchived] = useState(false);
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(false);
  const agents = useAsync(
    async () => unwrap(await api.GET("/api/agents", { params: { query: { include_archived: showArchived } } })),
    `agents:${showArchived}`,
  );
  const all = agents.data ?? [];
  const { sorted: shown, sort, toggle } = useSort<AgentSummary, Column>(
    all.filter((agent) => matches(agent, query)),
    sortValue,
    { key: "name", direction: "asc" },
  );

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        title="Agents"
        description="What your voice agents say and which models they use. Calls use each agent's published version."
        actions={
          canManage && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="size-4" aria-hidden /> New agent
            </Button>
          )
        }
      />

      <div className="mb-3 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <SearchInput value={query} onChange={setQuery} placeholder="Search agents" label="Search agents" />
        <div className="flex items-center justify-between gap-4 text-sm text-ink-3 lg:justify-end">
          <span>{agents.data ? `${shown.length} ${shown.length === 1 ? "agent" : "agents"}` : "\u00a0"}</span>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
            Show archived
          </label>
        </div>
      </div>

      {agents.error && <ErrorNotice error={agents.error} onRetry={agents.reload} />}
      <Card className="overflow-hidden">
        {agents.loading && !agents.data ? (
          <ListSkeleton />
        ) : all.length === 0 ? (
          <EmptyState icon={<Bot className="size-8" aria-hidden />} title="No agents yet">
            {canManage ? (
              <Button className="mt-2" onClick={() => setCreating(true)}>
                <Plus className="size-4" aria-hidden /> New agent
              </Button>
            ) : (
              "Ask an owner or admin to create one."
            )}
          </EmptyState>
        ) : shown.length === 0 ? (
          <EmptyState title="No agents match your search" />
        ) : (
          <table className="data-table w-full text-sm">
            <thead className="border-b border-line text-left text-xs text-ink-3">
              <tr>
                <SortHeader label="Agent" column="name" sort={sort} onSort={toggle} />
                <SortHeader label="Published" column="published" sort={sort} onSort={toggle} />
                <SortHeader label="Last change" column="updated" sort={sort} onSort={toggle} />
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {shown.map((agent) => (
                <tr key={agent.id} className={linkRowClass}>
                  <td className="px-4 py-3">
                    <RowLink href={`/agents/${agent.id}`} className="font-medium text-ink">
                      {agent.name}
                    </RowLink>
                    {(agent.has_draft || agent.archived) && (
                      <span className="ml-2 inline-flex gap-1 align-middle">
                        {agent.has_draft && <Badge tone="warn">Unpublished changes</Badge>}
                        {agent.archived && <Badge>Archived</Badge>}
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-ink-2" data-label="Published">
                    {agent.published_version_number !== null ? (
                      <>
                        Version {agent.published_version_number}
                        <span className="text-ink-3"> · {formatDateTime(agent.published_at)}</span>
                      </>
                    ) : (
                      <span className="text-ink-3">Not published</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-ink-3" data-label="Last change">
                    {formatDateTime(agent.updated_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      {canManage && (
        <NewAgentDialog open={creating} agents={all.filter((a) => !a.archived)} onClose={() => setCreating(false)} />
      )}
    </div>
  );
}

function NewAgentDialog({ open, agents, onClose }: { open: boolean; agents: AgentSummary[]; onClose: () => void }) {
  const router = useRouter();
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  const formId = "new-agent-copy";

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setSaving(true);
    setError(undefined);
    try {
      const source = unwrap(
        await api.GET("/api/agents/{agent_id}", { params: { path: { agent_id: String(form.get("source")) } } }),
      );
      // The newest settings of the source: its draft if it has one, else its published version.
      const definition = source.draft?.definition ?? source.published?.definition;
      if (!definition) throw new Error("The selected agent has no settings to copy");
      const created = unwrap(await api.POST("/api/agents", { body: { name: String(form.get("name")), definition } }));
      router.push(`/agents/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the agent");
      setSaving(false);
    }
  }

  return (
    <Dialog
      open={open}
      title="New agent"
      description="It starts as an unpublished draft: test it from the console, then publish it."
      onClose={onClose}
      footer={
        <>
          <Link
            href="/agents/new"
            className="mr-auto inline-flex items-center rounded-control px-3 py-2 text-sm font-medium text-ink-2 hover:bg-hover"
          >
            Start from scratch
          </Link>
          {agents.length > 0 && (
            <Button type="submit" form={formId} disabled={saving}>
              {saving ? "Creating…" : "Create copy"}
            </Button>
          )}
        </>
      }
    >
      {agents.length > 0 ? (
        <form id={formId} onSubmit={onSubmit} className="space-y-3">
          <div>
            <label htmlFor="agent-name" className="mb-1 block text-sm font-medium text-ink-2">
              Name
            </label>
            <input id="agent-name" name="name" required maxLength={100} className={inputClass} />
          </div>
          <div>
            <label htmlFor="agent-source" className="mb-1 block text-sm font-medium text-ink-2">
              Copy settings from
            </label>
            <select id="agent-source" name="source" required className={inputClass}>
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name}
                </option>
              ))}
            </select>
          </div>
          {error && (
            <p role="alert" className="text-sm text-bad">
              {error}
            </p>
          )}
        </form>
      ) : (
        <p className="text-sm text-ink-3">There is no agent to copy yet: start from scratch.</p>
      )}
    </Dialog>
  );
}
