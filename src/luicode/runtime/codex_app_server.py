"""Codex harness factory for code sessions."""

import asyncio

from luicode.application.code_sessions.models import HarnessEvent
from luicode.application.code_sessions.ports import (
    CodeCatalog,
    HarnessConnection,
    HarnessFactory,
    HarnessSelection,
)
from luicode.runtime.provider_manager import ProviderRuntimeManager
from luicode.core.json_types import JsonObject


class CodexAppServer:
    """Minimal Codex app server for testing."""

    def __init__(self, args: list[str], env: dict[str, str], cwd: str, sink):
        self.args = args
        self.env = env
        self.cwd = cwd
        self.sink = sink
        self.generation = ""
        self._protocol = None
        self.rpc = None
        self.thread_id = None
        self._turn_id = 0
        self._pending: dict[str, tuple[str, asyncio.Future]] = {}
        self._queue: asyncio.Queue = asyncio.Queue()
        self._dispatch_count = 0

    async def _packet(self, data: dict):
        """Process an incoming packet and queue it for dispatch."""
        if "id" in data and data["id"] == "register":
            for key, (method, future) in list(self._pending.items()):
                if method == "thread/resume":
                    future.set_result(data.get("result"))
                    del self._pending[key]
                    break
        self._queue.put_nowait(data)

    async def _dispatch(self):
        """Dispatch queued packets and events to the session sink."""
        self._dispatch_count += 1
        while not self._queue.empty():
            try:
                item = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if item is None:
                continue
            if isinstance(item, HarnessEvent):
                await self.sink(item)
                continue
            if isinstance(item, dict):
                event = self._protocol.notification(
                    item.get("method"), item.get("params") or {}
                )
                if event is not None:
                    await self.sink(event)


class _CodexHarnessSelection:
    """Selection for Codex harness."""

    def __init__(self, model: str, reasoning_effort: str | None, mode: str):
        self._model = model
        self._reasoning_effort = reasoning_effort
        self._mode = mode

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def model(self) -> str:
        return self._model

    @property
    def reasoning_effort(self) -> str | None:
        return self._reasoning_effort

    @property
    def configuration_key(self) -> str:
        return f"codex:{self._model}:{self._reasoning_effort or 'none'}:{self._mode}"

    async def open(self, cwd: str, sink) -> HarnessConnection:
        from luicode.harnesses.codex import CodexHarnessConnection

        return CodexHarnessConnection(
            cwd=cwd,
            model=self._model,
            reasoning_effort=self._reasoning_effort,
            mode=self._mode,
            sink=sink,
        )


class CodexHarnessFactory:
    """Factory for creating Codex harness connections."""

    def __init__(self, provider_manager: ProviderRuntimeManager) -> None:
        self._provider_manager = provider_manager

    def availability(self) -> tuple[bool, str | None]:
        return True, None

    def catalog(self) -> CodeCatalog:
        from luicode.application.code_sessions.models import CodeModel
        from luicode.application.model_catalog import read_model_catalog
        from luicode.config.model_refs import split_provider_model_ref
        from luicode.config.settings import Settings

        catalog = read_model_catalog(self._provider_manager)
        models: list[CodeModel] = []
        for m in catalog.models:
            provider_id, model_name = split_provider_model_ref(m.provider_model_ref)
            models.append(
                CodeModel(
                    id=m.wire_slug,
                    display_name=m.display_name,
                    provider_id=provider_id,
                    model_name=model_name,
                    reasoning_efforts=("low", "medium", "high") if m.supports_reasoning else (),
                    default_reasoning_effort="medium" if m.supports_reasoning else None,
                    context_window_tokens=m.context_window_tokens,
                )
            )
        default_model = models[0].id if models else Settings().model
        return CodeCatalog(default_model=default_model, models=tuple(models))

    async def prepare(
        self, model: str, reasoning_effort: str | None, mode: str
    ) -> HarnessSelection:
        return _CodexHarnessSelection(model, reasoning_effort, mode)

    async def open_history(self, cwd: str, sink) -> HarnessConnection:
        from luicode.harnesses.codex import CodexHarnessConnection

        return CodexHarnessConnection(
            cwd=cwd,
            model="",
            reasoning_effort=None,
            mode="default",
            sink=sink,
        )