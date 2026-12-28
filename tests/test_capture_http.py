import asyncio
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from capture_http import CaptureSession, record_dependency_failure
from safebundle import BundleError, archive, decode, digest, verify_archive


async def call(app, *, scope=None, send=None):
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"FAKE_REQUEST_BODY"}

    async def collect(message):
        messages.append(message)

    await app(scope or {"type": "http", "path": "/FAKE_PRIVATE_PATH",
                        "query_string": b"FAKE_QUERY_TOKEN",
                        "headers": [(b"authorization", b"FAKE_AUTH_TOKEN")],
                        "client": ("FAKE_CLIENT", 54321)},
              receive, send or collect)
    return messages


async def response(send, status=200):
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"x-private", b"FAKE_RESPONSE_HEADER")]})
    await send({"type": "http.response.body", "body": b"FAKE_RESPONSE_BODY"})


class CaptureTests(unittest.IsolatedAsyncioTestCase):
    async def test_failure_correlation_and_pass_through(self):
        session = CaptureSession("1.0.0")

        async def app(scope, receive, send):
            self.assertEqual((await receive())["body"], b"FAKE_REQUEST_BODY")
            self.assertTrue(record_dependency_failure("cache"))
            self.assertFalse(record_dependency_failure("FAKE_PRIVATE_HOST"))
            await response(send, 503)

        messages = await call(session.middleware(app))
        self.assertEqual(messages[-1]["body"], b"FAKE_RESPONSE_BODY")
        review = session.review(health="degraded", dependencies=[{"name": "cache", "status": "unavailable"}])
        self.assertNotIn(b"FAKE_", review)
        result = decode(review)["diagnostics"]
        self.assertEqual([e["event"] for e in result["events"]],
                         ["request_start", "dependency_error", "request_end"])
        self.assertEqual({e["request"] for e in result["events"]}, {"R0001"})
        self.assertEqual(result["events"][-1]["status_code"], 503)
        self.assertEqual(result["capture_window"]["completed_requests"], 1)
        self.assertEqual(verify_archive(archive(review, digest(review)))["review_sha256"], digest(review))

    async def test_request_and_dependency_bounds_and_stop(self):
        session = CaptureSession("1.0.0", request_limit=1)
        observed = []

        async def app(scope, receive, send):
            observed.append([record_dependency_failure("upstream", timeout=True) for _ in range(8)])
            await response(send)

        wrapped = session.middleware(app)
        await call(wrapped)
        await call(wrapped)
        session.stop()
        await call(wrapped)
        result = decode(session.review())["diagnostics"]
        self.assertEqual(observed[0], [True] * 5 + [False] * 3)
        self.assertEqual(observed[1:], [[False] * 8, [False] * 8])
        self.assertEqual(result["capture_window"], {"request_limit": 1, "completed_requests": 1,
                         "in_flight_requests": 0, "skipped_requests": 1, "skipped_dependency_events": 3})
        self.assertEqual(len(result["events"]), 7)
        self.assertEqual(sum(e["event"] == "timeout" for e in result["events"]), 5)

    async def test_inflight_and_concurrent_requests_do_not_mix(self):
        session = CaptureSession("1.0.0", request_limit=2)
        entered = asyncio.Event()
        finish = asyncio.Event()

        async def app(scope, receive, send):
            if scope["path"] == "/first":
                self.assertTrue(record_dependency_failure("cache"))
                entered.set()
                await finish.wait()
                self.assertTrue(record_dependency_failure("database"))
                await response(send, 503)
            else:
                self.assertTrue(record_dependency_failure("upstream", timeout=True))
                await response(send)

        wrapped = session.middleware(app)
        first = asyncio.create_task(call(wrapped, scope={"type": "http", "path": "/first"}))
        await entered.wait()
        await call(wrapped, scope={"type": "http", "path": "/second"})
        intermediate = decode(session.review())["diagnostics"]
        self.assertEqual(intermediate["capture_window"]["in_flight_requests"], 1)
        self.assertEqual(intermediate["capture_window"]["completed_requests"], 1)
        self.assertEqual([e.get("dependency") for e in intermediate["events"] if "dependency" in e], ["upstream"])
        finish.set()
        await first
        result = decode(session.review())["diagnostics"]
        groups = {}
        for event in result["events"]:
            if "dependency" in event:
                groups.setdefault(event["request"], []).append(event["dependency"])
        self.assertEqual(list(groups.values()), [["upstream"], ["cache", "database"]])

    async def test_exception_is_propagated_without_invented_status_or_text(self):
        session = CaptureSession("1.0.0")

        async def app(scope, receive, send):
            raise RuntimeError("FAKE_PRIVATE_EXCEPTION")

        with self.assertRaisesRegex(RuntimeError, "FAKE_PRIVATE_EXCEPTION"):
            await call(session.middleware(app))
        review = session.review()
        self.assertNotIn(b"FAKE_PRIVATE_EXCEPTION", review)
        events = decode(review)["diagnostics"]["events"]
        self.assertEqual([e["event"] for e in events], ["request_start", "internal_error", "request_end"])
        self.assertNotIn("status_code", events[-1])
        self.assertFalse(record_dependency_failure("cache"))

    async def test_announced_trailers_require_a_successful_final_send(self):
        start = {"type": "http.response.start", "status": 200, "trailers": True}
        body = {"type": "http.response.body", "body": b"FAKE_BODY"}
        partial = {"type": "http.response.trailers", "more_trailers": True,
                   "headers": [(b"x-private", b"FAKE_TRAILER")]}
        final = {"type": "http.response.trailers", "headers": [(b"x-private", b"FAKE_FINAL")]}
        for trailing, expected in (([], "warning"), ([partial], "warning"),
                                   ([partial, final], "info")):
            with self.subTest(trailing=trailing):
                session = CaptureSession("1.0.0")
                sent = [start, body, *trailing]

                async def app(scope, receive, send):
                    for message in sent:
                        await send(message)

                self.assertEqual(await call(session.middleware(app)), sent)
                review = session.review()
                self.assertNotIn(b"FAKE_", review)
                self.assertEqual(decode(review)["diagnostics"]["events"][-1]["level"], expected)

    async def test_app_handles_failed_final_trailer_send(self):
        session = CaptureSession("1.0.0")

        async def transport(message):
            if message["type"] == "http.response.trailers":
                raise OSError("disconnected")

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "trailers": True})
            await send({"type": "http.response.body", "body": b""})
            with self.assertRaises(OSError):
                await send({"type": "http.response.trailers", "headers": []})

        await call(session.middleware(app), send=transport)
        end = decode(session.review())["diagnostics"]["events"][-1]
        self.assertEqual((end["status_code"], end["level"]), (200, "warning"))

    async def test_failed_send_not_counted_as_sent_status(self):
        session = CaptureSession("1.0.0")

        async def app(scope, receive, send):
            await response(send)

        async def blocked(message):
            raise OSError("FAKE_TRANSPORT_ERROR")

        with self.assertRaises(OSError):
            await call(session.middleware(app), send=blocked)
        end = decode(session.review())["diagnostics"]["events"][-1]
        self.assertNotIn("status_code", end)
        self.assertEqual(end["level"], "error")

    async def test_cancellation_and_late_child_hook(self):
        session = CaptureSession("1.0.0")
        entered = asyncio.Event()
        go = asyncio.Event()
        child = None

        async def late():
            await go.wait()
            return record_dependency_failure("cache")

        async def app(scope, receive, send):
            nonlocal child
            child = asyncio.create_task(late())
            entered.set()
            await asyncio.Future()

        task = asyncio.create_task(call(session.middleware(app)))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        go.set()
        self.assertFalse(await child)
        events = decode(session.review())["diagnostics"]["events"]
        self.assertEqual([e["event"] for e in events], ["request_start", "request_end"])
        self.assertEqual(events[-1]["level"], "warning")

    async def test_non_http_not_recorded(self):
        session = CaptureSession("1.0.0")

        async def app(scope, receive, send):
            self.assertFalse(record_dependency_failure("cache"))
            await send({"type": "websocket.close"})

        self.assertEqual(await call(session.middleware(app), scope={"type": "websocket"}),
                         [{"type": "websocket.close"}])
        self.assertEqual(decode(session.review())["diagnostics"]["events"], [])

    def test_invalid_configuration_and_private_no_clobber(self):
        for limit in (0, True, 101):
            with self.subTest(limit=limit), self.assertRaises(BundleError):
                CaptureSession("1.0.0", request_limit=limit)
        session = CaptureSession("1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "review.json"
            sha = session.write_review(output)
            self.assertEqual(sha, digest(output.read_bytes()))
            with self.assertRaises(FileExistsError):
                session.write_review(output)
            self.assertEqual(sha, digest(output.read_bytes()))

    def test_reproducible_demo_cli_and_recipient_workflow(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            review = Path(directory) / "review.json"
            bundle = Path(directory) / "bundle.zip"
            result = subprocess.run([sys.executable, str(root / "examples/asgi_demo.py"),
                                     "--out", str(review)], capture_output=True, timeout=5, check=True)
            self.assertNotIn(b"FAKE_", review.read_bytes())
            data = decode(review.read_bytes())["diagnostics"]
            self.assertEqual([e["status_code"] for e in data["events"] if "status_code" in e], [503, 200])
            self.assertIn(digest(review.read_bytes()).encode(), result.stdout)
            subprocess.run([sys.executable, str(root / "safebundle.py"), "export", str(review),
                            "--approve", digest(review.read_bytes()), "--out", str(bundle)],
                           capture_output=True, timeout=5, check=True)
            checked = subprocess.run([sys.executable, str(root / "safebundle.py"), "verify", str(bundle),
                                      "--expect", digest(bundle.read_bytes())],
                                     capture_output=True, timeout=5, check=True)
            self.assertTrue(decode(checked.stdout)["expected_sha256_checked"])
