/**
 * Custom room events published by the agent on the `app.events` topic (protocol version 1).
 * Mirror of backend/src/voice_platform/agent/events.py; see docs/protocol.md.
 * Speech in progress comes from LiveKit's built-in `lk.transcription` stream, and typed messages
 * are sent on `lk.chat`; neither is part of this protocol.
 */
export const APP_EVENTS_TOPIC = "app.events";
export const CHAT_TOPIC = "lk.chat";

/** A finished conversation turn, exactly as it is stored for the call. */
export type TurnEvent = {
  v: 1;
  type: "turn";
  position: number;
  role: "user" | "assistant";
  text: string;
  interrupted: boolean;
  /** Milliseconds since the agent started the call. */
  offset_ms: number | null;
  transcription_delay_ms: number | null;
  end_of_turn_delay_ms: number | null;
  llm_ttft_ms: number | null;
  tts_ttfb_ms: number | null;
  e2e_latency_ms: number | null;
  /** When the speaker started (epoch ms, agent worker clock); missing from older agents. */
  spoken_at_ms?: number | null;
  /** When the agent committed this turn (epoch ms, agent worker clock). */
  committed_at_ms: number;
};

export type ToolCallEvent = {
  v: 1;
  type: "tool_call";
  /** Position of the last turn before the tool ran. */
  after_position: number;
  name: string;
  arguments: unknown;
  output: string | null;
  is_error: boolean;
  /** HTTP tools only: how long the request took; null for built-in tools. */
  duration_ms?: number | null;
  /** HTTP tools only: the response status, if a response arrived. */
  http_status?: number | null;
};

export type ErrorEvent = {
  v: 1;
  type: "error";
  after_position: number;
  source: string;
  message: string;
  recoverable: boolean;
};

export type AppEvent = TurnEvent | ToolCallEvent | ErrorEvent;

const KNOWN_TYPES = new Set(["turn", "tool_call", "error"]);

/** Parse a data packet; returns null for anything that is not a known v1 event. */
export function parseAppEvent(payload: Uint8Array): AppEvent | null {
  try {
    const data: unknown = JSON.parse(new TextDecoder().decode(payload));
    if (!data || typeof data !== "object") return null;
    const event = data as { v?: unknown; type?: unknown };
    if (event.v !== 1 || typeof event.type !== "string" || !KNOWN_TYPES.has(event.type)) return null;
    return data as AppEvent;
  } catch {
    return null;
  }
}
