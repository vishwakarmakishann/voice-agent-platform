"use client";

import { Bot } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorNotice, inputClass, PageHeader, Spinner } from "@/components/ui";
import { type AgentSummary, api, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

export function AgentList() {
  const { canManage } = useAuth();
  const [showArchived, setShowArchived] = useState(false);
  const agents = useAsync(
    async () => unwrap(await api.GET("/api/agents", { params: { query: { include_archived: showArchived } } })),
    `agents:${showArchived}`,
  );

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        eyebrow="Agent"
        title="Agents"
        description="What your voice agents say and which models they use. Calls use each agent's published version."
      />
      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <Card className="overflow-x-auto">
          <CardHeader
            title="All agents"
            action={
              <label className="flex items-center gap-2 text-xs text-ink-3">
                <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
                Show archived
              </label>
            }
          />
          {agents.error && <ErrorNotice error={agents.error} onRetry={agents.reload} />}
          {agents.loading && !agents.data ? (
            <div className="px-5">
              <Spinner />
            </div>
          ) : agents.data?.length === 0 ? (
            <EmptyState icon={<Bot className="size-8" aria-hidden />} title="No agents yet">
              {canManage ? "Create the first one with the form." : "Ask an owner or admin to create one."}
            </EmptyState>
          ) : (
            <table className="data-table w-full text-sm">
              <thead className="border-b border-line bg-subtle text-left text-xs text-ink-3">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Agent</th>
                  <th className="px-4 py-2.5 font-medium">Published</th>
                  <th className="px-4 py-2.5 font-medium">Last change</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {agents.data?.map((agent) => (
                  <tr key={agent.id}>
                    <td className="px-4 py-3">
                      <Link href={`/agents/${agent.id}`} className="font-medium text-ink hover:text-accent">
                        {agent.name}
                      </Link>
                      <div className="mt-1 flex flex-wrap gap-1">
                        {agent.has_draft && <Badge tone="warn">Unpublished changes</Badge>}
                        {agent.archived && <Badge>Archived</Badge>}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-ink-2" data-label="Published">
                      {agent.published_version_number !== null
                        ? `Version ${agent.published_version_number} · ${formatDateTime(agent.published_at)}`
                        : "Not published"}
                    </td>
                    <td className="px-4 py-3 text-ink-2" data-label="Last change">
                      {formatDateTime(agent.updated_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        {canManage && <CreateAgent agents={(agents.data ?? []).filter((a) => !a.archived)} />}
      </div>
    </div>
  );
}

function CreateAgent({ agents }: { agents: AgentSummary[] }) {
  const router = useRouter();
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const sourceId = String(form.get("source"));
    setSaving(true);
    setError(undefined);
    try {
      const source = unwrap(await api.GET("/api/agents/{agent_id}", { params: { path: { agent_id: sourceId } } }));
      // The newest settings of the source: its draft if it has one, else its published version.
      const definition = source.draft?.definition ?? source.published?.definition;
      if (!definition) throw new Error("The selected agent has no settings to copy");
      const created = unwrap(
        await api.POST("/api/agents", { body: { name: String(form.get("name")), definition } }),
      );
      router.push(`/agents/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the agent");
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader title="New agent" />
      <div className="space-y-3 px-5 py-4">
        {agents.length > 0 && (
          <form onSubmit={onSubmit} className="space-y-3">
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
              <p className="mt-1 text-xs text-ink-3">The copy starts as an unpublished draft.</p>
            </div>
            {error && (
              <p role="alert" className="text-sm text-bad">
                {error}
              </p>
            )}
            <Button type="submit" disabled={saving} className="w-full">
              {saving ? "Creating…" : "Create copy"}
            </Button>
          </form>
        )}
        <Link
          href="/agents/new"
          className="flex w-full items-center justify-center rounded-control border border-line-strong px-3.5 py-2 text-sm font-medium hover:bg-hover"
        >
          Start from scratch
        </Link>
      </div>
    </Card>
  );
}
