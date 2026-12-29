import asyncio
import io
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi.testclient import TestClient
from safebundle import MAX_INPUT, archive, digest
from web_app import app, ORIGIN, bounded_body, BodyTimeout

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = (ROOT / "examples/synthetic-capture.json").read_bytes()
EXPECTED = (ROOT / "examples/expected-review.json").read_bytes()
HEADERS = {"X-SafeBundle": "1", "Origin": ORIGIN, "Content-Type": "application/json"}

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, base_url=ORIGIN)

    def test_demo_and_upload_match_cli(self):
        for response in (self.client.get("/api/demo", headers=HEADERS),
                         self.client.post("/api/preview", headers=HEADERS, content=FIXTURE)):
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertEqual(result["review_text"].encode(), EXPECTED)
            self.assertEqual(result["review_sha256"], digest(EXPECTED))
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertNotIn("FAKE_AUTH_HEADER", response.text)

    def test_export_and_verify_exact_bytes(self):
        exported = self.client.post("/api/export", content=EXPECTED,
                                    headers={**HEADERS, "X-Review-SHA256": digest(EXPECTED)})
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(exported.content, archive(EXPECTED, digest(EXPECTED)))
        with zipfile.ZipFile(io.BytesIO(exported.content)) as z:
            self.assertEqual(z.read("review.json"), EXPECTED)
        verified = self.client.post("/api/verify", content=exported.content, headers={
            **HEADERS, "Content-Type": "application/zip",
            "X-Expected-SHA256": exported.headers["x-archive-sha256"]})
        self.assertEqual(verified.status_code, 200)
        self.assertTrue(verified.json()["expected_sha256_checked"])

    def test_approval_and_changed_bytes_rejected(self):
        for data, headers in ((EXPECTED, HEADERS),
                              (EXPECTED + b" ", {**HEADERS, "X-Review-SHA256": digest(EXPECTED)})):
            self.assertEqual(self.client.post("/api/export", content=data, headers=headers).status_code, 400)

    def test_bad_inputs_and_origin(self):
        for h in ({"Host": "evil.example"}, {"Origin": "https://evil.example"},
                  {"Sec-Fetch-Site": "cross-site"}, {"X-SafeBundle": "0"}):
            self.assertEqual(self.client.post("/api/preview", headers={**HEADERS, **h},
                                              content=FIXTURE).status_code, 403)
        for data, h in ((b"x"*(MAX_INPUT+1), HEADERS), (b"{", HEADERS),
                        (FIXTURE, {**HEADERS, "Content-Type": "text/plain"}),
                        (FIXTURE, {**HEADERS, "Content-Encoding": "gzip"})):
            self.assertEqual(self.client.post("/api/preview", content=data, headers=h).status_code, 400)
        bad = self.client.post("/api/verify", content=b"bad", headers={**HEADERS, "Content-Type":"application/zip"})
        self.assertEqual(bad.status_code, 400)

    def test_stream_limit_without_content_length(self):
        def chunks():
            yield b"x"*MAX_INPUT
            yield b"x"
        self.assertEqual(self.client.post("/api/preview", content=chunks(), headers=HEADERS).status_code, 400)

    def test_duplicate_security_headers_rejected(self):
        for key, value in (("Origin", ORIGIN), ("X-SafeBundle", "1"),
                           ("Content-Type", "application/json")):
            with self.subTest(header=key):
                response = self.client.post("/api/preview", content=FIXTURE,
                    headers=[*HEADERS.items(), (key, value)])
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"], "Ambiguous request headers")

    def test_body_deadline_cancels_stalled_stream(self):
        async def exercise():
            cancelled = asyncio.Event()

            async def stream():
                try:
                    yield b"{"
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

            request = SimpleNamespace(headers={"content-type": "application/json"},
                                      stream=stream)
            with patch("web_app.BODY_TIMEOUT_SECONDS", 0.02):
                with self.assertRaisesRegex(BodyTimeout, "deadline exceeded"):
                    await bounded_body(request, MAX_INPUT, "application/json")
            self.assertTrue(cancelled.is_set())

        asyncio.run(exercise())

    def test_timeout_response_no_partial_preview(self):
        with patch("web_app.bounded_body", side_effect=BodyTimeout("private detail")):
            response = self.client.post("/api/preview", headers=HEADERS, content=FIXTURE)
        self.assertEqual(response.status_code, 408)
        self.assertEqual(response.headers["connection"], "close")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json(), {"error": "Request body deadline exceeded"})
