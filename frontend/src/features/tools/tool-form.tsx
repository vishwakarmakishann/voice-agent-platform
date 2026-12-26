"use client";

import { Plus, Trash2 } from "lucide-react";

import { Field, Section } from "@/components/form";
import { Button, cx, inputClass } from "@/components/ui";
import type { HttpToolSpec, ToolParameter, ToolSecret } from "@/lib/api/client";

import { type AuthType, SECRET_FIELDS, type ToolDraft } from "./tool-draft";

type Pair = { name: string; value: string };

const METHODS: HttpToolSpec["method"][] = ["GET", "POST", "PUT", "PATCH", "DELETE"];
const PARAMETER_TYPES: ToolParameter["type"][] = ["string", "number", "integer", "boolean"];
const AUTH_LABELS: Record<AuthType, string> = {
  none: "None",
  bearer: "Bearer token",
  api_key_header: "API key in a header",
  basic: "Username and password (basic)",
};
const SECRET_LABELS: Record<keyof ToolSecret, string> = {
  token: "Token",
  api_key: "API key",
  username: "Username",
  password: "Password",
};

function numberOr(value: string, fallback: number): number {
  const parsed = Number(value);
  return value.trim() !== "" && Number.isFinite(parsed) ? parsed : fallback;
}

function Pairs({
  id,
  rows,
  readOnly,
  namePlaceholder,
  valuePlaceholder,
  onChange,
}: {
  id: string;
  rows: Pair[];
  readOnly: boolean;
  namePlaceholder: string;
  valuePlaceholder: string;
  onChange: (rows: Pair[]) => void;
}) {
  const update = (index: number, patch: Partial<Pair>) =>
    onChange(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  return (
    <div className="space-y-2">
      {rows.map((row, index) => (
        <div key={index} className="flex gap-2">
          <input
            aria-label={`${id} ${index + 1} name`}
            value={row.name}
            readOnly={readOnly}
            placeholder={namePlaceholder}
            onChange={(e) => update(index, { name: e.target.value })}
            className={`${inputClass} w-48`}
          />
          <input
            aria-label={`${id} ${index + 1} value`}
            value={row.value}
            readOnly={readOnly}
            placeholder={valuePlaceholder}
            onChange={(e) => update(index, { value: e.target.value })}
            className={inputClass}
          />
          {!readOnly && (
            <Button variant="ghost" aria-label="Remove" onClick={() => onChange(rows.filter((_, i) => i !== index))}>
              <Trash2 className="size-4" aria-hidden />
            </Button>
          )}
        </div>
      ))}
      {!readOnly && rows.length < 20 && (
        <Button variant="secondary" onClick={() => onChange([...rows, { name: "", value: "" }])}>
          <Plus className="size-4" aria-hidden /> Add
        </Button>
      )}
    </div>
  );
}

function ParameterRow({
  index,
  parameter,
  readOnly,
  onChange,
  onRemove,
}: {
  index: number;
  parameter: ToolParameter;
  readOnly: boolean;
  onChange: (next: ToolParameter) => void;
  onRemove: () => void;
}) {
  const set = <K extends keyof ToolParameter>(key: K, value: ToolParameter[K]) => onChange({ ...parameter, [key]: value });
  return (
    <div className="space-y-2 rounded-control border border-line p-3">
      <div className="flex flex-wrap gap-2">
        <input
          aria-label={`Parameter ${index + 1} name`}
          value={parameter.name}
          readOnly={readOnly}
          required
          placeholder="name, e.g. order_id"
          onChange={(e) => set("name", e.target.value)}
          className={`${inputClass} w-48 font-mono`}
        />
        <select
          aria-label={`Parameter ${index + 1} type`}
          value={parameter.type}
          disabled={readOnly}
          onChange={(e) => {
            const type = e.target.value as ToolParameter["type"];
            // Allowed values exist only for text parameters.
            onChange({ ...parameter, type, enum: type === "string" ? parameter.enum : null });
          }}
          className={`${inputClass} w-32`}
        >
          {PARAMETER_TYPES.map((type) => (
            <option key={type} value={type}>
              {type}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-sm text-ink-2">
          <input
            type="checkbox"
            checked={parameter.required}
            disabled={readOnly}
            onChange={(e) => set("required", e.target.checked)}
            className="size-4"
          />
          Required
        </label>
        {!readOnly && (
          <Button variant="ghost" aria-label={`Remove parameter ${index + 1}`} onClick={onRemove} className="ml-auto">
            <Trash2 className="size-4" aria-hidden />
          </Button>
        )}
      </div>
      <input
        aria-label={`Parameter ${index + 1} description`}
        value={parameter.description}
        readOnly={readOnly}
        required
        placeholder="What the agent should put here, e.g. The caller's order number"
        onChange={(e) => set("description", e.target.value)}
        className={inputClass}
      />
      {parameter.type === "string" && (
        <input
          aria-label={`Parameter ${index + 1} allowed values`}
          // Parsed when leaving the field, so commas can be typed freely.
          key={(parameter.enum ?? []).join(",")}
          defaultValue={(parameter.enum ?? []).join(", ")}
          readOnly={readOnly}
          placeholder="Allowed values, comma separated (optional)"
          onBlur={(e) => {
            const values = e.target.value
              .split(",")
              .map((v) => v.trim())
              .filter(Boolean);
            set("enum", values.length > 0 ? values : null);
          }}
          className={inputClass}
        />
      )}
    </div>
  );
}

export function ToolForm({
  value,
  readOnly,
  hasStoredSecret,
  onChange,
}: {
  value: ToolDraft;
  readOnly: boolean;
  /** Credentials are already stored for the saved authentication: leaving the fields empty keeps them. */
  hasStoredSecret: boolean;
  onChange?: (next: ToolDraft) => void;
}) {
  const spec = value.spec;
  const setSpec = <K extends keyof HttpToolSpec>(key: K, next: HttpToolSpec[K]) =>
    onChange?.({ ...value, spec: { ...spec, [key]: next } });
  const parameters = spec.parameters ?? [];
  const setParameter = (index: number, next: ToolParameter) =>
    setSpec(
      "parameters",
      parameters.map((p, i) => (i === index ? next : p)),
    );
  const secretFields = SECRET_FIELDS[spec.auth.type];
  const canHaveBody = spec.method !== "GET" && spec.method !== "DELETE";

  return (
    <div className={cx(readOnly && "[&_input]:bg-subtle [&_select]:bg-subtle [&_textarea]:bg-subtle")}>
      <Section title="What the agent sees" description="The model decides when to use the tool from its name and description.">
        <Field id="tool-name" label="Name" hint="Letters, digits and underscores, e.g. lookup_order.">
          <input
            id="tool-name"
            required
            pattern="[a-zA-Z_][a-zA-Z0-9_]{0,63}"
            value={value.name}
            readOnly={readOnly}
            onChange={(e) => onChange?.({ ...value, name: e.target.value })}
            className={`${inputClass} font-mono sm:w-80`}
          />
        </Field>
        <Field id="tool-description" label="Description" hint="When to use it and what it returns.">
          <textarea
            id="tool-description"
            required
            rows={3}
            maxLength={1000}
            value={spec.description}
            readOnly={readOnly}
            onChange={(e) => setSpec("description", e.target.value)}
            className={inputClass}
          />
        </Field>
      </Section>

      <Section
        title="Parameters"
        description="What the agent fills in. Use {name} in the URL path or a query value to insert one; with a JSON body the others are sent in the body."
      >
        {parameters.length === 0 && <p className="text-sm text-ink-3">No parameters.</p>}
        {parameters.map((parameter, index) => (
          <ParameterRow
            key={index}
            index={index}
            parameter={parameter}
            readOnly={readOnly}
            onChange={(next) => setParameter(index, next)}
            onRemove={() =>
              setSpec(
                "parameters",
                parameters.filter((_, i) => i !== index),
              )
            }
          />
        ))}
        {!readOnly && parameters.length < 20 && (
          <Button
            variant="secondary"
            onClick={() =>
              setSpec("parameters", [...parameters, { name: "", type: "string", description: "", required: true }])
            }
          >
            <Plus className="size-4" aria-hidden /> Add parameter
          </Button>
        )}
      </Section>

      <Section title="Request">
        <div className="flex flex-wrap gap-2">
          <select
            aria-label="Method"
            value={spec.method}
            disabled={readOnly}
            onChange={(e) => {
              const method = e.target.value as HttpToolSpec["method"];
              onChange?.({
                ...value,
                spec: { ...spec, method, body: method === "GET" || method === "DELETE" ? "none" : spec.body },
              });
            }}
            className={`${inputClass} w-28`}
          >
            {METHODS.map((method) => (
              <option key={method}>{method}</option>
            ))}
          </select>
          <input
            aria-label="URL"
            type="url"
            required
            value={spec.url}
            readOnly={readOnly}
            placeholder="https://api.example.com/orders/{order_id}"
            onChange={(e) => setSpec("url", e.target.value)}
            className={`${inputClass} min-w-0 flex-1 font-mono`}
          />
        </div>
        <Field id="tool-query" label="Query parameters">
          <Pairs
            id="Query parameter"
            rows={spec.query ?? []}
            readOnly={readOnly}
            namePlaceholder="name"
            valuePlaceholder="value, or {parameter}"
            onChange={(rows) => setSpec("query", rows)}
          />
        </Field>
        <Field id="tool-headers" label="Headers" hint="Fixed values. Put credentials under Authentication, where they are stored encrypted.">
          <Pairs
            id="Header"
            rows={spec.headers ?? []}
            readOnly={readOnly}
            namePlaceholder="name"
            valuePlaceholder="value"
            onChange={(rows) => setSpec("headers", rows)}
          />
        </Field>
        {canHaveBody && (
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={spec.body === "json"}
              disabled={readOnly}
              onChange={(e) => setSpec("body", e.target.checked ? "json" : "none")}
              className="size-4"
            />
            <span className="font-medium text-ink">Send parameters as a JSON body</span>
          </label>
        )}
      </Section>

      <Section title="Authentication" description="Credentials are stored encrypted and never shown again.">
        <Field id="tool-auth" label="Type">
          <select
            id="tool-auth"
            value={spec.auth.type}
            disabled={readOnly}
            onChange={(e) => {
              const type = e.target.value as AuthType;
              onChange?.({
                ...value,
                spec: { ...spec, auth: { type, header_name: type === "api_key_header" ? spec.auth.header_name : null } },
                secret: {},
              });
            }}
            className={`${inputClass} sm:w-80`}
          >
            {(Object.keys(AUTH_LABELS) as AuthType[]).map((type) => (
              <option key={type} value={type}>
                {AUTH_LABELS[type]}
              </option>
            ))}
          </select>
        </Field>
        {spec.auth.type === "api_key_header" && (
          <Field id="tool-auth-header" label="Header name">
            <input
              id="tool-auth-header"
              required
              value={spec.auth.header_name ?? ""}
              readOnly={readOnly}
              placeholder="X-API-Key"
              onChange={(e) => setSpec("auth", { ...spec.auth, header_name: e.target.value || null })}
              className={`${inputClass} sm:w-80`}
            />
          </Field>
        )}
        {!readOnly &&
          secretFields.map((field) => (
            <Field key={field} id={`tool-secret-${field}`} label={SECRET_LABELS[field]}>
              <input
                id={`tool-secret-${field}`}
                type={field === "username" ? "text" : "password"}
                autoComplete="off"
                required={!hasStoredSecret}
                value={value.secret[field] ?? ""}
                placeholder={hasStoredSecret ? "Stored. Type a new value to replace it." : undefined}
                onChange={(e) => onChange?.({ ...value, secret: { ...value.secret, [field]: e.target.value || null } })}
                className={`${inputClass} sm:w-80`}
              />
            </Field>
          ))}
        {readOnly && secretFields.length > 0 && (
          <p className="text-sm text-ink-3">{hasStoredSecret ? "Credentials are stored." : "No credentials stored."}</p>
        )}
      </Section>

      <Section title="Response and timing">
        <Field
          id="tool-response-path"
          label="Field to return (optional)"
          hint="A dot path into a JSON response, e.g. data.status or items.0.name. Empty: the whole response."
        >
          <input
            id="tool-response-path"
            value={spec.response.path ?? ""}
            readOnly={readOnly}
            onChange={(e) => setSpec("response", { ...spec.response, path: e.target.value || null })}
            className={`${inputClass} font-mono sm:w-80`}
          />
        </Field>
        <div className="flex flex-wrap gap-4">
          <Field id="tool-max-chars" label="Longest answer (characters)" hint="Longer responses are cut.">
            <input
              id="tool-max-chars"
              type="number"
              min={100}
              max={20000}
              value={spec.response.max_chars}
              readOnly={readOnly}
              onChange={(e) => setSpec("response", { ...spec.response, max_chars: numberOr(e.target.value, spec.response.max_chars) })}
              className={`${inputClass} w-40`}
            />
          </Field>
          <Field id="tool-timeout" label="Timeout (seconds)">
            <input
              id="tool-timeout"
              type="number"
              min={0.5}
              max={30}
              step="any"
              value={spec.timeout_seconds}
              readOnly={readOnly}
              onChange={(e) => setSpec("timeout_seconds", numberOr(e.target.value, spec.timeout_seconds))}
              className={`${inputClass} w-40`}
            />
          </Field>
        </div>
        <Field
          id="tool-filler"
          label="Say while waiting (optional)"
          hint="Spoken as soon as the tool starts, e.g. “One moment, let me check.”"
        >
          <input
            id="tool-filler"
            maxLength={300}
            value={spec.filler_message ?? ""}
            readOnly={readOnly}
            onChange={(e) => setSpec("filler_message", e.target.value || null)}
            className={inputClass}
          />
        </Field>
      </Section>
    </div>
  );
}
