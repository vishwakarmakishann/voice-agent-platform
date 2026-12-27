"use client";

import { ArrowLeft, Phone } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { useSetPageTitle } from "@/components/page-title";
import { Badge, Button, Card, CardHeader, cx, EmptyState, ErrorNotice, inputClass, MobileSaveBar, Spinner } from "@/components/ui";
import { type AgentDefinition, type AgentDetail, api, type Providers, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

import { writeConsoleTarget } from "./console-target";
import { missingChoices } from "./definition-checks";
import { DefinitionForm } from "./definition-form";

type Tab = "settings" | "history";

function asError(err: unknown, fallback: string): Error {
  return err instanceof Error ? err : new Error(fallback);
}

export function AgentEditor({ agentId }: { agentId: string }) {
  const path = { params: { path: { agent_id: agentId } } };
  const agent = useAsync(async () => unwrap(await api.GET("/api/agents/{agent_id}", path)), `agent:${agentId}`);
  const providers = useAsync(async () => unwrap(await api.GET("/api/providers")), "providers");

  if (agent.error && !agent.data) return <ErrorNotice error={agent.error} onRetry={agent.reload} />;
  if (providers.error) return <ErrorNotice error={providers.error} onRetry={providers.reload} />;
  if (!agent.data || !providers.data) return <Spinner />;
  // Keyed by what is shown: a reload after saving or publishing starts from the stored state.
  const shown = agent.data.draft ? `draft:${agent.data.draft.revision}` : `published:${agent.data.published_version_number}`;
  return <Editor key={shown} agent={agent.data} providers={providers.data} onChange={agent.reload} />;
}

function Editor({ agent, providers, onChange }: { agent: AgentDetail; providers: Providers; onChange: () => void }) {
  useSetPageTitle(agent.name);
  const router = useRouter();
  const { canManage, membership } = useAuth();
  const [tab, setTab] = useState<Tab>("settings");
  const stored = agent.draft?.definition ?? agent.published?.definition;
  const [working, setWorking] = useState<AgentDefinition | undefined>(stored);
  // Without a draft the published version is shown read-only until "Edit" is chosen.
  const [editing, setEditing] = useState(Boolean(agent.draft));
  const [error, setError] = useState<Error>();
  const [busy, setBusy] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const changed = JSON.stringify(working) !== JSON.stringify(stored);
  // Editing a published version: saving creates the draft, even before anything changed.
  const dirty = editing && (changed || !agent.draft);
  const missing = editing && working ? missingChoices(working) : [];

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  async function run(action: () => Promise<unknown>, fallback: string) {
    setBusy(true);
    setError(undefined);
    try {
      await action();
      onChange();
    } catch (err) {
      setError(asError(err, fallback));
    } finally {
      setBusy(false);
    }
  }

  const path = { params: { path: { agent_id: agent.id } } };
  const revision = agent.draft?.revision ?? null;

  const saveDraft = () =>
    run(async () => {
      if (!working) return;
      unwrap(await api.PUT("/api/agents/{agent_id}/draft", { ...path, body: { definition: working, revision } }));
    }, "Could not save the draft");

  const discardDraft = () =>
    run(async () => {
      if (revision === null) return;
      unwrap(
        await api.DELETE("/api/agents/{agent_id}/draft", {
          params: { path: { agent_id: agent.id }, query: { revision } },
        }),
      );
    }, "Could not discard the draft");

  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const notes = String(new FormData(event.currentTarget).get("notes") || "") || null;
    await run(async () => {
      if (revision === null) return;
      unwrap(await api.POST("/api/agents/{agent_id}/publish", { ...path, body: { revision, notes } }));
      setPublishing(false);
    }, "Could not publish");
  }

  function testInConsole() {
    if (!membership) return;
    writeConsoleTarget(membership.organization.id, { agentId: agent.id, draft: true });
    router.push("/console");
  }

  return (
    <div className="mx-auto max-w-4xl">
      <Link href="/agents" className="mb-3 inline-flex items-center gap-1 text-sm text-ink-3 hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden /> Agents
      </Link>
      <AgentHeader agent={agent} canManage={canManage} onChange={onChange} />

      {error && (
        <div className="mb-4">
          <ErrorNotice error={error} onDismiss={() => setError(undefined)} />
        </div>
      )}

      <div className="mb-4 flex gap-1 overflow-x-auto border-b border-line" role="tablist">
        {(["settings", "history"] as const).map((value) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={tab === value}
            onClick={() => setTab(value)}
            className={cx(
              "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
              tab === value ? "border-accent text-ink" : "border-transparent text-ink-3 hover:text-ink",
            )}
          >
            {value === "settings" ? "Settings" : "Version history"}
          </button>
        ))}
      </div>

      {tab === "history" ? (
        <VersionHistory agent={agent} providers={providers} canManage={canManage} onRestored={onChange} />
      ) : (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3 lg:px-5 lg:py-3.5">
            <p className="text-sm text-ink-2">
              {agent.draft
                ? `Draft · saved ${formatDateTime(agent.draft.updated_at)}`
                : agent.published
                  ? `Version ${agent.published.version_number} (published)`
                  : "No settings yet"}
              {dirty && <span className="ml-2 text-warn">· unsaved changes</span>}
              {missing.length > 0 && <span className="mt-1 block text-warn">To save: {missing.join(", ").toLowerCase()}.</span>}
            </p>
            {canManage && (
              <div className="flex flex-wrap gap-2">
                {!editing && (
                  <Button variant="secondary" onClick={() => setEditing(true)}>
                    Edit
                  </Button>
                )}
                {editing && (
                  <Button onClick={() => void saveDraft()} disabled={busy || !dirty || missing.length > 0}>
                    {busy ? "Saving…" : "Save draft"}
                  </Button>
                )}
                {agent.draft && !dirty && (
                  <>
                    <Button variant="secondary" onClick={testInConsole}>
                      <Phone className="size-4" aria-hidden /> Test in console
                    </Button>
                    <Button variant="accent" onClick={() => setPublishing(true)} disabled={busy}>
                      Publish…
                    </Button>
                    <Button variant="ghost" onClick={() => void discardDraft()} disabled={busy}>
                      Discard draft
                    </Button>
                  </>
                )}
              </div>
            )}
          </div>
          {publishing && agent.draft && (
            <form onSubmit={(e) => void publish(e)} className="space-y-3 border-b border-line bg-subtle px-5 py-4">
              <p className="text-sm text-ink-2">
                Publishing makes this draft version {(agent.published_version_number ?? 0) + 1}. New calls use it
                immediately; calls in progress finish with the version they started with.
              </p>
              <label htmlFor="publish-notes" className="block text-sm font-medium text-ink-2">
                What changed (optional)
              </label>
              <input id="publish-notes" name="notes" maxLength={1000} className={inputClass} />
              <div className="flex gap-2">
                <Button type="submit" variant="accent" disabled={busy}>
                  {busy ? "Publishing…" : `Publish version ${(agent.published_version_number ?? 0) + 1}`}
                </Button>
                <Button variant="ghost" onClick={() => setPublishing(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          )}
          {working ? (
            <DefinitionForm
              value={working}
              providers={providers}
              readOnly={!canManage || !editing}
              outdatedTools={agent.outdated_tools}
              outdatedBuiltins={agent.outdated_builtins}
              onChange={setWorking}
            />
          ) : (
            <EmptyState title="This agent has no settings" />
          )}
        </Card>
      )}
      {tab === "settings" && canManage && editing && dirty && (
        <MobileSaveBar message={missing.length > 0 ? `To save: ${missing.join(", ").toLowerCase()}` : "Unsaved changes"}>
          <Button onClick={() => void saveDraft()} disabled={busy || missing.length > 0}>
            {busy ? "Saving…" : "Save draft"}
          </Button>
        </MobileSaveBar>
      )}
    </div>
  );
}

function AgentHeader({ agent, canManage, onChange }: { agent: AgentDetail; canManage: boolean; onChange: () => void }) {
  const [renaming, setRenaming] = useState(false);
  const [error, setError] = useState<string>();
  const path = { params: { path: { agent_id: agent.id } } };

  async function update(body: { name?: string; archived?: boolean }) {
    setError(undefined);
    try {
      unwrap(await api.PATCH("/api/agents/{agent_id}", { ...path, body }));
      setRenaming(false);
      onChange();
    } catch (err) {
      setError(asError(err, "Could not update the agent").message);
    }
  }

  return (
    <header className="mb-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {renaming ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void update({ name: String(new FormData(e.currentTarget).get("name")) });
            }}
            className="flex gap-2"
          >
            <label htmlFor="rename" className="sr-only">
              Agent name
            </label>
            <input id="rename" name="name" required maxLength={100} defaultValue={agent.name} className={inputClass} />
            <Button type="submit">Save</Button>
            <Button variant="ghost" onClick={() => setRenaming(false)}>
              Cancel
            </Button>
          </form>
        ) : (
          <h1 className="text-[26px] leading-tight font-semibold tracking-tight text-ink">{agent.name}</h1>
        )}
        {canManage && !renaming && (
          <div className="flex gap-2">
            <Button variant="ghost" onClick={() => setRenaming(true)}>
              Rename
            </Button>
            <Button variant="ghost" onClick={() => void update({ archived: !agent.archived })}>
              {agent.archived ? "Unarchive" : "Archive"}
            </Button>
          </div>
        )}
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        <Badge tone={agent.published_version_number !== null ? "good" : "neutral"}>
          {agent.published_version_number !== null ? `Published: version ${agent.published_version_number}` : "Not published"}
        </Badge>
        {agent.has_draft && <Badge tone="warn">Unpublished draft</Badge>}
        {agent.archived && <Badge>Archived: takes no calls</Badge>}
      </div>
      {error && (
        <p role="alert" className="mt-2 text-sm text-bad">
          {error}
        </p>
      )}
    </header>
  );
}

function VersionHistory({
  agent,
  providers,
  canManage,
  onRestored,
}: {
  agent: AgentDetail;
  providers: Providers;
  canManage: boolean;
  onRestored: () => void;
}) {
  const path = { params: { path: { agent_id: agent.id } } };
  const versions = useAsync(
    async () => unwrap(await api.GET("/api/agents/{agent_id}/versions", path)),
    `versions:${agent.id}:${agent.published_version_number}`,
  );
  const [viewing, setViewing] = useState<number>();
  const version = useAsync(
    async () =>
      viewing === undefined
        ? undefined
        : unwrap(
            await api.GET("/api/agents/{agent_id}/versions/{number}", {
              params: { path: { agent_id: agent.id, number: viewing } },
            }),
          ),
    `version:${agent.id}:${viewing}`,
  );
  const [error, setError] = useState<Error>();

  async function restore(number: number) {
    setError(undefined);
    try {
      unwrap(
        await api.POST("/api/agents/{agent_id}/versions/{number}/restore", {
          params: { path: { agent_id: agent.id, number } },
          body: { revision: agent.draft?.revision ?? null },
        }),
      );
      onRestored();
    } catch (err) {
      setError(asError(err, "Could not restore the version"));
    }
  }

  return (
    <div className="space-y-4">
      {error && <ErrorNotice error={error} onDismiss={() => setError(undefined)} />}
      <Card>
        <CardHeader title="Published versions" />
        {versions.error && <ErrorNotice error={versions.error} onRetry={versions.reload} />}
        {versions.loading && !versions.data ? (
          <div className="px-5">
            <Spinner />
          </div>
        ) : versions.data?.length === 0 ? (
          <EmptyState title="Nothing published yet" />
        ) : (
          <ul className="divide-y divide-line">
            {versions.data?.map((v) => (
              <li key={v.version_number} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-sm">
                <div>
                  <p className="font-medium text-ink">
                    Version {v.version_number}
                    {v.version_number === agent.published_version_number && (
                      <span className="ml-2">
                        <Badge tone="good">In use</Badge>
                      </span>
                    )}
                  </p>
                  <p className="text-xs text-ink-3">
                    {formatDateTime(v.published_at)}
                    {v.published_by && ` · ${v.published_by}`}
                  </p>
                  {v.notes && <p className="mt-1 text-ink-2">{v.notes}</p>}
                </div>
                <div className="flex gap-1">
                  <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setViewing(v.version_number)}>
                    View
                  </Button>
                  {canManage && (
                    <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => void restore(v.version_number)}>
                      Restore as draft
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {viewing !== undefined && (
        <Card>
          <CardHeader
            title={`Version ${viewing}`}
            action={
              <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setViewing(undefined)}>
                Close
              </Button>
            }
          />
          {version.error && <ErrorNotice error={version.error} onRetry={version.reload} />}
          {version.data ? (
            <DefinitionForm value={version.data.definition} providers={providers} readOnly />
          ) : (
            <div className="px-5">
              <Spinner />
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
