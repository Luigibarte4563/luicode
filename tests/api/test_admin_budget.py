"""Tests for the daily budget Admin API and warning path."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from luicode.application.usage.record import RequestUsage
from luicode.config.settings import Settings
from luicode.runtime.usage_sqlite import UsageDatabase
from tests.api.support import create_test_app, runtime_for_app


@pytest_asyncio.fixture
async def isolated_usage_database(monkeypatch, tmp_path):
    database = UsageDatabase(
        db_path=tmp_path / "usage.db", lock_path=tmp_path / "usage.lock"
    )
    await database.initialize()

    async def provide() -> UsageDatabase:
        return database

    monkeypatch.setattr("luicode.runtime.usage_sqlite.get_usage_database", provide)
    yield database
    await database.close()


def _request_row(request_id: str, started_ms: int, cost_usd: float) -> RequestUsage:
    return RequestUsage(
        id=f"id-{request_id}",
        request_id=request_id,
        started_ms=started_ms,
        ended_ms=started_ms + 100,
        agent="claude-code",
        gateway_model="sonnet",
        provider_id="anthropic",
        provider_model="claude-sonnet-4",
        wire_api="anthropic",
        input_tokens=10,
        output_tokens=5,
        cost_usd=cost_usd,
        cost_source="table",
    )


@pytest.mark.asyncio
async def test_budget_endpoint_reports_disabled_by_default(isolated_usage_database):
    app = create_test_app()
    with TestClient(
        app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        response = client.get("/admin/api/usage/budget")

    assert response.status_code == 200
    body = response.json()
    assert body["config"] == {"daily_limit": 0.0, "alert_threshold": 0.8}
    assert body["status"]["enabled"] is False
    assert body["status"]["spent_usd"] == 0.0


@pytest.mark.asyncio
async def test_budget_warns_once_per_day_when_threshold_is_crossed(
    isolated_usage_database, caplog
):
    app = create_test_app(
        Settings(COST_BUDGET_DAILY=1.0, COST_BUDGET_ALERT_THRESHOLD=0.8)
    )
    runtime = runtime_for_app(app)
    day_start = isolated_usage_database.utc_day_start_ms()
    isolated_usage_database._sync_write_batch(
        [_request_row("spend", day_start + 1000, 0.85)], []
    )

    with (
        caplog.at_level("WARNING"),
        TestClient(
            app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
        ) as client,
    ):
        await runtime._check_daily_budget(isolated_usage_database)
        await runtime._check_daily_budget(isolated_usage_database)
        response = client.get("/admin/api/usage/budget")

    assert response.status_code == 200
    body = response.json()
    assert body["config"]["daily_limit"] == 1.0
    assert body["status"]["spent_usd"] == pytest.approx(0.85)
    assert body["status"]["percent_used"] == pytest.approx(0.85)
    assert body["status"]["should_alert"] is False
    assert caplog.text.count("Daily budget alert") == 1


@pytest.mark.asyncio
@pytest.mark.tier1
async def test_daily_budget_counts_only_today_and_deduplicates_alerts(
    isolated_usage_database,
):
    day_start = isolated_usage_database.utc_day_start_ms()
    today = _request_row("today", day_start + 60_000, 0.40)
    yesterday = _request_row("yesterday", day_start - 60_000, 5.0)
    isolated_usage_database._sync_write_batch([today, yesterday], [])

    status = isolated_usage_database.daily_budget_status(1.0, 0.8)
    assert status["enabled"] is True
    assert status["spent_usd"] == pytest.approx(0.40)
    assert status["percent_used"] == pytest.approx(0.40)
    assert status["should_alert"] is False

    isolated_usage_database._sync_write_batch(
        [_request_row("today-2", day_start + 120_000, 0.50)], []
    )
    status = isolated_usage_database.daily_budget_status(1.0, 0.8)
    assert status["spent_usd"] == pytest.approx(0.90)
    assert status["should_alert"] is True

    isolated_usage_database.mark_budget_alert(status["period_start_ms"], 0.8)
    status = isolated_usage_database.daily_budget_status(1.0, 0.8)
    assert status["should_alert"] is False
    assert status["is_exceeded"] is False

    isolated_usage_database._sync_write_batch(
        [_request_row("today-3", day_start + 180_000, 0.50)], []
    )
    status = isolated_usage_database.daily_budget_status(1.0, 0.8)
    assert status["is_exceeded"] is True
    assert status["should_alert"] is False


@pytest.mark.asyncio
@pytest.mark.tier1
async def test_daily_budget_disabled_when_limit_is_zero(isolated_usage_database):
    status = isolated_usage_database.daily_budget_status(0.0, 0.8)
    assert status["enabled"] is False
    assert status["should_alert"] is False
    assert status["is_exceeded"] is False
