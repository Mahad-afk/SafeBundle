import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from safebundle import (BundleError, MAX_EVENTS, MAX_INPUT, archive, canonical, decode,
                        digest, project, read_regular, validate_review)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples/synthetic-capture.json"
EXPECTED = ROOT / "examples/expected-review.json"
MARKERS = [
    b"SYNTHETIC_NOT_A_REAL_TOKEN_001", b"fake-person@example.invalid",
    b"FAKE_CACHE_PASSWORD", b"FAKE_AUTH_HEADER", b"private-trace-fixture-abc",
    b"private-trace-fixture-def", b"private-request-fixture-content",
]


def load():
    return json.loads(FIXTURE.read_text())


class ProjectionTests(unittest.TestCase):
    def test_exact_known_answer(self):
        projected = project(load())
        self.assertEqual(canonical(projected), EXPECTED.read_bytes())
        self.assertEqual(projected["manifest"], {
            "event_count": 4, "dependency_count": 2, "request_alias_count": 2,
            "omitted_field_count": 6, "raw_request_ids_retained": False,
        })

    def test_diagnostic_correlation_and_failure_retained(self):
        review = project(load())["diagnostics"]
        a, b, c, d = review["events"]
        self.assertEqual(a["request"], b["request"])
        self.assertEqual(b["request"], c["request"])
        self.assertNotEqual(c["request"], d["request"])
        self.assertEqual((b["event"], b["dependency"], c["status_code"]),
                         ("dependency_error", "cache", 503))
        self.assertEqual(review["dependencies"][0], {"name": "cache", "status": "unavailable"})

    def test_raw_markers_and_unknown_keys_absent(self):
        raw = FIXTURE.read_bytes()
        result = canonical(project(load()))
        for marker in MARKERS:
            with self.subTest(marker=marker):
                self.assertIn(marker, raw)
                self.assertNotIn(marker, result)
        for key in (b'"operator"', b'"environment"', b'"url"', b'"headers"',
                    b'"timestamp"', b'"request_id"', b'"message"'):
            self.assertNotIn(key, result)

    def test_adversarial_unknown_field_names_and_values_omitted(self):
        raw = load()
        raw["TOKEN_AS_KEY_123"] = {"secret": "FAKE_NESTED_VALUE"}
        raw["events"][0]["unknown-credential-as-key"] = "FAKE_VALUE"
        result = canonical(project(raw))
        for marker in (b"TOKEN_AS_KEY_123", b"FAKE_NESTED_VALUE", b"unknown-credential-as-key", b"FAKE_VALUE"):
            self.assertNotIn(marker, result)
        self.assertEqual(json.loads(result)["manifest"]["omitted_field_count"], 8)

    def test_aliases_are_local_and_ordered(self):
        raw = load()
        raw["events"].reverse()
        result = project(raw)["diagnostics"]["events"]
        self.assertEqual([x["request"] for x in result], ["R0001", "R0002", "R0002", "R0002"])

    def test_known_fields_invalid_values_rejected(self):
        for field, value in (("event", "FAKE_TOKEN"), ("level", ["info"]), ("request_id", ""),
                             ("request_id", "x"*257), ("status_code", True),
                             ("duration_ms", -1), ("dependency", "private-host")):
            raw = load()
            raw["events"][0][field] = value
            with self.subTest(field=field), self.assertRaises(BundleError) as context:
                project(raw)
            self.assertNotIn("FAKE_TOKEN", str(context.exception))

    def test_bad_version_health_schema(self):
        for field, value in (("schema_version", True), ("schema_version", 2),
                             ("service_version", "1.2.3-private"), ("health", "secret-site")):
            raw = load()
            raw[field] = value
            with self.subTest(field=field), self.assertRaises(BundleError):
                project(raw)

    def test_dependency_duplicate_rejected(self):
        raw = load()
        raw["dependencies"].append(copy.deepcopy(raw["dependencies"][0]))
        with self.assertRaisesRegex(BundleError, "duplicate dependency"):
            project(raw)

    def test_event_count_bound(self):
        raw = load()
        raw["events"] = raw["events"][:1] * (MAX_EVENTS + 1)
        with self.assertRaises(BundleError):
            project(raw)

    def test_duplicate_json_keys_and_malformed_input(self):
        for data in (b'{"x":1,"x":2}', b'{"x":{"private":1,"private":2}}', b'{', b'\xff', b'[NaN]'):
            with self.subTest(data=data), self.assertRaises(BundleError):
                decode(data)

    def test_missing_required_fields(self):
        raw = load()
        del raw["events"]
        with self.assertRaises(BundleError):
            project(raw)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.review = EXPECTED.read_bytes()

    def test_exact_deterministic_archive(self):
        approved = digest(self.review)
        first = archive(self.review, approved)
        self.assertEqual(first, archive(self.review, approved))
        with zipfile.ZipFile(io.BytesIO(first)) as z:
            self.assertEqual(z.namelist(), ["review.json", "receipt.json"])
            self.assertEqual(z.read("review.json"), self.review)
            receipt = json.loads(z.read("receipt.json"))
            self.assertEqual(receipt["review_sha256"], approved)
            self.assertEqual(receipt["review_bytes"], len(self.review))
            for name in z.namelist():
                for marker in MARKERS:
                    self.assertNotIn(marker, z.read(name))

    def test_changed_review_rejected(self):
        changed = self.review.replace(b'"degraded"', b'"unknown"')
        with self.assertRaisesRegex(BundleError, "mismatched"):
            archive(changed, digest(self.review))

    def test_forged_review_with_new_digest_rejected(self):
        review = decode(self.review)
        review["diagnostics"]["events"][0]["message"] = "FAKE_AUTH_HEADER"
        forged = canonical(review)
        with self.assertRaisesRegex(BundleError, "invalid review fields"):
            archive(forged, digest(forged))

    def test_forged_alias_manifest_and_extra_key_rejected(self):
        for change in ("alias", "count", "flag", "nested", "dependency"):
            review = decode(self.review)
            if change == "alias":
                review["diagnostics"]["events"][0]["request"] = "R9999"
            elif change == "count":
                review["manifest"]["request_alias_count"] = 999
            elif change == "flag":
                review["manifest"]["raw_request_ids_retained"] = True
            elif change == "nested":
                review["diagnostics"]["dependencies"][0]["url"] = "secret"
            else:
                review["diagnostics"]["dependencies"].reverse()
            with self.subTest(change=change), self.assertRaises(BundleError):
                validate_review(review)

    def test_noncanonical_bytes_even_if_approved_rejected(self):
        compact = json.dumps(decode(self.review)).encode()
        with self.assertRaisesRegex(BundleError, "not canonical"):
            archive(compact, digest(compact))

    def test_invalid_approval(self):
        for approval in ("", "abc", "A"*64, "0"*64):
            with self.subTest(approval=approval), self.assertRaises(BundleError):
                archive(self.review, approval)


class CLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.review = self.directory / "review.json"
        self.bundle = self.directory / "bundle.zip"

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "safebundle.py"), *map(str, args)],
                              capture_output=True, timeout=5)

    def make_preview(self):
        proc = self.run_cli("preview", FIXTURE, "--out", self.review)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, EXPECTED.read_bytes())
        return proc.stderr

    def test_end_to_end_and_private_permissions(self):
        stderr = self.make_preview()
        approval = digest(self.review.read_bytes())
        self.assertIn(approval.encode(), stderr)
        proc = self.run_cli("export", self.review, "--approve", approval, "--out", self.bundle)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.bundle.read_bytes(), archive(EXPECTED.read_bytes(), approval))
        if os.name == "posix":
            for path in (self.review, self.bundle):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_no_overwrite_preview_and_export(self):
        self.review.write_bytes(b"preserve")
        proc = self.run_cli("preview", FIXTURE, "--out", self.review)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, b"")
        self.assertEqual(self.review.read_bytes(), b"preserve")
        self.review.unlink()
        self.make_preview()
        self.bundle.write_bytes(b"preserve zip")
        proc = self.run_cli("export", self.review, "--approve", digest(self.review.read_bytes()), "--out", self.bundle)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.bundle.read_bytes(), b"preserve zip")
        self.assertEqual(list(self.directory.glob(".safebundle-*")), [])

    def test_source_changes_after_preview_do_not_change_archive(self):
        source = self.directory / "source.json"
        source.write_bytes(FIXTURE.read_bytes())
        proc = self.run_cli("preview", source, "--out", self.review)
        self.assertEqual(proc.returncode, 0)
        source.write_bytes(b"not json anymore")
        proc = self.run_cli("export", self.review, "--approve", digest(self.review.read_bytes()), "--out", self.bundle)
        self.assertEqual(proc.returncode, 0)
        with zipfile.ZipFile(self.bundle) as z:
            self.assertEqual(z.read("review.json"), EXPECTED.read_bytes())

    def test_tampered_preview_creates_no_zip(self):
        self.make_preview()
        approval = digest(self.review.read_bytes())
        self.review.write_bytes(self.review.read_bytes().replace(b'"degraded"', b'"unknown"'))
        proc = self.run_cli("export", self.review, "--approve", approval, "--out", self.bundle)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(self.bundle.exists())

    def test_invalid_capture_has_no_output_or_secret_in_error(self):
        raw = load()
        raw["events"][0]["event"] = "FAKE_TOKEN_IN_INVALID_EVENT"
        source = self.directory / "bad.json"
        source.write_bytes(canonical(raw))
        proc = self.run_cli("preview", source, "--out", self.review)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout, b"")
        self.assertNotIn(b"FAKE_TOKEN_IN_INVALID_EVENT", proc.stderr)
        self.assertFalse(self.review.exists())

    def test_large_input_refused(self):
        large = self.directory / "large.json"
        large.write_bytes(b"x"*(MAX_INPUT+1))
        with self.assertRaisesRegex(BundleError, "size limit"):
            read_regular(large, MAX_INPUT)
        proc = self.run_cli("preview", large, "--out", self.review)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(self.review.exists())

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "requires terminal symlink protection")
    def test_symlink_input_refused(self):
        link = self.directory / "link.json"
        link.symlink_to(FIXTURE)
        proc = self.run_cli("preview", link, "--out", self.review)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(self.review.exists())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX named pipes")
    def test_named_pipe_refused_without_blocking(self):
        fifo = self.directory / "pipe"
        os.mkfifo(fifo)
        proc = self.run_cli("preview", fifo, "--out", self.review)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(self.review.exists())


if __name__ == "__main__":
    unittest.main()
