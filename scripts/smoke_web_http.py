"""Synthetic, bounded HTTP contract smoke against the packaged local UI."""
import hashlib
import http.client
import io
import json
from pathlib import Path
import re
import time
import zipfile

if not __debug__:
    raise RuntimeError("HTTP smoke requires assertions. Disable Python optimization.")

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORT = 8765
ORIGIN = f"http://{HOST}:{PORT}"
LIMIT = 3 * 1024 * 1024
HEADERS = {"X-SafeBundle": "1", "Origin": ORIGIN}


def request(method, path, body=None, headers=None):
    connection = http.client.HTTPConnection(HOST, PORT, timeout=3)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read(LIMIT + 1)
        assert len(data) <= LIMIT, "oversized smoke response"
        return response.status, dict(response.getheaders()), data
    finally:
        connection.close()


def check(method, path, status, body=None, headers=None):
    code, raw_headers, data = request(method, path, body, headers)
    assert code == status, (path, code, status)
    response_headers = {key.lower(): value for key, value in raw_headers.items()}
    assert response_headers.get("cache-control") == "no-store", path
    assert response_headers.get("x-content-type-options") == "nosniff", path
    return response_headers, data


def main():
    for _ in range(60):
        try:
            _, _, data = request("GET", "/")
            break
        except OSError:
            time.sleep(0.25)
    else:
        raise RuntimeError("Packaged UI did not start")
    headers, html = check("GET", "/", 200)
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    asset = re.search(rb'src="(/assets/[^"]+\.js)"', html)
    assert asset, "missing built React asset"
    _, js = check("GET", asset.group(1).decode("ascii"), 200)
    assert js

    capture = (ROOT / "examples/synthetic-capture.json").read_bytes()
    expected = (ROOT / "examples/expected-review.json").read_bytes()
    review_sha = hashlib.sha256(expected).hexdigest()
    json_headers = {**HEADERS, "Content-Type": "application/json"}
    for method, path, body in (("GET", "/api/demo", None), ("POST", "/api/preview", capture)):
        _, data = check(method, path, 200, body, json_headers)
        review = json.loads(data)
        assert review["review_text"].encode("ascii") == expected
        assert review["review_sha256"] == review_sha
        assert b"FAKE_AUTH_HEADER" not in data
    check("POST", "/api/preview", 403, capture, {**json_headers, "Origin": "https://example.invalid"})
    check("GET", "/", 403, headers={"Host": "example.invalid"})
    check("POST", "/api/export", 400, expected, {**json_headers, "X-Review-SHA256": "0" * 64})
    response_headers, bundle = check("POST", "/api/export", 200, expected,
                                     {**json_headers, "X-Review-SHA256": review_sha})
    archive_sha = hashlib.sha256(bundle).hexdigest()
    assert response_headers["x-archive-sha256"] == archive_sha
    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        assert archive.read("review.json") == expected
    verify_headers = {**HEADERS, "Content-Type": "application/zip", "X-Expected-SHA256": archive_sha}
    _, data = check("POST", "/api/verify", 200, bundle, verify_headers)
    receipt = json.loads(data)
    assert receipt["archive_sha256"] == archive_sha
    assert receipt["review_sha256"] == review_sha
    assert receipt["expected_sha256_checked"] is True
    check("POST", "/api/verify", 400, bundle, {**verify_headers, "X-Expected-SHA256": "0" * 64})
    print("Packaged UI: assets, local boundary, exact review, approved archive and verification passed")


if __name__ == "__main__":
    main()
