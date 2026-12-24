# Rules for changing this code

These apply to everyone, human or AI. `frontend/AGENTS.md` adds Next.js-specific notes.

## 1. No hard-coding

- **No hard-coded data**: no cities, coordinates, canned answers, preset responses or lookup
  tables that fake behaviour.
- **No hard-coded providers or models**: STT, LLM, TTS and model identifiers come from settings
  and have **no defaults in code**. Suggested values live in `.env.example`.
- **Operational tunables** (timeouts, limits, intervals) may have defaults, but each one is a
  setting in `backend/src/voice_platform/config.py` and is documented in `.env.example`. Tell the
  user about any new default when you introduce it.
- **No fake speed**: optimise the pipeline (prewarming, connection reuse, turn-detection tuning,
  streaming), never with caches or shortcuts that change answers.
- **Never fabricate data**: if a value is unknown (analysis failed, model not recorded), store
  `NULL` or `unknown` and show `—`. Never show a guessed "resolved" or "neutral".

## 2. Where things go

| Change | Place |
| :-- | :-- |
| New setting | `config.py` (the only module that reads the environment) + `.env.example` + the process that needs it |
| New provider | One builder in `providers/__init__.py` + the `Literal` in `config.py` + key validation |
| New agent tool | `agent/tools.py`, enabled by name through `AGENT_TOOLS` |
| Database change | Edit `db/models.py`, then `uv run alembic revision --autogenerate`, review the file, commit it. Processes never run DDL. |
| Queries | `calls/repository.py` (or a sibling repository); never raw SQL in routers or the agent |
| API change | Router + `api/schemas.py`, then `make openapi` so the frontend's typed client is regenerated (CI checks it) |
| Room messages | `agent/events.py` and `frontend/src/lib/protocol.ts` together, plus `docs/protocol.md` |
| Frontend data | The generated client in `frontend/src/lib/api/`; no hand-written response types |

## 3. Quality bar

- `make lint` and `make test` pass. New behaviour comes with tests: unit tests for logic,
  integration tests (real Postgres) for queries and endpoints.
- Run `scripts/smoke_test.py` against a running stack after changing the agent, the call lifecycle
  or the console.
- Verify LiveKit SDK APIs against the installed version
  (`backend/.venv/lib/python3.13/site-packages/livekit/`) before relying on them. The SDK is
  pinned to a minor version; raising it means re-running the smoke test.
- Keep changes small and production-ready. Explain architectural changes before making them and
  update `docs/architecture.md` in the same change.
- Never commit secrets. `.env` is git-ignored; only `.env.example` is committed.
