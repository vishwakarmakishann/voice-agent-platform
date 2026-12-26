import type { DatabaseToolSpec, HttpToolSpec, ToolSecret } from "@/lib/api/client";

export type AnyToolSpec = HttpToolSpec | DatabaseToolSpec;
export type ToolKind = AnyToolSpec["kind"];
export type AuthType = HttpToolSpec["auth"]["type"];

const AUTH_SECRET_FIELDS: Record<AuthType, (keyof ToolSecret)[]> = {
  none: [],
  bearer: ["token"],
  api_key_header: ["api_key"],
  basic: ["username", "password"],
};

/** The credential fields a tool needs (as the API checks them). */
export function secretFields(spec: AnyToolSpec): (keyof ToolSecret)[] {
  return spec.kind === "database" ? ["password"] : AUTH_SECRET_FIELDS[spec.auth.type];
}

/** What the form edits: the tool's name, its spec, and credentials typed in this session. */
export type ToolDraft = { name: string; spec: AnyToolSpec; secret: ToolSecret };

/** Credentials to send: only the fields the tool uses, and only if all are filled in. */
export function secretToSend(draft: ToolDraft): ToolSecret | null {
  const fields = secretFields(draft.spec);
  if (fields.length === 0 || fields.some((field) => !draft.secret[field])) return null;
  return Object.fromEntries(fields.map((field) => [field, draft.secret[field]]));
}

/** Whether running the tool can change data (a database tool allowed to write). */
export function changesData(spec: AnyToolSpec): boolean {
  return spec.kind === "database" && spec.access === "write";
}

/** An empty spec of `kind`, to fill in; numbers start at the API's defaults. */
export function blankSpec(kind: ToolKind): AnyToolSpec {
  const common = { description: "", parameters: [], filler_message: null };
  if (kind === "database") {
    return {
      ...common,
      kind,
      engine: "postgresql",
      access: "read",
      connection: { host: "", port: 5432, database: "", username: "", ssl: "require" },
      query: "",
      max_rows: 20,
      max_chars: 2000,
      timeout_seconds: 5,
    };
  }
  return {
    ...common,
    kind,
    method: "GET",
    url: "",
    query: [],
    headers: [],
    body: "none",
    auth: { type: "none" },
    response: { max_chars: 2000 },
    timeout_seconds: 10,
  };
}
