# Backend

One Python package (`voice_platform`) with three processes and a few admin commands:

```bash
uv run voice-platform api          # HTTP API (API_HOST / API_PORT)
uv run voice-platform agent dev    # LiveKit agent worker (`start` in production)
uv run voice-platform analytics    # post-call analytics worker
uv run voice-platform migrate      # apply database migrations
uv run voice-platform create-user --email you@example.com --role admin
uv run voice-platform openapi -o ../frontend/src/lib/api/openapi.json
```

Settings come from the environment, or from `../.env` when it exists (see `../.env.example`).

## Tests

```bash
uv run pytest                                   # unit tests; integration tests are skipped
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/scratch uv run pytest   # everything
```

`TEST_DATABASE_URL` must point at a **disposable** database: the integration suite drops and
re-creates its schema.

Code map and design notes: [../docs/architecture.md](../docs/architecture.md).
