"""Opt-in, process-local ASGI diagnostics for a short troubleshooting window.

No request/response content, URI, header, client address, or exception text is read.
Install only around an authorized app; there is no HTTP export endpoint.
"""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from time import monotonic_ns
from typing import Any

from safebundle import (
    DEPENDENCIES, MAX_CAPTURE_REQUESTS, MAX_DURATION, MAX_WINDOW_COUNT,
    canonical, digest, integer, project, version, write_new,
)

MAX_DEPENDENCY_EVENTS = 5


@dataclass
class _Request:
    identifier: str
    started: int
    events: list[dict[str, Any]] = field(default_factory=list)
    closed: bool = False


_active: ContextVar[tuple[CaptureSession, _Request] | None] = ContextVar(
    "safebundle_request", default=None
)


def record_dependency_failure(dependency: str, *, timeout: bool = False) -> bool:
    """Record a known dependency failure in the current sampled request.

    False means no active slot, unrecognized category, or event capacity reached.
    The application handles the underlying error independently.
    """
    context = _active.get()
    if context is None or not isinstance(dependency, str) or dependency not in DEPENDENCIES or type(timeout) is not bool:
        return False
    session, request = context
    return session._dependency(request, dependency, timeout)


class CaptureSession:
    """Record at most the first N HTTP requests during one explicit capture session.

    Each accepted request reserves its whole lifecycle budget. Snapshots include
    only finished requests; concurrent/incomplete and skipped counts are explicit.
    The instance is intended to be discarded after the troubleshooting window.
    """

    def __init__(self, service_version: str, *, request_limit: int = 50) -> None:
        self._version = version(service_version)
        self._limit = integer(request_limit, 1, MAX_CAPTURE_REQUESTS, "request limit")
        self._lock = Lock()
        self._accepted = 0
        self._in_flight = 0
        self._skipped = 0
        self._skipped_events = 0
        self._finished: list[list[dict[str, Any]]] = []
        self._sealed = False

    def stop(self) -> None:
        """Stop accepting requests; in-flight accepted requests may still finish."""
        with self._lock:
            self._sealed = True

    def _begin(self) -> _Request | None:
        with self._lock:
            if self._sealed:
                return None
            if self._accepted >= self._limit:
                self._skipped = min(self._skipped + 1, MAX_WINDOW_COUNT)
                return None
            self._accepted += 1
            self._in_flight += 1
            identifier = f"capture-{self._accepted}"
        return _Request(identifier, monotonic_ns())

    def _dependency(self, request: _Request, dependency: str, timeout: bool) -> bool:
        with self._lock:
            if request.closed:
                return False
            if len(request.events) >= MAX_DEPENDENCY_EVENTS:
                self._skipped_events = min(self._skipped_events + 1, MAX_WINDOW_COUNT)
                return False
            request.events.append(
                {"request_id": request.identifier, "event": "timeout" if timeout else "dependency_error",
                 "level": "error", "dependency": dependency}
            )
            return True

    def _end(self, request: _Request, status: int | None, response_complete: bool,
             raised: bool) -> None:
        duration = min(MAX_DURATION, max(0, (monotonic_ns() - request.started) // 1_000_000))
        with self._lock:
            request.closed = True
            identifier = request.identifier
            events = [{"request_id": identifier, "event": "request_start", "level": "info"}]
            events.extend(request.events)
            if raised:
                events.append({"request_id": identifier, "event": "internal_error", "level": "error"})
            end = {"request_id": identifier, "event": "request_end",
                   "level": "error" if raised or (status is not None and status >= 500)
                   else "warning" if not response_complete or status is None else "info",
                   "duration_ms": duration}
            if status is not None:
                end["status_code"] = status
            events.append(end)
            self._finished.append(events)
            self._in_flight -= 1

    def middleware(self, app):
        """Wrap an ASGI application without inspecting or changing message bodies."""
        async def wrapped(scope, receive, send):
            request = self._begin() if scope.get("type") == "http" else None
            token = _active.set((self, request) if request is not None else None)
            status = None
            body_complete = False
            trailers_pending = False
            raised = False

            async def observed_send(message):
                nonlocal status, body_complete, trailers_pending
                # Only count protocol fields after the underlying send succeeds.
                await send(message)
                kind = message.get("type")
                if kind == "http.response.start" and status is None:
                    candidate = message.get("status")
                    if type(candidate) is int and 100 <= candidate <= 599:
                        status = candidate
                        trailers_pending = message.get("trailers", False)
                elif kind == "http.response.body" and not message.get("more_body", False):
                    body_complete = True
                elif kind == "http.response.trailers" and body_complete and not message.get("more_trailers", False):
                    trailers_pending = False

            try:
                await app(scope, receive, observed_send if request is not None else send)
            except Exception:
                raised = True
                raise
            finally:
                _active.reset(token)
                if request is not None:
                    self._end(request, status, body_complete and not trailers_pending, raised)

        return wrapped

    def review(self, *, health: str = "unknown", dependencies=()) -> bytes:
        """Create canonical preview bytes, without writing a raw capture."""
        with self._lock:
            # Events become immutable to the recorder when the request ends.
            events = [dict(event) for request in self._finished for event in request]
            meta = {"request_limit": self._limit, "completed_requests": len(self._finished),
                    "in_flight_requests": self._in_flight, "skipped_requests": self._skipped,
                    "skipped_dependency_events": self._skipped_events}
        # Only caller-supplied health/dependency state and allowlisted events.
        raw = {"schema_version": 1, "service_version": self._version, "health": health,
               "dependencies": list(dependencies), "events": events, "capture_window": meta}
        return canonical(project(raw))

    def write_review(self, path: Path, *, health: str = "unknown", dependencies=()) -> str:
        data = self.review(health=health, dependencies=dependencies)
        write_new(path, data)
        return digest(data)
