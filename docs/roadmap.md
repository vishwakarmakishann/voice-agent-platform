# Roadmap

The project was rebuilt from scratch in December 2026, using an audit of the previous prototype
(`voice_with_livekit`) as the requirements list. This page tracks what v1 delivers and what comes
next. Tick items as they ship.

## v1: delivered

- [x] Python package with `uv` lockfile, validated settings, structured logging, Alembic migrations
- [x] Agent: provider registry (Deepgram STT/TTS, Groq or Gemini LLM), explicit dispatch,
      `CallController`, ordered non-blocking persistence, LiveKit built-in recorder (stereo Opus),
      `EndCallTool`, per-turn latency metrics, usage, errors, finalization in `on_session_end`
- [x] Post-call analytics worker on a Postgres queue, with retries and a strict result schema
- [x] Safety nets: LiveKit `room_finished` webhook, stale-call sweep, stuck-analysis re-queue
- [x] API: sessions with Argon2 passwords, roles, CSRF origin check, rate limits, cursor
      pagination, recording streaming with Range support, stats with p50/p95 latency
- [x] Web: console with live transcript, typed input, tool/error events; calls list and detail
      with recording and timeline; analytics; user management; typed client from OpenAPI
- [x] Local workflow (`make setup && make dev`) and Docker workflow (`make docker-up`), both
      verified end to end with `scripts/smoke_test.py`
- [x] CI: lint, types, tests (with Postgres), OpenAPI drift check, builds, Docker images;
      Dependabot

## Next

### Telephony (product priority)
- [ ] Inbound SIP calls through LiveKit SIP: trunk and dispatch-rule configuration, caller number
      from participant attributes. The agent already records `channel = sip`. Port the useful
      parts of the old `feature/livekit-ivr` branch onto this structure.
- [ ] DTMF input, transfer to a human (SIP REFER), outbound calls
- [ ] Domain tools for the IVR use case (see the old `IVR_MIGRATION_TRACKER.md`)

### Production hardening
- [ ] Recording via LiveKit Egress (official API; survives agent crashes; writes to S3). Parked by
      decision on 2026-12-26: the agent's built-in recorder stays for now.
- [ ] S3-compatible recording storage (`STORAGE_BACKEND=s3`) for multi-host deployments
- [ ] Retention: configurable purge of calls and recordings older than N days
- [ ] Recording consent / disclosure option
- [x] LLM failover with LiveKit `FallbackAdapter` (`LLM_FALLBACKS`, optional, off by default)
- [ ] Same for STT and TTS, if needed
- [ ] Shared rate-limit store (Postgres) for multi-replica APIs
- [ ] Error tracking (Sentry, enabled by DSN) and OpenTelemetry traces
- [ ] Production LiveKit config example with TURN/TLS
- [ ] Release pipeline: push images tagged with the git SHA to a registry

### Product and UX
- [x] Per-call configuration snapshot: every call records the exact agent configuration it ran with
- [x] Agents per organization, managed in the dashboard with versions (draft / published), instead of files and env
- [x] Tool library per organization: HTTP tools with encrypted credentials, a test button,
      built-in tools listed alongside; agents choose their tools; frozen at publish
- [x] Database tools (PostgreSQL, owner-written queries, read-only unless allowed to change data)
      and editable built-in tools
- [x] Demo store with an inventory agent: stock, orders, cancellations, restock notices
- [ ] Database tools for MySQL and SQL Server, if needed
- [ ] MCP servers as a tool source
- [ ] Version diff view; per-organization provider keys (encrypted)
- [ ] Call search by transcript text (Postgres full-text)
- [x] Organizations (multi-tenancy) with per-organization roles; password change and platform-admin password reset
- [ ] Email invitations; per-organization API keys; optional SSO (OIDC)
- [ ] Browser end-to-end tests (Playwright) for sign-in, console and call detail
- [ ] Dark mode

## Known limitations of v1

- A typed message is added to the conversation only once its reply is about to be spoken
  (LiveKit's default text input handling). If a newer typed message interrupts a reply that is
  still being generated (for example with a slow model), the earlier message is dropped from the
  history. Spoken input is not affected. Fix belongs upstream in LiveKit Agents; working around it
  would require private SDK APIs.

- Recording storage is a local directory, so the agent and the API must share a disk or volume.
- Rate limits are per API process.
- Context from earlier calls with the same caller is not given to the agent. Add it only for
  verified identities (for example, a SIP caller number), behind a setting.
- The backend Docker image is about 1.1 GB, mainly the ML runtime used for voice activity
  detection.
