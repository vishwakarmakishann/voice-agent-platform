#!/usr/bin/env bash
# Runs the web app in development on WEB_PORT (default 3000), always that port and no other.
# The port is passed explicitly because process managers such as honcho set PORT for every process.
set -euo pipefail
cd "$(dirname "$0")/.."
port="${WEB_PORT:-3000}"
if (exec 3<>"/dev/tcp/127.0.0.1/${port}") 2>/dev/null; then
  echo "Port ${port} is already in use (WEB_PORT). Stop whatever is using it (Docker stack: make docker-down)," >&2
  echo "or set WEB_PORT in .env to a free port and add http://localhost:<port> to WEB_ORIGINS." >&2
  exit 1
fi
exec npm --prefix frontend run dev -- --port "${port}"
