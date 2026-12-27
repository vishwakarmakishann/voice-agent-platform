"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { ActionMenu } from "@/components/action-menu";
import { useAuth } from "@/components/auth-provider";
import { useConfirm } from "@/components/confirm";
import { useSetPageTitle } from "@/components/page-title";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, ErrorNotice, inputClass, MobileSaveBar, Spinner } from "@/components/ui";
import { api, type Tool, type ToolParameter, type ToolTestResult, unwrap } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

import { readableOutput } from "./output";
import { changesData, secretFields, secretToSend, type ToolDraft } from "./tool-draft";
import { ToolForm } from "./tool-form";

function asError(err: unknown, fallback: string): Error {
  return err instanceof Error ? err : new Error(fallback);
}

export function ToolEditor({ toolId }: { toolId: string }) {
  const tool = useAsync(
    async () => unwrap(await api.GET("/api/tools/{tool_id}", { params: { path: { tool_id: toolId } } })),
    `tool:${toolId}`,
  );
  if (tool.error && !tool.data) return <ErrorNotice error={tool.error} onRetry={tool.reload} />;
  if (!tool.data) return <Spinner />;
  // Keyed by the stored state: a reload after saving starts the form from it.
  return <Editor key={tool.data.updated_at} tool={tool.data} onChange={tool.reload} />;
}

function Editor({ tool, onChange }: { tool: Tool; onChange: () => void }) {
  useSetPageTitle(tool.name);
  const { canManage } = useAuth();
  const confirm = useConfirm();
  const toast = useToast();
  const stored: ToolDraft = { name: tool.name, spec: tool.spec, secret: {} };
  const [draft, setDraft] = useState<ToolDraft>(stored);
  const [error, setError] = useState<Error>();
  const [busy, setBusy] = useState(false);
  const typedSecret = Object.values(draft.secret).some(Boolean);
  const dirty = typedSecret || JSON.stringify({ ...draft, secret: {} }) !== JSON.stringify(stored);
  // Stored credentials no longer apply once the tool needs different ones.
  const credentialsChanged = secretFields(draft.spec).join() !== secretFields(tool.spec).join();
  const editable = canManage && !tool.archived;
  const formRef = useRef<HTMLFormElement>(null);
  const formId = `tool-${tool.id}`;

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  // Ctrl+S / ⌘S saves, as in any editor.
  useEffect(() => {
    if (!editable) return;
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        formRef.current?.requestSubmit();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [editable]);

  async function run(action: () => Promise<unknown>, done: string, fallback: string) {
    setBusy(true);
    setError(undefined);
    try {
      await action();
      toast({ message: done });
      onChange();
    } catch (err) {
      setError(asError(err, fallback));
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    if (!dirty || busy) return;
    void run(
      async () =>
        unwrap(
          await api.PATCH("/api/tools/{tool_id}", {
            params: { path: { tool_id: tool.id } },
            body: { name: draft.name, spec: draft.spec, secret: secretToSend(draft) },
          }),
        ),
      "Tool saved",
      "Could not save the tool",
    );
  }

  async function setArchived(archived: boolean) {
    if (
      archived &&
      !(await confirm({
        title: `Archive ${tool.name}?`,
        description:
          "It can no longer be added to agents. Agents already published with it keep it until they are published again.",
        confirmLabel: "Archive tool",
        destructive: true,
      }))
    ) {
      return;
    }
    await run(
      async () =>
        unwrap(
          await api.PATCH("/api/tools/{tool_id}", { params: { path: { tool_id: tool.id } }, body: { archived } }),
        ),
      archived ? "Tool archived" : "Tool restored",
      archived ? "Could not archive the tool" : "Could not restore the tool",
    );
  }

  return (
    <div className="mx-auto max-w-6xl">
      <div>
        <Link href="/tools" className="mb-3 inline-flex items-center gap-1 text-sm text-ink-3 hover:text-ink lg:hidden">
          <ArrowLeft className="size-4" aria-hidden /> Tools
        </Link>
        <header className="mb-5 flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-mono text-[22px] leading-tight font-semibold tracking-tight break-all text-ink">
                {tool.name}
              </h1>
              <Badge>{tool.spec.kind === "database" ? "Database query" : "HTTP request"}</Badge>
              {changesData(tool.spec) && <Badge tone="warn">Changes data</Badge>}
              {tool.archived && <Badge>Archived</Badge>}
            </div>
            <p className="mt-1 text-sm text-ink-3">
              Revision {tool.revision} · changed {formatDateTime(tool.updated_at)}
              {dirty && <span className="text-warn"> · unsaved changes</span>}
            </p>
          </div>
          {canManage && (
            <div className="flex items-center gap-2">
              {tool.archived ? (
                <Button variant="secondary" disabled={busy} onClick={() => void setArchived(false)}>
                  Restore
                </Button>
              ) : (
                <>
                  {/* Phones save from the bar at the bottom of the form. */}
                  <Button
                    type="submit"
                    form={formId}
                    disabled={busy || !dirty}
                    title="Save (Ctrl+S)"
                    className="max-lg:hidden"
                  >
                    {busy ? "Saving…" : "Save"}
                  </Button>
                  <ActionMenu
                    label="More actions"
                    items={[{ label: "Archive tool…", destructive: true, onSelect: () => void setArchived(true) }]}
                  />
                </>
              )}
            </div>
          )}
        </header>
        {error && (
          <div className="mb-4">
            <ErrorNotice error={error} onDismiss={() => setError(undefined)} />
          </div>
        )}
      </div>

      {/* Wide screens: the form on the left, the test beside it, so a change can be tried at once. */}
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_23rem] lg:items-start">
        <form id={formId} ref={formRef} onSubmit={save} className="min-w-0 space-y-3">
          <Card>
            <ToolForm
              value={draft}
              readOnly={!editable}
              hasStoredSecret={tool.has_secret && !credentialsChanged}
              onChange={setDraft}
            />
          </Card>
          {editable && (
            <p className="px-1 text-xs text-ink-3">
              Published agents keep the version of this tool they were published with until they are published again.
              New credentials apply to every agent at once.
            </p>
          )}
          {editable && dirty && (
            <MobileSaveBar message="Unsaved changes">
              <Button type="submit" disabled={busy}>
                {busy ? "Saving…" : "Save"}
              </Button>
            </MobileSaveBar>
          )}
        </form>
        {/* Outside the form: pressing Enter in a test field must not save the tool. */}
        {editable && (
          <div className="lg:sticky lg:top-0">
            <TestPanel tool={tool} unsaved={dirty} />
          </div>
        )}
      </div>
    </div>
  );
}

type ArgumentValue = string | boolean;

function toArgument(parameter: ToolParameter, value: ArgumentValue): unknown {
  if (parameter.type === "boolean") return value === true;
  if (parameter.type === "number" || parameter.type === "integer") return Number(value);
  return value;
}

/** Runs the saved tool once, with real requests, as an agent would. */
function TestPanel({ tool, unsaved }: { tool: Tool; unsaved: boolean }) {
  const parameters = tool.spec.parameters ?? [];
  const [values, setValues] = useState<Record<string, ArgumentValue>>({});
  const [result, setResult] = useState<ToolTestResult>();
  const [error, setError] = useState<Error>();
  const [running, setRunning] = useState(false);
  const missingSecret = secretFields(tool.spec).length > 0 && !tool.has_secret;
  const writes = changesData(tool.spec);
  const [acknowledged, setAcknowledged] = useState(false);

  async function test() {
    setRunning(true);
    setError(undefined);
    setResult(undefined);
    // Empty optional fields are left out, as the model would leave them out.
    const args = Object.fromEntries(
      parameters
        .filter((p) => values[p.name] !== undefined && values[p.name] !== "")
        .map((p) => [p.name, toArgument(p, values[p.name])]),
    );
    try {
      setResult(
        unwrap(
          await api.POST("/api/tools/{tool_id}/test", {
            params: { path: { tool_id: tool.id } },
            body: { arguments: args },
          }),
        ),
      );
    } catch (err) {
      setError(asError(err, "Could not run the test"));
    } finally {
      setRunning(false);
    }
  }

  return (
    <Card>
      <CardHeader title="Try it" />
      <div className="space-y-3 px-5 py-4">
        <p className="text-xs text-ink-3">
          Runs the saved tool for real, as an agent would ({tool.spec.kind === "database" ? "a database query" : "a real request"}).
        </p>
        {unsaved && (
          <p className="rounded-control border border-warn-line bg-warn-subtle px-3 py-2 text-xs text-warn">
            You have unsaved changes: the test uses the saved version. Save first to try them.
          </p>
        )}
        {parameters.map((parameter) => (
          <div key={parameter.name}>
            {parameter.type === "boolean" ? (
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={values[parameter.name] === true}
                  onChange={(e) => setValues({ ...values, [parameter.name]: e.target.checked })}
                  className="size-4"
                />
                <span className="font-mono">{parameter.name}</span>
              </label>
            ) : (
              <>
                <label htmlFor={`test-${parameter.name}`} className="mb-1 block font-mono text-sm text-ink-2">
                  {parameter.name}
                  {!parameter.required && <span className="font-sans text-xs text-ink-3"> (optional)</span>}
                </label>
                {parameter.enum ? (
                  <select
                    id={`test-${parameter.name}`}
                    value={String(values[parameter.name] ?? "")}
                    onChange={(e) => setValues({ ...values, [parameter.name]: e.target.value })}
                    className={inputClass}
                  >
                    <option value="">—</option>
                    {parameter.enum.map((option) => (
                      <option key={option}>{option}</option>
                    ))}
                  </select>
                ) : (
                  <input
                    id={`test-${parameter.name}`}
                    type={parameter.type === "string" ? "text" : "number"}
                    step={parameter.type === "integer" ? 1 : "any"}
                    value={String(values[parameter.name] ?? "")}
                    placeholder={parameter.description}
                    onChange={(e) => setValues({ ...values, [parameter.name]: e.target.value })}
                    className={inputClass}
                  />
                )}
              </>
            )}
          </div>
        ))}
        {missingSecret && <p className="text-sm text-warn">Add the credentials and save before testing.</p>}
        {writes && (
          <label className="flex items-start gap-2 text-sm text-warn">
            <input
              type="checkbox"
              checked={acknowledged}
              onChange={(e) => setAcknowledged(e.target.checked)}
              className="mt-0.5 size-4"
            />
            This tool changes data: running the test changes the real database.
          </label>
        )}
        <Button
          variant="secondary"
          disabled={running || missingSecret || (writes && !acknowledged)}
          onClick={() => void test()}
          className="w-full"
        >
          {running ? "Running…" : "Run test"}
        </Button>
        {error && <ErrorNotice error={error} onDismiss={() => setError(undefined)} />}
        {result && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge tone={result.ok ? "good" : "bad"}>{result.ok ? "Succeeded" : "Failed"}</Badge>
              {result.http_status !== null && <span className="text-ink-2">HTTP {result.http_status}</span>}
              <span className="text-ink-3">{Math.round(result.duration_ms)} ms</span>
            </div>
            <p className="text-xs text-ink-3">What the agent would receive:</p>
            <pre className="max-h-80 overflow-auto rounded-control border border-line bg-subtle p-3 text-xs whitespace-pre-wrap text-ink">
              {readableOutput(result.output)}
            </pre>
          </div>
        )}
      </div>
    </Card>
  );
}
