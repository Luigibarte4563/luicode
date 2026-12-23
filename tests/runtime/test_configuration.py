import asyncio
import io
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest

from luicode.application.errors import ConfigConflictError
from luicode.config import loader
from luicode.config.admin.persistence import prepare_admin_update
from luicode.config.env_files import LUICODE_CONFIG_SCHEMA_ENV
from luicode.config.env_migrations import CONFIG_SCHEMA_VERSION
from luicode.config.loader import ManagedConfigConflictError, ManagedConfigStore
from luicode.config.paths import config_lock_path
from luicode.core.interprocess_lock import InterprocessFileLock
from luicode.runtime.configuration import ConfigurationService


@pytest.mark.tier1
def test_reads_are_fresh_read_only_snapshots():
    store = ManagedConfigStore()
    store.initialize()
    for port in (8123, 8124):
        store.path.write_text(
            f"{LUICODE_CONFIG_SCHEMA_ENV}={CONFIG_SCHEMA_VERSION}\nPORT={port}\n"
        )
        with patch(
            "luicode.config.loader.consolidate_managed_config",
            side_effect=AssertionError("read migrated"),
        ):
            snapshot = store.read()
        assert snapshot.settings.port == port
        assert snapshot.managed["PORT"] == str(port)


@pytest.mark.tier1
def test_read_does_not_recreate_missing_storage():
    store = ManagedConfigStore()
    with pytest.raises(ValueError, match="initializ"):
        store.read()
    assert not store.path.exists()


@pytest.mark.tier1
def test_preparation_uses_captured_disk_and_process_state(monkeypatch):
    store = ManagedConfigStore()
    store.initialize()
    snapshot = store.read({"PORT": "8123"})
    monkeypatch.setenv("PORT", "9999")
    store.path.unlink()
    prepared = prepare_admin_update({"PORT": "8124"}, snapshot, snapshot.settings)
    assert prepared.settings is not None
    assert prepared.settings.port == 8123
    assert "PORT" not in prepared.target_values


@pytest.mark.tier1
def test_commit_refuses_to_overwrite_a_write_that_landed_first():
    """A prepared update must not clobber a change written after it was read."""

    store = ManagedConfigStore()
    store.initialize()
    snapshot = store.read()
    prepared = prepare_admin_update({"PORT": "8124"}, snapshot, snapshot.settings)
    assert prepared.valid

    # Another writer (an Admin Apply, or a second process) lands first.
    store.commit(dict(snapshot.managed) | {"PORT": "8125"})

    with pytest.raises(ManagedConfigConflictError, match="changed"):
        store.commit(
            prepared.target_values,
            expected_managed=prepared.expected_managed,
        )

    assert store.read().managed["PORT"] == "8125"


@pytest.mark.tier1
def test_commit_with_a_matching_before_image_succeeds():
    store = ManagedConfigStore()
    store.initialize()
    snapshot = store.read()
    prepared = prepare_admin_update({"PORT": "8126"}, snapshot, snapshot.settings)

    store.commit(prepared.target_values, expected_managed=prepared.expected_managed)

    assert store.read().managed["PORT"] == "8126"


@pytest.mark.asyncio
@pytest.mark.asyncio
@pytest.mark.tier1
async def test_configuration_service_reports_a_conflict_as_an_application_error():
    """The API needs a deterministic status code, not a raw runtime error."""

    store = ManagedConfigStore()
    store.initialize()
    configuration = ConfigurationService(store)
    active = store.read().settings
    prepared = await configuration.prepare({"PORT": "8127"}, active)

    store.commit(dict(store.read().managed) | {"PORT": "8128"})

    with pytest.raises(ConfigConflictError) as conflict:
        await configuration.commit(prepared)

    assert conflict.value.status_code == 409
    assert store.read().managed["PORT"] == "8128"


@pytest.mark.asyncio
@pytest.mark.asyncio
@pytest.mark.tier1
async def test_read_waits_for_storage_lock_without_blocking_event_loop():
    store = ManagedConfigStore()
    store.initialize()
    service = ConfigurationService(store)
    with InterprocessFileLock(config_lock_path()):
        reader = asyncio.create_task(service.admin_values())
        done, _ = await asyncio.wait({reader}, timeout=0.1)
    try:
        assert not done
    finally:
        await asyncio.wait_for(reader, 5)


@pytest.mark.parametrize("schema", ["", "999"])
@pytest.mark.tier1
def test_reads_and_commits_fail_closed_on_uninitialized_or_newer_schema(schema):
    store = ManagedConfigStore()
    store.initialize()
    text = f"LUICODE_CONFIG_SCHEMA={schema}\nANTHROPIC_AUTH_TOKEN=preserve\n"
    store.path.write_text(text)
    with pytest.raises(ValueError, match="schema"):
        store.read()
    with pytest.raises(ValueError, match="schema"):
        store.commit({"LUICODE_CONFIG_SCHEMA": "1"})
    assert store.path.read_text() == text


@pytest.mark.tier1
def test_cooperative_commits_are_serialized_and_leave_complete_files():
    store = ManagedConfigStore()
    store.initialize()
    original = loader.atomic_write_managed_config
    writing = threading.Lock()
    seen = []

    def checked_write(values, **kwargs):
        probe = InterprocessFileLock(config_lock_path())
        try:
            assert not probe.acquire(), "commit does not hold the shared write lock"
        finally:
            probe.release()
        assert writing.acquire(blocking=False), "cooperative writes overlap"
        try:
            seen.append(values["PORT"])
            return original(values, **kwargs)
        finally:
            writing.release()

    def write(port):
        ManagedConfigStore().commit({"LUICODE_CONFIG_SCHEMA": "1", "PORT": str(port)})

    with (
        patch("luicode.config.loader.atomic_write_managed_config", checked_write),
        ThreadPoolExecutor(max_workers=8) as executor,
    ):
        list(executor.map(write, range(8120, 8128)))
    assert len(seen) == 8
    assert store.read().managed["PORT"] == seen[-1]
    assert not list(store.path.parent.glob("*.tmp"))


@pytest.mark.tier1
def test_atomic_commit_waits_for_an_open_snapshot_reader(monkeypatch):
    store = ManagedConfigStore()
    store.initialize()
    store.commit({"LUICODE_CONFIG_SCHEMA": "1", "PORT": "8123"})
    opened, release = threading.Event(), threading.Event()
    original_open = io.open
    reader_thread = None

    def hold_reader(path, *args, **kwargs):
        handle = original_open(path, *args, **kwargs)
        if path == store.path and threading.current_thread() is reader_thread:
            opened.set()
            if not release.wait(5):
                handle.close()
                raise TimeoutError("snapshot reader was not released")
        return handle

    def read_snapshot():
        nonlocal reader_thread
        reader_thread = threading.current_thread()
        return store.read({})

    monkeypatch.setattr(io, "open", hold_reader)
    with ThreadPoolExecutor(max_workers=2) as executor:
        reader = executor.submit(read_snapshot)
        writer = None
        try:
            assert opened.wait(5)
            writer = executor.submit(
                store.commit, {"LUICODE_CONFIG_SCHEMA": "1", "PORT": "8124"}
            )
            with pytest.raises(TimeoutError):
                writer.result(timeout=0.1)
        finally:
            release.set()
        assert reader.result(timeout=5).settings.port == 8123
        assert writer.result(timeout=5) is None
    assert store.read({}).settings.port == 8124
    assert not list(store.path.parent.glob("*.tmp"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation", ["initialize", "admin_config", "admin_values", "prepare", "commit"]
)
@pytest.mark.asyncio
@pytest.mark.tier1
async def test_storage_work_does_not_block_event_loop(operation):
    store = ManagedConfigStore()
    store.initialize()
    service = ConfigurationService(store)
    active = store.read().settings
    prepared = await service.prepare({"PORT": "8123"}, active)
    entered = threading.Event()
    release = threading.Event()
    heartbeat = asyncio.Event()
    method = {"admin_config": "read", "admin_values": "read", "prepare": "read"}.get(
        operation, operation
    )
    original = getattr(store, method)

    def blocked(*args, **kwargs):
        entered.set()
        assert release.wait(5), "event loop failed to release storage"
        assert heartbeat.is_set()
        return original(*args, **kwargs)

    async def observe():
        while not entered.is_set():
            await asyncio.sleep(0)
        heartbeat.set()
        release.set()

    observer = asyncio.create_task(observe())
    try:
        with patch.object(store, method, side_effect=blocked):
            if operation == "prepare":
                await service.prepare({"PORT": "8124"}, active)
            elif operation == "commit":
                await service.commit(prepared)
            else:
                await getattr(service, operation)()
        await asyncio.wait_for(observer, 5)
    finally:
        release.set()
        observer.cancel()
