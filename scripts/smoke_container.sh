#!/usr/bin/env bash
set -euo pipefail
image="${1:?pass the already built image tag}"
cd "$(dirname "$0")/.."
opts=(--rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges)
docker run "${opts[@]}" "$image" --help >/dev/null
# All preview/export operations use the actual default non-root image user.
# A private tmpfs holds only synthetic data and is discarded when this run ends.
docker run -i "${opts[@]}" \
  --mount "type=bind,source=$PWD/examples,target=/fixtures,readonly" \
  --tmpfs /work:rw,noexec,nosuid,nodev,size=16m,mode=0700,uid=10001,gid=10001 \
  --entrypoint python "$image" - <<'PY'
import hashlib
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import zipfile

assert (os.getuid(), os.getgid()) == (10001, 10001)
assert os.statvfs("/").f_flag & os.ST_RDONLY
assert os.statvfs("/fixtures").f_flag & os.ST_RDONLY
assert {name for _, name in socket.if_nameindex()} == {"lo"}
assert stat.S_IMODE(Path("/work").stat().st_mode) == 0o700
print("Default UID/GID 10001; read-only root and fixtures; loopback-only network")


def invoke(*args, code=0):
    result = subprocess.run(
        [sys.executable, "/app/safebundle.py", *map(str, args)],
        capture_output=True, timeout=10,
    )
    assert result.returncode == code, (args[0], result.returncode, result.stderr)
    return result


review = Path("/work/review.json")
archive = Path("/work/bundle.zip")
result = invoke("preview", "/fixtures/synthetic-capture.json", "--out", review)
reviewed = review.read_bytes()
assert reviewed == Path("/fixtures/expected-review.json").read_bytes() == result.stdout
assert stat.S_IMODE(review.stat().st_mode) == 0o600
approval = hashlib.sha256(reviewed).hexdigest()
assert approval.encode() in result.stderr
# Wrong digest and existing destinations must fail without creating/altering files.
invoke("export", review, "--approve", "0" * 64, "--out", archive, code=1)
assert not archive.exists()
invoke("preview", "/fixtures/synthetic-capture.json", "--out", review, code=1)
assert review.read_bytes() == reviewed
print("Exact preview, owner-only file and no-clobber/approval refusal passed")

invoke("export", review, "--approve", approval, "--out", archive)
original = archive.read_bytes()
assert stat.S_IMODE(archive.stat().st_mode) == 0o600
archive_digest = hashlib.sha256(original).hexdigest()
verified = invoke("verify", archive, "--expect", archive_digest)
receipt = json.loads(verified.stdout)
assert receipt["review_sha256"] == approval
assert receipt["archive_sha256"] == archive_digest
assert receipt["expected_sha256_checked"] is True
invoke("verify", archive, "--expect", "0" * 64, code=1)
invoke("export", review, "--approve", approval, "--out", archive, code=1)
assert archive.read_bytes() == original
with zipfile.ZipFile(archive) as bundle:
    assert bundle.namelist() == ["review.json", "receipt.json"]
    assert bundle.read("review.json") == reviewed
    receipt_bytes = bundle.read("receipt.json")

# Make a schema-valid modification to the review without updating its receipt.
# Verify must refuse even without an independently supplied archive digest.
tampered = Path("/work/tampered.zip")
modified = reviewed.replace(b"503", b"502", 1)
assert modified != reviewed
with zipfile.ZipFile(tampered, "w") as bundle:
    bundle.writestr("review.json", modified)
    bundle.writestr("receipt.json", receipt_bytes)
invoke("verify", tampered, code=1)
assert archive.read_bytes() == original
print("Exact approved export, archive verification and tamper refusal passed")
PY
