import type { HttpToolSpec, ToolSecret } from "@/lib/api/client";

export type AuthType = HttpToolSpec["auth"]["type"];

/** The credential fields each authentication needs. */
export const SECRET_FIELDS: Record<AuthType, (keyof ToolSecret)[]> = {
  none: [],
  bearer: ["token"],
  api_key_header: ["api_key"],
  basic: ["username", "password"],
};

/** What the form edits: the tool's name, its spec, and credentials typed in this session. */
export type ToolDraft = { name: string; spec: HttpToolSpec; secret: ToolSecret };

/** Credentials to send: only the fields the authentication uses, and only if all are filled in. */
export function secretToSend(draft: ToolDraft): ToolSecret | null {
  const fields = SECRET_FIELDS[draft.spec.auth.type];
  if (fields.length === 0 || fields.some((field) => !draft.secret[field])) return null;
  return Object.fromEntries(fields.map((field) => [field, draft.secret[field]]));
}
