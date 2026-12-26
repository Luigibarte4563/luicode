"""Verify SQLite stores use crash-safe WAL pragmas."""

import asyncio
import sqlite3

from luicode.runtime.code_sessions_sqlite import SQLiteCodeStore
from luicode.runtime.usage_sqlite import UsageDatabase


def test_usage_database_enables_wal_and_busy_timeout(tmp_path) -> None:
    path = tmp_path / "usage.db"
    db = UsageDatabase(db_path=path, lock_path=tmp_path / "usage.lock")
    db._sync_migrate()
    with db._connect() as conn:
        _assert_pragmas(conn)


def test_code_store_enables_wal_and_busy_timeout(tmp_path) -> None:
    path = tmp_path / "code.db"
    store = SQLiteCodeStore(path, tmp_path / "code.lock")
    store._initialize()
    try:
        store._execute(_assert_pragmas)
    finally:
        asyncio.run(store.close())


def _assert_pragmas(conn: sqlite3.Connection) -> None:
    assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 5000
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
