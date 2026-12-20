import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from safebundle import (
    BundleError, MAX_ARCHIVE, archive, canonical, decode, digest, project,
    verify_archive,
)

ROOT = Path(__file__).resolve().parents[1]
REVIEW = (ROOT / "examples/expected-review.json").read_bytes()


def repack(entries, compression=zipfile.ZIP_STORED):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=compression) as bundle:
        for name, value in entries:
            bundle.writestr(name, value)
    return output.getvalue()


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.archive = archive(REVIEW, digest(REVIEW))

    def test_valid_and_expected_digest(self):
        info = verify_archive(self.archive)
        self.assertFalse(info["expected_sha256_checked"])
        self.assertEqual(info["review_sha256"], digest(REVIEW))
        self.assertEqual(info["archive_sha256"], digest(self.archive))
        self.assertTrue(verify_archive(self.archive, digest(self.archive))["expected_sha256_checked"])

    def test_reissued_archive_requires_independently_trusted_digest(self):
        alternate = canonical({**decode(REVIEW), "diagnostics": {
            **decode(REVIEW)["diagnostics"], "health": "unknown"}})
        other = archive(alternate, digest(alternate))
        self.assertEqual(verify_archive(other)["review_sha256"], digest(alternate))
        with self.assertRaisesRegex(BundleError, "digest mismatched"):
            verify_archive(other, digest(self.archive))

    def test_receipt_forgery_and_extra_entries_refused(self):
        for entries in ([("review.json", REVIEW), ("receipt.json", b"{}")],
                        [("review.json", REVIEW), ("receipt.json", b"{}"), ("../private", b"x")],
                        [("receipt.json", b"{}"), ("review.json", REVIEW)]):
            with self.subTest(entries=len(entries)), self.assertRaises(BundleError):
                verify_archive(repack(entries))

    def test_truncation_corruption_trailing_data_rejected(self):
        damaged = bytearray(self.archive)
        offset = damaged.index(b'"diagnostics"')
        damaged[offset] ^= 1
        for data in (b"not a zip", self.archive[:-10], self.archive + b"extra", bytes(damaged)):
            with self.subTest(length=len(data)), self.assertRaises(BundleError):
                verify_archive(data)

    def test_invalid_utf8_zip_entry_name_refused(self):
        damaged = bytearray(self.archive)
        central = damaged.index(b'PK\x01\x02')
        damaged[central + 9] |= 8  # UTF-8 file name flag
        damaged[central + 46] = 255
        with self.assertRaisesRegex(BundleError, "invalid ZIP archive"):
            verify_archive(bytes(damaged))

    def test_negative_zip_seek_offset_refused(self):
        # Removing bytes from the local-header region leaves stale offsets in
        # the central directory. zipfile may raise ValueError rather than BadZipFile.
        damaged = self.archive[:40] + self.archive[64:]
        with self.assertRaisesRegex(BundleError, "invalid ZIP archive"):
            verify_archive(damaged)

    def test_compression_and_size_limits_rejected(self):
        with self.assertRaises(BundleError):
            verify_archive(repack([("review.json", REVIEW), ("receipt.json", b"{}")], zipfile.ZIP_DEFLATED))
        with self.assertRaises(BundleError):
            verify_archive(b"x" * (MAX_ARCHIVE + 1))

    def test_invalid_capture_window_rejected_at_projection_and_export(self):
        raw = json.loads((ROOT / "examples/synthetic-capture.json").read_bytes())
        raw["events"].insert(3, {"request_id": "private-trace-fixture-def", "event": "request_start", "level": "info"})
        valid = {"request_limit": 3, "completed_requests": 2, "in_flight_requests": 1,
                 "skipped_requests": 0, "skipped_dependency_events": 0}
        raw["capture_window"] = valid
        review = project(raw)
        self.assertEqual(review["diagnostics"]["capture_window"], valid)
        for invalid in ({**valid, "completed_requests": 1}, {**valid, "in_flight_requests": 2},
                        {**valid, "skipped_requests": True}, {**valid, "secret": "FAKE_VALUE"}):
            raw["capture_window"] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(BundleError):
                project(raw)
            review["diagnostics"]["capture_window"] = invalid
            forged = canonical(review)
            with self.assertRaises(BundleError):
                archive(forged, digest(forged))

    def test_capture_window_must_have_complete_contiguous_groups(self):
        raw = json.loads((ROOT / "examples/synthetic-capture.json").read_bytes())
        raw["capture_window"] = {"request_limit": 2, "completed_requests": 2,
                                 "in_flight_requests": 0, "skipped_requests": 0,
                                 "skipped_dependency_events": 0}
        with self.assertRaisesRegex(BundleError, "lifecycle"):
            project(raw)
        raw["events"].insert(1, {"request_id": "private-trace-fixture-def", "event": "request_start", "level": "info"})
        with self.assertRaisesRegex(BundleError, "noncontiguous"):
            project(raw)

    def test_cli_receipt_no_extraction_and_generic_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "bundle.zip"
            bundle.write_bytes(self.archive)
            args = [sys.executable, str(ROOT / "safebundle.py"), "verify", str(bundle)]
            result = subprocess.run([*args, "--expect", digest(self.archive)], capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["archive_sha256"], digest(self.archive))
            self.assertEqual(list(Path(directory).iterdir()), [bundle])
            bundle.write_bytes(repack([("FAKE_SECRET_NAME", b"secret")]))
            result = subprocess.run(args, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"FAKE_SECRET_NAME", result.stderr)


if __name__ == "__main__":
    unittest.main()
