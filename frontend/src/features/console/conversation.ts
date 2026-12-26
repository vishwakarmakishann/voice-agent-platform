import type { AppEvent, ErrorEvent, ToolCallEvent, TurnEvent } from "@/lib/protocol";

/** An event of the current call, with the time the browser received it. */
export type LoggedEvent = AppEvent & { receivedAt: number };

export type Row =
  | { kind: "turn"; key: string; turn: TurnEvent & LoggedEvent }
  | { kind: "tool"; key: string; tool: ToolCallEvent }
  | { kind: "error"; key: string; error: ErrorEvent }
  | { kind: "live"; key: string; fromUser: boolean; text: string }
  | { kind: "pending"; key: string; text: string };

/**
 * A transcription segment. `final` is LiveKit's `lk.transcription_final` attribute; `timestamp` is
 * the segment's latest update, by the agent worker's clock.
 */
export type Segment = { key: string; text: string; fromUser: boolean; final: boolean; timestamp: number };

export type Pending = { id: string; text: string; sentAt: number };

/**
 * Builds the conversation:
 * - finished turns (from `turn` events, in position order), each followed by the tool calls and
 *   errors that happened after it;
 * - typed messages not yet recorded by the agent, reconciled one-to-one in sending order;
 * - speech in progress: segments LiveKit has not marked final. A final segment is a complete
 *   utterance, and complete utterances come from the finished turns. A segment that never became
 *   final (for example cut off by an interruption) is dropped once a turn of the same speaker was
 *   committed at or after its latest update; both times are the agent worker's clock.
 */
export function buildConversation(events: LoggedEvent[], pending: Pending[], segments: Segment[]): Row[] {
  const turns = events
    .filter((e): e is TurnEvent & LoggedEvent => e.type === "turn")
    .sort((a, b) => a.position - b.position);
  const extras = events.filter(
    (e): e is (ToolCallEvent | ErrorEvent) & LoggedEvent => e.type === "tool_call" || e.type === "error",
  );
  const extrasAfter = (position: number): Row[] =>
    extras
      .filter((e) => e.after_position === position)
      .map((e, i) =>
        e.type === "tool_call"
          ? { kind: "tool", key: `tool-${position}-${i}`, tool: e }
          : { kind: "error", key: `error-${position}-${i}`, error: e },
      );

  const rows: Row[] = [...extrasAfter(0)];
  for (const turn of turns) {
    rows.push({ kind: "turn", key: `turn-${turn.position}`, turn }, ...extrasAfter(turn.position));
  }

  const unmatched = [...pending].sort((a, b) => a.sentAt - b.sentAt);
  const userTurns = turns.filter((t) => t.role === "user").sort((a, b) => a.receivedAt - b.receivedAt);
  for (const turn of userTurns) {
    const index = unmatched.findIndex((m) => m.sentAt <= turn.receivedAt && m.text === turn.text);
    if (index !== -1) unmatched.splice(index, 1);
  }
  rows.push(...unmatched.map<Row>((m) => ({ kind: "pending", key: m.id, text: m.text })));

  for (const segment of segments) {
    const role = segment.fromUser ? "user" : "assistant";
    const covered = turns.some((t) => t.role === role && t.committed_at_ms >= segment.timestamp);
    if (!segment.final && !covered) {
      rows.push({ kind: "live", key: `live-${segment.key}`, fromUser: segment.fromUser, text: segment.text });
    }
  }
  return rows;
}
