import { describe, expect, it } from "vitest";

import { buildConversation, type LoggedEvent, type Segment } from "../src/features/console/conversation";

function turn(position: number, role: "user" | "assistant", text: string, committedAt: number, receivedAt = committedAt): LoggedEvent {
  return {
    v: 1,
    type: "turn",
    position,
    role,
    text,
    interrupted: false,
    offset_ms: position * 1000,
    transcription_delay_ms: null,
    end_of_turn_delay_ms: null,
    llm_ttft_ms: null,
    tts_ttfb_ms: null,
    e2e_latency_ms: null,
    committed_at_ms: committedAt,
    receivedAt,
  };
}

const segment = (key: string, text: string, fromUser: boolean, timestamp: number, final = false): Segment => ({
  key,
  text,
  fromUser,
  final,
  timestamp,
});

describe("buildConversation", () => {
  it("orders turns by position and places tool calls after the turn they followed", () => {
    const tool: LoggedEvent = { v: 1, type: "tool_call", after_position: 1, name: "get_current_time", arguments: {}, output: "9:00", is_error: false, receivedAt: 5 };
    const rows = buildConversation([turn(2, "assistant", "It is nine.", 20), tool, turn(1, "user", "Time?", 10)], [], []);
    expect(rows.map((r) => r.kind)).toEqual(["turn", "tool", "turn"]);
  });

  it("shows speech in progress until a turn of the same speaker is committed after its latest update", () => {
    const live = [segment("a", "Hello the", false, 100), segment("u", "What is", true, 120)];
    expect(buildConversation([], [], live).map((r) => r.kind)).toEqual(["live", "live"]);

    // The agent's turn covers the agent segment only; the user's segment is still in progress.
    const rows = buildConversation([turn(1, "assistant", "Hello there.", 150)], [], live);
    expect(rows.map((r) => (r.kind === "live" ? `live:${r.fromUser ? "user" : "agent"}` : r.kind))).toEqual(["turn", "live:user"]);
  });

  it("never shows final segments: a complete utterance comes from its finished turn", () => {
    // LiveKit re-sends the caller's final transcript after the turn is recorded (later timestamp).
    const rows = buildConversation([turn(1, "user", "What is your name?", 100)], [], [segment("u", "What is your name?", true, 140, true)]);
    expect(rows.map((r) => r.kind)).toEqual(["turn"]);
  });

  it("keeps showing a segment that was updated after the last commit (reply continued after a tool call)", () => {
    const rows = buildConversation([turn(1, "assistant", "Let me check.", 150)], [], [segment("a", "Let me check. It is nine.", false, 160)]);
    expect(rows.map((r) => r.kind)).toEqual(["turn", "live"]);
  });

  it("reconciles typed messages one-to-one, in order, including repeated text", () => {
    const pending = [
      { id: "p1", text: "hi", sentAt: 10 },
      { id: "p2", text: "hi", sentAt: 11 },
    ];
    const rows = buildConversation([turn(1, "user", "hi", 15, 15)], pending, []);
    expect(rows.filter((r) => r.kind === "pending").map((r) => r.key)).toEqual(["p2"]);
  });
  it("collapses a retry loop of identical errors into one row that shows the latest outcome", () => {
    const error = (recoverable: boolean, receivedAt: number): LoggedEvent => ({
      v: 1,
      type: "error",
      after_position: 1,
      source: "stt",
      message: "failed to connect to deepgram",
      recoverable,
      receivedAt,
    });
    const other: LoggedEvent = { v: 1, type: "error", after_position: 1, source: "tts", message: "timeout", recoverable: true, receivedAt: 9 };
    const rows = buildConversation([turn(1, "assistant", "Hi!", 1), error(true, 2), error(true, 3), error(false, 4), other], [], []);
    const errors = rows.filter((r) => r.kind === "error");
    expect(errors).toHaveLength(2);
    expect(errors[0]).toMatchObject({ key: "error-1-0", count: 3, error: { recoverable: false } });
    expect(errors[1]).toMatchObject({ count: 1, error: { source: "tts" } });
  });
});
