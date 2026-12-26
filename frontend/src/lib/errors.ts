import { humanize } from "@/lib/format";

/** The fields every pipeline error has, whether live (data channel) or stored (API). */
export type PipelineError = { source: string; message: string; recoverable: boolean };

const SOURCE_LABELS: Record<string, string> = {
  stt: "Speech recognition",
  llm: "Language model",
  tts: "Voice",
  startup: "Call start",
};

export function errorSourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? humanize(source);
}

/**
 * What became of the error. A recoverable error means LiveKit retried the operation; an
 * unrecoverable one means it gave up.
 */
export function errorOutcome(error: PipelineError): string {
  return error.recoverable ? "retried" : "gave up";
}

export function isSameError(a: PipelineError, b: PipelineError): boolean {
  return a.source === b.source && a.message === b.message;
}

export type ErrorGroup<T extends PipelineError> = { first: T; last: T; count: number };

/**
 * Collapses consecutive identical errors (one retry loop) into one group. The group's outcome is
 * its last error's.
 */
export function groupRepeatedErrors<T extends PipelineError>(errors: readonly T[]): ErrorGroup<T>[] {
  return errors.reduce<ErrorGroup<T>[]>((groups, error) => {
    const current = groups.at(-1);
    if (current && isSameError(current.last, error)) {
      return [...groups.slice(0, -1), { ...current, last: error, count: current.count + 1 }];
    }
    return [...groups, { first: error, last: error, count: 1 }];
  }, []);
}
