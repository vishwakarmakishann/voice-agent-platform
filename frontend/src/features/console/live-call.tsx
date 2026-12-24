"use client";

import {
  BarVisualizer,
  TrackToggle,
  useConnectionState,
  useDataChannel,
  useLocalParticipant,
  useRoomContext,
  useTranscriptions,
  useVoiceAssistant,
} from "@livekit/components-react";
import { ConnectionState, Track } from "livekit-client";
import { PhoneOff, Send, Wrench } from "lucide-react";
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";

import { Badge, Button, Card, CardHeader, cx, inputClass } from "@/components/ui";
import { type AppEvent, APP_EVENTS_TOPIC, CHAT_TOPIC, parseAppEvent } from "@/lib/protocol";

const MAX_MESSAGE_LENGTH = 1000;

const stateLabels: Record<string, string> = {
  disconnected: "Disconnected",
  connecting: "Connecting",
  initializing: "Starting",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
};

export function LiveCall() {
  const room = useRoomContext();
  const connection = useConnectionState();
  const { state, audioTrack } = useVoiceAssistant();
  const { localParticipant } = useLocalParticipant();
  const transcriptions = useTranscriptions();
  const [events, setEvents] = useState<(AppEvent & { at: number })[]>([]);
  const [draft, setDraft] = useState("");
  // Typed messages go to the agent on lk.chat and are not echoed back as transcripts, so the
  // console keeps its own copy to show them in the conversation.
  const [typed, setTyped] = useState<{ id: string; text: string; at: number }[]>([]);
  const bottomRef = useRef<HTMLDivElement>(null);

  useDataChannel(APP_EVENTS_TOPIC, (message) => {
    const event = parseAppEvent(message.payload);
    if (event) setEvents((prev) => [...prev, { ...event, at: Date.now() }]);
  });

  const lines = useMemo(
    () =>
      [
        ...transcriptions
          .filter((t) => t.text.trim())
          .map((t) => ({
            id: t.streamInfo.id,
            text: t.text,
            fromUser: t.participantInfo.identity === localParticipant.identity,
            at: t.streamInfo.timestamp,
          })),
        ...typed.map((t) => ({ ...t, fromUser: true })),
      ].sort((a, b) => a.at - b.at),
    [transcriptions, typed, localParticipant.identity],
  );

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [lines.length, events.length]);

  async function sendMessage(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setDraft("");
    await localParticipant.sendText(text, { topic: CHAT_TOPIC });
    setTyped((prev) => [...prev, { id: crypto.randomUUID(), text, at: Date.now() }]);
  }

  const connected = connection === ConnectionState.Connected;
  const errors = events.filter((e) => e.type === "error");

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_18rem]">
      <Card className="flex min-h-[32rem] flex-col">
        <CardHeader
          title="Conversation"
          action={<Badge tone={connected ? "green" : "amber"}>{stateLabels[state] ?? state}</Badge>}
        />
        <div className="flex-1 space-y-3 overflow-y-auto px-5 py-4" aria-live="polite">
          {lines.length === 0 && (
            <p className="text-sm text-slate-400">The conversation will appear here.</p>
          )}
          {lines.map((line) => (
            <div key={line.id} className={cx("flex", line.fromUser && "justify-end")}>
              <p
                className={cx(
                  "max-w-[80%] rounded-lg px-3 py-2 text-sm",
                  line.fromUser ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-900",
                )}
              >
                {line.text}
              </p>
            </div>
          ))}
          <div ref={bottomRef} />
        </div>
        <form onSubmit={sendMessage} className="flex gap-2 border-t border-slate-200 p-3">
          <label htmlFor="message" className="sr-only">
            Message
          </label>
          <input
            id="message"
            value={draft}
            maxLength={MAX_MESSAGE_LENGTH}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Type a message instead of speaking…"
            disabled={!connected}
            className={inputClass}
          />
          <Button type="submit" disabled={!connected || !draft.trim()} aria-label="Send message">
            <Send className="size-4" aria-hidden />
          </Button>
        </form>
      </Card>

      <div className="space-y-4">
        <Card className="p-5">
          <div className="h-24 text-brand-500">
            <BarVisualizer state={state} trackRef={audioTrack} barCount={7} className="h-full w-full" />
          </div>
          <div className="mt-4 flex gap-2">
            <TrackToggle
              source={Track.Source.Microphone}
              className="flex-1 rounded-md bg-white px-3 py-2 text-sm font-medium text-slate-700 ring-1 ring-slate-300 hover:bg-slate-50"
            >
              Mic
            </TrackToggle>
            <Button variant="danger" className="flex-1" onClick={() => void room.disconnect()}>
              <PhoneOff className="size-4" aria-hidden /> End
            </Button>
          </div>
        </Card>

        <Card>
          <CardHeader title="Tool calls" />
          <ul className="divide-y divide-slate-100 text-sm">
            {events.filter((e) => e.type === "tool_call").length === 0 && (
              <li className="px-5 py-3 text-slate-400">None yet</li>
            )}
            {events.map((event) =>
              event.type === "tool_call" ? (
                <li key={event.at} className="flex items-center gap-2 px-5 py-2.5">
                  <Wrench className="size-3.5 text-slate-400" aria-hidden />
                  <span className="font-mono text-xs">{event.name}</span>
                  {event.is_error && <Badge tone="red">error</Badge>}
                </li>
              ) : null,
            )}
          </ul>
        </Card>

        {errors.length > 0 && (
          <Card>
            <CardHeader title="Pipeline errors" />
            <ul className="divide-y divide-slate-100 text-sm">
              {errors.map((event) =>
                event.type === "error" ? (
                  <li key={event.at} className="px-5 py-2.5">
                    <Badge tone={event.recoverable ? "amber" : "red"}>{event.source}</Badge>
                    <p className="mt-1 text-xs break-words text-slate-600">{event.message}</p>
                  </li>
                ) : null,
              )}
            </ul>
          </Card>
        )}
      </div>
    </div>
  );
}
