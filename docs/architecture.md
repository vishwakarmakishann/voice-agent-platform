# Architecture

## Components

| Component | Code | What it does | Scales by |
| :-- | :-- | :-- | :-- |
| **web** | `frontend/` (Next.js) | Dashboard UI. Holds no secrets and has no database access. A route handler (`src/app/api/[...path]/route.ts`) forwards `/api/*` to the API, so the browser only talks to one origin. | Replicas (stateless) |
| **api** | `voice_platform.api` (FastAPI) | Sign-in, users, starting calls (LiveKit tokens with explicit agent dispatch), call history and detail, recordings, stats, LiveKit webhooks, health checks. | Replicas (stateless) |
| **agent** | `voice_platform.agent` | LiveKit worker. One job (child process) per call: runs the STT → LLM → TTS pipeline and records everything about the call. | Worker processes and hosts; LiveKit balances jobs |
| **analytics** | `voice_platform.analytics` | Post-call LLM analysis with retries, plus housekeeping for calls that were never finalized. | Replicas (Postgres row locking) |
| **PostgreSQL** | `backend/migrations` | System of record. The schema is owned by Alembic migrations. | Managed service |
| **Storage** | `voice_platform.storage` | Call recordings. A local directory (a shared volume in Docker); S3-compatible storage is on the roadmap. | Managed service |
| **LiveKit server** | `scripts/`, `docker-compose.yml` | WebRTC media server. Self-hosted, or LiveKit Cloud by changing configuration only. | LiveKit cluster |

`api`, `agent` and `analytics` are one Python package and one Docker image, started with
different commands (`voice-platform api|agent|analytics|migrate|create-user|create-org|openapi`). They share
configuration, models, the repository layer and logging, so there is no internal API to keep in
sync between them.

## Backend layout

```text
backend/src/voice_platform/
├── config.py          # the only place environment variables are read (one settings class per process)
├── logging_setup.py   # text or JSON logs; call_id attached to every log line during a call
├── enums.py           # call status, end reason, analysis status, roles, outcomes
├── db/                # SQLAlchemy models, engine/session
├── calls/repository.py# every query about calls (used by api, agent and analytics)
├── auth/              # Argon2 password hashing, server-side sessions
├── storage/           # recording storage interface
├── providers/         # STT/LLM/TTS registry: provider name -> builder
├── agent_definitions/ # what an agent is (AgentDefinition) and its versions (draft/published)
├── tools/             # organization tools (HTTP, database), built-in tool settings, credentials
├── demo/              # demo store and inventory agent (make demo-inventory), in its own database
├── organizations/     # organizations, memberships and their rules
├── agent/             # LiveKit worker, CallController, ordered DB writer, tools, prompt
├── analytics/         # analysis prompt, result schema, queue worker
├── api/               # FastAPI app, routers, schemas, rate limiting
└── cli.py             # `voice-platform` command
```

## Life of a web call

1. **Start.** The console calls `POST /api/calls` with the agent to call. The API resolves the
   agent's published version (or its draft, for an owner's or admin's test call), creates a
   `calls` row (`pending`), picks a unique room name, and returns a short-lived LiveKit token. The
   token's room configuration dispatches the agent worker **by name** with the call, organization
   and agent version as metadata. Neither the browser nor
   anyone else chooses the room or identity.
2. **Join.** The browser joins the room. LiveKit dispatches a job to an agent worker, which starts
   a `CallController` in a fresh child process.
3. **Conversation.** The controller loads the agent version (checked against the call's
   organization), builds the pipeline from its definition with the worker's provider keys,
   records the configuration snapshot, starts an `AgentSession`
   with LiveKit's built-in recorder, and listens to session events. Turns (with LiveKit's
   per-message latency metrics), tool calls and errors are queued to `CallWriter`, which applies
   them **in order**, each in its own transaction, without ever blocking the audio path.
   Speech in progress reaches the browser through LiveKit's built-in `lk.transcription` stream and
   typed messages go to the agent on `lk.chat`. Finished turns (the exact stored record, with
   timestamps and latency), tool calls and errors are published on the custom `app.events` topic
   ([protocol.md](protocol.md)), so the console shows exactly what is stored.
4. **End.** The caller hangs up, or the model calls the built-in `end_call` tool (which says
   goodbye, waits for the audio to finish, and deletes the room). If speech recognition fails
   for good (every connection attempt within `STT_CONNECT_TIMEOUT_SECONDS` x `STT_MAX_RETRIES`
   failed), the caller can no longer be heard: the controller speaks `AGENT_STT_FAILURE_MESSAGE`
   and ends the call as `failed`, instead of leaving the caller in silence. LiveKit then runs the
   `on_session_end` hook, which has a 5-minute budget, after the session and recorder have closed.
   The controller uploads the recording, writes the outcome (status, end reason, duration, usage)
   and marks the call `pending` for analysis, then drains the writer.
5. **Analysis.** The analytics worker claims due calls with `SELECT … FOR UPDATE SKIP LOCKED`,
   sends the transcript to the configured LLM, validates the JSON answer against a strict schema,
   and stores it. Failures retry with exponential backoff, then end as `failed` with the reason.
6. **Safety nets.** LiveKit's `room_finished` webhook records when the room closed. The agent
   normally writes the outcome a moment later (it deletes the room on hang-up, then finalizes),
   so the webhook never decides the status itself. A periodic sweep marks a call `abandoned` if
   it still has no outcome `CALL_FINALIZE_GRACE_MINUTES` after its room closed (the worker
   died), if its caller never joined, or if it exceeded the maximum duration; it also re-queues
   analyses stuck in `running`.

SIP calls follow the same path from step 2. A call without API metadata creates its own row, and
SIP participants are recorded with `channel = sip`.

## Data model

- `users`, `user_sessions`: accounts and server-side sessions. The browser holds a random token
  in an `HttpOnly`, `SameSite=Lax` cookie; the database stores only its SHA-256 hash.
- `calls`: one row per call: lifecycle (`status`, `end_reason`, timestamps), the providers and
  models actually used, counts, usage, recording location, and the analysis queue fields and
  results. Soft-deleted with `deleted_at`.
- `call_turns`: one row per message, in order (`position`), with `interrupted` and latency
  columns.
- `call_tool_calls`, `call_errors`: what the agent did and what went wrong.
- `agent_workers`: running agent workers and their last heartbeat. A worker reports in once
  LiveKit has registered it; the API starts calls only while one is fresh. Calls record when the
  agent joined (`agent_joined_at`, from LiveKit's webhook); a call whose room closes before any
  agent joined ends as failed with the end reason `no_agent`.
- `call_config_snapshots`: the agent configuration a call ran with (prompt, providers and models
  with fallbacks, turn handling, tools, greeting; never secrets), stored once per distinct
  configuration and organization (`content_hash`); `calls.config_snapshot_id` points to it.
- `organizations`, `organization_members`: tenants and per-organization roles.
- `agents`, `agent_versions`: an organization's agents. Each agent has at most one editable
  draft and immutable, numbered published versions; `agents.published_version_id` is what calls
  use. Versions store an `AgentDefinition` (JSONB, validated before it is stored). Calls record
  `agent_id` and `agent_version_id`.
- `tools`: an organization's own tools (name, spec as JSONB with its `kind`, `http` or
  `database`, `revision`, encrypted credentials). Archived tools keep their row; names are unique
  among active tools. `builtin_tool_settings`: an organization's instructions for the built-in
  tools, revisioned. Publishing an agent version freezes both into `agent_versions`
  (`tool_snapshots`, `builtin_tool_settings`); drafts use them as they are now. Agent
  definitions list the organization's tools as `custom_tools`. `call_tool_calls` records each
  tool call's `duration_ms` and `http_status`.

Enumerations are `VARCHAR` with `CHECK` constraints. All timestamps are `timestamptz`.

## Security model

- Every API endpoint except health checks and the signed LiveKit webhook requires a session.
- **Organizations (tenants).** Every call belongs to one organization. A session works in one
  active organization at a time, and every call, recording and statistics query is scoped to it
  in one place (`OrgCallRepository`); a call of another organization answers 404, exactly like a
  call that does not exist. Membership is re-checked on every request, so a removed member loses
  access at once. The agent only accepts jobs whose metadata names the call and organization.
- **Roles are per organization.** Viewers read; admins also delete, restore and re-analyze calls
  and manage members; owners can additionally grant or revoke the owner role and rename the
  organization. An organization always keeps at least one owner. **Platform admins** create
  organizations and manage accounts (deactivate, reset passwords), but see an organization's calls
  only if they are a member of it.
- State-changing requests must carry an `Origin` (or `Referer`) listed in `WEB_ORIGINS` (CSRF
  protection on top of `SameSite=Lax`).
- Sign-in and call creation are rate-limited. Unknown emails and wrong passwords get identical
  responses and timing.
- LiveKit tokens are minted only by the API, for one room, for one hour by default, and dispatch
  the agent explicitly. Agents never join rooms that did not ask for them.
- In production (`APP_ENV=production`) the processes refuse LiveKit dev credentials and send
  cookies with `Secure`.
- **Tool credentials** are encrypted with `SECRET_ENCRYPTION_KEY` (Fernet; several keys allow
  rotation), write-only in the API, and never part of a spec, snapshot, log line or call record.
  Only owners and admins create, change or test tools.
- **Tool requests** go only to public addresses: every address a host resolves to must be global,
  redirects are not followed, responses are size-capped, and each request has a timeout
  (`TOOLS_ALLOW_PRIVATE_NETWORKS` lifts the address check for development only). The same
  address rule applies to database tools.
- **Database tools never let the model write SQL.** The owner writes one statement with
  `{parameter}` placeholders; the model's values are type-checked and sent as bound parameters.
  Placeholders inside quotes, several statements and raw `$1` are refused when the tool is saved.
  A tool is read-only (a SELECT in a read-only transaction, also the session default) unless its
  owner allows it to change data; every statement has a timeout and a row limit. Tools that
  change data should call database functions holding the business rules, with a login that may
  only execute them (the demo store shows this), and are marked "Changes data" everywhere.
- Clients get generic error messages with a request ID; details stay in the server logs.

## Key decisions

| Decision | Why |
| :-- | :-- |
| One repository, two apps | The agent, API and UI share contracts (API schema, room messages) that change together. CI builds each app on its own, and `frontend/` can be split out later without code changes. |
| One Python package for api, agent and analytics | No duplicated models or queries, and no internal service contract to version. |
| Postgres as the analytics queue | Retries, backoff and multi-worker safety without adding Redis or Celery. |
| LiveKit built-ins over custom code | Built-in transcription and chat streams, the recorder, `EndCallTool`, explicit dispatch and per-message metrics: less code, maintained upstream. The SDK is pinned to `>=1.9.7,<1.10` because the recorder's file location is read from the session directory. |
| Models are agent configuration, not code | Each agent version names its STT, LLM (with an ordered fallback chain via LiveKit's `FallbackAdapter` and optional Gemini thinking options) and TTS models; only providers with a configured key can be chosen. The pipeline is tuned independently of the model; provider errors are surfaced, and the model that actually answered is recorded per call. |
| Model lists are live | The agent editor's model, voice and language dropdowns come from the providers' own model APIs (Deepgram `/v1/models`, Groq `/models`, Gemini `models.list`), filtered by reported capability (live streaming, text in and out, content generation, thinking support), never by name, and cached by the API (`MODEL_CATALOG_TTL_SECONDS`). Unlisted models can still be typed. |
| No hidden cloud dependencies | LiveKit Agents' defaults depend on the run mode (`dev` uses LiveKit Cloud's turn detector and adaptive interruptions). With `LIVEKIT_CLOUD_INFERENCE=false` (self-hosted), unset turn handling explicitly means the local turn-detector model and voice-activity interruptions, and cloud-only choices are refused when an agent is saved. The setting is recorded in each call's configuration snapshot. |
| Agents are versioned | Editing never changes what live calls use: a draft is tested from the console, then published as a numbered, immutable version. Every call records its agent version and a snapshot of the exact configuration. |
| Tools freeze at publish | A published agent version keeps the tool definitions (and built-in tool settings) it was published with, so editing a tool never changes live calls by surprise and every call is reproducible. Credentials are the exception: they stay live, so rotating one needs no republish. The agent page flags tools that changed since publishing. |
| Database tools are owner-written queries | Letting the model write SQL would make the database login the only safeguard and invite slow or surprising queries. A fixed query with bound values keeps what the agent can read reviewable. A call keeps one connection per database tool, so lookups after the first skip the connection setup. |
| Settings validated at startup | A missing key or unknown provider stops the process at boot, not in the middle of a call. |
| Typed frontend client generated from OpenAPI | The backend is the single source of truth; CI fails if the generated schema is stale. |
