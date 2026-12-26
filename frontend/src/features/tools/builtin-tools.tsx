"use client";

import { type FormEvent, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Badge, Button, Card, CardHeader, ErrorNotice, inputClass, Spinner } from "@/components/ui";
import { api, type BuiltinTool, unwrap } from "@/lib/api/client";
import { useAsync } from "@/lib/use-async";

/** The built-in tools, with the organization's settings; owners and admins can change them. */
export function BuiltinTools() {
  const builtins = useAsync(async () => unwrap(await api.GET("/api/tools/builtins")), "tools:builtins");
  return (
    <Card>
      <CardHeader title="Built-in tools" />
      {builtins.error && <ErrorNotice error={builtins.error} onRetry={builtins.reload} />}
      {!builtins.data && !builtins.error && (
        <div className="px-5">
          <Spinner />
        </div>
      )}
      <ul className="divide-y divide-line text-sm">
        {builtins.data?.map((tool) => (
          // Keyed by revision: after saving, the row starts from the stored settings.
          <BuiltinRow key={`${tool.key}:${tool.revision}`} tool={tool} onSaved={builtins.reload} />
        ))}
      </ul>
    </Card>
  );
}

function BuiltinRow({ tool, onSaved }: { tool: BuiltinTool; onSaved: () => void }) {
  const { canManage } = useAuth();
  const [editing, setEditing] = useState(false);
  const [instructions, setInstructions] = useState(tool.settings.instructions ?? "");
  const [endInstructions, setEndInstructions] = useState(tool.settings.end_instructions ?? "");
  const [error, setError] = useState<Error>();
  const [saving, setSaving] = useState(false);
  const hasEndInstructions = tool.key === "end_call";
  const customized = tool.settings.instructions !== null || tool.settings.end_instructions !== null;

  async function save(settings: BuiltinTool["settings"]) {
    setSaving(true);
    setError(undefined);
    try {
      unwrap(
        await api.PUT("/api/tools/builtins/{key}", { params: { path: { key: tool.key } }, body: settings }),
      );
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err : new Error("Could not save the settings"));
      setSaving(false);
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void save({
      instructions: instructions || null,
      end_instructions: hasEndInstructions ? endInstructions || null : null,
    });
  }

  return (
    <li className="space-y-3 px-5 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <span className="flex items-center gap-2">
            <span className="font-medium text-ink">{tool.title}</span>
            {customized && <Badge tone="accent">Customized</Badge>}
          </span>
          <span className="block text-xs text-ink-3">{tool.summary}</span>
        </div>
        {canManage && !editing && (
          <Button variant="secondary" onClick={() => setEditing(true)}>
            Edit
          </Button>
        )}
      </div>
      {editing && (
        <form onSubmit={onSubmit} className="space-y-3">
          <details className="rounded-control border border-line bg-subtle px-3 py-2 text-xs text-ink-2">
            <summary className="cursor-pointer">What the model is told</summary>
            <p className="mt-2 whitespace-pre-wrap">{tool.description}</p>
          </details>
          <div>
            <label htmlFor={`${tool.key}-instructions`} className="mb-1 block text-sm font-medium text-ink-2">
              Additional instructions
            </label>
            <textarea
              id={`${tool.key}-instructions`}
              rows={3}
              maxLength={1000}
              value={instructions}
              placeholder="Added after the text above, e.g. “Only end the call after the booking is confirmed.”"
              onChange={(e) => setInstructions(e.target.value)}
              className={inputClass}
            />
          </div>
          {hasEndInstructions && (
            <div>
              <label htmlFor={`${tool.key}-end`} className="mb-1 block text-sm font-medium text-ink-2">
                Before hanging up, the agent should
              </label>
              <input
                id={`${tool.key}-end`}
                maxLength={500}
                value={endInstructions}
                placeholder={tool.default_end_instructions ? `Default: ${tool.default_end_instructions}` : undefined}
                onChange={(e) => setEndInstructions(e.target.value)}
                className={inputClass}
              />
            </div>
          )}
          <p className="text-xs text-ink-3">
            Applies to every agent of the organization that uses this tool, once the agent is published again.
          </p>
          {error && <ErrorNotice error={error} onDismiss={() => setError(undefined)} />}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={saving}>
              {saving ? "Saving…" : "Save"}
            </Button>
            <Button variant="ghost" disabled={saving} onClick={() => setEditing(false)}>
              Cancel
            </Button>
            {customized && (
              <Button
                variant="ghost"
                disabled={saving}
                className="ml-auto"
                onClick={() => void save({ instructions: null, end_instructions: null })}
              >
                Reset to default
              </Button>
            )}
          </div>
        </form>
      )}
    </li>
  );
}
