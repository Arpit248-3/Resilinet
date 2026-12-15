"""Bound incoming bytes (including chunked requests) before parsing any JSON."""

import asyncio
import json
import sqlite3
from uuid import uuid4

from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.config import Settings
from backend.errors import Problem, error
from backend.logs import record
from backend.persistence.db import locked
from backend.throttle import Limiter


def unambiguous_json(pairs):
    obj = dict(pairs)
    # No schema accepts this sentinel. Batch validation rejects only the affected item.
    return obj if len(obj) == len(pairs) else {"__duplicate_keys__": True}


class Limits:
    def __init__(self, app: ASGIApp, settings: Settings, limiter: Limiter | None = None):
        self.app, self.settings = app, settings
        self.limiter = limiter or Limiter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        correlation = uuid4()
        scope.setdefault("state", {})["correlation_id"] = correlation
        started = False

        async def respond(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message.setdefault("headers", []).append(
                    (b"x-correlation-id", str(correlation).encode())
                )
                message["headers"].extend(
                    [
                        (b"cache-control", b"no-store"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"x-content-type-options", b"nosniff"),
                    ]
                )
                # Keep connected citizen and coordinator views local, including injected resources.
                if scope.get("path") in ("/", "/index.html"):
                    message["headers"].append(
                        (
                            b"content-security-policy",
                            b"default-src 'self'; script-src 'self'; connect-src 'self'; "
                            b"style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                            b"object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
                        )
                    )
                if self.settings.environment == "production" and scope.get("scheme") == "https":
                    message["headers"].append((b"strict-transport-security", b"max-age=31536000"))
                record("request", correlation, status=message["status"])
            await send(message)

        async def execute():
            if self.settings.environment == "production" and scope.get("scheme") != "https":
                raise Problem(400, "https_required")
            if scope.get("path") != "/api/health/live":
                self.limiter.check("global", "api", self.settings.global_limit)
            body = bytearray()
            while True:
                chunk = await receive()
                if chunk["type"] == "http.disconnect":
                    return
                if len(body) + len(chunk["body"]) > self.settings.body_bytes:
                    raise Problem(413, "body_too_large")
                body.extend(chunk["body"])
                if not chunk.get("more_body"):
                    break

            path = scope.get("path", "").rstrip("/")
            if body and (
                (scope.get("method") in ("POST", "PUT", "PATCH") and path.startswith("/api/"))
                or path == "/api/sync"
            ):
                try:
                    parsed = json.loads(body, object_pairs_hook=unambiguous_json)
                    body = json.dumps(parsed, ensure_ascii=True).encode()
                except (ValueError, RecursionError) as exc:
                    raise Problem(422, "invalid_request") from exc
            replayed = False

            async def replay():
                nonlocal replayed
                if replayed:
                    return await receive()
                replayed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            await self.app(scope, replay, respond)

        try:
            budget = self.settings.request_seconds
            if (
                self.settings.environment == "development"
                and scope.get("method") == "POST"
                and scope.get("path", "").rstrip("/").endswith("/simulation/runs")
            ):
                budget = self.settings.exercise_seconds
            await asyncio.wait_for(execute(), budget)
            return
        except TimeoutError:
            status, code = 504, "request_timeout"
        except Problem as exc:
            status, code = exc.status, exc.code
        except (SQLAlchemyError, sqlite3.Error) as exc:
            busy = isinstance(exc, DBAPIError) and locked(exc)
            status, code = 503, "database_busy" if busy else "database_unavailable"
        except Exception:
            status, code = 500, "internal_error"
        if not started:
            await error(status, code, correlation)(scope, receive, respond)
