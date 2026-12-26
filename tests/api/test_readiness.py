"""Tests for readiness probe reflecting real dependency state."""

import pytest
from fastapi.testclient import TestClient

from luicode.runtime.usage_sqlite import UsageDatabase
from tests.api.support import create_test_app


@pytest.mark.tier1
def test_readiness_returns_503_when_usage_store_fails(monkeypatch) -> None:
    async def broken():
        raise OSError("disk unavailable")

    monkeypatch.setattr("luicode.runtime.usage_sqlite.get_usage_database", broken)
    with TestClient(create_test_app()) as client:
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json() == {"detail": "Not ready"}


@pytest.mark.tier1
def test_readiness_succeeds_with_a_working_usage_store(monkeypatch, tmp_path) -> None:
    database = UsageDatabase(
        db_path=tmp_path / "usage.db", lock_path=tmp_path / "usage.lock"
    )

    async def provide() -> UsageDatabase:
        await database.initialize()
        return database

    monkeypatch.setattr("luicode.runtime.usage_sqlite.get_usage_database", provide)
    try:
        with TestClient(create_test_app()) as client:
            response = client.get("/ready")
            assert response.status_code == 200
            assert response.json() == {"status": "ready"}
    finally:
        import asyncio

        asyncio.run(database.close())
