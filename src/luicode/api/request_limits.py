"""Ingress guards for proxy request size and per-client rate limiting."""

import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from luicode.config.settings import Settings

_PROXY_PATHS = frozenset(
    {
        "/",
        "/v1/messages",
        "/v1/messages/count_tokens",
        "/v1/responses",
        "/v1/models",
        "/muse-code/models",
    }
)


class _BodyTooLarge(Exception):
    """Raised when a streaming body exceeds the configured limit."""


class RequestLimitsMiddleware:
    """Reject oversized bodies and bursts on proxy endpoints."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self._app = app
        self._max_bytes = settings.max_request_body_bytes
        self._limit_per_minute = settings.proxy_rate_limit_per_minute
        self._hits: dict[str, list[float]] = {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") not in _PROXY_PATHS:
            await self._app(scope, receive, send)
            return

        if self._limit_per_minute and not self._allow(scope):
            await _reject(send, 429, "Proxy rate limit exceeded")
            return

        max_bytes = self._max_bytes
        if max_bytes:
            headers = dict(scope.get("headers", ()))
            declared = headers.get(b"content-length")
            if declared is not None:
                try:
                    if int(declared) > max_bytes:
                        await _reject(send, 413, "Request body too large")
                        return
                except ValueError:
                    await _reject(send, 400, "Invalid Content-Length")
                    return

            received = 0

            async def limited_receive() -> Message:
                nonlocal received
                message = await receive()
                if message["type"] == "http.request":
                    received += len(message.get("body", b""))
                    if received > max_bytes:
                        raise _BodyTooLarge
                return message

            try:
                await self._app(scope, limited_receive, send)
            except _BodyTooLarge:
                await _reject(send, 413, "Request body too large")
            return

        await self._app(scope, receive, send)

    def _allow(self, scope: Scope) -> bool:
        client = scope.get("client")
        key = client[0] if client else "unknown"
        now = time.monotonic()
        cutoff = now - 60.0
        hits = [t for t in self._hits.get(key, ()) if t > cutoff]
        if len(self._hits) > 1024:
            self._hits = {
                ip: recent
                for ip, timestamps in self._hits.items()
                if (recent := [t for t in timestamps if t > cutoff])
            }
        if len(hits) >= self._limit_per_minute:
            self._hits[key] = hits
            return False
        hits.append(now)
        self._hits[key] = hits
        return True


async def _reject(send: Send, status: int, message: str) -> None:
    body = message.encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"text/plain; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
