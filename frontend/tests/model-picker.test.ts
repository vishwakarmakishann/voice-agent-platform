import { describe, expect, it } from "vitest";

import { groupModels, type ModelInfo } from "../src/features/agents/model-picker";

const model = (id: string, group: string | null): ModelInfo => ({ id, label: id, group, languages: [], thinking: null });

describe("groupModels", () => {
  it("puts ungrouped models first, then groups by name, keeping the given order inside a group", () => {
    const groups = groupModels([model("b-fr", "French"), model("plain", null), model("a-en", "English"), model("c-fr", "French")]);
    expect(groups.map(([group, items]) => [group, items.map((m) => m.id)])).toEqual([
      [null, ["plain"]],
      ["English", ["a-en"]],
      ["French", ["b-fr", "c-fr"]],
    ]);
  });
});
