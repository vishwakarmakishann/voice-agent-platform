"use client";

import { ArrowLeft, Check, Copy, Play, Wrench } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { ActionMenu } from "@/components/action-menu";
import { useConfirm } from "@/components/confirm";
import { useSetPageTitle } from "@/components/page-title";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, cx, EmptyState, ErrorNotice, Spinner, StatusBadge } from "@/components/ui";
import { api, type CallDetail, type Schemas, unwrap } from "@/lib/api/client";
import { errorOutcome, errorSourceLabel, groupRepeatedErrors } from "@/lib/errors";
import { formatDateTime, formatDuration, formatMs, formatNumber, formatTimeOfDay, humanize } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

import { type PlayerControls, RecordingPlayer } from "./recording-player";

type Turn = Schemas["TurnOut"];
type ToolCall = Schemas["ToolCallOut"];
type Tab = "timeline" | "metrics" | "configuration";

export function CallDetailView({ callId }: { callId: string }) {
  const call = useAsync(
    async () => unwrap(await api.GET("/api/calls/{call_id}", { params: { path: { call_id: callId } } })),
    callId,
  );
  return (
    <div className="mx-auto max-w-6xl">
      <Link href="/calls" className="mb-4 inline-flex items-center gap-1.5 text-sm text-ink-3 hover:text-ink lg:hidden">
        <ArrowLeft className="size-4" aria-hidden /> Call History
      </Link>
      {call.error && <ErrorNotice error={call.error} onRetry={call.reload} />}
      {call.loading && !call.data && <Spinner />}
      {call.data && <CallBody call={call.data} onChange={call.reload} />}
    </div>
  );
}

/** Which version of its agent the call used. */
function agentVersionLabel(call: CallDetail): string {
  if (call.agent_version_status === "published") return `version ${call.agent_version_number}`;
  if (call.agent_version_status === "draft") return "draft test";
  return "discarded draft";
}

function CopyId({ id }: { id: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard.writeText(id);
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      }}
      className="inline-flex items-center gap-1 font-mono text-xs text-ink-3 hover:text-ink"
      title="Copy call ID"
    >
      {id}
      {copied ? <Check className="size-3.5 text-good" /> : <Copy className="size-3.5" />}
    </button>
  );
}

function CallBody({ call, onChange }: { call: CallDetail; onChange: () => void }) {
  useSetPageTitle(`Call ${call.id.slice(0, 8)}`);
  const { canManage } = useAuth();
  const [tab, setTab] = useState<Tab>("timeline");
  const confirm = useConfirm();
  const toast = useToast();
  const player = useRef<PlayerControls>(null);
  const [playingMs, setPlayingMs] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<Error>();
  const path = { params: { path: { call_id: call.id } } };
  const open = call.status === "pending" || call.status === "in_progress";

  async function run(action: () => Promise<{ response: Response; error?: unknown }>, done: string) {
    setBusy(true);
    setActionError(undefined);
    try {
      unwrap(await action());
      toast({ message: done });
      onChange();
    } catch (err) {
      setActionError(err instanceof Error ? err : new Error("Action failed"));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    const ok = await confirm({
      title: "Delete this call?",
      description: "It disappears from Call History. An admin can restore it from Deleted calls.",
      confirmLabel: "Delete call",
      destructive: true,
    });
    if (ok) await run(() => api.DELETE("/api/calls/{call_id}", path), "Call deleted");
  }

  const facts: [string, string, boolean?][] = [
    ["Started", formatDateTime(call.started_at ?? call.created_at)],
    ["Duration", formatDuration(call.duration_ms)],
    ["Turns", formatNumber(call.turn_count)],
    ["Avg response", formatMs(call.avg_e2e_latency_ms)],
    ["Tools used", formatNumber(call.tool_calls.length)],
    ["Errors", formatNumber(call.error_count), call.error_count > 0],
  ];

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-[22px] font-semibold tracking-tight">Call {call.id.slice(0, 8)}</h1>
            <StatusBadge value={call.status} />
            {call.deleted_at && <Badge tone="bad">Deleted</Badge>}
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-ink-3">
            {call.agent_id && call.agent_name && (
              <>
                <Link href={`/agents/${call.agent_id}`} className="font-medium text-ink-2 hover:text-accent">
                  {call.agent_name}
                </Link>
                <span>{agentVersionLabel(call)}</span>
                <span aria-hidden>·</span>
              </>
            )}
            {call.end_reason && <span>{humanize(call.end_reason)}</span>}
            {call.end_reason && <span aria-hidden>·</span>}
            <CopyId id={call.id} />
          </div>
        </div>
        {canManage && (
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              disabled={busy || open}
              onClick={() => void run(() => api.POST("/api/calls/{call_id}/reanalyze", path), "Analysis queued")}
            >
              Re-run analysis
            </Button>
            <ActionMenu
              label="More actions"
              items={[
                call.deleted_at
                  ? {
                      label: "Restore call",
                      onSelect: () => void run(() => api.POST("/api/calls/{call_id}/restore", path), "Call restored"),
                    }
                  : { label: "Delete call…", destructive: true, onSelect: () => void remove() },
              ]}
            />
          </div>
        )}
      </header>

      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-card border border-line bg-line shadow-card sm:grid-cols-3 xl:grid-cols-6">
        {facts.map(([label, value, bad]) => (
          <div key={label} className="bg-surface px-4 py-3">
            <dt className="text-xs text-ink-3">{label}</dt>
            <dd className={cx("mt-0.5 text-[15px] font-medium tabular-nums", bad && "text-bad")}>{value}</dd>
          </div>
        ))}
      </dl>

      {actionError && <ErrorNotice error={actionError} onDismiss={() => setActionError(undefined)} />}

      {/* Wide screens: the transcript on the left; the recording and analysis stay beside it. */}
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_24rem] lg:items-start">
        <Card className="min-w-0">
          <div role="tablist" aria-label="Call sections" className="flex gap-1 overflow-x-auto border-b border-line px-3 pt-2">
            {(["timeline", "metrics", "configuration"] as const).map((value) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={tab === value}
                onClick={() => setTab(value)}
                className={cx(
                  "-mb-px border-b-2 px-3 py-2.5 text-sm font-medium whitespace-nowrap",
                  tab === value ? "border-accent text-ink" : "border-transparent text-ink-3 hover:text-ink",
                )}
              >
                {value === "timeline" ? "Transcript" : humanize(value)}
                {value === "timeline" && call.errors.length > 0 && (
                  <span className="ml-1.5 rounded-full bg-bad-subtle px-1.5 text-xs text-bad">{call.errors.length}</span>
                )}
              </button>
            ))}
          </div>
          <div role="tabpanel">
            {tab === "timeline" && (
              <Timeline
                call={call}
                playingMs={playingMs}
                onPlayFrom={call.has_recording ? (ms) => player.current?.playFrom(ms) : undefined}
              />
            )}
            {tab === "metrics" && <Metrics call={call} />}
            {tab === "configuration" && <Configuration call={call} />}
          </div>
        </Card>

        {/* Phones: before the transcript, so the player is in view when a time is tapped. */}
        <div className="order-first space-y-5 lg:sticky lg:top-0 lg:order-none">
          {call.has_recording && (
            <Card>
              <CardHeader title="Recording" />
              <div className="p-4">
                <RecordingPlayer
                  ref={player}
                  src={`/api/calls/${call.id}/recording`}
                  filename={`call-${call.id}.ogg`}
                  onTime={setPlayingMs}
                />
                <p className="mt-3 text-xs text-ink-3">Select a time in the transcript to play from there.</p>
              </div>
            </Card>
          )}
          <Analysis call={call} />
        </div>
      </div>
    </div>
  );
}

function Analysis({ call }: { call: CallDetail }) {
  const messages: Record<string, string> = {
    not_requested: "Analysis runs when the call ends.",
    pending: "Analysis is queued and will appear shortly.",
    running: "Analysis is running.",
    failed: `Analysis failed: ${call.analysis_error ?? "unknown error"}`,
    skipped: "Nothing to analyze: the caller did not speak.",
  };
  return (
    <Card>
      <CardHeader title="Analysis" />
      {call.analysis_status !== "completed" ? (
        <p className="px-5 py-4 text-sm text-ink-3">{messages[call.analysis_status]}</p>
      ) : (
        <div className="space-y-4 px-5 py-4">
          <p className="text-[15px] leading-relaxed">{call.summary}</p>
          <dl className="flex flex-wrap gap-x-6 gap-y-3 text-sm">
            {(
              [
                ["Resolution", call.resolution],
                ["Satisfaction", call.satisfaction],
                ["Sentiment", call.sentiment],
              ] as const
            ).map(([label, value]) => (
              <div key={label}>
                <dt className="mb-1 text-xs text-ink-3">{label}</dt>
                <dd><StatusBadge value={value} /></dd>
              </div>
            ))}
          </dl>
          {call.resolution_notes && (
            <p className="rounded-control bg-subtle px-3 py-2 text-sm text-ink-2">{call.resolution_notes}</p>
          )}
        </div>
      )}
    </Card>
  );
}

function LatencyChips({ turn }: { turn: Turn }) {
  const chips = (
    [
      ["STT", turn.transcription_delay_ms],
      ["End of turn", turn.end_of_turn_delay_ms],
      ["LLM", turn.llm_ttft_ms],
      ["TTS", turn.tts_ttfb_ms],
      ["Total", turn.e2e_latency_ms],
    ] as const
  ).filter(([, value]) => value != null);
  if (!chips.length) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {chips.map(([label, value]) => (
        <span key={label} className="rounded-md bg-subtle px-1.5 py-0.5 font-mono text-[11px] text-ink-3">
          {label} {formatMs(value)}
        </span>
      ))}
    </div>
  );
}

function ToolCallRow({ tool }: { tool: ToolCall }) {
  return (
    <details className="mt-2 rounded-control border border-line bg-subtle px-3 py-2 text-xs">
      <summary className="flex cursor-pointer items-center gap-2 text-ink-2">
        <Wrench className="size-3.5 text-ink-3" aria-hidden />
        <span className="font-mono">{tool.name}</span>
        {tool.is_error && <Badge tone="bad">failed</Badge>}
        {tool.http_status != null && <span className="text-ink-3">HTTP {tool.http_status}</span>}
        {tool.duration_ms != null && <span className="text-ink-3">{formatMs(tool.duration_ms)}</span>}
      </summary>
      <dl className="mt-2 space-y-1 font-mono break-words text-ink-2">
        <dt className="text-ink-4">arguments</dt>
        <dd>{JSON.stringify(tool.arguments)}</dd>
        <dt className="text-ink-4">output</dt>
        <dd>{tool.output ?? "—"}</dd>
      </dl>
    </details>
  );
}

/** When a turn was spoken (time of day) and how far into the call (matches the recording). */
/** When a turn was spoken (time of day) and how far into the call; plays the recording from
 * there when `onPlay` is given. */
function TurnTime({
  startedAt,
  offsetMs,
  onPlay,
}: {
  startedAt: string | null;
  offsetMs: number | null;
  onPlay?: (ms: number) => void;
}) {
  if (offsetMs == null) return <span className="w-16 shrink-0" />;
  const spokenAt = startedAt ? Date.parse(startedAt) + offsetMs : null;
  const content = (
    <>
      {spokenAt != null && (
        <time dateTime={new Date(spokenAt).toISOString()} className="block text-ink-2">
          {formatTimeOfDay(spokenAt)}
        </time>
      )}
      <span className="flex items-center gap-1 text-ink-4">
        {onPlay && <Play className="size-2.5" aria-hidden />}
        {formatDuration(offsetMs)}
      </span>
    </>
  );
  if (!onPlay) {
    return (
      <span className="w-16 shrink-0 pt-0.5 font-mono text-xs leading-tight" title="Time into the call (same as the recording)">
        {content}
      </span>
    );
  }
  return (
    <button
      type="button"
      onClick={() => onPlay(offsetMs)}
      title={`Play the recording from ${formatDuration(offsetMs)}`}
      className="-m-1 w-[4.5rem] shrink-0 self-start rounded-control p-1 text-left font-mono text-xs leading-tight hover:bg-hover"
    >
      {content}
    </button>
  );
}

function Timeline({
  call,
  playingMs,
  onPlayFrom,
}: {
  call: CallDetail;
  playingMs: number | null;
  onPlayFrom?: (ms: number) => void;
}) {
  // The turn being heard: the last one that started before the playback position.
  const playing =
    playingMs === null
      ? null
      : call.turns.filter((turn) => turn.offset_ms != null && turn.offset_ms <= playingMs).at(-1)?.position ?? null;
  return (
    <div>
      {call.errors.length > 0 && (
        <ul className="space-y-2 border-b border-line px-5 py-4">
          {groupRepeatedErrors(call.errors).map(({ first, last, count }) => (
            <li key={first.id} className="rounded-control border border-bad-line bg-bad-subtle px-3 py-2 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={last.recoverable ? "warn" : "bad"}>{errorSourceLabel(first.source)}</Badge>
                <span className="text-xs text-ink-3">{formatDateTime(first.created_at)}</span>
                <span className="text-xs text-ink-3">
                  {count > 1 && `${count} times · `}
                  {errorOutcome(last)}
                </span>
              </div>
              <p className="mt-1 text-xs break-words text-bad">{first.message}</p>
            </li>
          ))}
        </ul>
      )}
      {call.turns.length === 0 ? (
        <EmptyState title="No conversation was recorded" />
      ) : (
        <ol className="divide-y divide-line">
          {call.turns.map((turn) => (
            <li
              key={turn.position}
              aria-current={playing === turn.position ? "true" : undefined}
              className={cx("flex gap-4 px-5 py-4 transition-colors", playing === turn.position && "bg-accent-subtle")}
            >
              <TurnTime startedAt={call.started_at} offsetMs={turn.offset_ms} onPlay={onPlayFrom} />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className={cx("text-xs font-semibold", turn.role === "user" ? "text-accent" : "text-ink-3")}>
                    {turn.role === "user" ? "Caller" : "Agent"}
                  </span>
                  {turn.interrupted && <Badge tone="warn">interrupted</Badge>}
                </div>
                <p className="mt-1 text-[15px] leading-relaxed">{turn.text}</p>
                <LatencyChips turn={turn} />
                {call.tool_calls
                  .filter((tool) => tool.after_position === turn.position)
                  .map((tool) => (
                    <ToolCallRow key={tool.id} tool={tool} />
                  ))}
              </div>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function Metrics({ call }: { call: CallDetail }) {
  const replies = call.turns.filter((t) => t.role === "assistant");
  const userTurns = new Map(call.turns.map((t) => [t.position, t]));
  const usage: [string, string][] = [
    ["LLM input tokens", formatNumber(call.llm_input_tokens)],
    ["LLM output tokens", formatNumber(call.llm_output_tokens)],
    ["TTS characters", formatNumber(call.tts_characters)],
    ["STT audio", call.stt_audio_seconds == null ? "—" : `${call.stt_audio_seconds.toFixed(1)} s`],
  ];
  return (
    <div className="space-y-6 px-5 py-5">
      <div>
        <h3 className="mb-2 text-sm font-semibold">Latency per agent reply</h3>
        {replies.length === 0 ? (
          <p className="text-sm text-ink-3">The agent did not reply in this call.</p>
        ) : (
          <div className="overflow-x-auto rounded-control border border-line">
            <table className="data-table w-full text-sm tabular-nums">
              <thead className="bg-subtle text-left text-xs text-ink-3">
                <tr>
                  <th className="px-3 py-2 font-medium">Reply</th>
                  <th className="px-3 py-2 text-right font-medium">STT</th>
                  <th className="px-3 py-2 text-right font-medium">End of turn</th>
                  <th className="px-3 py-2 text-right font-medium">LLM first token</th>
                  <th className="px-3 py-2 text-right font-medium">TTS first audio</th>
                  <th className="px-3 py-2 text-right font-medium">Total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {replies.map((turn, index) => {
                  // STT and end-of-turn timings belong to the caller turn this reply answers.
                  const asked = userTurns.get(turn.position - 1);
                  const question = asked?.role === "user" ? asked : undefined;
                  return (
                    <tr key={turn.position}>
                      <td className="max-w-xs truncate px-3 py-2 text-ink-2" title={turn.text}>
                        {index + 1}. {turn.text}
                      </td>
                      <td className="px-3 py-2 text-right whitespace-nowrap" data-label="STT">
                        {formatMs(question?.transcription_delay_ms)}
                      </td>
                      <td className="px-3 py-2 text-right whitespace-nowrap" data-label="End of turn">
                        {formatMs(question?.end_of_turn_delay_ms)}
                      </td>
                      <td className="px-3 py-2 text-right whitespace-nowrap" data-label="LLM first token">
                        {formatMs(turn.llm_ttft_ms)}
                      </td>
                      <td className="px-3 py-2 text-right whitespace-nowrap" data-label="TTS first audio">
                        {formatMs(turn.tts_ttfb_ms)}
                      </td>
                      <td className="px-3 py-2 text-right font-medium whitespace-nowrap" data-label="Total">
                        {formatMs(turn.e2e_latency_ms)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <p className="mt-2 text-xs text-ink-3">
          Total is the time from the caller finishing speaking to the agent starting to reply. The greeting has
          no total because nobody spoke before it.
        </p>
      </div>
      <div>
        <h3 className="mb-2 text-sm font-semibold">Usage</h3>
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {usage.map(([label, value]) => (
            <div key={label} className="rounded-control border border-line px-3 py-2.5">
              <dt className="text-xs text-ink-3">{label}</dt>
              <dd className="mt-0.5 font-medium tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}

type Rows = [string, string][];
type RecordedConfig = NonNullable<CallDetail["config"]>;

function DefinitionRows({ rows }: { rows: Rows }) {
  return (
    <dl className="divide-y divide-line">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-6 px-5 py-3 text-sm">
          <dt className="shrink-0 text-ink-3">{label}</dt>
          <dd className="text-right font-mono text-[13px] break-words whitespace-pre-line text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function SectionTitle({ children }: { children: ReactNode }) {
  return (
    <h3 className="border-y border-line bg-subtle px-5 py-2 text-xs font-semibold tracking-wide text-ink-3 uppercase">
      {children}
    </h3>
  );
}

const joined = (...parts: (string | number | null | undefined)[]) =>
  parts.filter((part) => part !== null && part !== undefined && part !== "").join(" · ") || "—";

function configRows(config: RecordedConfig): Rows {
  const { stt, tts, turn_handling: turn } = config;
  const llm = config.llm
    .map((m, i) =>
      joined(
        `${i + 1}. ${m.provider} ${m.model}`,
        m.temperature !== null && m.temperature !== undefined ? `temperature ${m.temperature}` : null,
        m.thinking_level ? `thinking ${m.thinking_level}` : null,
        m.thinking_budget !== null && m.thinking_budget !== undefined ? `thinking budget ${m.thinking_budget}` : null,
      ),
    )
    .join("\n");
  const turnSettings = [
    turn.turn_detection && `turn detection ${turn.turn_detection}`,
    turn.endpointing_min_delay !== null && `endpointing min ${turn.endpointing_min_delay}s`,
    turn.endpointing_max_delay !== null && `endpointing max ${turn.endpointing_max_delay}s`,
    turn.interruption_mode && `interruptions ${turn.interruption_mode}`,
    turn.interruption_min_duration !== null && `interruption min ${turn.interruption_min_duration}s`,
    turn.preemptive_generation !== null && `preemptive generation ${turn.preemptive_generation ? "on" : "off"}`,
  ].filter(Boolean);
  return [
    ["Speech-to-text", joined(stt.provider, stt.model, stt.language)],
    [
      "STT connection",
      stt.connect_timeout_seconds === null && stt.max_retries === null
        ? "LiveKit defaults"
        : joined(
            stt.connect_timeout_seconds !== null ? `${stt.connect_timeout_seconds}s per attempt` : null,
            stt.max_retries !== null ? `${stt.max_retries} retries` : null,
          ),
    ],
    [config.llm.length > 1 ? "Language models (in order)" : "Language model", llm],
    ...(config.llm.length > 1
      ? ([["Per-model timeout", config.llm_attempt_timeout_seconds !== null ? `${config.llm_attempt_timeout_seconds}s` : "LiveKit default"]] as Rows)
      : []),
    ["Text-to-speech", joined(tts.provider, tts.model)],
    ["Turn handling", turnSettings.length ? turnSettings.join("\n") : "LiveKit defaults"],
    ["Greeting", config.greeting ?? "None (waits for the caller)"],
    ["STT failure message", config.stt_failure_message ?? "None"],
    ["Tools", config.tools.length ? config.tools.join(", ") : "None"],
    ["Timezone", config.timezone ?? "—"],
    ["Recording", config.recording_enabled ? "On" : "Off"],
  ];
}

function Configuration({ call }: { call: CallDetail }) {
  const callRows: Rows = [
    ["Speech-to-text used", joined(call.stt_provider, call.stt_model)],
    ["Language model that answered", joined(call.llm_provider, call.llm_model)],
    ["Text-to-speech used", joined(call.tts_provider, call.tts_model)],
    ["Agent", call.agent_name ? `${call.agent_name} · ${agentVersionLabel(call)}` : "—"],
    ["Channel", humanize(call.channel)],
    ["Participant", call.participant_identity ?? "—"],
    ["Room", call.room_name],
    ["Created", formatDateTime(call.created_at)],
    ["Ended", formatDateTime(call.ended_at)],
    ["Analysis", `${humanize(call.analysis_status)}${call.analysis_attempts ? ` (${call.analysis_attempts} attempt${call.analysis_attempts > 1 ? "s" : ""})` : ""}`],
  ];
  const config = call.config;
  return (
    <div>
      <SectionTitle>This call</SectionTitle>
      <DefinitionRows rows={callRows} />
      <SectionTitle>Agent configuration</SectionTitle>
      {config ? (
        <>
          <DefinitionRows rows={configRows(config)} />
          <details className="group border-t border-line px-5 py-3 text-sm">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-4">
              <span className="text-ink-3">Prompt</span>
              <span className="font-mono text-[13px] text-ink-2" title={config.prompt_sha256}>
                fingerprint {config.prompt_sha256.slice(0, 12)} · <span className="text-accent group-open:hidden">show</span>
                <span className="hidden text-accent group-open:inline">hide</span>
              </span>
            </summary>
            <pre className="mt-3 max-h-96 overflow-auto rounded-control bg-subtle p-3 font-mono text-[12.5px] leading-relaxed whitespace-pre-wrap text-ink">
              {config.prompt}
            </pre>
          </details>
        </>
      ) : (
        <p className="px-5 py-4 text-sm text-ink-3">
          Not recorded: this call was made before agent configurations were captured.
        </p>
      )}
    </div>
  );
}
