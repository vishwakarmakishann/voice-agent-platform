"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Button, Card, ErrorNotice, inputClass, MobileSaveBar, PageHeader, Spinner } from "@/components/ui";
import { type AgentDefinition, api, type Providers, unwrap } from "@/lib/api/client";
import { useAsync } from "@/lib/use-async";

import { DefinitionForm } from "./definition-form";

/** An empty definition: providers preselected from those with a key, everything else to fill in. */
function blankDefinition(providers: Providers): AgentDefinition {
  return {
    prompt: "",
    greeting: null,
    stt_failure_message: null,
    stt: { provider: providers.stt[0], model: "", language: "" },
    llm: [{ provider: providers.llm[0], model: "" }],
    tts: { provider: providers.tts[0], model: "" },
    turn_handling: {},
    tools: [],
    custom_tools: [],
    timezone: null,
    recording_enabled: true,
  };
}

export function NewAgent() {
  const { canManage } = useAuth();
  const providers = useAsync(async () => unwrap(await api.GET("/api/providers")), "providers");
  if (!canManage) return <ErrorNotice error={new Error("Only owners and admins can create agents.")} />;
  if (providers.error) return <ErrorNotice error={providers.error} onRetry={providers.reload} />;
  if (!providers.data) return <Spinner />;
  const missing = (["stt", "llm", "tts"] as const).filter((kind) => providers.data?.[kind].length === 0);
  if (missing.length > 0) {
    return (
      <ErrorNotice
        error={new Error(`No API key is configured for: ${missing.join(", ")}. Add one to the server's environment.`)}
      />
    );
  }
  return <NewAgentForm providers={providers.data} />;
}

function NewAgentForm({ providers }: { providers: Providers }) {
  const router = useRouter();
  const [name, setName] = useState("");
  const [definition, setDefinition] = useState(() => blankDefinition(providers));
  const [error, setError] = useState<Error>();
  const [saving, setSaving] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(undefined);
    try {
      const created = unwrap(await api.POST("/api/agents", { body: { name, definition } }));
      router.push(`/agents/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err : new Error("Could not create the agent"));
      setSaving(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="mx-auto max-w-4xl">
      <PageHeader
        eyebrow="Agents"
        title="New agent"
        description="It starts as an unpublished draft: test it from the console, then publish it."
        actions={
          <Button type="submit" disabled={saving}>
            {saving ? "Creating…" : "Create agent"}
          </Button>
        }
      />
      {error && (
        <div className="mb-4">
          <ErrorNotice error={error} onDismiss={() => setError(undefined)} />
        </div>
      )}
      <Card>
        <div className="border-b border-line px-5 py-4">
          <label htmlFor="new-agent-name" className="mb-1 block text-sm font-medium text-ink-2">
            Name
          </label>
          <input
            id="new-agent-name"
            required
            maxLength={100}
            value={name}
            onChange={(e) => setName(e.target.value)}
            className={`${inputClass} sm:w-80`}
          />
        </div>
        <DefinitionForm value={definition} providers={providers} readOnly={false} onChange={setDefinition} />
      </Card>
      <MobileSaveBar>
        <Button type="submit" disabled={saving} className="flex-1">
          {saving ? "Creating…" : "Create agent"}
        </Button>
      </MobileSaveBar>
    </form>
  );
}
