"use client";

import { useState } from "react";

import { Button, inputClass } from "@/components/ui";
import { api, type Schemas, unwrap } from "@/lib/api/client";
import { type AsyncState, useAsync } from "@/lib/use-async";

export type ModelKind = "stt" | "llm" | "tts";
export type ModelList = Schemas["ModelListOut"];
export type ModelInfo = Schemas["ModelOut"];

const OTHER = "__other__";

/** A provider's models of one kind, fetched live by the API (which caches them). */
export function useModelList(kind: ModelKind, provider: string): AsyncState<ModelList> {
  return useAsync(
    async () =>
      unwrap(await api.GET("/api/providers/{kind}/{provider}/models", { params: { path: { kind, provider } } })),
    `models:${kind}:${provider}`,
  );
}

/** Models in display order, grouped by their `group` (ungrouped models first). */
export function groupModels(models: readonly ModelInfo[]): [string | null, ModelInfo[]][] {
  const groups = new Map<string | null, ModelInfo[]>();
  for (const model of models) {
    const list = groups.get(model.group) ?? [];
    list.push(model);
    groups.set(model.group, list);
  }
  return [...groups.entries()].sort(([a], [b]) => (a === null ? -1 : b === null ? 1 : a.localeCompare(b)));
}

function optionLabel(model: ModelInfo): string {
  return model.label === model.id ? model.id : `${model.label} (${model.id})`;
}

/**
 * A model dropdown filled from the provider's live list. A value the provider does not list (an
 * older or brand-new model) stays selectable, and "Other model…" allows typing any name. If the
 * list cannot be loaded, the field falls back to typing the name.
 */
export function ModelPicker({
  id,
  list,
  provider,
  value,
  onChange,
}: {
  id: string;
  list: AsyncState<ModelList>;
  provider: string;
  value: string;
  onChange: (next: string) => void;
}) {
  const models = list.data?.models ?? [];
  const listed = models.some((m) => m.id === value);
  // Typing is the starting mode only when there is a value the provider does not list.
  const [typing, setTyping] = useState(false);

  if (list.error || typing) {
    return (
      <div>
        <input id={id} required value={value} onChange={(e) => onChange(e.target.value)} className={inputClass} />
        <p className="mt-1 text-xs text-ink-3">
          {list.error ? `Could not load ${provider}'s model list; type the model name.` : "Type the model name."}{" "}
          {!list.error && (
            <Button variant="ghost" className="px-1 py-0 text-xs" onClick={() => setTyping(false)}>
              Choose from the list
            </Button>
          )}
        </p>
      </div>
    );
  }

  return (
    <select
      id={id}
      required
      value={value}
      disabled={list.loading && !list.data}
      onChange={(e) => (e.target.value === OTHER ? setTyping(true) : onChange(e.target.value))}
      className={inputClass}
    >
      {list.loading && !list.data && <option value={value}>{value || "Loading models…"}</option>}
      {!value && list.data && (
        <option value="" disabled>
          Choose a model
        </option>
      )}
      {value && !listed && list.data && <option value={value}>{value} (not in {provider}&apos;s list)</option>}
      {groupModels(models).map(([group, items]) =>
        group === null ? (
          items.map((model) => (
            <option key={model.id} value={model.id}>
              {optionLabel(model)}
            </option>
          ))
        ) : (
          <optgroup key={group} label={group}>
            {items.map((model) => (
              <option key={model.id} value={model.id}>
                {optionLabel(model)}
              </option>
            ))}
          </optgroup>
        ),
      )}
      {list.data && <option value={OTHER}>Other model…</option>}
    </select>
  );
}

/** The languages the chosen speech-recognition model transcribes live, by name. */
export function LanguagePicker({
  id,
  list,
  model,
  value,
  onChange,
}: {
  id: string;
  list: AsyncState<ModelList>;
  model: string;
  value: string;
  onChange: (next: string) => void;
}) {
  const languages = list.data?.models.find((m) => m.id === model)?.languages ?? [];
  if (languages.length === 0) {
    // Unknown model or list unavailable: the language is typed (a provider language code).
    return <input id={id} required value={value} onChange={(e) => onChange(e.target.value)} className={inputClass} />;
  }
  const names = list.data?.language_names ?? {};
  const label = (code: string) => (names[code] ? `${names[code]} (${code})` : code);
  const sorted = [...languages].sort((a, b) => label(a).localeCompare(label(b)));
  return (
    <select id={id} required value={value} onChange={(e) => onChange(e.target.value)} className={inputClass}>
      {!value && (
        <option value="" disabled>
          Choose a language
        </option>
      )}
      {value && !languages.includes(value) && <option value={value}>{label(value)} (not offered by this model)</option>}
      {sorted.map((code) => (
        <option key={code} value={code}>
          {label(code)}
        </option>
      ))}
    </select>
  );
}
