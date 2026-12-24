/**
 * Custom room events published by the agent on the `app.events` topic (protocol version 1).
 * Mirror of backend/src/voice_platform/agent/events.py. Transcripts and chat use LiveKit's
 * built-in `lk.transcription` / `lk.chat` streams and are not part of this protocol.
 */
export const APP_EVENTS_TOPIC = "app.events";
export const CHAT_TOPIC = "lk.chat";

export type ToolCallEvent = {
  v: 1;
  type: "tool_call";
  name: string;
  arguments: unknown;
  output: string | null;
  is_error: boolean;
};

export type ErrorEvent = {
  v: 1;
  type: "error";
  source: string;
  message: string;
  recoverable: boolean;
};

export type AppEvent = ToolCallEvent | ErrorEvent;

/** Parse a data packet; returns null for anything that is not a known v1 event. */
export function parseAppEvent(payload: Uint8Array): AppEvent | null {
  try {
    const data: unknown = JSON.parse(new TextDecoder().decode(payload));
    if (!data || typeof data !== "object") return null;
    const event = data as { v?: unknown; type?: unknown };
    if (event.v !== 1) return null;
    if (event.type === "tool_call" || event.type === "error") return data as AppEvent;
    return null;
  } catch {
    return null;
  }
}
