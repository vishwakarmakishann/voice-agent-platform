import type { AgentDefinition } from "@/lib/api/client";

/**
 * Choices still missing before a definition can be saved, in plain words. Empty choices happen
 * when a provider changes: its previous model (and language) do not apply to the new provider.
 */
export function missingChoices(definition: AgentDefinition): string[] {
  const missing: string[] = [];
  if (!definition.prompt.trim()) missing.push("Write a prompt");
  if (!definition.stt.model) missing.push("Choose a speech-to-text model");
  if (!definition.stt.language) missing.push("Choose a speech-to-text language");
  definition.llm.forEach((spec, index) => {
    if (!spec.model) missing.push(index === 0 ? "Choose a language model" : `Choose fallback model ${index}`);
  });
  if (!definition.tts.model) missing.push("Choose a voice");
  return missing;
}
