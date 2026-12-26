# In-call protocol

What travels between the agent and a browser (or any participant) inside a LiveKit room.

## Built-in LiveKit streams (no custom code)

| Direction | Topic | Content |
| :-- | :-- | :-- |
| agent → participants | `lk.transcription` | Speech of the agent and of the caller as it happens, synchronized with audio, one segment per utterance (`lk.segment_id`). Read with `useTranscriptions()` in `@livekit/components-react`. |
| participant → agent | `lk.chat` | A typed message, handled as if the caller had said it. Send with `localParticipant.sendText(text, { topic: "lk.chat" })`. |

## Custom events: topic `app.events` (version 1)

Reliable data packets with a JSON body. Every event has `v` (protocol version) and `type`.
Receivers must ignore unknown versions and types. Defined in
`backend/src/voice_platform/agent/events.py` (published from `agent/call.py`) and
`frontend/src/lib/protocol.ts`, which must change together. String fields are truncated to 4,000
characters.

### `turn`

Sent when a conversation turn is finished, with exactly the data that is stored for the call. The
console shows finished turns from these events and uses `lk.transcription` only for speech still
in progress.

```json
{ "v": 1, "type": "turn", "position": 2, "role": "assistant", "text": "It's five past six.",
  "interrupted": false, "offset_ms": 8312, "transcription_delay_ms": null,
  "end_of_turn_delay_ms": null, "llm_ttft_ms": 296.1, "tts_ttfb_ms": 519.4,
  "e2e_latency_ms": 912.7, "spoken_at_ms": 1798125599210, "committed_at_ms": 1798125600123 }
```

- `position` orders turns; `offset_ms` is time since the agent started the call (the call's
  stored `started_at`), so it matches the recording.
- `spoken_at_ms` is when the speaker started (epoch ms, agent worker's clock): the console shows
  it as the time of day. Added within v1; clients treat a missing value as unknown.
- Latency fields are milliseconds, or `null` when LiveKit reports none for that turn.
- `committed_at_ms` is the agent worker's clock (epoch ms). The worker also publishes the
  `lk.transcription` streams, so a transcription segment whose latest update is at or before this
  time is covered by this turn. No comparison with the browser's clock is needed.

### `tool_call`

Sent after the agent runs a tool. `after_position` is the position of the last turn before it.
HTTP tools also carry `duration_ms` (how long the request took) and `http_status` (the response
status, or `null` when no response arrived, e.g. a timeout); both are `null` for built-in tools.

```json
{ "v": 1, "type": "tool_call", "after_position": 1, "name": "get_current_time", "arguments": {}, "output": "Thursday 24 December 2026, 18:05 (Asia/Kolkata)", "is_error": false }
```

### `error`

Sent when a pipeline component reports an error. `recoverable: true` means LiveKit retried or
continued; `false` usually ends the call.

```json
{ "v": 1, "type": "error", "after_position": 3, "source": "tts", "message": "…", "recoverable": true }
```

`source` is one of `stt`, `llm`, `tts`, `session`, `startup`.

## Changing the protocol

- Adding an optional field or a new event type: keep `v: 1` and update both files and this page.
- Removing or changing the meaning of a field: bump `v`, and keep the frontend reading both
  versions until every agent worker has been redeployed.
