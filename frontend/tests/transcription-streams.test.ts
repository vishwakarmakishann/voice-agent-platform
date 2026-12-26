import type { TextStreamInfo } from "livekit-client";
import { describe, expect, it } from "vitest";

import { applyTranscriptionUpdate, type TranscriptionStream } from "../src/features/console/transcription-streams";

function stream(id: string, text: string, segment?: string): TranscriptionStream {
  const streamInfo = {
    id,
    topic: "lk.transcription",
    timestamp: 0,
    attributes: segment ? { "lk.segment_id": segment } : {},
  } as unknown as TextStreamInfo;
  return { text, participantInfo: { identity: "agent" }, streamInfo };
}

describe("applyTranscriptionUpdate", () => {
  it("replaces the same stream and the same segment, appends new ones", () => {
    let streams = applyTranscriptionUpdate([], stream("a", "Hel", "s1"));
    streams = applyTranscriptionUpdate(streams, stream("a", "Hello", "s1"));
    expect(streams.map((s) => s.text)).toEqual(["Hello"]);
    // A later update of the same segment arrives as a separate stream.
    streams = applyTranscriptionUpdate(streams, stream("b", "Hello there", "s1"));
    expect(streams.map((s) => s.text)).toEqual(["Hello there"]);
    streams = applyTranscriptionUpdate(streams, stream("c", "Next", "s2"));
    streams = applyTranscriptionUpdate(streams, stream("d", "No segment"));
    expect(streams.map((s) => s.text)).toEqual(["Hello there", "Next", "No segment"]);
  });
});
