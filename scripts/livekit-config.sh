#!/usr/bin/env sh
# Prints the LiveKit server YAML config built from environment variables.
# Used by the local workflow (scripts/run-livekit.sh) and the Docker image (deploy/livekit.Dockerfile).
set -eu
: "${LIVEKIT_API_KEY:?}" "${LIVEKIT_API_SECRET:?}"
cat <<YAML
port: 7880
bind_addresses: ["${LIVEKIT_BIND_ADDRESS:-127.0.0.1}"]
rtc:
  tcp_port: 7881
  port_range_start: ${LIVEKIT_RTC_PORT_START:-50000}
  port_range_end: ${LIVEKIT_RTC_PORT_END:-50100}
  use_external_ip: false
  node_ip: ${LIVEKIT_NODE_IP:-127.0.0.1}
keys:
  ${LIVEKIT_API_KEY}: ${LIVEKIT_API_SECRET}
webhook:
  api_key: ${LIVEKIT_API_KEY}
  urls:
    - ${LIVEKIT_WEBHOOK_URL:-http://127.0.0.1:${API_PORT:-8000}/api/webhooks/livekit}
room:
  empty_timeout: 60
  departure_timeout: 20
logging:
  level: ${LIVEKIT_LOG_LEVEL:-info}
YAML
