#!/usr/bin/env bash
# Runs a command with variables from .env, parsed by python-dotenv exactly as the backend parses
# them (quotes, inline comments). Variables already set in the environment take precedence.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f .env ]]; then
  exports="$(uv run --project backend --quiet python scripts/env_exports.py .env)"
  eval "$exports"
fi
exec "$@"
