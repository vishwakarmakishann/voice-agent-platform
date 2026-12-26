# Operations

## Deploying

Both supported workflows run the same images and commands:

| Process | Command | Notes |
| :-- | :-- | :-- |
| Migrations | `voice-platform migrate` | Run once per deploy, before the other processes start. |
| API | `voice-platform api` | Set `API_HOST=0.0.0.0` in containers. Health: `/healthz` (process), `/readyz` (database). |
| Agent | `voice-platform agent start` | Production mode: JSON logs and warm idle processes. On `SIGTERM` it stops taking jobs and lets running calls finish. |
| Analytics | `voice-platform analytics` | Stops cleanly on `SIGTERM`; work in progress is re-queued after `ANALYTICS_RUNNING_TIMEOUT_MINUTES`. |
| Web | `node server.js` (frontend image) | Needs only `API_INTERNAL_URL`. |

Production checklist:

- `APP_ENV=production`, `LOG_FORMAT=json`.
- Real LiveKit key and secret (at least 32 characters; the processes refuse the dev pair).
- HTTPS in front of the web app. Cookies are `Secure` in production, so plain HTTP sign-in fails.
- `WEB_ORIGINS` set to the public origin of the web app.
- The API reachable **only** through the web app or your reverse proxy (`TRUST_FORWARDED_FOR=true`
  trusts the first `X-Forwarded-For` hop).
- LiveKit reachable by browsers on its signalling port and its UDP range. Set `LIVEKIT_NODE_IP` to
  the address browsers can reach, and add TURN/TLS for restrictive networks (see the LiveKit
  deployment docs). LiveKit Cloud is a drop-in alternative: set `LIVEKIT_URL`,
  `LIVEKIT_PUBLIC_URL` and the credentials.
- The LiveKit webhook pointing at `https://<api>/api/webhooks/livekit`.
- Managed PostgreSQL with backups. Recordings on a volume (single host) shared by the agent and the
  API, until the S3 backend lands (see the roadmap).

## Scaling

- **web, api, analytics**: stateless; add replicas. The rate limiter is per API process, so with N
  API replicas the effective limits are N times higher (see the roadmap).
- **agent**: each call is a child process. `AGENT_IDLE_PROCESSES` keeps that many started and
  ready (with the voice-activity model loaded), so a new call does not wait for a process to spawn;
  each one costs memory. LiveKit stops sending jobs to a worker above its load
  threshold, so add workers or hosts as calls grow. Each call process holds at most two database
  connections.
- **Database connections**: roughly `(api + analytics replicas) × (DB_POOL_SIZE + DB_MAX_OVERFLOW)`
  plus two per concurrent call. Use PgBouncer if that approaches `max_connections`.

## Monitoring

- Logs: one JSON object per line in production. Every line logged during a call carries `call_id`,
  and API errors carry `request_id` (also returned to the client).
- Agent metrics: set `AGENT_METRICS_PORT` to expose LiveKit Agents' Prometheus metrics.
- Worth alerting on: `/readyz` failures; calls with `status = failed`; `analysis_status = failed`;
  p95 `e2e_latency_ms` (from `/api/stats`); calls marked `abandoned` (each one means a worker died
  or a caller never joined).

## Data

- **Backups**: back up PostgreSQL and the recordings volume together. A call row points at its
  recording through `recording_key`.
- **Deleting a call** in the dashboard is a soft delete: it disappears from lists and is excluded
  from analysis, but the transcript and recording are kept. A retention job that purges old calls
  and their recordings is on the roadmap. Until then, purge manually if your policy requires it.
- **Personal data**: transcripts and recordings contain what callers say. Restrict dashboard access
  to people who need it, and tell callers that calls are recorded (`AGENT_GREETING` is a natural
  place).

## Testing on your phone

Mobile browsers only allow the microphone on HTTPS pages, so the phone reaches the local stack
through [Tailscale](https://tailscale.com): a private network between your own devices that
gives this machine an HTTPS address with a valid certificate. Nothing is exposed to the
internet; only devices signed in to your Tailscale account can open it. The free Personal plan
is enough (it is for non-commercial use).

One-time setup:

1. Laptop: install Tailscale and sign in (opens a browser):
   `curl -fsSL https://tailscale.com/install.sh | sh`, then `sudo tailscale up`.
2. Let your user run `tailscale serve` without sudo: `sudo tailscale set --operator=$USER`.
3. In the [Tailscale admin console](https://login.tailscale.com/admin/dns), under DNS, keep
   MagicDNS on and enable HTTPS Certificates.
4. Phone: install the Tailscale app (App Store or Play Store) and sign in with the same account.
5. Laptop: `make phone`. It serves the web app at `https://<machine>.<tailnet>.ts.net` and
   LiveKit at port 8443 of the same name, and prints three lines for `.env`
   (`WEB_ORIGINS`, `LIVEKIT_PUBLIC_URL`, `LIVEKIT_NODE_IP`). Set them and restart `make dev`.

Then, with Tailscale on, open the printed `https://` address in the phone's browser. The laptop
can keep using `http://localhost:3000`, as long as Tailscale is running on it (LiveKit is
reached through the Tailscale address). The serve setting survives restarts; `make phone-off`
removes it, after which `LIVEKIT_PUBLIC_URL` and `LIVEKIT_NODE_IP` go back to the values in
`.env.example`.

The first visit to the address takes a few seconds while Tailscale obtains the certificate.
Over mobile data, audio may go through Tailscale's relays when a direct connection is not
possible, which adds some delay.

## Common tasks

| Task | Local | Docker |
| :-- | :-- | :-- |
| Create a platform admin | `make user EMAIL=…` | `make docker-user EMAIL=…` |
| Create an organization | `make org NAME="Acme" SLUG=acme OWNER=…` (or the dashboard, as platform admin) | `make docker-org NAME=… SLUG=… OWNER=…` |
| Add someone to an organization | Members page (owner or admin of that organization) | same |
| Create an organization's first agent from `.env` | `make seed-agent ORG=acme NAME="Support agent"` | `make docker-seed-agent ORG=… NAME=…` |
| Change an agent | Agents page: edit the draft, test it from the console, then publish | same |
| Add a tool, or adjust a built-in tool | Tools page (owner or admin); then tick it on an agent and publish | same |
| Try the demo store and inventory agent | `make demo-inventory ORG=acme` rebuilds a separate `demo_inventory` database (random stock and past orders; rules as database functions: 10-digit Indian mobile numbers, orders and cancellations quoted first and confirmed a few seconds later; a login limited to those functions), eight tools, and an "Inventory agent". A new agent copies its models from the newest published agent (`MODELS_FROM="Name"` to choose); rerunning resets its prompt and tools and keeps its models. Needs `TOOLS_ALLOW_PRIVATE_NETWORKS=true`, since the database is local | `docker compose exec api voice-platform demo-inventory --org acme` |
| Apply migrations | `make migrate` | runs automatically on `up` |
| Re-run analysis for a call | Call detail page, "Re-run analysis" (organization admin) | same |
| Change your password | Account page (signs out your other sessions) | same |
| Reset someone's password | Accounts page, as platform admin (signs the user out everywhere) | same |
