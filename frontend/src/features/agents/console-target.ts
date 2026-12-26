/**
 * Which agent the voice console calls, per organization, kept in the browser so it survives
 * page changes and reloads. The agent editor sets it for "Test draft".
 */
export type ConsoleTarget = { agentId: string; draft: boolean };

const key = (organizationId: string) => `vp.console-target.${organizationId}`;

export function readConsoleTarget(organizationId: string): ConsoleTarget | null {
  const raw = localStorage.getItem(key(organizationId));
  if (!raw) return null;
  try {
    const value: unknown = JSON.parse(raw);
    if (value && typeof value === "object" && "agentId" in value && typeof value.agentId === "string") {
      return { agentId: value.agentId, draft: "draft" in value && value.draft === true };
    }
  } catch {
    // A malformed value is ignored and replaced on the next choice.
  }
  return null;
}

export function writeConsoleTarget(organizationId: string, target: ConsoleTarget): void {
  localStorage.setItem(key(organizationId), JSON.stringify(target));
}
