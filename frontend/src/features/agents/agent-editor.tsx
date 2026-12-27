"use client";

import { ArrowLeft, History, Phone } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useEffectEvent, useState } from "react";

import { ActionMenu, type MenuItem } from "@/components/action-menu";
import { useAuth } from "@/components/auth-provider";
import { useConfirm } from "@/components/confirm";
import { Dialog } from "@/components/dialog";
import { Drawer } from "@/components/drawer";
import { useSetPageTitle } from "@/components/page-title";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, cx, EmptyState, ErrorNotice, inputClass, SaveBar, Spinner } from "@/components/ui";
import { type AgentDefinition, type AgentDetail, api, type Providers, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

import { writeConsoleTarget } from "./console-target";
import { missingChoices } from "./definition-checks";
import { DEFINITION_SECTIONS, DefinitionForm } from "./definition-form";

function message(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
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

/**
 * Scrolls the page area (not the whole window) to a section. A plain #anchor jump would also
 * scroll the app frame, which hides its top bar, because it aligns the section with the window.
 */
function scrollToSection(id: string) {
  const section = document.getElementById(id);
  const area = section?.closest("main");
  if (!section || !area) return;
  const offset = section.getBoundingClientRect().top - area.getBoundingClientRect().top;
  area.scrollTo({ top: area.scrollTop + offset - 16, behavior: "smooth" });
  history.replaceState(null, "", `#${id}`);
}

/** Wide screens: the form's sections as a menu; the one in view is highlighted. */
function SectionMenu() {
  const [current, setCurrent] = useState<string>(DEFINITION_SECTIONS[0].id);
  useEffect(() => {
    const sections = DEFINITION_SECTIONS.map((s) => document.getElementById(s.id)).filter(
      (el): el is HTMLElement => el !== null,
    );
    // Sections currently in the upper part of the screen; the first of them (in form order) is
    // the current one.
    const inView = new Set<string>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) inView.add(entry.target.id);
          else inView.delete(entry.target.id);
        }
        const first = DEFINITION_SECTIONS.find((section) => inView.has(section.id));
        if (first) setCurrent(first.id);
      },
      // Below the top bar and the scroll offset, down to 40% of the screen.
      { rootMargin: "-96px 0px -60% 0px" },
    );
    sections.forEach((section) => observer.observe(section));
    return () => observer.disconnect();
  }, []);
  return (
    <nav aria-label="Agent settings" className="hidden lg:sticky lg:top-0 lg:block">
      <ul className="space-y-px">
        {DEFINITION_SECTIONS.map((section) => (
          <li key={section.id}>
            <a
              href={`#${section.id}`}
              onClick={(event) => {
                event.preventDefault();
                scrollToSection(section.id);
              }}
              aria-current={current === section.id ? "true" : undefined}
              className={cx(
                "block rounded-control px-2.5 py-1.5 text-sm",
                current === section.id ? "bg-surface font-medium text-ink shadow-card ring-1 ring-line" : "text-ink-3 hover:text-ink",
              )}
            >
              {section.title}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function Editor({ agent, providers, onChange }: { agent: AgentDetail; providers: Providers; onChange: () => void }) {
  useSetPageTitle(agent.name);
  const router = useRouter();
  const confirm = useConfirm();
  const toast = useToast();
  const { canManage, membership } = useAuth();
  const stored = agent.draft?.definition ?? agent.published?.definition;
  const [working, setWorking] = useState<AgentDefinition | undefined>(stored);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error>();
  const [publishing, setPublishing] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [history, setHistory] = useState(false);
  const dirty = JSON.stringify(working) !== JSON.stringify(stored);
  const missing = working ? missingChoices(working) : [];
  const path = { params: { path: { agent_id: agent.id } } };
  const revision = agent.draft?.revision ?? null;
  const nextVersion = (agent.published_version_number ?? 0) + 1;

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  async function run(action: () => Promise<unknown>, done: string, fallback: string): Promise<boolean> {
    setBusy(true);
    setError(undefined);
    try {
      await action();
      toast({ message: done });
      onChange();
      return true;
    } catch (err) {
      setError(new Error(message(err, fallback)));
      return false;
    } finally {
      setBusy(false);
    }
  }

  // Saving creates the draft when there is none; published versions never change.
  const saveDraft = () => {
    if (!working || !dirty || missing.length > 0 || busy) return;
    void run(
      async () => unwrap(await api.PUT("/api/agents/{agent_id}/draft", { ...path, body: { definition: working, revision } })),
      agent.draft ? "Draft saved" : "Draft created",
      "Could not save the draft",
    );
  };

  // Ctrl+S / ⌘S saves the draft, as in any editor (always with the latest form state).
  const onSaveShortcut = useEffectEvent(saveDraft);
  useEffect(() => {
    if (!canManage) return;
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        onSaveShortcut();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [canManage]);

  async function discardDraft() {
    if (revision === null) return;
    const ok = await confirm({
      title: "Discard the draft?",
      description: agent.published
        ? `The settings go back to version ${agent.published.version_number}, the one calls use.`
        : "The agent has no published version, so it is left without settings to call.",
      confirmLabel: "Discard draft",
      destructive: true,
    });
    if (!ok) return;
    await run(
      async () =>
        unwrap(
          await api.DELETE("/api/agents/{agent_id}/draft", { params: { path: { agent_id: agent.id }, query: { revision } } }),
        ),
      "Draft discarded",
      "Could not discard the draft",
    );
  }

  async function setArchived(archived: boolean) {
    if (
      archived &&
      !(await confirm({
        title: `Archive ${agent.name}?`,
        description: "It takes no calls until it is restored. Its versions and call history are kept.",
        confirmLabel: "Archive agent",
        destructive: true,
      }))
    ) {
      return;
    }
    await run(
      async () => unwrap(await api.PATCH("/api/agents/{agent_id}", { ...path, body: { archived } })),
      archived ? "Agent archived" : "Agent restored",
      archived ? "Could not archive the agent" : "Could not restore the agent",
    );
  }

  function testInConsole() {
    if (!membership) return;
    writeConsoleTarget(membership.organization.id, { agentId: agent.id, draft: true });
    router.push("/console");
  }

  const menu: MenuItem[] = [
    { label: "Rename…", onSelect: () => setRenaming(true) },
    ...(agent.draft ? [{ label: "Discard draft…", destructive: true, onSelect: () => void discardDraft() }] : []),
    agent.archived
      ? { label: "Restore agent", onSelect: () => void setArchived(false) }
      : { label: "Archive agent…", destructive: true, onSelect: () => void setArchived(true) },
  ];
  const ready = Boolean(agent.draft) && !dirty;

  return (
    <div className="mx-auto max-w-6xl">
      <Link href="/agents" className="mb-3 inline-flex items-center gap-1 text-sm text-ink-3 hover:text-ink lg:hidden">
        <ArrowLeft className="size-4" aria-hidden /> Agents
      </Link>
      <header className="mb-5 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-[22px] leading-tight font-semibold tracking-tight text-ink">{agent.name}</h1>
            {agent.published_version_number !== null ? (
              <Badge tone="good">Version {agent.published_version_number} live</Badge>
            ) : (
              <Badge>Not published</Badge>
            )}
            {agent.archived && <Badge>Archived: takes no calls</Badge>}
          </div>
          <p className="mt-1 text-sm text-ink-3">
            {agent.draft
              ? `Editing the draft · saved ${formatDateTime(agent.draft.updated_at)}`
              : agent.published
                ? `Showing version ${agent.published.version_number}: changes are saved as a new draft`
                : "No settings yet"}
            {dirty && <span className="text-warn"> · unsaved changes</span>}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="ghost" onClick={() => setHistory(true)}>
            <History className="size-4" aria-hidden /> History
          </Button>
          {canManage && (
            <>
              {agent.draft && (
                <Button
                  variant="secondary"
                  onClick={testInConsole}
                  disabled={!ready}
                  title={dirty ? "Save the draft first" : "Call the draft from the console"}
                >
                  <Phone className="size-4" aria-hidden /> Test
                </Button>
              )}
              {agent.draft && (
                <Button
                  variant="accent"
                  onClick={() => setPublishing(true)}
                  disabled={!ready || busy}
                  title={dirty ? "Save the draft first" : `Publish as version ${nextVersion}`}
                >
                  Publish…
                </Button>
              )}
              <ActionMenu label="More actions" items={menu} />
            </>
          )}
        </div>
      </header>

      {error && (
        <div className="mb-4">
          <ErrorNotice error={error} onDismiss={() => setError(undefined)} />
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[11rem_minmax(0,1fr)] lg:items-start">
        <SectionMenu />
        <div className="min-w-0">
          <Card>
            {working ? (
              <DefinitionForm
                value={working}
                providers={providers}
                readOnly={!canManage}
                outdatedTools={agent.outdated_tools}
                outdatedBuiltins={agent.outdated_builtins}
                onChange={setWorking}
              />
            ) : (
              <EmptyState title="This agent has no settings" />
            )}
          </Card>
          {canManage && dirty && (
            <SaveBar
              message={
                missing.length > 0 ? (
                  <span className="text-warn">To save: {missing.join(", ").toLowerCase()}</span>
                ) : (
                  "Unsaved changes"
                )
              }
            >
              <Button variant="ghost" onClick={() => setWorking(stored)} disabled={busy}>
                Discard changes
              </Button>
              <Button onClick={saveDraft} disabled={busy || missing.length > 0} title="Save (Ctrl+S)">
                {busy ? "Saving…" : agent.draft ? "Save draft" : "Save as draft"}
              </Button>
            </SaveBar>
          )}
        </div>
      </div>

      {canManage && agent.draft && (
        <PublishDialog
          open={publishing}
          version={nextVersion}
          busy={busy}
          onClose={() => setPublishing(false)}
          onPublish={async (notes) => {
            if (revision === null) return;
            const ok = await run(
              async () => unwrap(await api.POST("/api/agents/{agent_id}/publish", { ...path, body: { revision, notes } })),
              `Version ${nextVersion} published`,
              "Could not publish",
            );
            if (ok) setPublishing(false);
          }}
        />
      )}
      {canManage && (
        <RenameDialog
          open={renaming}
          name={agent.name}
          onClose={() => setRenaming(false)}
          onRename={async (name) => {
            const ok = await run(
              async () => unwrap(await api.PATCH("/api/agents/{agent_id}", { ...path, body: { name } })),
              "Agent renamed",
              "Could not rename the agent",
            );
            if (ok) setRenaming(false);
          }}
        />
      )}
      <Drawer open={history} title="Version history" onClose={() => setHistory(false)}>
        {history && (
          <VersionHistory
            agent={agent}
            providers={providers}
            canManage={canManage}
            onRestored={() => {
              setHistory(false);
              toast({ message: "Version restored as the draft" });
              onChange();
            }}
          />
        )}
      </Drawer>
    </div>
  );
}

function PublishDialog({
  open,
  version,
  busy,
  onClose,
  onPublish,
}: {
  open: boolean;
  version: number;
  busy: boolean;
  onClose: () => void;
  onPublish: (notes: string | null) => Promise<void>;
}) {
  const formId = "publish-agent";
  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void onPublish(String(new FormData(event.currentTarget).get("notes") || "") || null);
  }
  return (
    <Dialog
      open={open}
      title={`Publish version ${version}`}
      description="New calls use it immediately; calls in progress finish with the version they started with."
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form={formId} variant="accent" disabled={busy}>
            {busy ? "Publishing…" : `Publish version ${version}`}
          </Button>
        </>
      }
    >
      <form id={formId} onSubmit={onSubmit}>
        <label htmlFor="publish-notes" className="mb-1 block text-sm font-medium text-ink-2">
          What changed (optional)
        </label>
        <input id="publish-notes" name="notes" maxLength={1000} className={inputClass} />
      </form>
    </Dialog>
  );
}

function RenameDialog({
  open,
  name,
  onClose,
  onRename,
}: {
  open: boolean;
  name: string;
  onClose: () => void;
  onRename: (name: string) => Promise<void>;
}) {
  const formId = "rename-agent";
  return (
    <Dialog
      open={open}
      title="Rename agent"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form={formId}>
            Save name
          </Button>
        </>
      }
    >
      <form
        id={formId}
        onSubmit={(e) => {
          e.preventDefault();
          void onRename(String(new FormData(e.currentTarget).get("name")).trim());
        }}
      >
        <label htmlFor="agent-rename" className="mb-1 block text-sm font-medium text-ink-2">
          Name
        </label>
        <input id="agent-rename" name="name" required maxLength={100} defaultValue={name} className={inputClass} />
      </form>
    </Dialog>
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
  const confirm = useConfirm();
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
    if (
      agent.draft &&
      !(await confirm({
        title: `Restore version ${number}?`,
        description: "It replaces the current draft. Published versions do not change.",
        confirmLabel: "Replace draft",
      }))
    ) {
      return;
    }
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
      setError(new Error(message(err, "Could not restore the version")));
    }
  }

  if (viewing !== undefined) {
    return (
      <div>
        <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-3">
          <Button variant="ghost" className="-ml-2" onClick={() => setViewing(undefined)}>
            <ArrowLeft className="size-4" aria-hidden /> All versions
          </Button>
          {canManage && (
            <Button variant="secondary" onClick={() => void restore(viewing)}>
              Restore as draft
            </Button>
          )}
        </div>
        {version.error && <ErrorNotice error={version.error} onRetry={version.reload} />}
        {version.data ? (
          <DefinitionForm value={version.data.definition} providers={providers} readOnly />
        ) : (
          <div className="px-5">
            <Spinner />
          </div>
        )}
      </div>
    );
  }

  return (
    <div>
      {error && (
        <div className="p-4">
          <ErrorNotice error={error} onDismiss={() => setError(undefined)} />
        </div>
      )}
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
            <li key={v.version_number} className="flex items-start justify-between gap-3 px-5 py-3.5 text-sm">
              <div className="min-w-0">
                <p className="flex items-center gap-2 font-medium text-ink">
                  Version {v.version_number}
                  {v.version_number === agent.published_version_number && <Badge tone="good">Live</Badge>}
                </p>
                <p className="text-xs text-ink-3">
                  {formatDateTime(v.published_at)}
                  {v.published_by && ` · ${v.published_by}`}
                </p>
                {v.notes && <p className="mt-1 text-ink-2">{v.notes}</p>}
              </div>
              <div className="flex shrink-0 gap-1">
                <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setViewing(v.version_number)}>
                  View
                </Button>
                {canManage && (
                  <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => void restore(v.version_number)}>
                    Restore
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
