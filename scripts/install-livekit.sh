#!/usr/bin/env bash
# Downloads a pinned LiveKit server release into ./bin and verifies its checksum.
set -euo pipefail
VERSION="${LIVEKIT_VERSION:-1.13.11}"
cd "$(dirname "$0")/.."
if [[ -x bin/livekit-server ]] && bin/livekit-server --version 2>/dev/null | grep -q "$VERSION"; then
  echo "livekit-server $VERSION already installed"; exit 0
fi
case "$(uname -s)" in Linux) os=linux ;; Darwin) os=darwin ;; *) echo "Unsupported OS" >&2; exit 1 ;; esac
case "$(uname -m)" in x86_64|amd64) arch=amd64 ;; arm64|aarch64) arch=arm64 ;; *) echo "Unsupported CPU" >&2; exit 1 ;; esac
base="https://github.com/livekit/livekit/releases/download/v${VERSION}"
archive="livekit_${VERSION}_${os}_${arch}.tar.gz"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
curl -fsSL "$base/$archive" -o "$tmp/$archive"
curl -fsSL "$base/checksums.txt" -o "$tmp/checksums.txt"
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
(cd "$tmp" && grep " $archive\$" checksums.txt | sha256 -c -)
mkdir -p bin
tar -xzf "$tmp/$archive" -C "$tmp"
install -m 0755 "$tmp/livekit-server" bin/livekit-server
echo "Installed livekit-server $VERSION to bin/"
