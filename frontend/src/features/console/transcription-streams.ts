import type { TextStreamInfo } from "livekit-client";

/** The topic LiveKit agents send live transcriptions on. */
export const TRANSCRIPTION_TOPIC = "lk.transcription";
export const SEGMENT_ATTRIBUTE = "lk.segment_id";

/** One transcription segment as received so far (same shape as LiveKit's useTranscriptions). */
export type TranscriptionStream = {
  text: string;
  participantInfo: { identity: string };
  streamInfo: TextStreamInfo;
};

/**
 * `streams` with `update` applied: it replaces the entry for the same stream, or for the same
 * transcription segment (a segment's updates arrive as separate streams sharing its segment id),
 * and is appended otherwise.
 */
export function applyTranscriptionUpdate(
  streams: TranscriptionStream[],
  update: TranscriptionStream,
): TranscriptionStream[] {
  const segment = update.streamInfo.attributes?.[SEGMENT_ATTRIBUTE];
  const index = streams.findIndex(
    (s) =>
      s.streamInfo.id === update.streamInfo.id ||
      (segment !== undefined && s.streamInfo.attributes?.[SEGMENT_ATTRIBUTE] === segment),
  );
  if (index === -1) return [...streams, update];
  return streams.map((s, i) => (i === index ? update : s));
}
