"""Actual built React UI over loopback, synthetic fixtures only."""
import argparse
from pathlib import Path
import hashlib
import subprocess
import sys
import tempfile
import time
import urllib.request
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8765"

def main(existing_server=False):
    proc = None if existing_server else subprocess.Popen([sys.executable, "web_app.py"], cwd=ROOT)
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(URL, timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                if proc is not None and proc.poll() is not None:
                    raise RuntimeError("Local server exited")
                time.sleep(.2)
        else:
            raise RuntimeError("Local server not ready")
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(accept_downloads=True, viewport={"width": 390, "height": 844})
            external = []
            errors = []
            page.on("request", lambda r: external.append(r.url) if not r.url.startswith((URL + "/", "blob:" + URL + "/")) else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(URL)
            page.get_by_role("button", name="Load synthetic demo").click()
            expect(page.get_by_test_id("review-json")).to_contain_text("503")
            assert "FAKE_AUTH_HEADER" not in page.get_by_test_id("review-json").inner_text()
            button = page.get_by_role("button", name="Download approved ZIP")
            expect(button).to_be_disabled()
            downloads = []
            page.on("download", lambda download: downloads.append(download))

            # Keep real server-produced ZIP bytes but corrupt its digest header.
            def wrong_export_digest(route):
                response = route.fetch()
                assert response.ok
                route.fulfill(response=response, headers={**response.headers, "x-archive-sha256": "0" * 64})

            page.route(URL + "/api/export", wrong_export_digest)
            page.get_by_role("checkbox").check()
            button.click()
            expect(page.get_by_role("alert")).to_contain_text("download refused")
            expect(button).to_be_disabled()
            expect(page.get_by_test_id("archive-sha")).to_have_count(0)
            assert not downloads
            page.unroute(URL + "/api/export", wrong_export_digest)
            page.get_by_role("checkbox").check()
            with page.expect_download() as event:
                button.click()
            path = Path(tmp) / "bundle.zip"
            event.value.save_as(path)
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            expect(page.get_by_test_id("archive-sha")).to_have_text(sha)
            expect(button).to_be_disabled()
            page.get_by_label("Choose ZIP archive").set_input_files(path)
            expected = page.get_by_label("Expected archive SHA-256 (optional)")
            expected.fill("0" * 64)
            page.get_by_role("button", name="Verify archive").click()
            expect(page.get_by_role("alert")).to_contain_text("archive digest mismatched")
            expect(page.get_by_text("Archive verified", exact=True)).to_have_count(0)
            # Correct the expected digest without selecting the same file again.
            expected.fill(sha)
            page.get_by_role("button", name="Verify archive").click()
            expect(page.get_by_text("Trusted digest matched.")).to_be_visible()
            page.get_by_role("button", name="Clear verification").click()
            expect(page.get_by_text("Archive verified", exact=True)).to_have_count(0)
            expect(expected).to_have_value("")
            expect(page.get_by_role("button", name="Verify archive")).to_be_disabled()

            def wrong_verification_receipt(route):
                response = route.fetch()
                assert response.ok
                receipt = response.json()
                receipt["expected_sha256_checked"] = True
                route.fulfill(json=receipt)

            page.route(URL + "/api/verify", wrong_verification_receipt)
            page.get_by_label("Choose ZIP archive").set_input_files(path)
            page.get_by_role("button", name="Verify archive").click()
            expect(page.get_by_role("alert")).to_contain_text("receipt does not match")
            expect(page.get_by_text("Archive verified", exact=True)).to_have_count(0)
            page.unroute(URL + "/api/verify", wrong_verification_receipt)
            page.get_by_role("button", name="Clear verification").click()
            page.get_by_role("checkbox").check()
            page.get_by_label("Choose JSON capture").set_input_files(ROOT / "examples/synthetic-capture.json")
            expect(page.get_by_role("checkbox")).not_to_be_checked()
            expect(button).to_be_disabled()
            page.get_by_label("Choose JSON capture").set_input_files({
                "name": "bad.json", "mimeType": "application/json", "buffer": b"{"})
            expect(page.get_by_role("alert")).to_be_visible()
            expect(page.get_by_test_id("review-json")).to_have_count(0)

            # A mismatched preview must never expose an approvable review.
            def wrong_preview_digest(route):
                response = route.fetch()
                assert response.ok
                payload = response.json()
                payload["review_sha256"] = "0" * 64
                route.fulfill(json=payload)

            page.route(URL + "/api/demo", wrong_preview_digest)
            page.get_by_role("button", name="Load synthetic demo").click()
            expect(page.get_by_role("alert")).to_contain_text("Review digest mismatch")
            expect(page.get_by_role("checkbox")).to_have_count(0)
            expect(page.get_by_test_id("review-json")).to_have_count(0)
            page.unroute(URL + "/api/demo", wrong_preview_digest)
            page.get_by_role("button", name="Load synthetic demo").click()
            expect(page.get_by_test_id("review-json")).to_contain_text("503")
            expect(button).to_be_disabled()
            assert len(downloads) == 1
            assert not external, external
            assert not errors, errors
            browser.close()
    finally:
        if proc is not None:
            proc.terminate()
            proc.wait(timeout=10)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing-server", action="store_true", help="test an already started synthetic loopback server")
    main(parser.parse_args().existing_server)
