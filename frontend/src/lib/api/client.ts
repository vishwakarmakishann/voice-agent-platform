import createClient, { type Middleware } from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type User = Schemas["UserOut"];
export type Me = Schemas["MeOut"];
export type Membership = Schemas["MembershipOut"];
export type MemberRole = Membership["role"];
export type Member = Schemas["MemberOut"];
export type OrganizationSummary = Schemas["OrganizationSummary"];
export type AgentDefinition = Schemas["AgentDefinition"];
export type LlmSpec = Schemas["LlmSpec"];
export type AgentSummary = Schemas["AgentSummary"];
export type AgentDetail = Schemas["AgentDetail"];
export type AgentDraft = Schemas["AgentDraftOut"];
export type AgentVersionSummary = Schemas["AgentVersionSummary"];
export type AgentVersion = Schemas["AgentVersionOut"];
export type Providers = Schemas["ProvidersOut"];
export type StartCallRequest = Schemas["StartCallRequest"];
export type CallSummary = Schemas["CallSummary"];
export type CallDetail = Schemas["CallDetail"];
export type Stats = Schemas["StatsOut"];
export type Tool = Schemas["ToolOut"];
export type HttpToolSpec = Schemas["HttpToolSpec"];
export type DatabaseToolSpec = Schemas["DatabaseToolSpec"];
export type DatabaseConnection = Schemas["DatabaseConnection"];
export type ToolParameter = Schemas["ToolParameter"];
export type ToolSecret = Schemas["ToolSecret"];
export type BuiltinTool = Schemas["BuiltinToolOut"];
export type ToolTestResult = Schemas["ToolTestOut"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

type Listener = () => void;
const unauthorizedListeners = new Set<Listener>();

/** Called when any request (other than login) returns 401, e.g. an expired session. */
export function onUnauthorized(listener: Listener): () => void {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

const authMiddleware: Middleware = {
  onResponse({ response, request }) {
    if (response.status === 401 && !request.url.endsWith("/api/auth/login")) {
      unauthorizedListeners.forEach((listener) => listener());
    }
  },
};

export const api = createClient<paths>({ baseUrl: "", credentials: "same-origin" });
api.use(authMiddleware);

function errorMessage(error: unknown, status: number): string {
  if (error && typeof error === "object" && "detail" in error) {
    const detail = (error as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
  }
  return status >= 500 ? "Something went wrong on the server" : `Request failed (${status})`;
}

/** Return `data` or throw an ApiError with the API's message. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined || !result.response.ok) {
    throw new ApiError(result.response.status, errorMessage(result.error, result.response.status));
  }
  return result.data as T;
}
