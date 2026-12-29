"""Same-origin local UI; the CLI core remains the only projection/export engine."""
import asyncio
from pathlib import Path
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import ClientDisconnect
from starlette.concurrency import run_in_threadpool

from safebundle import (BundleError, MAX_INPUT, MAX_REVIEW, MAX_ARCHIVE,
                        archive, canonical, decode, digest, project, verify_archive,
                        read_regular, require)

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1:8765"
ORIGIN = "http://" + HOST
DIST = ROOT / "frontend/dist"
BODY_TIMEOUT_SECONDS = 10
SINGLETON_HEADERS = ("host", "origin", "sec-fetch-site", "x-safebundle",
                     "content-type", "content-encoding", "content-length",
                     "x-review-sha256", "x-expected-sha256")


class BodyTimeout(BundleError):
    """The entire request body must arrive within the local deadline."""

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def local_boundary(request: Request, call_next):
    # Reject rebinding and browser cross-origin access. No CORS middleware.
    host = request.headers.get("host")
    origin = request.headers.get("origin")
    if any(len(request.headers.getlist(name)) > 1 for name in SINGLETON_HEADERS):
        response = JSONResponse({"error": "Ambiguous request headers"}, status_code=400)
    elif host != HOST or (origin is not None and origin != ORIGIN):
        response = JSONResponse({"error": "Local origin required"}, status_code=403)
    elif request.method not in ("GET", "HEAD", "POST"):
        response = JSONResponse({"error": "Unsupported method"}, status_code=405)
    elif request.url.path.startswith("/api/") and (
            request.headers.get("x-safebundle") != "1" or
            request.headers.get("sec-fetch-site") not in (None, "same-origin")):
        response = JSONResponse({"error": "Same-origin application request required"}, status_code=403)
    else:
        try:
            response = await call_next(request)
        except Exception:
            # Never return tracebacks or request bodies to the client.
            response = JSONResponse({"error": "Local processing failed"}, status_code=500)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; object-src 'none'")
    response.headers["X-Frame-Options"] = "DENY"
    return response


async def bounded_body(request: Request, limit: int, media: str) -> bytes:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != media:
        raise BundleError("Unsupported content type")
    if request.headers.get("content-encoding", "identity").lower() != "identity":
        raise BundleError("Unsupported content encoding")
    length = request.headers.get("content-length")
    if length is not None and (not length.isascii() or not length.isdecimal()
                               or len(length) > 12 or int(length) > limit):
        raise BundleError("Input exceeds size limit")
    async def collect():
        data = bytearray()
        async for chunk in request.stream():
            if len(chunk) > limit - len(data):
                raise BundleError("Input exceeds size limit")
            data.extend(chunk)
        return bytes(data)

    try:
        return await asyncio.wait_for(collect(), timeout=BODY_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        raise BodyTimeout("Request body deadline exceeded") from None


def failure(exc: Exception):
    if isinstance(exc, BodyTimeout):
        return JSONResponse({"error": "Request body deadline exceeded"}, status_code=408,
                            headers={"Connection": "close"})
    return JSONResponse({"error": str(exc) if isinstance(exc, BundleError)
                         else "Input interrupted or unavailable"}, status_code=400)


def preview(raw: bytes):
    reviewed = canonical(project(decode(raw)))
    require(len(reviewed) <= MAX_REVIEW, "review exceeds size limit")
    return {"review_text": reviewed.decode("ascii"), "review_sha256": digest(reviewed)}


@app.get("/api/demo")
def demo():
    try:
        return preview(read_regular(ROOT / "examples/synthetic-capture.json", MAX_INPUT))
    except (BundleError, OSError) as exc:
        return failure(exc)


@app.post("/api/preview")
async def make_preview(request: Request):
    try:
        raw = await bounded_body(request, MAX_INPUT, "application/json")
        return await run_in_threadpool(preview, raw)
    except (BundleError, ClientDisconnect) as exc:
        return failure(exc)


@app.post("/api/export")
async def export(request: Request):
    try:
        approved = request.headers.get("x-review-sha256", "")
        reviewed = await bounded_body(request, MAX_REVIEW, "application/json")
        bundle = await run_in_threadpool(archive, reviewed, approved)
        return Response(bundle, media_type="application/zip", headers={
            "Content-Disposition": 'attachment; filename="safebundle.zip"',
            "X-Archive-SHA256": digest(bundle)})
    except (BundleError, ClientDisconnect) as exc:
        return failure(exc)


@app.post("/api/verify")
async def verify(request: Request):
    try:
        expected = request.headers.get("x-expected-sha256")
        bundle = await bounded_body(request, MAX_ARCHIVE, "application/zip")
        return await run_in_threadpool(verify_archive, bundle, expected)
    except (BundleError, ClientDisconnect) as exc:
        return failure(exc)


@app.get("/")
def index():
    if not (DIST / "index.html").is_file():
        return Response("Build the React frontend first; see README.", status_code=503)
    return FileResponse(DIST / "index.html", media_type="text/html")


if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


if __name__ == "__main__":
    # Explicit loopback only, no proxy header trust or access logging.
    uvicorn.run(app, host="127.0.0.1", port=8765, proxy_headers=False,
                access_log=False, limit_concurrency=16, timeout_keep_alive=5)
