"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button, Card, cx, ErrorNotice, MobileSaveBar, PageHeader } from "@/components/ui";
import { api, unwrap } from "@/lib/api/client";

import { blankSpec, secretToSend, type ToolDraft, type ToolKind } from "./tool-draft";
import { ToolForm } from "./tool-form";

const KINDS: { kind: ToolKind; title: string; summary: string }[] = [
  { kind: "http", title: "HTTP request", summary: "Call an API: your CRM, booking system or any web service." },
  { kind: "database", title: "Database query", summary: "Read from a PostgreSQL database with a query you write." },
];

export function NewTool() {
  const { canManage } = useAuth();
  const router = useRouter();
  const [draft, setDraft] = useState<ToolDraft>(() => ({ name: "", spec: blankSpec("http"), secret: {} }));
  const [error, setError] = useState<Error>();
  const [saving, setSaving] = useState(false);

  if (!canManage) return <ErrorNotice error={new Error("Only owners and admins can create tools.")} />;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(undefined);
    try {
      const created = unwrap(
        await api.POST("/api/tools", { body: { name: draft.name, spec: draft.spec, secret: secretToSend(draft) } }),
      );
      router.push(`/tools/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err : new Error("Could not create the tool"));
      setSaving(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="mx-auto max-w-4xl">
      <PageHeader
        eyebrow="Tools"
        title="New tool"
        description="After creating it you can test it, then turn it on for an agent."
        actions={
          <Button type="submit" disabled={saving}>
            {saving ? "Creating…" : "Create tool"}
          </Button>
        }
      />
      {error && (
        <div className="mb-4">
          <ErrorNotice error={error} onDismiss={() => setError(undefined)} />
        </div>
      )}
      <fieldset className="mb-4 grid gap-3 sm:grid-cols-2">
        <legend className="sr-only">Kind of tool</legend>
        {KINDS.map((option) => (
          <label
            key={option.kind}
            className={cx(
              "flex cursor-pointer items-start gap-3 rounded-card border bg-surface p-4",
              draft.spec.kind === option.kind ? "border-accent ring-2 ring-accent/20" : "border-line",
            )}
          >
            <input
              type="radio"
              name="kind"
              checked={draft.spec.kind === option.kind}
              // Keeps the name and what the agent sees; the rest belongs to the other kind.
              onChange={() =>
                setDraft({
                  name: draft.name,
                  spec: {
                    ...blankSpec(option.kind),
                    description: draft.spec.description,
                    parameters: draft.spec.parameters,
                  },
                  secret: {},
                })
              }
              className="mt-1 size-4"
            />
            <span>
              <span className="block font-medium text-ink">{option.title}</span>
              <span className="block text-xs text-ink-3">{option.summary}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <Card>
        <ToolForm value={draft} readOnly={false} hasStoredSecret={false} onChange={setDraft} />
      </Card>
      <MobileSaveBar>
        <Button type="submit" disabled={saving} className="flex-1">
          {saving ? "Creating…" : "Create tool"}
        </Button>
      </MobileSaveBar>
    </form>
  );
}
