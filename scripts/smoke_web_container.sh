#!/usr/bin/env bash
set -euo pipefail
image="${1:?image tag required}"
mode="${2:-}"
if [[ -n "$mode" && "$mode" != "--browser" ]]; then
  echo "Unknown smoke mode" >&2
  exit 2
fi
# Native Linux only. Never probe another service already occupying the port.
if ! listeners=$(ss -H -ltn 'sport = :8765'); then
  echo "Cannot check port 8765" >&2
  exit 1
fi
if [[ -n "$listeners" ]]; then
  echo "Port 8765 already in use" >&2
  exit 1
fi
cid="$(docker run --rm -d --network host --read-only --cap-drop ALL \
  --security-opt no-new-privileges --pids-limit 128 --memory 256m "$image")"
trap 'docker rm -f "$cid" >/dev/null 2>&1 || true' EXIT
test "$(docker inspect --format '{{.HostConfig.ReadonlyRootfs}}' "$cid")" = true
docker exec "$cid" python -c 'import os, shutil; assert os.getuid() == os.getgid() == 10001; assert shutil.which("node") is None'
python scripts/smoke_web_http.py
# Confirm the server did not widen its socket to 0.0.0.0 or IPv6.
test "$(ss -H -ltn 'sport = :8765' | awk '{print $4}')" = '127.0.0.1:8765'
if [[ "$mode" == "--browser" ]]; then
  python web_tests/browser_flow.py --existing-server
fi
