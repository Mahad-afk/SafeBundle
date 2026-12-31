# SafeBundle

A dependency-free, local research prototype for deliberately structured HTTP-service diagnostics. Share a small, reviewed support bundle rather than raw application logs. The CLI does not discover files, execute external commands, connect to services, scan arbitrary text, or send data anywhere. An optional in-process ASGI adapter records bounded protocol metadata only.

## Run the synthetic demo

Python 3.10+; no runtime dependencies. From this directory, run:

```sh
python -m unittest discover -s tests -v
python examples/evaluate.py
```

For a manual review, choose a new output path in a private directory outside this checkout (the fixture below is synthetic):

```sh
python safebundle.py preview examples/synthetic-capture.json --out review.json
```

Read the entire printed preview or open the saved file. The command prints its SHA-256 to stderr. The expected digest for the checked synthetic input is recorded by the command, not selected automatically. After inspecting it, paste that digest into the following command in place of APPROVAL_SHA256:

```sh
python safebundle.py export review.json --approve APPROVAL_SHA256 --out bundle.zip
```

The export contains exactly two fixed, relative entries: `review.json` (the approved bytes) and `receipt.json` (their checksum and length). The original capture is not re-opened during export; a changed preview is refused. Each destination must be new. Files are created with owner-only permissions on POSIX, written to a sibling temporary file and published using an atomic no-overwrite hard link on supporting local filesystems. A crash can leave a private temporary file; clean it up in the private output directory. There is no automatic transmission.

## Verify a received bundle

The exporter prints the archive SHA-256. Give the recipient the digest separately through an authenticated channel when appropriate. The recipient checks the ZIP without extracting files:

```sh
python safebundle.py verify bundle.zip --expect ARCHIVE_SHA256
```

Without `--expect`, verification checks internal consistency, the allowlisted review schema, and the exact deterministic archive format; it does not establish who created the archive or detect a completely reissued, internally valid archive. With `--expect` it additionally compares the whole archive to the supplied digest. A rejected archive exits 1 and prints no receipt. Extra/duplicate entries, compression, oversize input, changed receipt, trailing bytes and malformed ZIPs are refused. Never open or extract an unverified archive just to inspect it; a successful verification is not an endorsement that its metadata can be shared.

## Integrate an opt-in HTTP capture

Run the independent synthetic demonstration (no HTTP network, external credentials or real records):

```sh
python examples/asgi_demo.py --out demo-review.json
```

Inspect the review in a text editor, copy its printed digest, then export and verify as above using the demo path. One simulated cache failure produces a 503, a second request returns 200, and the fault event shares the failed request's alias. Mock secrets in URI/query, headers, and request/response bodies are not collected. This is an in-process ASGI protocol demonstration, not a live service.

In an authorized ASGI app, use an explicit process-local session:

```python
from capture_http import CaptureSession, record_dependency_failure
from pathlib import Path

session = CaptureSession("1.0.0", request_limit=20)
instrumented_app = session.middleware(existing_asgi_app)

# Inside the app's existing exception/timeout handler, before sending a response:
# record_dependency_failure("cache", timeout=True)

# From an authorized local operator path, after reproducing the incident:
session.stop()
# Wait for accepted in-flight requests, or inspect counts in a snapshot.
approval = session.write_review(
    Path("/private/new-review.json"),
    health="degraded",
    dependencies=[{"name": "cache", "status": "unavailable"}],
)
```

The snippet assumes an existing ASGI app and a private writable directory; there is deliberately no remote capture endpoint. Install only for an authorized short troubleshooting window, stop and discard the session afterwards. At most 100 requests are accepted (default 50), with at most five explicitly recorded dependency events per request and up to eight events including lifecycle and failure metadata. Only finished request groups are included in completion order. Counts identify in-flight, capacity-skipped requests and skipped dependency events (counters saturate at 2,147,483,647); after stop, new requests are not recorded or counted. Incomplete response, cancellation, failed send and application exceptions are handled without inventing a status code. For an HTTP response that announces trailers, completion requires a successful final trailer send after the body ends. The adapter reads only the protocol flags and omits trailer names and values. The status is an observed successful response-start send, not proof the client received the whole response. Durations use monotonic time and saturate at one hour. No scope fields except type, no content, and no exception text are collected; explicit health and dependency assessments are provided by the operator. Capture is process-local, not a distributed trace; per-worker windows and incomplete coverage must be considered. Health is unknown by default. The app still handles its own errors normally.

## Capture contract

Input is one explicit UTF-8 JSON file, at most 1 MiB, with schema_version 1. It must contain these fields:

| Field | Allowed values |
|---|---|
| service_version | Numeric major.minor.patch, each 1–3 digits |
| health | ok, degraded, unavailable, unknown |
| dependencies | At most 16 entries, unique names cache/database/upstream, each with a valid health status |
| events | At most 1,000 entries with request_id (nonempty string, at most 256 characters), event and level |
| event | request_start, request_end, dependency_error, timeout, internal_error |
| level | debug, info, warning, error |
| optional event fields | status_code (100–599), duration_ms (0–3,600,000), dependency (cache/database/upstream) |

Unknown fields in the general capture objects are omitted, including their names and all descendant values. The optional adapter-only `capture_window` object has exact keys: request_limit, completed_requests, in_flight_requests, skipped_requests, skipped_dependency_events. Its counts are bounded and its request groups must be contiguous and contain start/end events. Unknown window fields are refused, not copied. The manifest counts omitted fields at the object level, not each descendant and not the number of secrets. Every request identifier is replaced by an alias R0001, R0002, etc. in first-appearance order; no mapping is exported. Aliases only mean equality within one capture, never identity across captures. Invalid required or optional known fields, duplicate JSON keys, unsupported schemas, oversized files and non-regular files fail. POSIX terminal symlinks are refused. Capture order is retained; the tool makes no claims about causality or completeness of traces. The output preview has a separate 2 MiB limit. This is a deliberately narrow capture format, not a general log parser.

## Evidence and privacy limits

The synthetic comparator sends the raw fixture as its baseline and compares the review and both archive entries against seven distinct authored fake markers. All seven are present in the raw fixture; zero are present in the review and archive entries. Six independently specified diagnostic checks pass, including cache unavailability, HTTP 503 and same-request correlation. This is a known-answer test, not a measurement of real-world sensitivity or diagnostic speed. No real user data or production logs were used.

The allowlist avoids accidentally carrying common free-text fields, headers, URLs, environment variables, exact timestamps and request IDs into the export. Even allowed fields, order, counts and timing can disclose operational or personal information; a malicious producer can encode information in allowed values. Aliasing is not anonymization. The digest binds the approved bytes, not an identity or signature. It does not authenticate the producer or prove the submitted facts. Inspect every preview under your own information-sharing policy; keep files private, delete them when no longer required, and never treat the archive as automatically safe to share.

See [problem brief](PROBLEM.md) for the research, alternatives and user-access gate. We have not established adoption or validated customer demand. Next: exercise the opt-in adapter with a consenting maintainer and compare diagnosis and preparation time against their existing process. Do not collect real captures without authorization.

## Container delivery and recovery

Linux Docker, amd64; the digest-pinned multi-stage image has no runtime Python dependencies and runs as UID/GID 10001. Build and exercise the exact image:

```sh
docker build --platform linux/amd64 --build-arg REVISION="$(git rev-parse HEAD)" -t safebundle:local .
bash scripts/smoke_container.sh safebundle:local
```

For actual private files, give UID/GID 10001 read access to the input and write access to a dedicated output directory; do not make sensitive files world-readable or run as root merely to access them. Mount only selected input files read-only, use a private new output directory, and use `--network none --read-only --cap-drop ALL --security-opt no-new-privileges`. The smoke script uses a private temporary filesystem and only the checked synthetic fixture. There is no daemon or public port to deploy; no Compose/reverse proxy or monitoring stack is required for this CLI.

On main, CI runs the same smoke and a critical-vulnerability Trivy gate, then retains the tested image archive, checksum and image ID as a one-day workflow artifact (not a public registry release). For rollback/recovery, download the desired verified main run's `tested-image-SHA` artifact, extract the outer artifact into `image-export/`, set `SHA` to that exact commit and run:

```sh
(cd image-export && sha256sum -c image.sha256)
gzip -dc image-export/image.tar.gz | docker load
test "$(docker image inspect --format '{{.Id}}' "safebundle:$SHA")" = "$(cat image-export/image-id)"
bash scripts/smoke_container.sh "safebundle:$SHA"
```

GHCR is an explicit main-only workflow dispatch with `publish=true`, after all gates and artifact checksum/identity checks. Permission to publish is not established for this project; the previous portfolio package was denied. No token belongs in source or CLI capture. Use the tested SHA tag (or digest once actually available), not a mutable latest tag. A critical-only scan does not establish absence of other vulnerabilities.

## Validation

Initial main [CI run](https://github.com/Mahad-afk/SafeBundle/actions/runs/50641519384) passed 25 tests on Python 3.10 and 3.13. The capture/verification slice locally passes 44 tests on Python 3.12.16, Ruff F/E9, compileall and the deterministic synthetic comparator. CI exercises both Python versions, demo/export/verify and Docker/Trivy; check the exact commit's Actions results for container evidence. No production integration, hosted deployment or real-user pilot has been performed.

## Optional local React review UI

This new interface uses the same Python projection, canonical review, digest approval and ZIP verification as the CLI. The CLI and its offline Docker image remain dependency-free; the UI adds separate dependencies. From the repository root in PowerShell, with Python 3.10+ and Node 22.12+ (or a supported newer LTS):

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-web.txt
Set-Location frontend
npm ci
npm run build
Set-Location ..
.\.venv\Scripts\python.exe web_app.py
```

Open http://127.0.0.1:8765 only. Use the demo, or choose a structured JSON file, inspect every projected field and the digest, explicitly approve the exact review, download the ZIP, then verify it (optionally with a trusted digest). Selecting a new capture clears approval. The server processes bounded raw bytes in memory, has no capture/session database or uploads to external services, disables access logs and docs, serves built assets on the same origin, rejects foreign Host/Origin and cross-site API requests, and has a restrictive CSP. Do not expose this local-only server through a proxy or public host. Local processes, browser extensions, OS paging, and retained downloads are outside this threat model. Closing the tab is not guaranteed secure memory erasure. The digest proves byte equality, not identity or whether the user actually inspected a review.

Git attributes force LF for canonical JSON fixtures on Windows. Existing worktrees with local changes should preserve those changes before refreshing fixture files from Git. No automatic overwrite or normalization of arbitrary user captures is performed.

Direct UI dependencies and the resolved npm dependency graph are pinned. The lock was generated by the Linux Actions job, including Windows optional native bindings, and checked for registry URLs, integrity fields and direct dependency versions. The separate CI workflow uses npm ci, audits for critical npm vulnerabilities, runs the API tests and built Chromium workflow on Linux and Windows, and checks Windows core fixtures. Python web dependency transitives are not hash-locked. Verify the exact revision's CI before calling the UI validated. The UI is not packaged in the existing CLI Docker image.

### Local request bounds

The UI rejects duplicate security-sensitive request headers, in addition to its loopback and same-origin checks. Preview, export and verify enforce a 10-second total body-read deadline, including chunked requests; a stalled body returns HTTP 408 and closes the connection without producing a partial review or archive. The bounded projection, export and verification operations run in worker threads rather than synchronously blocking the async server loop. This does not make the service safe to expose publicly, nor does the body deadline bound header parsing or all CPU work.

The browser uses Web Crypto on loopback to compute SHA-256 over the received review and ZIP bytes before enabling approval or starting a download. It also checks the verification receipt against the selected archive and whether a trusted digest was supplied. A mismatch fails closed; these redundant consistency checks do not authenticate a compromised local service or prove the content is safe. Failed archive verification retains the selected file for a corrected digest retry; successful verification releases it, and **Clear verification** removes the selection, expected digest and receipt. The browser tests inject mismatched responses to exercise these failure paths.

## Separate local UI image (native Linux)

The optional web image includes the compiled React assets and existing FastAPI runtime; the offline CLI image is unchanged. It accepts no build-time diagnostic files except the authored demo fixture. Build on native Linux with Docker:

```sh
docker build --platform linux/amd64 -f Dockerfile.web -t safebundle-web:local .
docker run --rm --network host --read-only --cap-drop ALL \
  --security-opt no-new-privileges --pids-limit 128 --memory 256m safebundle-web:local
```

Visit http://127.0.0.1:8765. The service retains its hard-coded loopback binding; no port publication, proxy configuration, or external bind is supported. Host networking is intentional to reach the container's unchanged loopback listener from the Linux host browser. It is **not network isolation**: the process shares the host network namespace. Do not use it on a shared/untrusted host or treat it as a network sandbox. For Windows, use the PowerShell native instructions above; Docker Desktop host networking is not validated.

CI builds this separate image, checks non-root UID/GID 10001 and read-only root filesystem, asserts the actual listening address, runs synthetic review/export/verify and the Chromium workflow against it, then scans for critical OS/library vulnerabilities. Test locally on native Linux with `bash scripts/smoke_web_container.sh safebundle-web:local`; add `--browser` after installing the web test requirements and Chromium. The test refuses an already occupied port. The runtime contains no Node toolchain or raw user captures. The Node build-stage tag is mutable and Python transitive web requirements are not hash-locked, so identical rebuilds are not promised. No web registry publication or deployment is part of this change. Stop the container and rebuild an earlier verified revision to roll back; no server-side user state migration is required.

### Web image recovery artifact

The web-container CI job exports the already-smoked and critically scanned image under its exact commit-SHA tag, removes that tag on the disposable CI runner, reloads the archive, checks its image ID and repeats the HTTP smoke. Main retains the checked archive, checksum and image ID as `tested-web-image-SHA` for one day. This is a workflow artifact, not a public registry release. Check the exact run's success and artifact availability before relying on it.

On a trusted, isolated native Linux Docker host, download the desired successful main run's artifact and extract the outer artifact into a new `web-image-export/` directory. Use the helper from the matching source revision, with the full commit SHA:

```sh
SHA=FULL_COMMIT_SHA
bash scripts/web_image_artifact.sh restore "safebundle-web:$SHA" web-image-export
bash scripts/smoke_web_container.sh "safebundle-web:$SHA"
```

The helper refuses an existing tag rather than replacing it, and checks the archive checksum before loading and the image ID afterward. Use only a trusted CI artifact: its bundled checksum is a consistency check, not an independent signature, and loading an untrusted Docker archive is unsafe. A failed identity check must not be followed by running the image. The artifact has short retention and is not a durable backup. No external registry permission or Docker Desktop support is implied.
