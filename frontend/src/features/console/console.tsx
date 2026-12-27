"use client";

import {
  BarVisualizer,
  useConnectionState,
  useLocalParticipant,
  useRoomContext,
  useVoiceAssistant,
} from "@livekit/components-react";
import { ConnectionState } from "livekit-client";
import { ArrowUp, Mic, MicOff, Phone, PhoneOff, TriangleAlert, Wrench } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { Badge, Card, cx, ErrorNotice, inputClass, Spinner } from "@/components/ui";
import { type ConsoleTarget, readConsoleTarget, writeConsoleTarget } from "@/features/agents/console-target";
import { type AgentSummary, api, unwrap } from "@/lib/api/client";
import { errorOutcome, errorSourceLabel } from "@/lib/errors";
import { formatClock, formatMs, formatTimeOfDay } from "@/lib/format";
import { CHAT_TOPIC } from "@/lib/protocol";
import { useAsync } from "@/lib/use-async";

import { useCall } from "./call-provider";
import { buildConversation, type Pending, type Row, type Segment } from "./conversation";
import { SidePanel } from "./side-panel";
import { SEGMENT_ATTRIBUTE } from "./transcription-streams";
import { useTranscriptionStreams } from "./use-transcription-streams";

const MAX_MESSAGE_LENGTH = 1000;
const FINAL_ATTRIBUTE = "lk.transcription_final";

const AGENT_STATE_LABELS: Record<string, string> = {
  connecting: "Connecting",
  initializing: "Starting",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
};

/**
 * Speech still in progress, from LiveKit's transcription stream (one entry per segment).
 * `timestamp` is when the segment's latest update was sent, by the agent worker's clock.
 */
function useLiveSegments(localIdentity: string): Segment[] {
  const transcriptions = useTranscriptionStreams();
  return useMemo(
    () =>
      transcriptions
        .filter((t) => t.text.trim())
        .map((t) => ({
          key: t.streamInfo.attributes?.[SEGMENT_ATTRIBUTE] ?? t.streamInfo.id,
          text: t.text.trim(),
          fromUser: t.participantInfo.identity === localIdentity,
          final: t.streamInfo.attributes?.[FINAL_ATTRIBUTE] === "true",
          timestamp: t.streamInfo.timestamp,
        })),
    [transcriptions, localIdentity],
  );
}

function AgentPicker({
  agents,
  selected,
  draft,
  onChoose,
}: {
  agents: AgentSummary[];
  selected: AgentSummary | undefined;
  draft: boolean;
  onChoose: (target: ConsoleTarget) => void;
}) {
  const { canManage } = useAuth();
  if (agents.length === 0) {
    return (
      <p className="text-sm text-ink-3">
        This organization has no agents yet.{" "}
        {canManage ? (
          <Link href="/agents" className="font-medium text-accent hover:underline">
            Create one
          </Link>
        ) : (
          "Ask an owner or admin to create one."
        )}
      </p>
    );
  }
  const unpublished = selected && selected.published_version_number === null && !draft;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
      <label htmlFor="console-agent" className="text-ink-3">
        Agent
      </label>
      <select
        id="console-agent"
        value={selected?.id ?? ""}
        onChange={(e) => onChoose({ agentId: e.target.value, draft: false })}
        className={`${inputClass} w-auto py-1.5`}
      >
        {agents.map((agent) => (
          <option key={agent.id} value={agent.id}>
            {agent.name}
            {agent.published_version_number !== null ? ` · v${agent.published_version_number}` : " · not published"}
          </option>
        ))}
      </select>
      {canManage && selected?.has_draft && (
        <label className="flex items-center gap-2 text-ink-2">
          <input
            type="checkbox"
            checked={draft}
            onChange={(e) => onChoose({ agentId: selected.id, draft: e.target.checked })}
            className="size-4 accent-[var(--color-accent)]"
          />
          Test unpublished draft
        </label>
      )}
      {unpublished && (
        <span className="text-warn">
          Not published yet{canManage ? ": test its draft, or publish it on the " : "."}
          {canManage && (
            <Link href={`/agents/${selected.id}`} className="font-medium text-accent hover:underline">
              Agents page
            </Link>
          )}
        </span>
      )}
    </div>
  );
}

export function Console() {
  const { phase, events, error, start, clearError } = useCall();
  const { membership, canManage } = useAuth();
  const organizationId = membership?.organization.id ?? "";
  const agents = useAsync(async () => unwrap(await api.GET("/api/agents")), `agents:${organizationId}`);
  const [target, setTarget] = useState<ConsoleTarget | null>(() => readConsoleTarget(organizationId));
  const agentList = agents.data ?? [];
  const selected =
    agentList.find((a) => a.id === target?.agentId) ??
    agentList.find((a) => a.published_version_number !== null) ??
    agentList[0];
  const testDraft = Boolean(canManage && target?.draft && selected?.has_draft && target.agentId === selected.id);
  const callable = Boolean(selected && (testDraft || selected.published_version_number !== null));
  const [calling, setCalling] = useState<{ name: string; draft: boolean }>();

  function choose(next: ConsoleTarget) {
    setTarget(next);
    writeConsoleTarget(organizationId, next);
  }
  const room = useRoomContext();
  const connection = useConnectionState();
  const { state: agentState, audioTrack } = useVoiceAssistant();
  const { localParticipant, isMicrophoneEnabled } = useLocalParticipant();
  const segments = useLiveSegments(localParticipant.identity);
  const [pending, setPending] = useState<Pending[]>([]);
  const [draft, setDraft] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  const connected = phase === "live" && connection === ConnectionState.Connected;
  const rows = useMemo(() => buildConversation(events, pending, segments), [events, pending, segments]);

  const thinking = connected && agentState === "thinking";

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [rows.length, thinking]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || !connected) return;
    setDraft("");
    setPending((prev) => [...prev, { id: crypto.randomUUID(), text, sentAt: Date.now() }]);
    await localParticipant.sendText(text, { topic: CHAT_TOPIC });
  }

  async function startCall() {
    if (!selected || !callable) return;
    setPending([]);
    setCalling({ name: selected.name, draft: testDraft });
    await start({ agent_id: selected.id, draft: testDraft });
  }

  const inCall = phase === "live" || phase === "starting";
  const status = phase === "live" ? "Live call" : phase === "ended" ? "Call ended" : "New call";
  const title =
    calling && (phase === "live" || phase === "ended")
      ? `${status} · ${calling.name}${calling.draft ? " (draft)" : ""}`
      : status;

  return (
    <div className="flex h-full flex-col gap-4 lg:flex-row lg:gap-5">
      {/* Phones: during a call the conversation fills the screen. */}
      <Card
        className={cx(
          "flex min-w-0 flex-col overflow-hidden lg:min-h-[28rem] lg:flex-1",
          inCall ? "min-h-0 flex-1" : "shrink-0",
        )}
      >
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3 lg:px-6 lg:py-4">
          <h1 className="min-w-0 truncate text-base font-semibold lg:text-lg">{title}</h1>
          <Badge tone={connected ? "good" : "neutral"}>
            <span className={cx("size-1.5 rounded-full", connected ? "bg-good" : "bg-ink-4")} />
            {connected
              ? (AGENT_STATE_LABELS[agentState] ?? "Connected")
              : phase === "starting" || phase === "live"
                ? "Connecting"
                : phase === "ended"
                  ? "Ended"
                  : "Standby"}
          </Badge>
        </div>

        {inCall && (
          // Phones only: the live panel (with its visualizer) is hidden during a call.
          <div className="flex h-12 items-center justify-center border-b border-line text-accent lg:hidden">
            <BarVisualizer state={agentState} trackRef={audioTrack} barCount={7} className="h-8 w-40" />
          </div>
        )}

        {!inCall && (
          <div className="border-b border-line px-4 py-3 lg:px-6">
            {agents.error ? (
              <ErrorNotice error={agents.error} onRetry={agents.reload} />
            ) : agents.data ? (
              <AgentPicker agents={agentList} selected={selected} draft={testDraft} onChoose={choose} />
            ) : (
              <Spinner label="Loading agents" />
            )}
          </div>
        )}

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 lg:px-6 lg:py-5" aria-live="polite">
          {error && (
            <div className="mb-4">
              <ErrorNotice error={error} onDismiss={clearError} />
            </div>
          )}
          {rows.length === 0 && !thinking ? (
            <div className="flex h-full flex-col items-center justify-center gap-3 py-4 text-center lg:py-0">
              <span className="flex size-14 items-center justify-center rounded-full bg-subtle">
                <Mic className="size-6 text-ink-3" aria-hidden />
              </span>
              <p className="text-[17px] font-medium text-ink">
                {phase === "live" ? "Connected. Say hello." : selected ? `Talk to ${selected.name}` : "Talk to your voice agent"}
              </p>
              <p className="max-w-sm text-sm text-ink-3">
                {phase === "live"
                  ? "Speak naturally, or type a message below."
                  : "Start a call to speak with the agent from your browser. Every call is recorded and appears in Call History."}
              </p>
            </div>
          ) : (
            <ol className="mx-auto max-w-3xl space-y-4">
              {rows.map((row) => (
                <ConversationRow key={row.key} row={row} />
              ))}
              {thinking && (
                <li className="flex">
                  <span className="flex items-center gap-1 rounded-[18px] bg-subtle px-4 py-3" aria-label="Agent is thinking">
                    {[0, 150, 300].map((delay) => (
                      <span
                        key={delay}
                        className="size-1.5 animate-bounce rounded-full bg-ink-4"
                        style={{ animationDelay: `${delay}ms` }}
                      />
                    ))}
                  </span>
                </li>
              )}
              {phase === "ended" && (
                <li className="flex items-center gap-3 pt-2 text-xs text-ink-3">
                  <span className="h-px flex-1 bg-line" />
                  Call ended
                  <span className="h-px flex-1 bg-line" />
                </li>
              )}
              <div ref={bottomRef} />
            </ol>
          )}
        </div>

        {phase === "live" ? (
          <form onSubmit={send} className="flex items-center gap-2 border-t border-line px-3 py-3 lg:gap-3 lg:px-6 lg:py-4">
            <div className="relative min-w-0 flex-1">
              <label htmlFor="message" className="sr-only">
                Message
              </label>
              <input
                id="message"
                value={draft}
                maxLength={MAX_MESSAGE_LENGTH}
                onChange={(e) => setDraft(e.target.value)}
                placeholder={connected ? "Type a message…" : "Connecting…"}
                disabled={!connected}
                enterKeyHint="send"
                className="w-full rounded-full border border-line-strong bg-surface py-3 pr-14 pl-5 text-base placeholder:text-ink-4 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none disabled:bg-subtle lg:text-[15px]"
              />
              <button
                type="submit"
                aria-label="Send message"
                disabled={!connected || !draft.trim()}
                className="absolute top-1/2 right-1.5 flex size-9 -translate-y-1/2 items-center justify-center rounded-full bg-ink text-on-ink disabled:bg-line-strong"
              >
                <ArrowUp className="size-4" aria-hidden />
              </button>
            </div>
            <button
              type="button"
              onClick={() => void localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled)}
              aria-label={isMicrophoneEnabled ? "Mute microphone" : "Unmute microphone"}
              aria-pressed={!isMicrophoneEnabled}
              disabled={!connected}
              className={cx(
                "flex size-12 shrink-0 items-center justify-center rounded-full border",
                isMicrophoneEnabled
                  ? "border-line-strong bg-surface text-ink hover:bg-hover"
                  : "border-bad-line bg-bad-subtle text-bad",
              )}
            >
              {isMicrophoneEnabled ? <Mic className="size-5" /> : <MicOff className="size-5" />}
            </button>
            <button
              type="button"
              onClick={() => void room.disconnect()}
              aria-label="End call"
              className="flex size-12 shrink-0 items-center justify-center rounded-full bg-bad-fill text-white hover:opacity-90"
            >
              <PhoneOff className="size-5" />
            </button>
          </form>
        ) : (
          <div className="flex justify-end border-t border-line px-4 py-3 lg:px-6 lg:py-4">
            <button
              type="button"
              onClick={() => void startCall()}
              disabled={phase === "starting" || !callable}
              className="flex h-12 w-full items-center justify-center gap-2 rounded-full bg-ink px-6 text-base font-medium text-on-ink hover:bg-ink-2 disabled:bg-ink-4 lg:w-auto lg:text-sm"
            >
              <Phone className="size-4" aria-hidden />
              {phase === "starting" ? "Starting…" : phase === "ended" ? "New call" : "Start call"}
            </button>
          </div>
        )}
      </Card>

      <SidePanel
        onNewCall={() => void startCall()}
        agentId={selected?.id}
        draft={testDraft}
        // Phones: hidden during a call; after it, the summary comes before the transcript.
        className={cx(inCall && "hidden lg:flex", phase === "ended" && "order-first lg:order-none")}
      />
    </div>
  );
}

function Meta({ children, right }: { children: React.ReactNode; right?: boolean }) {
  return (
    <div className={cx("mb-1 flex items-center gap-2 px-1 text-xs text-ink-3", right && "justify-end")}>
      {children}
    </div>
  );
}

function ConversationRow({ row }: { row: Row }) {
  if (row.kind === "turn") {
    const { turn } = row;
    const fromUser = turn.role === "user";
    return (
      <li className={cx("flex flex-col", fromUser ? "items-end" : "items-start")}>
        <Meta right={fromUser}>
          <span className="font-medium text-ink-2">{fromUser ? "You" : "Agent"}</span>
          {turn.spoken_at_ms != null ? (
            <time
              className="font-mono"
              dateTime={new Date(turn.spoken_at_ms).toISOString()}
              title={turn.offset_ms != null ? `${formatClock(turn.offset_ms)} into the call` : undefined}
            >
              {formatTimeOfDay(turn.spoken_at_ms)}
            </time>
          ) : (
            turn.offset_ms != null && <span className="font-mono">{formatClock(turn.offset_ms)}</span>
          )}
          {turn.interrupted && <Badge tone="warn">interrupted</Badge>}
        </Meta>
        <p
          className={cx(
            "max-w-[85%] rounded-[18px] px-4 py-2.5 text-[15px] leading-relaxed",
            fromUser ? "rounded-br-md bg-accent-fill text-white" : "rounded-bl-md bg-subtle text-ink",
          )}
        >
          {turn.text}
        </p>
        {!fromUser && turn.e2e_latency_ms != null && (
          <span className="mt-1 px-1 text-[11px] text-ink-4" title="Time from you finishing speaking to the agent starting to reply">
            Responded in {formatMs(turn.e2e_latency_ms)}
          </span>
        )}
      </li>
    );
  }
  if (row.kind === "live" || row.kind === "pending") {
    const fromUser = row.kind === "pending" || row.fromUser;
    return (
      <li className={cx("flex flex-col", fromUser ? "items-end" : "items-start")}>
        <Meta right={fromUser}>
          <span className="font-medium text-ink-2">{fromUser ? "You" : "Agent"}</span>
          <span className="italic">{row.kind === "pending" ? "sending…" : "speaking…"}</span>
        </Meta>
        <p
          className={cx(
            "max-w-[85%] rounded-[18px] px-4 py-2.5 text-[15px] leading-relaxed opacity-70",
            fromUser ? "rounded-br-md bg-accent-fill text-white" : "rounded-bl-md bg-subtle text-ink",
          )}
        >
          {row.text}
        </p>
      </li>
    );
  }
  if (row.kind === "tool") {
    const { tool } = row;
    return (
      <li className="flex justify-center">
        <details className="group max-w-xl rounded-full border border-line px-3 py-1 text-xs text-ink-3 open:rounded-control open:bg-subtle">
          <summary className="flex cursor-pointer list-none items-center gap-1.5">
            <Wrench className="size-3" aria-hidden />
            Used <span className="font-mono text-ink-2">{tool.name}</span>
            {tool.is_error && <Badge tone="bad">failed</Badge>}
          </summary>
          <dl className="mt-2 space-y-1 pb-1 font-mono break-words text-ink-2">
            <dt className="text-ink-4">arguments</dt>
            <dd>{JSON.stringify(tool.arguments)}</dd>
            <dt className="text-ink-4">output</dt>
            <dd>{tool.output ?? "—"}</dd>
          </dl>
        </details>
      </li>
    );
  }
  const { error, count } = row;
  return (
    <li className="flex justify-center">
      <span className="inline-flex max-w-xl items-start gap-1.5 rounded-control border border-bad-line bg-bad-subtle px-3 py-1.5 text-xs text-bad">
        <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
        <span>
          <strong>{errorSourceLabel(error.source)}:</strong> {error.message}
          {count > 1 && <span className="ml-1 font-semibold tabular-nums">×{count}</span>}
          <span className="ml-1 text-ink-3">· {errorOutcome(error)}</span>
        </span>
      </span>
    </li>
  );
}
