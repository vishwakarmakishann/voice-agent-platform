# Web

Next.js dashboard: console, calls, analytics and users. It has no secrets and no database access:
`src/app/api/[...path]/route.ts` forwards `/api/*` to the backend (`API_INTERNAL_URL`, default
`http://127.0.0.1:$API_PORT`).

```bash
npm run dev          # from the repo root use `make web`, which loads ../.env
npm run lint
npm run typecheck
npm test
npm run build
npm run gen:api      # regenerate src/lib/api/schema.d.ts (run `make openapi` from the root)
```

- `src/app/`: routes (`(app)` requires sign-in)
- `src/features/`: one folder per screen
- `src/components/`: shared UI and the auth/session provider
- `src/lib/api/`: the typed API client generated from the backend's OpenAPI schema
- `src/lib/protocol.ts`: custom in-call events (see `../docs/protocol.md`)
