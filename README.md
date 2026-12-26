# Voice Platform

A real-time voice agent with an operations dashboard, built on [LiveKit](https://livekit.io).

- **Talk to the agent** from the browser console (speech or typed messages). The agent can use
  tools (current time, hang up) and is built so phone calls over SIP can be added next.
- **Every call is stored**: transcript, per-turn latency (STT, end-of-turn, LLM, TTS, end-to-end),
  tool calls, errors, token usage and a stereo recording (caller and agent on separate channels).
- **Every call is analyzed** after it ends: summary, sentiment, satisfaction and resolution.
- **Dashboard** with call history, call detail with audio playback, analytics and member
  management.
- **Organizations**: several companies can share one installation, each seeing only its own calls.
  People can belong to several organizations with a role in each (owner, admin, viewer).
- **Providers are configuration**: Deepgram for speech, Groq or Google Gemini for the language
  model. Nothing provider- or model-specific is hard-coded.

## How it fits together

```text
Browser ──► web (Next.js) ──/api/*──► api (FastAPI) ──► PostgreSQL ◄── analytics worker
   │                                    │    ▲                │
   │ WebRTC                     tokens  │    │ webhooks       │ recordings
   ▼                                    ▼    │                ▼
LiveKit server ◄──── dispatch ──── agent worker ─────────► storage (local disk / volume)
```

The backend is one Python package with three processes (`api`, `agent`, `analytics`) that share
configuration, models and the database layer. Details: [docs/architecture.md](docs/architecture.md).

## Quickstart

You need API keys for **Deepgram** and for **Groq** or **Google Gemini**.

### Option A: Docker (everything in containers)

Requirements: Docker with Compose v2.

```bash
cp .env.example .env               # add DEEPGRAM_API_KEY and GROQ_API_KEY (or GOOGLE_API_KEY)
make docker-up                     # builds and starts postgres, livekit, api, agent, analytics, web
make docker-user EMAIL=you@example.com   # your platform-admin account (asks for a password)
make docker-org NAME="Acme" SLUG=acme OWNER=you@example.com   # your first organization
make docker-seed-agent ORG=acme NAME="Support agent"        # its first agent, from .env
```

Open <http://localhost:3000> and sign in. Stop with `make docker-down` (data is kept in volumes).
For hot reload while developing in containers, use `make docker-dev`.

### Option B: Local (no Docker)

Requirements: [uv](https://docs.astral.sh/uv/), Node.js 24+, PostgreSQL 16+, `make`.

```bash
# 1. A database for the app (adjust to your PostgreSQL setup)
createuser --pwprompt voice        # choose a password
createdb --owner voice voice_platform

# 2. Configuration and dependencies
make setup                         # creates .env, installs backend + frontend deps and LiveKit
#    edit .env: provider API keys, and DATABASE_URL if your credentials differ

# 3. Database schema, your account and your first organization
make migrate
make user EMAIL=you@example.com                       # platform admin (asks for a password)
make org NAME="Acme" SLUG=acme OWNER=you@example.com  # you become its owner
make seed-agent ORG=acme NAME="Support agent"         # its first agent, from .env

# 4. Run everything in one terminal
make dev
```

Open <http://localhost:3000>. To run processes in separate terminals instead: `make livekit`,
`make api`, `make agent`, `make analytics`, `make web`. If port 8000 is taken on your machine,
set `API_PORT` in `.env`.

### Check that it works

With the stack running, this script plays the browser's role: it starts a call, talks to the agent
over text, asks for the time, says goodbye, and checks the stored call, recording and analysis.

```bash
SMOKE_EMAIL=you@example.com SMOKE_PASSWORD=... uv run --project backend python scripts/smoke_test.py --api http://localhost:3000
```

## Development

| Task | Command |
| :-- | :-- |
| All tests | `make test` (backend integration tests need `TEST_DATABASE_URL` pointing at a disposable database) |
| Lint and type checks | `make lint` |
| Format backend | `make format` |
| After changing the API | `make openapi` (regenerates the frontend's typed client) |
| Try it on your phone | `make phone`, over Tailscale (setup in [docs/operations.md](docs/operations.md#testing-on-your-phone)) |
| New database migration | `cd backend && uv run alembic revision --autogenerate -m "..."` |

CI runs all of the above plus Docker image builds on every pull request.

## Configuration

Infrastructure (database, LiveKit, provider API keys, ports) is configured through environment
variables; [.env.example](.env.example) documents every setting. **Agents** (prompt, greeting,
models, voice, tools, turn handling) are configured per organization in the dashboard, with
versions; the agent variables in `.env` are only read once, by `make seed-agent`. Processes validate their settings at startup and refuse to start on missing or
invalid values. `APP_ENV=production` additionally refuses LiveKit dev credentials and enables
secure cookies.

## Documentation

- [docs/architecture.md](docs/architecture.md): components, call lifecycle, data model, decisions
- [docs/protocol.md](docs/protocol.md): what the agent and the browser exchange during a call
- [docs/operations.md](docs/operations.md): deployment, scaling, monitoring, backups
- [docs/roadmap.md](docs/roadmap.md): what is done and what comes next
- [AGENTS.md](AGENTS.md): rules for anyone (human or AI) changing this code
