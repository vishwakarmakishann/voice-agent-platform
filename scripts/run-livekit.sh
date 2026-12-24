#!/usr/bin/env bash
# Runs the pinned LiveKit server binary (installed by scripts/install-livekit.sh) for local development.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -x bin/livekit-server ]] || { echo "LiveKit not installed: run 'make setup'" >&2; exit 1; }
export LIVEKIT_CONFIG="$(sh scripts/livekit-config.sh)"
exec bin/livekit-server
