"use client";

import { LiveKitRoom, RoomAudioRenderer, useDataChannel } from "@livekit/components-react";
import { ConnectionError, ConnectionErrorReason, Room } from "livekit-client";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";

import { api, type Schemas, type StartCallRequest, unwrap } from "@/lib/api/client";
import { type AppEvent, APP_EVENTS_TOPIC, parseAppEvent } from "@/lib/protocol";
import { useWakeLock } from "@/lib/use-wake-lock";

import type { LoggedEvent } from "./conversation";

type Session = Schemas["StartCallResponse"];

/**
 * A connection attempt that was cancelled on purpose (for example React running effects twice in
 * development, or the user ending the call while connecting) is not a failure.
 */
function isCancelledConnection(error: Error): boolean {
  return error instanceof ConnectionError && error.reason === ConnectionErrorReason.Cancelled;
}

export type CallPhase = "idle" | "starting" | "live" | "ended";

/**
 * How long a call waits for the agent to join before it is ended with an explanation. The API
 * only starts calls while an agent worker is running, so this covers a worker that stopped
 * between the call starting and LiveKit sending it the job.
 */
const AGENT_JOIN_TIMEOUT_MS = 15_000;


type CallContextValue = {
  phase: CallPhase;
  callId: string | null;
  /** Epoch ms when the current call was started (also filters out earlier calls' transcripts). */
  startedAt: number | null;
  /** Epoch ms when the current call ended. */
  endedAt: number | null;
  /** Events of the current call. Kept here so they survive page changes and the end of the call. */
  events: LoggedEvent[];
  error: Error | null;
  start: (request: StartCallRequest) => Promise<void>;
  clearError: () => void;
};

const CallContext = createContext<CallContextValue | null>(null);

export function useCall(): CallContextValue {
  const value = useContext(CallContext);
  if (!value) throw new Error("useCall must be used inside <CallProvider>");
  return value;
}

function EventCollector({ onEvent }: { onEvent: (event: AppEvent) => void }) {
  useDataChannel(APP_EVENTS_TOPIC, (message) => {
    const event = parseAppEvent(message.payload);
    if (event) onEvent(event);
  });
  return null;
}

/**
 * Owns the LiveKit room for the whole signed-in app, so a call keeps running (and its audio
 * keeps playing) while the user navigates between pages.
 */
export function CallProvider({ children }: { children: ReactNode }) {
  const [phase, setPhase] = useState<CallPhase>("idle");
  // One Room object per call, so nothing (transcripts, streams, listeners) carries over between calls.
  const [room, setRoom] = useState(() => new Room());
  const [session, setSession] = useState<Session | null>(null);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [endedAt, setEndedAt] = useState<number | null>(null);
  const [events, setEvents] = useState<LoggedEvent[]>([]);
  const [error, setError] = useState<Error | null>(null);

  const start = useCallback(async (request: StartCallRequest) => {
    setError(null);
    setPhase("starting");
    try {
      const next = unwrap(await api.POST("/api/calls", { body: request }));
      setRoom(new Room());
      setEvents([]);
      setEndedAt(null);
      setSession(next);
      setStartedAt(Date.now());
      setPhase("live");
    } catch (err) {
      setError(err instanceof Error ? err : new Error("Could not start the call"));
      setPhase((p) => (p === "starting" ? "idle" : p));
    }
  }, []);

  const onEvent = useCallback((event: AppEvent) => {
    setEvents((prev) => [...prev, { ...event, receivedAt: Date.now() }]);
  }, []);

  useWakeLock(phase === "live");

  // End a call no agent joined, instead of leaving the caller in silence.
  useEffect(() => {
    if (phase !== "live") return;
    const timer = window.setTimeout(() => {
      const agentJoined = [...room.remoteParticipants.values()].some((p) => p.isAgent);
      if (agentJoined) return;
      setError(new Error("No voice agent joined the call. Check that the agent is running, then try again."));
      void room.disconnect();
    }, AGENT_JOIN_TIMEOUT_MS);
    return () => window.clearTimeout(timer);
  }, [phase, room]);

  const onDisconnected = useCallback(() => {
    setEndedAt(Date.now()); // only read while phase is "ended"; reset when a call starts
    setPhase((p) => (p === "live" ? "ended" : p));
  }, []);

  const value: CallContextValue = {
    phase,
    callId: session?.call_id ?? null,
    startedAt,
    endedAt,
    events,
    error,
    start,
    clearError: () => setError(null),
  };

  return (
    <CallContext.Provider value={value}>
      <LiveKitRoom
        room={room}
        serverUrl={session?.livekit_url}
        token={session?.token}
        connect={phase === "live"}
        audio={phase === "live"}
        video={false}
        onDisconnected={onDisconnected}
        onError={(err) => {
          if (!isCancelledConnection(err)) setError(err);
        }}
        className="contents"
      >
        <RoomAudioRenderer />
        <EventCollector onEvent={onEvent} />
        {children}
      </LiveKitRoom>
    </CallContext.Provider>
  );
}
