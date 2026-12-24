"""Reproduce the terminal storage failure close() hang."""
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, "src")
sys.path.insert(0, "tests")

from luicode.application.code_sessions import CodeService
from luicode.runtime.code_sessions_sqlite import SQLiteCodeStore
from luicode.runtime.codex_app_server import CodexAppServer
from tests.code_sessions_support import FakeHarness
from luicode.application.model_metadata import ProviderModelInfo
from luicode.application.ports import ModelCatalogSnapshot, RequestRuntimePort
from luicode.config.settings import Settings
from luicode.core.gateway_model_ids import no_thinking_gateway_model_id
from luicode.application.code_sessions.models import CodeUnavailableError


async def main():
    tmp_path = Path("C:/tmp/repro_dbg")
    import shutil
    shutil.rmtree(tmp_path, ignore_errors=True)
    tmp_path.mkdir(parents=True)

    harness = FakeHarness()
    prepare = harness.prepare
    connections = []

    async def select(model, effort, mode):
        selection = await prepare(model, effort, mode)

        async def open_native(cwd, sink):
            native = CodexAppServer(
                [
                    sys.executable,
                    str(Path("tests/runtime/codex_fake_process.py").resolve()),
                    "large",
                ],
                dict(os.environ),
                cwd,
                sink,
                model_slugs={model: model},
                fingerprints=selection.catalog,
            )
            await native.start()
            connections.append(native)
            return native

        selection.open = open_native
        return selection

    # Need to monkeypatch harness.prepare
    import types

    orig_prepare = harness.prepare

    async def patched_prepare(model, effort, mode):
        return await select(model, effort, mode)

    harness.prepare = patched_prepare

    store = SQLiteCodeStore(tmp_path / "code.db", tmp_path / "code.lock")
    save = store.save_progress
    rejected = []

    async def reject_terminal(session, revision, **values):
        run = values.get("run")
        if run is not None and run.status == "completed":
            rejected.append(run)
            raise CodeUnavailableError("Terminal commit failed")
        await save(session, revision, **values)

    import inspect

    store.save_progress = reject_terminal

    service = CodeService(store, harness)
    await service.start()
    try:
        session = await service.create_session(str(uuid.uuid4()), str(tmp_path))
        await service.send(
            session.id,
            str(uuid.uuid4()),
            session.revision,
            "hello",
            expected_epoch=service.epoch,
        )
        print("waiting idle...")
        await asyncio.wait_for(service.wait_idle(session.id), 5)
        print("idle returned, rejected:", len(rejected))
        native = connections[0]
        print("process returncode:", native.process.returncode)
        print("reader done:", native._reader.done(), "dispatcher done:", native._dispatcher.done())
        print("about to close service...")
        await asyncio.wait_for(service.close(), 5)
        print("close returned OK")
    except Exception as e:
        print("ERROR:", type(e).__name__, e)
        import traceback
        traceback.print_exc()
    finally:
        print("done")


asyncio.run(main())
