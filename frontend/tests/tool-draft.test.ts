import { describe, expect, it } from "vitest";

import { secretToSend, type ToolDraft } from "../src/features/tools/tool-draft";

function draft(auth: ToolDraft["spec"]["auth"], secret: ToolDraft["secret"]): ToolDraft {
  return {
    name: "lookup_order",
    spec: {
      description: "Look up an order",
      method: "GET",
      url: "https://api.example.com/orders",
      body: "none",
      auth,
      response: { max_chars: 2000 },
      timeout_seconds: 10,
    },
    secret,
  };
}

describe("secretToSend", () => {
  it("sends only the fields the authentication uses", () => {
    expect(secretToSend(draft({ type: "bearer" }, { token: "t", username: "stale" }))).toEqual({ token: "t" });
    expect(secretToSend(draft({ type: "basic" }, { username: "u", password: "p" }))).toEqual({
      username: "u",
      password: "p",
    });
  });

  it("sends nothing until every field is filled in, or when no credentials are needed", () => {
    expect(secretToSend(draft({ type: "basic" }, { username: "u" }))).toBeNull();
    expect(secretToSend(draft({ type: "api_key_header", header_name: "X-Key" }, {}))).toBeNull();
    expect(secretToSend(draft({ type: "none" }, { token: "t" }))).toBeNull();
  });
});
