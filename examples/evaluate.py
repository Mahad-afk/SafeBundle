"""Known-answer synthetic comparison, not an estimate of real secret recall."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MARKERS = [
    b"SYNTHETIC_NOT_A_REAL_TOKEN_001", b"fake-person@example.invalid",
    b"FAKE_CACHE_PASSWORD", b"FAKE_AUTH_HEADER", b"private-trace-fixture-abc",
    b"private-trace-fixture-def", b"private-request-fixture-content",
]


def main() -> None:
    capture = ROOT / "examples/synthetic-capture.json"
    baseline = capture.read_bytes()
    with tempfile.TemporaryDirectory() as directory:
        preview = Path(directory) / "preview.json"
        archive = Path(directory) / "bundle.zip"
        cli = [sys.executable, str(ROOT / "safebundle.py")]
        p = subprocess.run(cli + ["preview", str(capture), "--out", str(preview)],
                           check=True, capture_output=True)
        reviewed = preview.read_bytes()
        assert p.stdout == reviewed == (ROOT / "examples/expected-review.json").read_bytes()
        import hashlib
        approved = hashlib.sha256(reviewed).hexdigest()
        subprocess.run(cli + ["export", str(preview), "--approve", approved, "--out", str(archive)],
                       check=True, capture_output=True)
        with zipfile.ZipFile(archive) as z:
            assert z.namelist() == ["review.json", "receipt.json"]
            assert z.read("review.json") == reviewed
            assert json.loads(z.read("receipt.json"))["review_sha256"] == approved
            contents = b"\n".join(z.read(name) for name in z.namelist())
        diag = json.loads(reviewed)["diagnostics"]
        first, failure, end, unrelated = diag["events"]
        diagnostic_checks = [
            diag["health"] == "degraded",
            {"name": "cache", "status": "unavailable"} in diag["dependencies"],
            first["request"] == failure["request"] == end["request"] != unrelated["request"],
            failure["event"] == "dependency_error" and failure["dependency"] == "cache",
            end["status_code"] == 503,
            end["duration_ms"] == 130,
        ]
        results = {
            "fixture": "authored synthetic backend incident",
            "baseline_raw_markers_present": sum(marker in baseline for marker in MARKERS),
            "review_markers_present": sum(marker in reviewed for marker in MARKERS),
            "archive_entry_markers_present": sum(marker in contents for marker in MARKERS),
            "diagnostic_checks_passed": sum(diagnostic_checks),
            "diagnostic_checks_total": len(diagnostic_checks),
            "review_and_export_exact_match": True,
        }
        assert results["baseline_raw_markers_present"] == len(MARKERS)
        assert results["review_markers_present"] == results["archive_entry_markers_present"] == 0
        assert all(diagnostic_checks)
        print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
