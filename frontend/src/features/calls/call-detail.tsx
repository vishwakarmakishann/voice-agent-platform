"use client";

import { ArrowLeft, Wrench } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Badge, Button, Card, CardHeader, cx, ErrorNotice, Spinner, StatusBadge } from "@/components/ui";
import { api, type CallDetail, type Schemas, unwrap } from "@/lib/api/client";
import { formatDateTime, formatDuration, formatMs, formatNumber, humanize } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

type Turn = Schemas["TurnOut"];
type ToolCall = Schemas["ToolCallOut"];

export function CallDetailView({ callId }: { callId: string }) {
  const call = useAsync(
    async () => unwrap(await api.GET("/api/calls/{call_id}", { params: { path: { call_id: callId } } })),
    callId,
  );

  return (
    <div className="mx-auto max-w-6xl">
      <Link href="/calls" className="mb-4 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-900">
        <ArrowLeft className="size-4" aria-hidden /> All calls
      </Link>
      {call.error && <ErrorNotice error={call.error} onRetry={call.reload} />}
      {call.loading && !call.data && <Spinner />}
      {call.data && <CallBody call={call.data} onChange={call.reload} />}
    </div>
  );
}

function CallBody({ call, onChange }: { call: CallDetail; onChange: () => void }) {
  const { isAdmin } = useAuth();
  const [actionError, setActionError] = useState<Error>();
  const [busy, setBusy] = useState(false);
  const path = { params: { path: { call_id: call.id } } };

  async function run(action: () => Promise<{ response: Response; error?: unknown }>) {
    setBusy(true);
    setActionError(undefined);
    try {
      unwrap(await action());
      onChange();
    } catch (err) {
      setActionError(err instanceof Error ? err : new Error("Action failed"));
    } finally {
      setBusy(false);
    }
  }

  const deleteCall = () => {
    if (window.confirm("Delete this call? It can be restored from the deleted calls list.")) {
      void run(() => api.DELETE("/api/calls/{call_id}", path));
    }
  };

  return (
    <>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">
            Call on {formatDateTime(call.started_at ?? call.created_at)}
          </h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-slate-500">
            <StatusBadge value={call.status} />
            {call.deleted_at && <Badge tone="red">deleted</Badge>}
            <span>{humanize(call.end_reason)}</span>
            <span aria-hidden>·</span>
            <span className="font-mono text-xs">{call.id}</span>
          </div>
        </div>
        {isAdmin && (
          <div className="flex gap-2">
            <Button
              variant="secondary"
              disabled={busy || call.status === "in_progress" || call.status === "pending"}
              onClick={() => void run(() => api.POST("/api/calls/{call_id}/reanalyze", path))}
            >
              Re-run analysis
            </Button>
            {call.deleted_at ? (
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => void run(() => api.POST("/api/calls/{call_id}/restore", path))}
              >
                Restore
              </Button>
            ) : (
              <Button variant="danger" disabled={busy} onClick={deleteCall}>
                Delete
              </Button>
            )}
          </div>
        )}
      </header>
      {actionError && (
        <div className="mb-4">
          <ErrorNotice error={actionError} />
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <div className="space-y-4">
          {call.has_recording && (
            <Card className="p-4">
              <audio controls preload="metadata" src={`/api/calls/${call.id}/recording`} className="w-full">
                <track kind="captions" />
              </audio>
            </Card>
          )}
          <Analysis call={call} />
          <Timeline turns={call.turns} tools={call.tool_calls} />
        </div>
        <div className="space-y-4">
          <Facts call={call} />
          {call.errors.length > 0 && (
            <Card>
              <CardHeader title={`Errors (${call.errors.length})`} />
              <ul className="divide-y divide-slate-100 text-sm">
                {call.errors.map((error) => (
                  <li key={error.id} className="px-5 py-3">
                    <div className="flex items-center gap-2">
                      <Badge tone={error.recoverable ? "amber" : "red"}>{error.source}</Badge>
                      <span className="text-xs text-slate-500">{formatDateTime(error.created_at)}</span>
                    </div>
                    <p className="mt-1 text-xs break-words text-slate-700">{error.message}</p>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}

function Analysis({ call }: { call: CallDetail }) {
  if (call.analysis_status !== "completed") {
    const messages: Record<string, string> = {
      not_requested: "Analysis runs when the call ends.",
      pending: "Analysis is queued.",
      running: "Analysis is running.",
      failed: `Analysis failed: ${call.analysis_error ?? "unknown error"}`,
      skipped: "Nothing to analyze: the caller did not speak.",
    };
    return (
      <Card>
        <CardHeader title="Analysis" />
        <p className="px-5 py-4 text-sm text-slate-500">{messages[call.analysis_status]}</p>
      </Card>
    );
  }
  return (
    <Card>
      <CardHeader title="Analysis" />
      <div className="space-y-3 px-5 py-4 text-sm">
        <p className="text-slate-800">{call.summary}</p>
        <div className="flex flex-wrap gap-4 text-xs text-slate-500">
          <span>
            Resolution <StatusBadge value={call.resolution} />
          </span>
          <span>
            Satisfaction <StatusBadge value={call.satisfaction} />
          </span>
          <span>
            Sentiment <StatusBadge value={call.sentiment} />
          </span>
        </div>
        {call.resolution_notes && <p className="text-slate-600">{call.resolution_notes}</p>}
      </div>
    </Card>
  );
}

function LatencyChips({ turn }: { turn: Turn }) {
  const chips = [
    ["STT", turn.transcription_delay_ms],
    ["End of turn", turn.end_of_turn_delay_ms],
    ["LLM", turn.llm_ttft_ms],
    ["TTS", turn.tts_ttfb_ms],
    ["Total", turn.e2e_latency_ms],
  ] as const;
  const present = chips.filter(([, value]) => value != null);
  if (present.length === 0) return null;
  return (
    <div className="mt-1.5 flex flex-wrap gap-1.5">
      {present.map(([label, value]) => (
        <span key={label} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">
          {label} {formatMs(value)}
        </span>
      ))}
    </div>
  );
}

function Timeline({ turns, tools }: { turns: Turn[]; tools: ToolCall[] }) {
  return (
    <Card>
      <CardHeader title="Conversation" />
      {turns.length === 0 ? (
        <p className="px-5 py-4 text-sm text-slate-400">No conversation was recorded.</p>
      ) : (
        <ol className="divide-y divide-slate-100">
          {turns.map((turn) => (
            <li key={turn.position} className="px-5 py-3">
              <div className="flex items-baseline gap-2">
                <span
                  className={cx(
                    "text-xs font-semibold uppercase",
                    turn.role === "user" ? "text-brand-700" : "text-slate-500",
                  )}
                >
                  {turn.role === "user" ? "Caller" : "Agent"}
                </span>
                {turn.offset_ms != null && (
                  <span className="font-mono text-xs text-slate-400">{formatDuration(turn.offset_ms)}</span>
                )}
                {turn.interrupted && <Badge tone="amber">interrupted</Badge>}
              </div>
              <p className="mt-1 text-sm text-slate-800">{turn.text}</p>
              <LatencyChips turn={turn} />
              {tools
                .filter((tool) => tool.after_position === turn.position)
                .map((tool) => (
                  <ToolCallRow key={tool.id} tool={tool} />
                ))}
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

function ToolCallRow({ tool }: { tool: ToolCall }) {
  return (
    <details className="mt-2 rounded-md bg-slate-50 px-3 py-2 text-xs ring-1 ring-slate-200">
      <summary className="flex cursor-pointer items-center gap-2">
        <Wrench className="size-3.5 text-slate-400" aria-hidden />
        <span className="font-mono">{tool.name}</span>
        {tool.is_error && <Badge tone="red">error</Badge>}
      </summary>
      <dl className="mt-2 space-y-1 font-mono break-words text-slate-600">
        <dt className="text-slate-400">arguments</dt>
        <dd>{JSON.stringify(tool.arguments)}</dd>
        <dt className="text-slate-400">output</dt>
        <dd>{tool.output ?? "—"}</dd>
      </dl>
    </details>
  );
}

function Facts({ call }: { call: CallDetail }) {
  const rows: [string, string][] = [
    ["Duration", formatDuration(call.duration_ms)],
    ["Channel", humanize(call.channel)],
    ["Participant", call.participant_identity ?? "—"],
    ["Turns", formatNumber(call.turn_count)],
    ["Avg latency", formatMs(call.avg_e2e_latency_ms)],
    ["Speech-to-text", [call.stt_provider, call.stt_model].filter(Boolean).join(" · ") || "—"],
    ["Language model", [call.llm_provider, call.llm_model].filter(Boolean).join(" · ") || "—"],
    ["Text-to-speech", [call.tts_provider, call.tts_model].filter(Boolean).join(" · ") || "—"],
    ["LLM tokens in / out", `${formatNumber(call.llm_input_tokens)} / ${formatNumber(call.llm_output_tokens)}`],
    ["TTS characters", formatNumber(call.tts_characters)],
    ["STT audio", call.stt_audio_seconds == null ? "—" : `${call.stt_audio_seconds.toFixed(1)} s`],
  ];
  return (
    <Card>
      <CardHeader title="Details" />
      <dl className="divide-y divide-slate-100 text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="flex justify-between gap-4 px-5 py-2">
            <dt className="text-slate-500">{label}</dt>
            <dd className="text-right break-all text-slate-900">{value}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
