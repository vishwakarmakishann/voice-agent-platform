import { describe, expect, it } from "vitest";

import { blankSpec, secretToSend, type ToolDraft } from "../src/features/tools/tool-draft";
import type { HttpToolSpec } from "../src/lib/api/client";

function http(auth: HttpToolSpec["auth"], secret: ToolDraft["secret"]): ToolDraft {
  const spec = blankSpec("http");
  if (spec.kind !== "http") throw new Error("expected an HTTP spec");
  return { name: "lookup_order", spec: { ...spec, auth }, secret };
}

describe("secretToSend", () => {
  it("sends only the fields the tool uses", () => {
    expect(secretToSend(http({ type: "bearer" }, { token: "t", username: "stale" }))).toEqual({ token: "t" });
    expect(secretToSend(http({ type: "basic" }, { username: "u", password: "p" }))).toEqual({
      username: "u",
      password: "p",
    });
    const database: ToolDraft = { name: "stock", spec: blankSpec("database"), secret: { password: "p", token: "x" } };
    expect(secretToSend(database)).toEqual({ password: "p" });
  });

  it("sends nothing until every field is filled in, or when no credentials are needed", () => {
    expect(secretToSend(http({ type: "basic" }, { username: "u" }))).toBeNull();
    expect(secretToSend(http({ type: "api_key_header", header_name: "X-Key" }, {}))).toBeNull();
    expect(secretToSend(http({ type: "none" }, { token: "t" }))).toBeNull();
  });
});
