"use client";

import { BarVisualizer, useConnectionState, useLocalParticipant, useVoiceAssistant } from "@livekit/components-react";
import { ConnectionState } from "livekit-client";
import { ArrowRight, Loader2, Phone, Wrench } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Card, CardHeader, cx, ErrorNotice, StatusBadge } from "@/components/ui";
import { RecordingPlayer } from "@/features/calls/recording-player";
import { api, type CallDetail, unwrap } from "@/lib/api/client";
import { formatClock, formatDateTime, formatDuration, formatMs, humanize } from "@/lib/format";
import type { ToolCallEvent, TurnEvent } from "@/lib/protocol";
import { useAsync } from "@/lib/use-async";

import { useCall } from "./call-provider";
import type { LoggedEvent } from "./conversation";

const AGENT_STATE_LABELS: Record<string, string> = {
  connecting: "Connecting",
  initializing: "Starting",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
};

const END_REASONS: Record<NonNullable<CallDetail["end_reason"]>, string> = {
  caller_hangup: "You hung up",
  agent_hangup: "The agent ended the call",
  error: "Ended by an error",
  system_shutdown: "Interrupted by a server restart",
  abandoned: "The call was never finalized",
  no_agent: "No voice agent joined the call",
};

const POLL_MS = 2000;
const POLL_LIMIT_MS = 120_000;

export function SidePanel({
  onNewCall,
  agentId,
  draft,
  className,
}: {
  onNewCall: () => void;
  /** The agent chosen for the next call (shown before a call). */
  agentId: string | undefined;
  draft: boolean;
  className?: string;
}) {
  const { phase, callId } = useCall();
  return (
    <aside className={cx("flex w-full shrink-0 flex-col gap-4 lg:w-80 lg:gap-5 xl:w-96", className)}>
      {phase === "ended" && callId ? (
        <CallSummary callId={callId} onNewCall={onNewCall} />
      ) : phase === "live" || phase === "starting" ? (
        <LivePanel />
      ) : (
        <>
          {agentId && <AgentOverview key={agentId} agentId={agentId} draft={draft} />}
          <RecentCalls />
        </>
      )}
    </aside>
  );
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: "bad" }) {
  return (
    <div className="rounded-control border border-line px-3 py-2.5">
      <dt className="text-xs text-ink-3">{label}</dt>
      <dd className={cx("mt-0.5 text-[15px] font-semibold tabular-nums", tone === "bad" && "text-bad")}>{value}</dd>
    </div>
  );
}

// ----------------------------------------------------------------- during a call

function useElapsed(since: number | null, running: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);
  return since ? Math.max(0, now - since) : 0;
}

function LivePanel() {
  const { startedAt, events } = useCall();
  const connection = useConnectionState();
  const { state, audioTrack } = useVoiceAssistant();
  const { isMicrophoneEnabled } = useLocalParticipant();
  const connected = connection === ConnectionState.Connected;
  const elapsed = useElapsed(startedAt, connected);

  const turns = events.filter((e): e is TurnEvent & LoggedEvent => e.type === "turn");
  const replies = turns.filter((t) => t.role === "assistant");
  const latencies = replies.map((t) => t.e2e_latency_ms).filter((v): v is number => v != null);
  const average = latencies.length ? latencies.reduce((a, b) => a + b, 0) / latencies.length : null;
  const tools = events.filter((e): e is ToolCallEvent & LoggedEvent => e.type === "tool_call");
  const errors = events.filter((e) => e.type === "error");

  return (
    <>
      <Card className="p-5">
        <div className="flex items-center justify-between">
          <span className="text-sm text-ink-3">{connected ? "In call" : "Connecting…"}</span>
          {!isMicrophoneEnabled && connected && <span className="text-xs font-medium text-bad">Microphone muted</span>}
        </div>
        <p className="mt-1 font-mono text-4xl font-semibold tabular-nums">{formatClock(elapsed)}</p>
        <div className="mt-5 h-20 text-accent">
          <BarVisualizer state={state} trackRef={audioTrack} barCount={9} className="h-full w-full" />
        </div>
        <p className="mt-3 text-center text-sm font-medium text-ink-2">
          {connected ? `Agent is ${(AGENT_STATE_LABELS[state] ?? state).toLowerCase()}` : "Waiting for the agent"}
        </p>
      </Card>

      <Card>
        <CardHeader title="This call" />
        <dl className="grid grid-cols-2 gap-3 p-4">
          <Stat label="Turns" value={String(turns.length)} />
          <Stat label="Avg response" value={formatMs(average)} />
          <Stat label="Last response" value={formatMs(latencies.at(-1))} />
          <Stat label="Errors" value={String(errors.length)} tone={errors.length ? "bad" : undefined} />
        </dl>
      </Card>

      {latencies.length > 0 && (
        <Card>
          <CardHeader title="Response time per reply" />
          <ReplyLatencies values={latencies} />
        </Card>
      )}

      {tools.length > 0 && (
        <Card>
          <CardHeader title="Tools used" />
          <ul className="divide-y divide-line">
            {tools.map((tool, i) => (
              <li key={`${tool.name}-${i}`} className="flex items-center gap-2.5 px-4 py-2.5 text-sm">
                <Wrench className={cx("size-3.5 shrink-0", tool.is_error ? "text-bad" : "text-ink-3")} aria-hidden />
                <span className="min-w-0 flex-1 truncate font-mono text-[13px] text-ink">{tool.name}</span>
                {tool.is_error && <span className="text-xs font-medium text-bad">Failed</span>}
                {tool.duration_ms != null && (
                  <span className="text-xs text-ink-3 tabular-nums">{formatMs(tool.duration_ms)}</span>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  );
}

/**
 * The agent's replies in order, each a bar as long as its response time (one hue; the value is
 * written next to every bar, so the bars are not the only way to read it).
 */
function ReplyLatencies({ values }: { values: number[] }) {
  const max = Math.max(...values);
  return (
    <ol className="space-y-1.5 px-4 py-3">
      {values.map((value, i) => (
        <li key={i} className="flex items-center gap-2 text-xs">
          <span className="w-5 shrink-0 text-right text-ink-4 tabular-nums">{i + 1}</span>
          <span className="h-1.5 flex-1 rounded-full bg-subtle">
            <span
              className="block h-full rounded-full"
              style={{ width: `${Math.max((value / max) * 100, 4)}%`, backgroundColor: "var(--color-chart)" }}
            />
          </span>
          <span className="w-14 shrink-0 text-right text-ink-2 tabular-nums">{formatMs(value)}</span>
        </li>
      ))}
    </ol>
  );
}

// ------------------------------------------------------------------ after a call

function settled(call: CallDetail | undefined): boolean {
  if (!call) return false;
  const callDone = call.status !== "pending" && call.status !== "in_progress";
  const analysisDone = ["completed", "failed", "skipped"].includes(call.analysis_status);
  return callDone && analysisDone;
}

function CallSummary({ callId, onNewCall }: { callId: string; onNewCall: () => void }) {
  const { startedAt, endedAt } = useCall();
  const call = useAsync(
    async () => unwrap(await api.GET("/api/calls/{call_id}", { params: { path: { call_id: callId } } })),
    callId,
  );
  const [timedOut, setTimedOut] = useState(false);
  const done = settled(call.data);
  const { reload } = call;

  // Follow the stored record until the agent has saved the call and the analysis has finished,
  // for at most POLL_LIMIT_MS.
  useEffect(() => {
    if (done || timedOut) return;
    const poll = setInterval(reload, POLL_MS);
    const limit = setTimeout(() => setTimedOut(true), POLL_LIMIT_MS);
    return () => {
      clearInterval(poll);
      clearTimeout(limit);
    };
  }, [done, timedOut, reload]);

  const data = call.data;
  const saving = !data || data.status === "pending" || data.status === "in_progress";
  const localDuration = startedAt && endedAt ? endedAt - startedAt : null;

  return (
    <>
      <Card className="p-5">
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm text-ink-3">Call ended</span>
          {data && !saving && <StatusBadge value={data.status} />}
        </div>
        <p className="mt-1 font-mono text-4xl font-semibold tabular-nums">
          {formatDuration(data?.duration_ms ?? localDuration)}
        </p>
        <p className="mt-2 text-sm text-ink-2">
          {saving ? "Saving the call…" : data.end_reason ? END_REASONS[data.end_reason] : humanize(data.end_reason)}
        </p>
        {data && !saving && (
          <dl className="mt-4 grid grid-cols-2 gap-3">
            <Stat label="Turns" value={String(data.turn_count)} />
            <Stat label="Avg response" value={formatMs(data.avg_e2e_latency_ms)} />
            <Stat label="Tools used" value={String(data.tool_calls.length)} />
            <Stat label="Errors" value={String(data.error_count)} tone={data.error_count ? "bad" : undefined} />
          </dl>
        )}
        <div className="mt-5 flex gap-2">
          <Link
            href={`/calls/${callId}`}
            className="flex flex-1 items-center justify-center gap-1.5 rounded-control border border-line-strong px-3 py-2 text-sm font-medium hover:bg-hover"
          >
            Full details <ArrowRight className="size-4" aria-hidden />
          </Link>
          <button
            type="button"
            onClick={onNewCall}
            className="flex flex-1 items-center justify-center gap-1.5 rounded-control bg-ink px-3 py-2 text-sm font-medium text-on-ink hover:bg-ink-2"
          >
            <Phone className="size-4" aria-hidden /> New call
          </button>
        </div>
      </Card>

      {call.error && !data && <ErrorNotice error={call.error} onRetry={call.reload} />}

      {data?.has_recording && (
        <Card>
          <CardHeader title="Recording" />
          <div className="p-4">
            <RecordingPlayer src={`/api/calls/${callId}/recording`} filename={`call-${callId}.ogg`} />
          </div>
        </Card>
      )}

      {data && !saving && <AnalysisCard call={data} timedOut={timedOut && !done} />}
    </>
  );
}

function AnalysisCard({ call, timedOut }: { call: CallDetail; timedOut: boolean }) {
  let body: React.ReactNode;
  if (call.analysis_status === "completed") {
    body = (
      <div className="space-y-3">
        <p className="text-sm leading-relaxed">{call.summary}</p>
        <div className="flex flex-wrap gap-1.5">
          <StatusBadge value={call.resolution} />
          <StatusBadge value={call.satisfaction} />
          <StatusBadge value={call.sentiment} />
        </div>
        {call.resolution_notes && <p className="text-xs text-ink-3">{call.resolution_notes}</p>}
      </div>
    );
  } else if (call.analysis_status === "skipped") {
    body = <p className="text-sm text-ink-3">Nothing to analyze: you did not say anything.</p>;
  } else if (call.analysis_status === "failed") {
    body = <p className="text-sm text-bad">Analysis failed: {call.analysis_error ?? "unknown error"}</p>;
  } else if (timedOut) {
    body = <p className="text-sm text-ink-3">Analysis is taking longer than usual. Check Call History later.</p>;
  } else {
    body = (
      <p className="flex items-center gap-2 text-sm text-ink-3">
        <Loader2 className="size-4 animate-spin" aria-hidden /> Analyzing the conversation…
      </p>
    );
  }
  return (
    <Card>
      <CardHeader title="Analysis" />
      <div className="p-4">{body}</div>
    </Card>
  );
}

// -------------------------------------------------------------------- no call yet

/** What the next call will use: the agent's version, models, voice and tools. */
function AgentOverview({ agentId, draft }: { agentId: string; draft: boolean }) {
  const agent = useAsync(
    async () => unwrap(await api.GET("/api/agents/{agent_id}", { params: { path: { agent_id: agentId } } })),
    `console-agent:${agentId}`,
  );
  const data = agent.data;
  const definition = data ? (draft ? data.draft?.definition : data.published?.definition) : undefined;
  if (agent.error) return <ErrorNotice error={agent.error} onRetry={agent.reload} />;
  if (!data) return null;
  const [primary, ...fallbacks] = definition?.llm ?? [];
  const toolCount = (definition?.tools?.length ?? 0) + (definition?.custom_tools?.length ?? 0);
  const rows: [string, string][] = definition
    ? [
        ["Speech-to-text", `${definition.stt.model} · ${definition.stt.language}`],
        [
          "Language model",
          primary ? `${primary.model}${fallbacks.length ? ` (+${fallbacks.length} fallback)` : ""}` : "—",
        ],
        ["Voice", definition.tts.model],
        ["Tools", toolCount ? String(toolCount) : "None"],
      ]
    : [];
  return (
    <Card>
      <CardHeader
        title={data.name}
        action={
          <Link href={`/agents/${data.id}`} className="text-sm text-accent hover:underline">
            Open
          </Link>
        }
      />
      <div className="px-4 py-3">
        <p className="mb-3 text-xs text-ink-3">
          {draft
            ? "Calls test the unpublished draft."
            : data.published_version_number !== null
              ? `Calls use version ${data.published_version_number}.`
              : "Not published yet."}
        </p>
        {definition && (
          <dl className="space-y-2 text-sm">
            {rows.map(([label, value]) => (
              <div key={label} className="flex justify-between gap-3">
                <dt className="shrink-0 text-ink-3">{label}</dt>
                <dd className="min-w-0 truncate text-right text-ink-2" title={value}>
                  {value}
                </dd>
              </div>
            ))}
          </dl>
        )}
        {definition?.greeting && (
          <p className="mt-3 border-t border-line pt-3 text-xs text-ink-3">
            Greeting: <span className="text-ink-2">“{definition.greeting}”</span>
          </p>
        )}
      </div>
    </Card>
  );
}

function RecentCalls() {
  const calls = useAsync(
    async () => unwrap(await api.GET("/api/calls", { params: { query: { limit: 6 } } })).items,
    "recent",
  );
  return (
    <Card>
      <CardHeader
        title="Recent calls"
        action={
          <Link href="/calls" className="text-sm text-accent hover:underline">
            View all
          </Link>
        }
      />
      {calls.error && (
        <div className="p-4">
          <ErrorNotice error={calls.error} onRetry={calls.reload} />
        </div>
      )}
      {calls.data?.length === 0 && <p className="px-5 py-6 text-sm text-ink-3">No calls yet. Your calls will appear here.</p>}
      <ul className="divide-y divide-line">
        {calls.data?.map((call) => (
          <li key={call.id}>
            <Link href={`/calls/${call.id}`} className="block px-5 py-3 hover:bg-subtle/70">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium">{formatDateTime(call.started_at ?? call.created_at)}</span>
                <StatusBadge value={call.status} />
              </div>
              <p className="mt-1 line-clamp-2 text-xs text-ink-3">
                {call.summary ?? `${formatDuration(call.duration_ms)} · ${call.turn_count} turns`}
              </p>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}
