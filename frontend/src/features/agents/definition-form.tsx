"use client";

import { Plus, Trash2 } from "lucide-react";
import Link from "next/link";

import { Field, Section } from "@/components/form";
import { Badge, Button, cx, ErrorNotice, inputClass } from "@/components/ui";
import { type AgentDefinition, api, type BuiltinTool, type LlmSpec, type Providers, unwrap } from "@/lib/api/client";
import { type AsyncState, useAsync } from "@/lib/use-async";

import { LanguagePicker, type ModelList, ModelPicker, useModelList } from "./model-picker";

type Turn = AgentDefinition["turn_handling"];

/** The form's sections, in order, for a section menu (ids match the sections below). */
export const DEFINITION_SECTIONS = [
  { id: "conversation", title: "Conversation" },
  { id: "speech-to-text", title: "Speech-to-text" },
  { id: "language-model", title: "Language model" },
  { id: "voice", title: "Voice" },
  { id: "turn-taking", title: "Turn taking" },
  { id: "tools", title: "Tools" },
  { id: "time-and-recording", title: "Time and recording" },
] as const;
const MAX_MODELS = 5;
const TIMEZONES = Intl.supportedValuesOf("timeZone");

function numberOrNull(value: string): number | null {
  if (value.trim() === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

/** Provider choices: those with a key, plus the current one (marked) if its key is missing. */
function ProviderOptions({ available, current }: { available: string[]; current: string }) {
  const options = available.includes(current) ? available : [current, ...available];
  return (
    <>
      {options.map((provider) => (
        <option key={provider} value={provider}>
          {provider}
          {available.includes(provider) ? "" : " (no API key configured)"}
        </option>
      ))}
    </>
  );
}

type ModelRowProps = {
  index: number;
  spec: LlmSpec;
  providers: string[];
  readOnly: boolean;
  onChange: (next: LlmSpec) => void;
  onRemove?: () => void;
};

/** A model row while editing: its model list is fetched from the chosen provider. */
function LiveModelRow(props: ModelRowProps) {
  const list = useModelList("llm", props.spec.provider);
  return <ModelRow {...props} list={list} />;
}

function ModelRow({ index, spec, providers, readOnly, onChange, onRemove, list }: ModelRowProps & { list?: AsyncState<ModelList> }) {
  const id = `llm-${index}`;
  const known = list?.data?.models.find((m) => m.id === spec.model);
  // Shown unless the provider says the chosen model cannot think.
  const canThink = spec.provider === "google" && known?.thinking !== false;
  const thinking = spec.thinking_level ? "level" : spec.thinking_budget !== null && spec.thinking_budget !== undefined ? "budget" : "default";
  return (
    <div className="rounded-control border border-line p-3">
      <div className="mb-2 flex items-center justify-between">
        <p className="text-xs font-semibold tracking-wide text-ink-3 uppercase">
          {index === 0 ? "Primary model" : `Fallback ${index}`}
        </p>
        {onRemove && !readOnly && (
          <Button variant="ghost" className="px-2 py-1 text-xs" onClick={onRemove} aria-label={`Remove fallback ${index}`}>
            <Trash2 className="size-3.5" aria-hidden /> Remove
          </Button>
        )}
      </div>
      <div className="grid gap-3 sm:grid-cols-[10rem_1fr_8rem]">
        <Field id={`${id}-provider`} label="Provider">
          <select
            id={`${id}-provider`}
            value={spec.provider}
            disabled={readOnly}
            // A model (and its thinking options) belongs to its provider: switching clears them.
            onChange={(e) =>
              onChange({
                ...spec,
                provider: e.target.value as LlmSpec["provider"],
                model: "",
                thinking_level: null,
                thinking_budget: null,
              })
            }
            className={inputClass}
          >
            <ProviderOptions available={providers} current={spec.provider} />
          </select>
        </Field>
        <Field id={`${id}-model`} label="Model">
          {list ? (
            <ModelPicker
              id={`${id}-model`}
              list={list}
              provider={spec.provider}
              value={spec.model}
              onChange={(model) => {
                const thinks = list.data?.models.find((m) => m.id === model)?.thinking !== false;
                onChange(thinks ? { ...spec, model } : { ...spec, model, thinking_level: null, thinking_budget: null });
              }}
            />
          ) : (
            <input id={`${id}-model`} required value={spec.model} readOnly className={inputClass} />
          )}
        </Field>
        <Field id={`${id}-temperature`} label="Temperature" hint="Empty: provider default">
          <input
            id={`${id}-temperature`}
            type="number"
            min={0}
            max={2}
            step={0.1}
            value={spec.temperature ?? ""}
            readOnly={readOnly}
            onChange={(e) => onChange({ ...spec, temperature: numberOrNull(e.target.value) })}
            className={inputClass}
          />
        </Field>
      </div>
      {canThink && (
        <div className="mt-3 grid gap-3 sm:grid-cols-[10rem_1fr]">
          <Field
            id={`${id}-thinking`}
            label="Thinking"
            hint="Less thinking keeps the first spoken word fast. A setting the model does not accept fails when the call starts."
          >
            <select
              id={`${id}-thinking`}
              value={thinking}
              disabled={readOnly}
              onChange={(e) =>
                onChange({
                  ...spec,
                  thinking_level: e.target.value === "level" ? "minimal" : null,
                  thinking_budget: e.target.value === "budget" ? 0 : null,
                })
              }
              className={inputClass}
            >
              <option value="default">Model default</option>
              <option value="level">Level</option>
              <option value="budget">Token budget</option>
            </select>
          </Field>
          {thinking === "level" && (
            <Field id={`${id}-level`} label="Thinking level">
              <select
                id={`${id}-level`}
                value={spec.thinking_level ?? "minimal"}
                disabled={readOnly}
                onChange={(e) => onChange({ ...spec, thinking_level: e.target.value as LlmSpec["thinking_level"] })}
                className={inputClass}
              >
                {(["minimal", "low", "medium", "high"] as const).map((level) => (
                  <option key={level} value={level}>
                    {level}
                  </option>
                ))}
              </select>
            </Field>
          )}
          {thinking === "budget" && (
            <Field id={`${id}-budget`} label="Thinking budget (tokens)" hint="0 disables thinking.">
              <input
                id={`${id}-budget`}
                type="number"
                min={0}
                step={1}
                value={spec.thinking_budget ?? 0}
                readOnly={readOnly}
                onChange={(e) => onChange({ ...spec, thinking_budget: numberOrNull(e.target.value) ?? 0 })}
                className={inputClass}
              />
            </Field>
          )}
        </div>
      )}
    </div>
  );
}

function LiveSpeechToText({
  value,
  providers,
  onChange,
}: {
  value: AgentDefinition["stt"];
  providers: Providers["stt"];
  onChange: (next: AgentDefinition["stt"]) => void;
}) {
  const list = useModelList("stt", value.provider);
  return (
    <div className="grid gap-3 sm:grid-cols-[10rem_1fr_14rem]">
      <Field id="stt-provider" label="Provider">
        <select
          id="stt-provider"
          value={value.provider}
          // The model and language belong to the provider: switching clears them.
          onChange={(e) =>
            onChange({ provider: e.target.value as AgentDefinition["stt"]["provider"], model: "", language: "" })
          }
          className={inputClass}
        >
          <ProviderOptions available={providers} current={value.provider} />
        </select>
      </Field>
      <Field id="stt-model" label="Model" hint="Models that transcribe live calls.">
        <ModelPicker
          id="stt-model"
          list={list}
          provider={value.provider}
          value={value.model}
          onChange={(model) => onChange({ ...value, model })}
        />
      </Field>
      <Field id="stt-language" label="Language">
        <LanguagePicker
          id="stt-language"
          list={list}
          model={value.model}
          value={value.language}
          onChange={(language) => onChange({ ...value, language })}
        />
      </Field>
    </div>
  );
}

function LiveTextToSpeech({
  value,
  providers,
  onChange,
}: {
  value: AgentDefinition["tts"];
  providers: Providers["tts"];
  onChange: (next: AgentDefinition["tts"]) => void;
}) {
  const list = useModelList("tts", value.provider);
  return (
    <div className="grid gap-3 sm:grid-cols-[10rem_1fr]">
      <Field id="tts-provider" label="Provider">
        <select
          id="tts-provider"
          value={value.provider}
          // A voice belongs to its provider: switching clears it.
          onChange={(e) => onChange({ provider: e.target.value as AgentDefinition["tts"]["provider"], model: "" })}
          className={inputClass}
        >
          <ProviderOptions available={providers} current={value.provider} />
        </select>
      </Field>
      <Field id="tts-model" label="Voice">
        <ModelPicker
          id="tts-model"
          list={list}
          provider={value.provider}
          value={value.model}
          onChange={(model) => onChange({ ...value, model })}
        />
      </Field>
    </div>
  );
}

function OptionalSelect<T extends string>({
  id,
  value,
  options,
  defaultLabel,
  readOnly,
  onChange,
}: {
  id: string;
  value: T | null | undefined;
  options: readonly T[];
  defaultLabel: string;
  readOnly: boolean;
  onChange: (next: T | null) => void;
}) {
  // A stored value this installation no longer offers stays visible rather than vanishing.
  const shown = value && !options.includes(value) ? [...options, value] : options;
  return (
    <select
      id={id}
      value={value ?? ""}
      disabled={readOnly}
      onChange={(e) => onChange(e.target.value === "" ? null : (e.target.value as T))}
      className={inputClass}
    >
      <option value="">{defaultLabel}</option>
      {shown.map((option) => (
        <option key={option} value={option}>
          {options.includes(option) ? option : `${option} (not available here)`}
        </option>
      ))}
    </select>
  );
}

type BuiltinKey = BuiltinTool["key"];

function toggled<T>(list: T[], item: T, on: boolean): T[] {
  return on ? [...list, item] : list.filter((existing) => existing !== item);
}

/** The built-in tools and the organization's own tools, as checkboxes. */
function AgentTools({
  builtins,
  customTools,
  outdated,
  outdatedBuiltins,
  readOnly,
  onBuiltinsChange,
  onCustomToolsChange,
}: {
  builtins: BuiltinKey[];
  customTools: string[];
  outdated: string[];
  outdatedBuiltins: BuiltinKey[];
  readOnly: boolean;
  onBuiltinsChange: (next: BuiltinKey[]) => void;
  onCustomToolsChange: (next: string[]) => void;
}) {
  const builtinList = useAsync(async () => unwrap(await api.GET("/api/tools/builtins")), "tools:builtins");
  // Archived tools are listed too, so a selection that refers to one still shows its name.
  const orgTools = useAsync(
    async () => unwrap(await api.GET("/api/tools", { params: { query: { include_archived: true } } })),
    "tools:all",
  );
  const shown = (orgTools.data ?? []).filter((tool) => !tool.archived || customTools.includes(tool.id));
  const unknown = orgTools.data ? customTools.filter((id) => !orgTools.data?.some((tool) => tool.id === id)) : [];

  return (
    <div className="space-y-2 text-sm">
      {builtinList.error && <ErrorNotice error={builtinList.error} onRetry={builtinList.reload} />}
      {orgTools.error && <ErrorNotice error={orgTools.error} onRetry={orgTools.reload} />}
      {builtinList.data?.map((tool) => (
        <label key={tool.key} className="flex items-start gap-2">
          <input
            type="checkbox"
            checked={builtins.includes(tool.key)}
            disabled={readOnly}
            onChange={(e) => onBuiltinsChange(toggled(builtins, tool.key, e.target.checked))}
            className="mt-0.5 size-4"
          />
          <span>
            <span className="flex flex-wrap items-center gap-1.5">
              <span className="font-medium text-ink">{tool.title}</span>
              {outdatedBuiltins.includes(tool.key) && <Badge tone="warn">Changed since publish</Badge>}
            </span>
            <span className="block text-xs text-ink-3">{tool.summary}</span>
          </span>
        </label>
      ))}
      {shown.map((tool) => (
        <label key={tool.id} className="flex items-start gap-2">
          <input
            type="checkbox"
            checked={customTools.includes(tool.id)}
            disabled={readOnly}
            onChange={(e) => onCustomToolsChange(toggled(customTools, tool.id, e.target.checked))}
            className="mt-0.5 size-4"
          />
          <span>
            <span className="flex flex-wrap items-center gap-1.5">
              <Link href={`/tools/${tool.id}`} className="font-mono font-medium text-ink hover:text-accent">
                {tool.name}
              </Link>
              {tool.spec.kind === "database" && tool.spec.access === "write" && <Badge tone="warn">Changes data</Badge>}
              {tool.archived && <Badge tone="bad">Archived: remove it</Badge>}
              {outdated.includes(tool.id) && !tool.archived && <Badge tone="warn">Changed since publish</Badge>}
            </span>
            <span className="block text-xs text-ink-3">{tool.spec.description}</span>
          </span>
        </label>
      ))}
      {unknown.length > 0 && !readOnly && (
        <p className="text-xs text-bad">
          {unknown.length === 1 ? "A selected tool no longer exists." : "Some selected tools no longer exist."}{" "}
          <button
            type="button"
            className="underline"
            onClick={() => onCustomToolsChange(customTools.filter((id) => !unknown.includes(id)))}
          >
            Remove
          </button>
        </p>
      )}
    </div>
  );
}

export function DefinitionForm({
  value,
  providers,
  readOnly,
  outdatedTools = [],
  outdatedBuiltins = [],
  onChange,
}: {
  value: AgentDefinition;
  providers: Providers;
  readOnly: boolean;
  /** Tools of the shown published version that changed since it was published. */
  outdatedTools?: string[];
  /** Built-in tools whose organization settings changed since the shown version was published. */
  outdatedBuiltins?: BuiltinKey[];
  /** Not needed when read-only. */
  onChange?: (next: AgentDefinition) => void;
}) {
  const set = <K extends keyof AgentDefinition>(key: K, next: AgentDefinition[K]) => onChange?.({ ...value, [key]: next });
  const setTurn = <K extends keyof Turn>(key: K, next: Turn[K]) =>
    onChange?.({ ...value, turn_handling: { ...value.turn_handling, [key]: next } });
  const turn = value.turn_handling;
  const cloud = providers.livekit_cloud_inference;

  return (
    <div className={cx(readOnly && "[&_input]:bg-subtle [&_select]:bg-subtle [&_textarea]:bg-subtle")}>
      <Section id="conversation" title="Conversation" description="What the agent says and how it behaves.">
        <Field id="prompt" label="Prompt" hint={`${value.prompt.length.toLocaleString()} / 20,000 characters`}>
          <textarea
            id="prompt"
            required
            rows={14}
            maxLength={20000}
            value={value.prompt}
            readOnly={readOnly}
            onChange={(e) => set("prompt", e.target.value)}
            className={`${inputClass} font-mono text-[13px] leading-relaxed`}
          />
        </Field>
        <Field id="greeting" label="Greeting" hint="Spoken when the call starts. Empty: the agent waits for the caller.">
          <input
            id="greeting"
            maxLength={500}
            value={value.greeting ?? ""}
            readOnly={readOnly}
            onChange={(e) => set("greeting", e.target.value || null)}
            className={inputClass}
          />
        </Field>
        <Field
          id="stt-failure"
          label="Message when the caller cannot be heard"
          hint="Spoken before the call ends because speech recognition is unavailable. Empty: no message."
        >
          <input
            id="stt-failure"
            maxLength={500}
            value={value.stt_failure_message ?? ""}
            readOnly={readOnly}
            onChange={(e) => set("stt_failure_message", e.target.value || null)}
            className={inputClass}
          />
        </Field>
      </Section>

      <Section id="speech-to-text" title="Speech-to-text">
        {readOnly ? (
          <div className="grid gap-3 sm:grid-cols-3">
            <Field id="stt-provider" label="Provider">
              <input id="stt-provider" readOnly value={value.stt.provider} className={inputClass} />
            </Field>
            <Field id="stt-model" label="Model">
              <input id="stt-model" readOnly value={value.stt.model} className={inputClass} />
            </Field>
            <Field id="stt-language" label="Language">
              <input id="stt-language" readOnly value={value.stt.language} className={inputClass} />
            </Field>
          </div>
        ) : (
          <LiveSpeechToText value={value.stt} providers={providers.stt} onChange={(stt) => set("stt", stt)} />
        )}
      </Section>

      <Section id="language-model"
        title="Language model"
        description="Fallbacks are tried in order when the model before them errors or times out."
      >
        <div className="space-y-3">
          {value.llm.map((spec, index) => {
            const Row = readOnly ? ModelRow : LiveModelRow;
            return (
              <Row
                key={index}
                index={index}
                spec={spec}
                providers={providers.llm}
                readOnly={readOnly}
                onChange={(next) => set("llm", value.llm.map((m, i) => (i === index ? next : m)))}
                onRemove={index > 0 ? () => set("llm", value.llm.filter((_, i) => i !== index)) : undefined}
              />
            );
          })}
        </div>
        {!readOnly && value.llm.length < MAX_MODELS && (
          <Button
            variant="secondary"
            onClick={() => set("llm", [...value.llm, { provider: value.llm[0].provider, model: "" }])}
          >
            <Plus className="size-4" aria-hidden /> Add fallback model
          </Button>
        )}
        {value.llm.length > 1 && (
          <Field id="llm-timeout" label="Time limit per model (seconds)" hint="Empty: LiveKit default (5 s).">
            <input
              id="llm-timeout"
              type="number"
              min={0.5}
              max={60}
              step={0.5}
              value={value.llm_attempt_timeout_seconds ?? ""}
              readOnly={readOnly}
              onChange={(e) => set("llm_attempt_timeout_seconds", numberOrNull(e.target.value))}
              className={`${inputClass} sm:w-40`}
            />
          </Field>
        )}
      </Section>

      <Section id="voice" title="Voice (text-to-speech)">
        {readOnly ? (
          <div className="grid gap-3 sm:grid-cols-[10rem_1fr]">
            <Field id="tts-provider" label="Provider">
              <input id="tts-provider" readOnly value={value.tts.provider} className={inputClass} />
            </Field>
            <Field id="tts-model" label="Voice">
              <input id="tts-model" readOnly value={value.tts.model} className={inputClass} />
            </Field>
          </div>
        ) : (
          <LiveTextToSpeech value={value.tts} providers={providers.tts} onChange={(tts) => set("tts", tts)} />
        )}
      </Section>

      <Section id="turn-taking"
        title="Turn taking"
        description="When the agent decides the caller has finished, and when the caller can interrupt it."
      >
        <div className="grid gap-3 sm:grid-cols-3">
          <Field id="turn-detection" label="Turn detection">
            <OptionalSelect
              id="turn-detection"
              value={turn.turn_detection}
              options={["vad", "stt"] as const}
              defaultLabel={cloud ? "LiveKit default" : "Default: local turn detector"}
              readOnly={readOnly}
              onChange={(next) => setTurn("turn_detection", next)}
            />
          </Field>
          <Field id="endpointing-min" label="Min. pause before replying (s)">
            <input
              id="endpointing-min"
              type="number"
              min={0}
              max={10}
              step={0.1}
              value={turn.endpointing_min_delay ?? ""}
              readOnly={readOnly}
              onChange={(e) => setTurn("endpointing_min_delay", numberOrNull(e.target.value))}
              className={inputClass}
            />
          </Field>
          <Field id="endpointing-max" label="Max. wait before replying (s)">
            <input
              id="endpointing-max"
              type="number"
              min={0}
              max={30}
              step={0.1}
              value={turn.endpointing_max_delay ?? ""}
              readOnly={readOnly}
              onChange={(e) => setTurn("endpointing_max_delay", numberOrNull(e.target.value))}
              className={inputClass}
            />
          </Field>
          <Field id="interruption-mode" label="Interruptions">
            <OptionalSelect
              id="interruption-mode"
              value={turn.interruption_mode}
              options={cloud ? (["vad", "adaptive"] as const) : (["vad"] as const)}
              defaultLabel={cloud ? "LiveKit default" : "Default: voice activity"}
              readOnly={readOnly}
              onChange={(next) => setTurn("interruption_mode", next)}
            />
          </Field>
          <Field id="interruption-min" label="Min. speech to interrupt (s)">
            <input
              id="interruption-min"
              type="number"
              min={0}
              max={10}
              step={0.1}
              value={turn.interruption_min_duration ?? ""}
              readOnly={readOnly}
              onChange={(e) => setTurn("interruption_min_duration", numberOrNull(e.target.value))}
              className={inputClass}
            />
          </Field>
          <Field id="preemptive" label="Start replying early">
            <select
              id="preemptive"
              value={turn.preemptive_generation === null || turn.preemptive_generation === undefined ? "" : String(turn.preemptive_generation)}
              disabled={readOnly}
              onChange={(e) => setTurn("preemptive_generation", e.target.value === "" ? null : e.target.value === "true")}
              className={inputClass}
            >
              <option value="">LiveKit default</option>
              <option value="true">On</option>
              <option value="false">Off</option>
            </select>
          </Field>
        </div>
        <p className="text-xs text-ink-3">
          {cloud
            ? "Empty fields use the LiveKit Agents defaults."
            : "Empty fields use local defaults: this installation does not use LiveKit Cloud inference."}
        </p>
      </Section>

      <Section id="tools" title="Tools" description="What the agent can do besides talking. Add your own on the Tools page.">
        <AgentTools
          builtins={value.tools ?? []}
          customTools={value.custom_tools ?? []}
          outdated={outdatedTools}
          outdatedBuiltins={outdatedBuiltins}
          readOnly={readOnly}
          onBuiltinsChange={(next) => set("tools", next)}
          onCustomToolsChange={(next) => set("custom_tools", next)}
        />
      </Section>

      <Section id="time-and-recording" title="Time and recording">
        <Field id="timezone" label="Timezone" hint="An IANA name, e.g. Asia/Kolkata.">
          <input
            id="timezone"
            list="timezones"
            value={value.timezone ?? ""}
            readOnly={readOnly}
            onChange={(e) => set("timezone", e.target.value || null)}
            className={`${inputClass} sm:w-72`}
          />
          <datalist id="timezones">
            {TIMEZONES.map((zone) => (
              <option key={zone} value={zone} />
            ))}
          </datalist>
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={value.recording_enabled}
            disabled={readOnly}
            onChange={(e) => set("recording_enabled", e.target.checked)}
            className="size-4"
          />
          <span className="font-medium text-ink">Record calls</span>
        </label>
      </Section>
    </div>
  );
}
