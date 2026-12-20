"""Reproduce a synthetic HTTP service failure using ASGI messages, no network."""
import argparse
import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capture_http import CaptureSession, record_dependency_failure  # noqa: E402


async def application(scope, receive, send):
    # This fixture intentionally contains fake secrets. SafeBundle does not read
    # the request body or the response body/header content.
    await receive()
    if scope["path"] == "/private/fixture-failure":
        record_dependency_failure("cache")
        code = 503
    else:
        code = 200
    await send({"type": "http.response.start", "status": code,
                "headers": [(b"x-private", b"FAKE_RESPONSE_HEADER")]})
    await send({"type": "http.response.body", "body": b"FAKE_RESPONSE_BODY"})


async def exercise(app):
    for path in ("/private/fixture-failure", "/private/fixture-ok"):
        messages = []

        async def receive():
            return {"type": "http.request", "body": b"FAKE_REQUEST_BODY"}

        async def send(message):
            messages.append(message)

        await app({"type": "http", "path": path, "query_string": b"token=FAKE_QUERY",
                   "headers": [(b"authorization", b"FAKE_REQUEST_HEADER")]},
                  receive, send)
        assert messages[-1]["body"] == b"FAKE_RESPONSE_BODY"
        assert messages[0]["status"] == (503 if path.endswith("failure") else 200)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    session = CaptureSession("1.0.0", request_limit=2)
    asyncio.run(exercise(session.middleware(application)))
    session.stop()
    sha = session.write_review(args.out, health="degraded",
                               dependencies=[{"name": "cache", "status": "unavailable"}])
    print(f"Review SHA-256: {sha}")


if __name__ == "__main__":
    main()
