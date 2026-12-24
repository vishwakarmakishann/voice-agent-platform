# In-call protocol

What travels between the agent and a browser (or any participant) inside a LiveKit room.

## Built-in LiveKit streams (no custom code)

| Direction | Topic | Content |
| :-- | :-- | :-- |
| agent → participants | `lk.transcription` | Transcripts of the agent's speech and of the caller's speech, synchronized with audio. Read with `useTranscriptions()` in `@livekit/components-react`. |
| participant → agent | `lk.chat` | A typed message, handled as if the caller had said it. Send with `localParticipant.sendText(text, { topic: "lk.chat" })`. |

## Custom events: topic `app.events` (version 1)

Reliable data packets with a JSON body. Every event has `v` (protocol version) and `type`.
Receivers must ignore unknown versions and types. Defined in
`backend/src/voice_platform/agent/events.py` and `frontend/src/lib/protocol.ts`, which must change
together. String fields are truncated to 4,000 characters.

### `tool_call`

Sent after the agent runs a tool.

```json
{ "v": 1, "type": "tool_call", "name": "get_current_time", "arguments": {}, "output": "Thursday 24 December 2026, 18:05 (Asia/Kolkata)", "is_error": false }
```

### `error`

Sent when a pipeline component reports an error. `recoverable: true` means LiveKit retried or
continued; `false` usually ends the call.

```json
{ "v": 1, "type": "error", "source": "tts", "message": "…", "recoverable": true }
```

`source` is one of `stt`, `llm`, `tts`, `session`, `startup`.

## Changing the protocol

- Adding an optional field or a new event type: keep `v: 1` and update both files and this page.
- Removing or changing the meaning of a field: bump `v`, and keep the frontend reading both
  versions until every agent worker has been redeployed.
