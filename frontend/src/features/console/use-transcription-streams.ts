"use client";

import { useConnectionState, useRoomContext } from "@livekit/components-react";
import { ConnectionState, DataStreamError, DataStreamErrorReason, type Room } from "livekit-client";
import { useEffect, useState } from "react";

import { applyTranscriptionUpdate, TRANSCRIPTION_TOPIC, type TranscriptionStream } from "./transcription-streams";

/** A stream cut off because the call ended (the room disconnected mid-segment). */
function endedWithTheCall(error: unknown): boolean {
  return error instanceof DataStreamError && error.reason === DataStreamErrorReason.AbnormalEnd;
}

/**
 * Live transcription segments of the current room. Used instead of LiveKit's useTranscriptions,
 * which leaves a stream cut off by a hang-up as an uncaught error: here such a segment simply
 * keeps the text that arrived.
 */
export function useTranscriptionStreams(): TranscriptionStream[] {
  const room = useRoomContext();
  const connection = useConnectionState(room);
  // Keyed by room: each call has its own Room, so a new call starts with no segments.
  const [state, setState] = useState<{ room: Room; streams: TranscriptionStream[] }>({ room, streams: [] });

  useEffect(() => {
    room.registerTextStreamHandler(TRANSCRIPTION_TOPIC, async (reader, participantInfo) => {
      let text = "";
      try {
        for await (const chunk of reader) {
          text += chunk;
          const update: TranscriptionStream = { text, participantInfo, streamInfo: reader.info };
          setState((prev) => ({
            room,
            streams: applyTranscriptionUpdate(prev.room === room ? prev.streams : [], update),
          }));
        }
      } catch (error) {
        if (!endedWithTheCall(error)) throw error;
      }
    });
    return () => room.unregisterTextStreamHandler(TRANSCRIPTION_TOPIC);
  }, [room]);

  if (connection === ConnectionState.Disconnected || state.room !== room) return [];
  return state.streams;
}
