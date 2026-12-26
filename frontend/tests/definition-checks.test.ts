import { describe, expect, it } from "vitest";

import { missingChoices } from "../src/features/agents/definition-checks";
import type { AgentDefinition } from "../src/lib/api/client";

const complete: AgentDefinition = {
  prompt: "Be brief.",
  greeting: null,
  stt_failure_message: null,
  stt: { provider: "deepgram", model: "nova-3-general", language: "en" },
  llm: [{ provider: "groq", model: "openai/gpt-oss-120b" }],
  tts: { provider: "deepgram", model: "aura-2-andromeda-en" },
  turn_handling: {},
  tools: [],
  timezone: null,
  recording_enabled: true,
};

describe("missingChoices", () => {
  it("accepts a complete definition", () => {
    expect(missingChoices(complete)).toEqual([]);
  });

  it("names every choice cleared by a provider switch", () => {
    const switched: AgentDefinition = {
      ...complete,
      stt: { provider: "deepgram", model: "", language: "" },
      llm: [{ provider: "google", model: "" }, { provider: "groq", model: "" }],
      tts: { provider: "deepgram", model: "" },
    };
    expect(missingChoices(switched)).toEqual([
      "Choose a speech-to-text model",
      "Choose a speech-to-text language",
      "Choose a language model",
      "Choose fallback model 1",
      "Choose a voice",
    ]);
  });
});
