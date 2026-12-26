#!/usr/bin/env bash
# Makes the local stack reachable from your own devices (e.g. your phone) over Tailscale, with
# HTTPS so mobile browsers allow the microphone. Only devices signed in to your tailnet can reach
# it; nothing is exposed to the internet. Run `make phone`; `make phone-off` undoes it.
#
#   https://<this-machine>.<tailnet>.ts.net        -> the web app (WEB_PORT)
#   https://<this-machine>.<tailnet>.ts.net:8443   -> LiveKit signaling (port 7880)
#
# Media (audio) goes straight to this machine's Tailscale IP, which LiveKit must advertise:
# the script prints the .env lines that do that. Needs Tailscale installed, signed in, HTTPS
# certificates enabled for the tailnet, and this user set as operator (see docs/operations.md).
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v tailscale >/dev/null; then
  echo "Tailscale is not installed: see 'Testing on your phone' in docs/operations.md." >&2
  exit 1
fi

if [[ "${1:-}" == "off" ]]; then
  tailscale serve --https=443 off || true
  tailscale serve --https=8443 off || true
  echo "Stopped serving. Restore LIVEKIT_PUBLIC_URL and LIVEKIT_NODE_IP in .env (see .env.example)."
  exit 0
fi

status="$(tailscale status --json)"
read -r host ip < <(printf '%s' "$status" | uv run --project backend --quiet python -c '
import json, sys
me = json.load(sys.stdin)["Self"]
ipv4 = [a for a in me["TailscaleIPs"] if "." in a]
print(me["DNSName"].rstrip("."), ipv4[0])
')
if [[ -z "$host" || -z "$ip" ]]; then
  echo "Tailscale is not signed in: run 'sudo tailscale up' first." >&2
  exit 1
fi

web_port="${WEB_PORT:-3000}"
tailscale serve --bg --https=443 "http://127.0.0.1:${web_port}"
tailscale serve --bg --https=8443 "http://127.0.0.1:7880"

origins="${WEB_ORIGINS:-http://localhost:${web_port}}"
[[ ",${origins}," == *",https://${host},"* ]] || origins="${origins},https://${host}"

cat <<TEXT

Serving on your tailnet:
  web app  https://${host}
  LiveKit  wss://${host}:8443

Set these in .env, then restart make dev:
  WEB_ORIGINS=${origins}
  LIVEKIT_PUBLIC_URL=wss://${host}:8443
  LIVEKIT_NODE_IP=${ip}

Then open https://${host} on your phone (Tailscale app on and signed in).
TEXT
