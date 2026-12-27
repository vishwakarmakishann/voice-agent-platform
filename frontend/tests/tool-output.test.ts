import { describe, expect, it } from "vitest";

import { readableOutput } from "../src/features/tools/output";

describe("readableOutput", () => {
  it("indents JSON and keeps the row-limit note", () => {
    expect(readableOutput('[{"a":1}]\n(Only the first 1 rows are shown.)')).toBe(
      '[\n  {\n    "a": 1\n  }\n]\n(Only the first 1 rows are shown.)',
    );
  });

  it("leaves other text alone", () => {
    expect(readableOutput("No rows matched.")).toBe("No rows matched.");
  });
});
