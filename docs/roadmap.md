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
- [ ] S3-compatible recording storage (`STORAGE_BACKEND=s3`) for multi-host deployments
- [ ] Retention: configurable purge of calls and recordings older than N days
- [ ] Recording consent / disclosure option
- [ ] Provider failover with LiveKit `FallbackAdapter` (optional secondary STT/LLM/TTS)
- [ ] Shared rate-limit store (Postgres) for multi-replica APIs
- [ ] Error tracking (Sentry, enabled by DSN) and OpenTelemetry traces
- [ ] Production LiveKit config example with TURN/TLS
- [ ] Release pipeline: push images tagged with the git SHA to a registry

### Product and UX
- [ ] Prompt and greeting management in the dashboard (versioned), instead of files and env
- [ ] Call search by transcript text (Postgres full-text)
- [ ] Password change and admin password reset in the dashboard; optional SSO (OIDC)
- [ ] Browser end-to-end tests (Playwright) for sign-in, console and call detail
- [ ] Dark mode

## Known limitations of v1

- Recording storage is a local directory, so the agent and the API must share a disk or volume.
- Rate limits are per API process.
- Context from earlier calls with the same caller is not given to the agent. Add it only for
  verified identities (for example, a SIP caller number), behind a setting.
- The backend Docker image is about 1.1 GB, mainly the ML runtime used for voice activity
  detection.
