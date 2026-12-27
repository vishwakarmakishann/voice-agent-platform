/** The tool's output, indented when it is JSON (a trailing note after the JSON is kept as is). */
export function readableOutput(output: string): string {
  const [body, ...notes] = output.split("\n(");
  try {
    const parsed: unknown = JSON.parse(body);
    return [JSON.stringify(parsed, null, 2), ...notes.map((note) => `(${note}`)].join("\n");
  } catch {
    return output;
  }
}
