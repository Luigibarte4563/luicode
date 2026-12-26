import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from luicode.api.request_limits import RequestLimitsMiddleware
from luicode.config.settings import Settings


@pytest.mark.tier1
def test_oversized_declared_body_is_rejected_with_413() -> None:
    app = FastAPI()
    app.add_middleware(
        RequestLimitsMiddleware,
        settings=Settings(LUICODE_MAX_REQUEST_BODY_BYTES=128),
    )

    @app.exception_handler(Exception)
    async def catch_all(request, exc):
        return {"detail": "internal"}, 500

    @app.post("/v1/messages")
    async def messages(request: dict):
        return request

    client = TestClient(app)
    response = client.post(
        "/v1/messages",
        content=b"x" * 256,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413


@pytest.mark.tier1
def test_undeclared_oversized_body_is_rejected_with_413() -> None:
    app = RequestLimitsMiddleware(
        _EchoApp(),
        Settings(LUICODE_MAX_REQUEST_BODY_BYTES=128),
    )
    statuses: list[int] = []

    async def send(message):
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    scope = {"type": "http", "path": "/v1/messages", "method": "POST", "headers": []}

    async def receive():
        return {"type": "http.request", "body": b"x" * 256, "more_body": False}

    asyncio.run(app(scope, receive, send))
    assert statuses == [413]


class _EchoApp:
    async def __call__(self, scope, receive, send) -> None:
        while True:
            message = await receive()
            if not message.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


@pytest.mark.tier1
def test_proxy_rate_limit_returns_429() -> None:
    app = FastAPI()
    app.add_middleware(
        RequestLimitsMiddleware,
        settings=Settings(
            LUICODE_MAX_REQUEST_BODY_BYTES=0,
            LUICODE_PROXY_RATE_LIMIT_PER_MINUTE=2,
        ),
    )

    @app.get("/")
    async def root():
        return {"status": "ok"}

    client = TestClient(app)
    assert client.get("/").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/").status_code == 429
