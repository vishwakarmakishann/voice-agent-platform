import { afterEach, describe, expect, it, vi } from "vitest";

import { readConsoleTarget, writeConsoleTarget } from "../src/features/agents/console-target";

function stubStorage(initial: Record<string, string> = {}) {
  const store = new Map(Object.entries(initial));
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
  });
  return store;
}

afterEach(() => vi.unstubAllGlobals());

describe("console target", () => {
  it("is remembered per organization", () => {
    stubStorage();
    writeConsoleTarget("org-a", { agentId: "agent-1", draft: true });
    expect(readConsoleTarget("org-a")).toEqual({ agentId: "agent-1", draft: true });
    expect(readConsoleTarget("org-b")).toBeNull();
  });

  it("ignores malformed or foreign values", () => {
    stubStorage({
      "vp.console-target.bad-json": "{not json",
      "vp.console-target.no-agent": JSON.stringify({ draft: true }),
      "vp.console-target.loose-draft": JSON.stringify({ agentId: "a", draft: "yes" }),
    });
    expect(readConsoleTarget("bad-json")).toBeNull();
    expect(readConsoleTarget("no-agent")).toBeNull();
    expect(readConsoleTarget("loose-draft")).toEqual({ agentId: "a", draft: false });
  });
});
