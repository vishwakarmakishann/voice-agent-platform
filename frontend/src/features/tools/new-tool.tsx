"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button, Card, ErrorNotice, PageHeader } from "@/components/ui";
import { api, unwrap } from "@/lib/api/client";

import { secretToSend, type ToolDraft } from "./tool-draft";
import { ToolForm } from "./tool-form";

/** An empty tool: a GET request without authentication; the rest is filled in by the user. */
function blankTool(): ToolDraft {
  return {
    name: "",
    spec: {
      description: "",
      parameters: [],
      method: "GET",
      url: "",
      query: [],
      headers: [],
      body: "none",
      auth: { type: "none" },
      response: { max_chars: 2000 },
      timeout_seconds: 10,
      filler_message: null,
    },
    secret: {},
  };
}

export function NewTool() {
  const { canManage } = useAuth();
  const router = useRouter();
  const [draft, setDraft] = useState(blankTool);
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
      <Card>
        <ToolForm value={draft} readOnly={false} hasStoredSecret={false} onChange={setDraft} />
      </Card>
    </form>
  );
}
