"""Local structured diagnostic projection and exact-preview export.

No discovery, networking, raw log redaction, or upload is performed.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
import tempfile
from typing import Any
import zipfile

MAX_INPUT = 1024 * 1024
MAX_REVIEW = 2 * MAX_INPUT
MAX_EVENTS = 1000
MAX_DEPENDENCIES = 16
MAX_OMISSIONS = 20000
MAX_DURATION = 3_600_000
MAX_ARCHIVE = MAX_REVIEW + 4096
MAX_CAPTURE_REQUESTS = 100
MAX_WINDOW_COUNT = 2_147_483_647
POLICY = "http-service-v1"
HEALTH = {"ok", "degraded", "unavailable", "unknown"}
DEPENDENCIES = {"cache", "database", "upstream"}
EVENTS = {"request_start", "request_end", "dependency_error", "timeout", "internal_error"}
LEVELS = {"debug", "info", "warning", "error"}
VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", re.ASCII)
ALIAS = re.compile(r"R[0-9]{4}", re.ASCII)
SHA = re.compile(r"[0-9a-f]{64}", re.ASCII)


class BundleError(ValueError):
    """Public errors are generic and never interpolate capture values."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise BundleError(message)


def obj(value: Any, name: str) -> dict[str, Any]:
    require(isinstance(value, dict), f"{name} must be an object")
    return value


def array(value: Any, limit: int, name: str) -> list[Any]:
    require(isinstance(value, list) and len(value) <= limit, f"{name} exceeds bounds or is not an array")
    return value


def integer(value: Any, low: int, high: int, name: str) -> int:
    require(type(value) is int and low <= value <= high, f"invalid {name}")
    return value


def choice(value: Any, allowed: set[str], name: str) -> str:
    require(isinstance(value, str) and value in allowed, f"invalid {name}")
    return value


def exact_keys(value: dict[str, Any], required: set[str], optional: set[str] | None = None) -> None:
    require(required <= value.keys() <= required | (optional or set()), "invalid review fields")


def omitted(value: dict[str, Any], allowed: set[str]) -> int:
    # Count omitted top-level fields at each projected object, not nested keys.
    return len(value.keys() - allowed)


def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in items:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(_: str) -> None:
    raise BundleError("invalid JSON constant")


def decode(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, BundleError):
            raise
        raise BundleError("malformed UTF-8 JSON") from exc


def canonical(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True,
                       allow_nan=False) + "\n").encode("ascii")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_regular(path: Path, maximum: int) -> bytes:
    # Explicit path only. Reject terminal symlinks and non-regular files on POSIX;
    # O_NONBLOCK prevents hanging while opening a named pipe.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        require(stat.S_ISREG(meta.st_mode), "input must be a regular file")
        require(meta.st_size <= maximum, "input exceeds size limit")
        data = stream.read(maximum + 1)
    require(len(data) <= maximum, "input exceeds size limit")
    return data


def write_new(path: Path, data: bytes) -> None:
    """Publish complete private bytes without replacing an existing destination."""
    fd, name = tempfile.mkstemp(prefix=".safebundle-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(name, path)  # atomic no-clobber on supporting local filesystems
    finally:
        os.unlink(name)


def version(value: Any) -> str:
    require(isinstance(value, str) and VERSION.fullmatch(value) is not None, "invalid service version")
    return value


def event_fields(event: dict[str, Any], request: str) -> dict[str, Any]:
    result = {"request": request,
              "event": choice(event.get("event"), EVENTS, "event"),
              "level": choice(event.get("level"), LEVELS, "level")}
    if "status_code" in event:
        result["status_code"] = integer(event["status_code"], 100, 599, "HTTP status")
    if "duration_ms" in event:
        result["duration_ms"] = integer(event["duration_ms"], 0, MAX_DURATION, "duration")
    if "dependency" in event:
        result["dependency"] = choice(event["dependency"], DEPENDENCIES, "dependency")
    return result


def capture_window(value: Any, alias_count: int) -> dict[str, int]:
    """Validate optional bounded capture metadata; never copy arbitrary fields."""
    window = obj(value, "capture window")
    keys = {"request_limit", "completed_requests", "in_flight_requests",
            "skipped_requests", "skipped_dependency_events"}
    exact_keys(window, keys)
    limit = integer(window["request_limit"], 1, MAX_CAPTURE_REQUESTS, "request limit")
    completed = integer(window["completed_requests"], alias_count, alias_count, "completed requests")
    integer(window["in_flight_requests"], 0, limit - completed, "in-flight requests")
    for key in ("skipped_requests", "skipped_dependency_events"):
        integer(window[key], 0, MAX_WINDOW_COUNT, "skipped count")
    return {key: window[key] for key in keys}


def project(raw: Any) -> dict[str, Any]:
    root = obj(raw, "capture")
    integer(root.get("schema_version"), 1, 1, "capture schema")
    drop = omitted(root, {"schema_version", "service_version", "health", "dependencies", "events", "capture_window"})
    deps = []
    seen_deps = set()
    for item in array(root.get("dependencies"), MAX_DEPENDENCIES, "dependencies"):
        item = obj(item, "dependency")
        name = choice(item.get("name"), DEPENDENCIES, "dependency")
        require(name not in seen_deps, "duplicate dependency")
        seen_deps.add(name)
        deps.append({"name": name, "status": choice(item.get("status"), HEALTH, "dependency status")})
        drop += omitted(item, {"name", "status"})
    aliases: dict[str, str] = {}
    events = []
    for item in array(root.get("events"), MAX_EVENTS, "events"):
        item = obj(item, "event")
        request_id = item.get("request_id")
        require(isinstance(request_id, str) and 0 < len(request_id) <= 256, "invalid request identifier")
        alias = aliases.setdefault(request_id, f"R{len(aliases) + 1:04d}")
        events.append(event_fields(item, alias))
        drop += omitted(item, {"request_id", "event", "level", "status_code", "duration_ms", "dependency"})
    require(drop <= MAX_OMISSIONS, "too many omitted fields")
    review = {
        "schema_version": 1, "policy": POLICY,
        "diagnostics": {
            "service_version": version(root.get("service_version")),
            "health": choice(root.get("health"), HEALTH, "health"),
            "dependencies": sorted(deps, key=lambda x: x["name"]),
            "events": events,
        },
        "manifest": {
            "event_count": len(events), "dependency_count": len(deps),
            "request_alias_count": len(aliases), "omitted_field_count": drop,
            "raw_request_ids_retained": False,
        },
    }
    if "capture_window" in root:
        review["diagnostics"]["capture_window"] = capture_window(root["capture_window"], len(aliases))
    validate_review(review)
    return review


def validate_review(raw: Any) -> None:
    """Enforce the projected shape again at export, even if a review was forged."""
    root = obj(raw, "review")
    exact_keys(root, {"schema_version", "policy", "diagnostics", "manifest"})
    integer(root["schema_version"], 1, 1, "review schema")
    require(root["policy"] == POLICY, "unsupported review policy")
    diag = obj(root["diagnostics"], "diagnostics")
    exact_keys(diag, {"service_version", "health", "dependencies", "events"}, {"capture_window"})
    version(diag["service_version"])
    choice(diag["health"], HEALTH, "health")
    deps = array(diag["dependencies"], MAX_DEPENDENCIES, "dependencies")
    names = []
    for item in deps:
        item = obj(item, "dependency")
        exact_keys(item, {"name", "status"})
        names.append(choice(item["name"], DEPENDENCIES, "dependency"))
        choice(item["status"], HEALTH, "dependency status")
    require(names == sorted(set(names)), "duplicate or unsorted dependencies")
    aliases = set()
    events = array(diag["events"], MAX_EVENTS, "events")
    for event in events:
        event = obj(event, "event")
        exact_keys(event, {"request", "event", "level"}, {"status_code", "duration_ms", "dependency"})
        request = event["request"]
        require(isinstance(request, str) and ALIAS.fullmatch(request) is not None, "invalid request alias")
        if request not in aliases:
            require(request == f"R{len(aliases) + 1:04d}", "noncanonical request alias")
            aliases.add(request)
        event_fields(event, request)
    if "capture_window" in diag:
        capture_window(diag["capture_window"], len(aliases))
        # The optional window contract describes completed, contiguous request
        # groups, unlike the more general legacy explicit capture format.
        groups: list[list[dict[str, Any]]] = []
        for event in events:
            if not groups or groups[-1][0]["request"] != event["request"]:
                groups.append([])
            groups[-1].append(event)
        require(len(groups) == len(aliases), "noncontiguous capture window requests")
        for group in groups:
            kinds = [event["event"] for event in group]
            require(2 <= len(group) <= 8 and kinds[0] == "request_start" and kinds[-1] == "request_end" and
                    all(kind in {"dependency_error", "timeout", "internal_error"} for kind in kinds[1:-1]),
                    "invalid capture window lifecycle")
    m = obj(root["manifest"], "manifest")
    exact_keys(m, {"event_count", "dependency_count", "request_alias_count",
                   "omitted_field_count", "raw_request_ids_retained"})
    for key, expected in (("event_count", len(events)), ("dependency_count", len(deps)),
                          ("request_alias_count", len(aliases))):
        integer(m[key], expected, expected, "manifest count")
    integer(m["omitted_field_count"], 0, MAX_OMISSIONS, "omission count")
    require(m["raw_request_ids_retained"] is False, "invalid raw identifier declaration")


def archive(review_bytes: bytes, approval: str) -> bytes:
    require(len(review_bytes) <= MAX_REVIEW, "review exceeds size limit")
    require(isinstance(approval, str) and SHA.fullmatch(approval) is not None, "invalid approval digest")
    require(hmac.compare_digest(digest(review_bytes), approval), "review changed or approval digest mismatched")
    review = decode(review_bytes)
    validate_review(review)
    require(canonical(review) == review_bytes, "review is not canonical")
    receipt = canonical({"schema_version": 1, "policy": POLICY,
                         "review_sha256": approval, "review_bytes": len(review_bytes)})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as bundle:
        for name, data in (("review.json", review_bytes), ("receipt.json", receipt)):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            bundle.writestr(info, data)
    return out.getvalue()


def verify_archive(data: bytes, expected_sha256: str | None = None) -> dict[str, Any]:
    """Verify without extraction; optionally bind to a separately trusted digest."""
    require(len(data) <= MAX_ARCHIVE, "archive exceeds size limit")
    actual = digest(data)
    if expected_sha256 is not None:
        require(isinstance(expected_sha256, str) and SHA.fullmatch(expected_sha256) is not None, "invalid expected archive digest")
        require(hmac.compare_digest(actual, expected_sha256), "archive digest mismatched")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            entries = bundle.infolist()
            require([entry.filename for entry in entries] == ["review.json", "receipt.json"],
                    "unexpected archive entries")
            for entry, limit in zip(entries, (MAX_REVIEW, 1024)):
                require(entry.compress_type == zipfile.ZIP_STORED and
                        entry.file_size <= limit and entry.compress_size == entry.file_size and
                        not entry.flag_bits & 1, "unsupported or oversized archive entry")
            review = bundle.read(entries[0])
        # Reconstruct the only archive format we issue. This checks the receipt,
        # canonical review schema, ZIP headers, CRCs, metadata and trailing bytes.
        require(hmac.compare_digest(archive(review, digest(review)), data), "archive contents or receipt mismatched")
    except BundleError:
        raise
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError,
            ValueError, struct.error, OverflowError) as exc:
        raise BundleError("invalid ZIP archive") from exc
    return {"schema_version": 1, "policy": POLICY, "review_sha256": digest(review),
            "review_bytes": len(review), "archive_sha256": actual,
            "expected_sha256_checked": expected_sha256 is not None}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("preview", help="create a sanitized local review")
    preview.add_argument("capture", type=Path)
    preview.add_argument("--out", type=Path, required=True)
    export = commands.add_parser("export", help="archive exactly the approved preview")
    export.add_argument("review", type=Path)
    export.add_argument("--approve", required=True, metavar="SHA256")
    export.add_argument("--out", type=Path, required=True)
    verify = commands.add_parser("verify", help="verify a received bundle without extracting it")
    verify.add_argument("bundle", type=Path)
    verify.add_argument("--expect", metavar="SHA256")
    args = parser.parse_args(argv)
    try:
        if args.command == "preview":
            reviewed = canonical(project(decode(read_regular(args.capture, MAX_INPUT))))
            require(len(reviewed) <= MAX_REVIEW, "review exceeds size limit")
            write_new(args.out, reviewed)
            sys.stdout.buffer.write(reviewed)
            print(f"Review SHA-256: {digest(reviewed)}", file=sys.stderr)
        elif args.command == "export":
            reviewed = read_regular(args.review, MAX_REVIEW)
            bundle = archive(reviewed, args.approve)
            write_new(args.out, bundle)
            print(f"Exported archive SHA-256: {digest(bundle)}")
        else:
            receipt = verify_archive(read_regular(args.bundle, MAX_ARCHIVE), args.expect)
            sys.stdout.buffer.write(canonical(receipt))
    except BundleError as exc:
        print(f"SafeBundle: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("SafeBundle: could not read or create the specified local file (no overwrite)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
