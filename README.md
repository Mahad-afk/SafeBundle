# SafeBundle

A dependency-free, local research prototype for deliberately structured HTTP-service diagnostics. Share a small, reviewed support bundle rather than raw application logs. It does not discover files, run external commands, connect to services, scan arbitrary text, or send data anywhere.

## Run the synthetic demo

Python 3.10+; no runtime dependencies. From this directory, run:

```sh
python -m unittest discover -s tests -v
python examples/evaluate.py
```

For a manual review, choose a new output path in a private directory:

```sh
python safebundle.py preview examples/synthetic-capture.json --out review.json
```

Read the entire printed preview or open the saved file. The command prints its SHA-256 to stderr. The expected digest for the checked synthetic input is recorded by the command, not selected automatically. After inspecting it, paste that digest into the following command in place of APPROVAL_SHA256:

```sh
python safebundle.py export review.json --approve APPROVAL_SHA256 --out bundle.zip
```

The export contains exactly two fixed, relative entries: `review.json` (the approved bytes) and `receipt.json` (their checksum and length). The original capture is not re-opened during export; a changed preview is refused. Each destination must be new. Files are created with owner-only permissions on POSIX, written to a sibling temporary file and published using an atomic no-overwrite hard link on supporting local filesystems. A crash can leave a private temporary file; clean it up in the private output directory. There is no automatic transmission.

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

Unknown fields at every projected object are omitted, including their names and all descendant values. The manifest counts omitted fields at the object level, not each descendant and not the number of secrets. Every request identifier is replaced by an alias R0001, R0002, etc. in first-appearance order; no mapping is exported. Aliases only mean equality within one capture, never identity across captures. Invalid required or optional known fields, duplicate JSON keys, unsupported schemas, oversized files and non-regular files fail. POSIX terminal symlinks are refused. Capture order is retained; the tool makes no claims about causality or completeness of traces. The output preview has a separate 2 MiB limit. This is a deliberately narrow capture format, not a general log parser.

## Evidence and privacy limits

The synthetic comparator sends the raw fixture as its baseline and compares the review and both archive entries against seven distinct authored fake markers. All seven are present in the raw fixture; zero are present in the review and archive entries. Six independently specified diagnostic checks pass, including cache unavailability, HTTP 503 and same-request correlation. This is a known-answer test, not a measurement of real-world sensitivity or diagnostic speed. No real user data or production logs were used.

The allowlist avoids accidentally carrying common free-text fields, headers, URLs, environment variables, exact timestamps and request IDs into the export. Even allowed fields, order, counts and timing can disclose operational or personal information; a malicious producer can encode information in allowed values. Aliasing is not anonymization. The digest binds the approved bytes, not an identity or signature. It does not authenticate the producer or prove the submitted facts. Inspect every preview under your own information-sharing policy; keep files private, delete them when no longer required, and never treat the archive as automatically safe to share.

See [problem brief](PROBLEM.md) for the research, alternatives and user-access gate. We have not established adoption or validated customer demand. Next: try an explicit structured fixture contract with one authorized backend maintainer; improve the capture adapter based on that workflow, without logging request bodies or indiscriminately collecting files.

## Validation

Local Python 3.12.16: 25 unittest cases pass, including reject-on-failure and no-overwrite paths, symlink/FIFO refusal, exact archive approval, synthetic marker omission and correlation. Ruff F/E9, compileall, and deterministic CLI evaluation pass. CI is configured for Python 3.10 and 3.13; remote results must be verified before declaring a release. This is not deployed or piloted.
