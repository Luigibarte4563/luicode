"""Minimal in-process request counters exposed on the local Admin surface."""

from collections import Counter
from dataclasses import dataclass, field

from starlette.types import ASGIApp, Message, Receive, Scope, Send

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


@dataclass(slots=True)
class MetricsRegistry:
    requests: Counter[str] = field(default_factory=Counter)
    errors: Counter[str] = field(default_factory=Counter)

    def render(self) -> str:
        lines = ["# TYPE luicode_proxy_requests_total counter"]
        for path, count in sorted(self.requests.items()):
            lines.append(f'luicode_proxy_requests_total{{path="{path}"}} {count}')
        lines.append("# TYPE luicode_proxy_errors_total counter")
        for key, count in sorted(self.errors.items()):
            path, _, status = key.rpartition(":")
            lines.append(
                f'luicode_proxy_errors_total{{path="{path}",status="{status}"}} {count}'
            )
        return "\n".join(lines) + "\n"


class MetricsMiddleware:
    def __init__(self, app: ASGIApp, registry: MetricsRegistry) -> None:
        self._app = app
        self._registry = registry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") not in _PROXY_PATHS:
            await self._app(scope, receive, send)
            return

        path = scope["path"]
        status = 500

        async def record_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self._app(scope, receive, record_status)
        finally:
            self._registry.requests[path] += 1
            if status >= 400:
                self._registry.errors[f"{path}:{status}"] += 1
