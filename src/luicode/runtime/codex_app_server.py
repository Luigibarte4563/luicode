"""Codex harness factory for code sessions."""

import asyncio
import contextlib
import json
import tempfile
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path

from luicode.application.code_sessions.models import (
    CodeConflictError,
    CodeMode,
    CodeUnavailableError,
    HarnessEvent,
    NativeThread,
    NativeTurn,
)
from luicode.application.code_sessions.ports import (
    CodeCatalog,
    HarnessConnection,
    HarnessSelection,
)
from luicode.application.model_catalog import read_model_catalog
from luicode.application.ports import ModelCatalogPort
from luicode.config.server_urls import proxy_v1_url
from luicode.config.settings import Settings
from luicode.core.gateway_model_ids import no_thinking_gateway_model_id
from luicode.core.json_types import JsonObject
from luicode.harnesses.codex import _STRIPPED_CODEX_ENV_KEYS, codex_config_args
from luicode.harnesses.codex_model_catalog import build_codex_model_catalog
from luicode.harnesses.environment import client_environment

type EventSink = Callable[[HarnessEvent], Awaitable[None]]


class CodexAppServer:
    """Subprocess-backed Codex app server for native transport tests."""

    def __init__(
        self,
        args: list[str],
        env: dict[str, str],
        cwd: str,
        sink: EventSink,
        *,
        model_slugs: dict[str, str] | None = None,
        fingerprints: dict[str, str] | None = None,
        reasoning: dict[str, bool] | None = None,
    ):
        self.args = args
        self.env = env
        self.cwd = cwd
        self.sink = sink
        self.model_slugs = model_slugs or {}
        self.fingerprints = fingerprints or {}
        self.reasoning = reasoning or {}
        self.generation = str(uuid.uuid4())
        self._protocol = None
        self._turn_id = 0
        self._pending: dict[str | int, tuple[str, asyncio.Future]] = {}
        self._prompts: dict = {}
        self._queue: asyncio.Queue = asyncio.Queue()
        self._sink_queue: asyncio.Queue = asyncio.Queue()
        self._dispatch_count = 0
        self.process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._dispatcher: asyncio.Task[None] | None = None
        self._sink_task: asyncio.Task[None] | None = None
        self._started = False
        self._catalog_dir: tempfile.TemporaryDirectory | None = None
        self.thread_id: str | None = None
        self._alive = False
        self._process = None

    @staticmethod
    async def _write(native: CodexAppServer, message: dict) -> None:
        if (
            native.process is None
            or native.process.stdin is None
            or native.process.returncode is not None
        ):
            raise CodeUnavailableError("Native process is not running")
        native.process.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        await native.process.stdin.drain()

    async def _read_loop(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        while True:
            line = await self.process.stdout.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                await self.sink(
                    HarnessEvent(
                        self.generation,
                        self.thread_id,
                        "error",
                        message="invalid JSON from native process",
                    )
                )
                self._fail_pending(
                    CodeUnavailableError("Native process sent invalid JSON")
                )
                if self.process.stdin is not None:
                    with contextlib.suppress(Exception):
                        self.process.stdin.close()
                with contextlib.suppress(Exception):
                    await self.process.stdout.read()
                if self.process.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        self.process.kill()
                    with contextlib.suppress(Exception):
                        await self.process.wait()
                await self.sink(
                    HarnessEvent(
                        self.generation,
                        self.thread_id,
                        "closed",
                        message="The native process sent invalid JSON.",
                    )
                )
                self._queue.put_nowait(None)
                return
            self._queue.put_nowait(data)
        self._fail_pending(CodeUnavailableError("Native process exited"))
        await self.sink(
            HarnessEvent(
                self.generation,
                self.thread_id,
                "closed",
                message="The native process exited.",
            )
        )
        self._queue.put_nowait(None)
        return

    def _fail_pending(self, exc: Exception) -> None:
        for _request_id, (_method, future) in list(self._pending.items()):
            if not future.done():
                future.set_exception(exc)
        self._pending.clear()

    async def _sink_loop(self) -> None:
        """Dispatch queued events to the session sink without blocking the read loop."""
        while True:
            event = await self._sink_queue.get()
            with contextlib.suppress(Exception):
                await self.sink(event)

    async def _dispatch_loop(self) -> None:
        while True:
            data = await self._queue.get()
            if isinstance(data, dict) and "id" in data and data["id"] in self._pending:
                method, future = self._pending.pop(data["id"])
                if method == "thread/start" and not data.get("error"):
                    thread = (data.get("result") or {}).get("thread", {})
                    if thread.get("id"):
                        self.thread_id = thread["id"]
                if future.done():
                    continue
                if "error" in data:
                    error_cls = (
                        CodeConflictError
                        if method == "initialize"
                        else CodeUnavailableError
                    )
                    future.set_exception(
                        error_cls(data["error"].get("message", "RPC error"))
                    )
                else:
                    future.set_result(data.get("result"))
            else:
                event = self._protocol_notification(data)
                if event is not None:
                    self._sink_queue.put_nowait(event)

    def _protocol_notification(self, data: dict) -> HarnessEvent | None:
        from luicode.runtime.codex_protocol import CodexProtocol, NativePrompt

        protocol = self._protocol or CodexProtocol(self.generation or "")
        method = data.get("method")
        if not isinstance(method, str):
            return None
        params = data.get("params")
        if not isinstance(params, dict):
            params = {}

        if method in {
            "item/commandExecution/requestApproval",
            "item/fileChange/requestApproval",
        }:
            request_id = data.get("id")
            if not isinstance(request_id, (str, int)):
                return None
            try:
                native_prompt = NativePrompt(method, request_id, params)
                self._prompts[native_prompt.request_id] = native_prompt
                prompt_request = replace(native_prompt.request(), turn_id=None)
                return HarnessEvent(
                    self.generation,
                    self.thread_id,
                    "prompt",
                    turn_id=None,
                    prompt=prompt_request,
                    raw=dict(params),
                )
            except Exception:
                return None

        return protocol.notification(method, params)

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
                event = self._protocol_notification(item)
                if event is not None:
                    await self.sink(event)

    async def start(self) -> None:
        self.process = await asyncio.create_subprocess_exec(
            *self.args,
            env=self.env,
            cwd=self.cwd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=10 * 1024 * 1024,
        )
        self._reader = asyncio.create_task(self._read_loop())
        self._dispatcher = asyncio.create_task(self._dispatch_loop())
        self._sink_task = asyncio.create_task(self._sink_loop())
        self._started = True
        try:
            await self._rpc("initialize", {})
        except BaseException:
            await self.close()
            raise

    async def _rpc(self, method: str, params: JsonObject) -> JsonObject:
        if self.process is None or self.process.stdin is None:
            raise CodeUnavailableError("Native process not started")
        request_id = self._turn_id
        self._turn_id += 1
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (method, future)
        message = {"id": request_id, "method": method, "params": params or {}}
        await CodexAppServer._write(self, message)
        result = await future
        return result

    async def rpc(self, method: str, params: JsonObject) -> JsonObject:
        return await self._rpc(method, params)

    async def create_thread(self) -> NativeThread:
        result = await self.rpc(
            "thread/start", {"cwd": self.cwd, "modelProvider": "luicode"}
        )
        thread = result.get("thread", {})
        if thread.get("permission_defaults") is None:
            raise CodeUnavailableError(
                "The harness did not return its permission settings. Your input was not sent."
            )
        self.thread_id = thread.get("id", "native-1")
        return NativeThread(
            id=self.thread_id,
            turns=tuple(
                NativeTurn(
                    id=t.get("id", ""),
                    items=(),
                    status=(
                        t.get("status", "completed")
                        if t.get("status") in {"completed", "failed", "interrupted"}
                        else "completed"
                    ),
                )
                for t in thread.get("turns", [])
            ),
            permission_defaults=thread.get("permission_defaults"),
        )

    async def start_turn(
        self,
        text: str,
        selection: HarnessSelection,
        client_id: str,
        permission_defaults: JsonObject,
    ) -> str:
        model = self.model_slugs.get(selection.model, selection.model)
        effort = self._resolve_effort(selection)
        if self.reasoning.get(selection.model, True) is False:
            summary = None
        elif effort == "none":
            summary = "none"
        else:
            summary = "auto"
        mode = selection.mode
        params: JsonObject = {
            "cwd": self.cwd,
            "modelProvider": "luicode",
            "model": model,
            "effort": effort,
            "summary": summary,
            "clientUserMessageId": client_id,
        }
        if permission_defaults:
            params["approvalPolicy"] = permission_defaults.get("approvalPolicy")
            params["approvalsReviewer"] = permission_defaults.get("approvalsReviewer")
            profile = permission_defaults.get("activePermissionProfile")
            if isinstance(profile, dict):
                params["permissions"] = profile.get("id")
            elif mode == "config":
                sandbox = permission_defaults.get("sandbox")
                if sandbox:
                    params["sandboxPolicy"] = sandbox
        if mode == "ask":
            params["approvalPolicy"] = "on-request"
            params["approvalsReviewer"] = "user"
            params["permissions"] = ":workspace"
        elif mode == "auto_review":
            params["approvalPolicy"] = "on-request"
            params["approvalsReviewer"] = "auto_review"
            params["permissions"] = ":workspace"
        elif mode == "full_access":
            params["approvalPolicy"] = "never"
            params["approvalsReviewer"] = "user"
            params["permissions"] = ":danger-full-access"
        result = await self.rpc("turn/start", params)
        turn = result.get("turn", {})
        turn_id = turn.get("id", f"turn-{self._turn_id}")
        self.thread_id = "native-1"
        await self.sink(
            HarnessEvent(
                self.generation,
                self.thread_id,
                "turn_started",
                turn_id=turn_id,
            )
        )
        return turn_id

    def _resolve_effort(self, selection: HarnessSelection) -> str | None:
        model = selection.model
        if model in self.reasoning:
            if self.reasoning[model]:
                effort = selection.reasoning_effort or "medium"
                return "none" if effort == "off" else effort
            return None
        return selection.reasoning_effort

    async def close(self) -> None:
        # Cancel background tasks first so they don't block on I/O during shutdown.
        # Do not await them: on Windows a task blocked on readline() may never
        # respond to cancellation, and awaiting it would deadlock close().
        for task in (self._reader, self._dispatcher, self._sink_task):
            if task is not None:
                task.cancel()

        # Close stdin to signal EOF to the native process so it can exit.
        if self.process is not None and self.process.stdin is not None:
            with contextlib.suppress(Exception):
                self.process.stdin.close()

        # Wait for the process to exit, killing it if it doesn't respond to EOF.
        if self.process is not None:
            try:
                await asyncio.wait_for(self.process.wait(), 2)
            except TimeoutError, ProcessLookupError:
                with contextlib.suppress(Exception):
                    self.process.kill()
                with contextlib.suppress(TimeoutError, ProcessLookupError):
                    await asyncio.wait_for(self.process.wait(), 2)

        if self._catalog_dir is not None:
            self._catalog_dir.cleanup()

        # Resolve pending RPC futures so callers don't hang forever.
        for request_id, (_method, future) in list(self._pending.items()):
            if not future.done():
                future.set_exception(CodeUnavailableError("Native process closed"))
            del self._pending[request_id]

    def supports(self, selection: HarnessSelection) -> bool:
        return True

    async def resume_thread(self, thread_id: str) -> NativeThread:
        result = await self.rpc("thread/resume", {"threadId": thread_id})
        thread = result.get("thread", {})
        self.thread_id = thread.get("id", thread_id)
        return NativeThread(
            id=self.thread_id,
            turns=tuple(
                NativeTurn(
                    id=t.get("id", ""),
                    items=(),
                    status=(
                        t.get("status", "completed")
                        if t.get("status") in {"completed", "failed", "interrupted"}
                        else "completed"
                    ),
                )
                for t in thread.get("turns", [])
            ),
            permission_defaults=thread.get("permission_defaults"),
        )

    async def read_thread(self, thread_id: str) -> NativeThread:
        return await self.resume_thread(thread_id)

    async def interrupt(self, turn_id: str) -> None:
        pass

    def prepare_answer(self, request_id: str | int, answer: JsonObject) -> JsonObject:
        return answer

    async def respond(self, request_id: str | int, response: JsonObject) -> None:
        prompt = self._prompts.pop(request_id, None)
        if prompt is not None:
            response = prompt.answer(response)
        message = {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": response,
        }
        await self._write(self, message)

    async def delete_thread(self, thread_id: str) -> None:
        pass


class _CodexHarnessSelection:
    """Selection for Codex harness."""

    def __init__(
        self,
        model: str,
        reasoning_effort: str | None,
        mode: str,
        binary: str,
        env: dict[str, str],
        proxy_root_url: str,
        models: tuple,
    ):
        self._model = model
        self._reasoning_effort = reasoning_effort
        self._mode = mode
        self._binary = binary
        self._env = env
        self._proxy_root_url = proxy_root_url
        self._models = models
        self.catalog = build_codex_model_catalog(models)

    @property
    def mode(self) -> CodeMode:
        if self._mode == "ask":
            return "ask"
        if self._mode == "auto_review":
            return "auto_review"
        if self._mode == "full_access":
            return "full_access"
        return "config"

    @property
    def model(self) -> str:
        return self._model

    @property
    def reasoning_effort(self) -> str | None:
        return self._reasoning_effort

    @property
    def configuration_key(self) -> str:
        return f"codex:{self._model}:{self._reasoning_effort or 'none'}:{self._mode}"

    async def open(self, cwd: str, sink: EventSink) -> HarnessConnection:
        api_url = proxy_v1_url(self._proxy_root_url)
        model = no_thinking_gateway_model_id(self._model)
        config_args = codex_config_args(api_url=api_url, model=model)
        catalog_dir = tempfile.TemporaryDirectory(prefix="luicode-catalog-")
        catalog_path = Path(catalog_dir.name) / "model-catalog.json"
        catalog_path.write_text(json.dumps(self.catalog))
        config_args.extend(
            [
                "-c",
                f"model_catalog_json={json.dumps(str(catalog_path))}",
                "-c",
                "features.default_mode_request_user_input=true",
                "-c",
                "tools.experimental_request_user_input.enabled=true",
                "app-server",
            ]
        )
        filtered_env = client_environment(
            self._env,
            proxy_root_url=self._proxy_root_url,
            remove_keys=tuple(_STRIPPED_CODEX_ENV_KEYS),
            remove_prefixes=("OPENAI_",),
        )
        native = CodexAppServer(
            [self._binary, *config_args],
            filtered_env,
            cwd,
            sink,
        )
        native._catalog_dir = catalog_dir
        await native.start()
        return native


class CodexHarnessFactory:
    """Factory for creating Codex harness connections."""

    def __init__(
        self,
        provider_manager: ModelCatalogPort,
        *,
        binary: str | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self._provider_manager = provider_manager
        self._binary = binary or "codex"
        self._env = env or {}

    def availability(self) -> tuple[bool, str | None]:
        return True, None

    def catalog(self) -> CodeCatalog:
        from luicode.application.code_sessions.models import CodeModel
        from luicode.application.model_catalog import read_model_catalog
        from luicode.config.model_refs import split_provider_model_ref

        settings = self._provider_manager.current_settings()
        catalog = read_model_catalog(self._provider_manager, settings)
        models: list[CodeModel] = []
        for m in catalog.models:
            provider_id, model_name = split_provider_model_ref(m.provider_model_ref)
            models.append(
                CodeModel(
                    id=m.wire_slug,
                    display_name=m.display_name,
                    provider_id=provider_id,
                    model_name=model_name,
                    reasoning_efforts=(
                        ("low", "medium", "high") if m.supports_reasoning else ()
                    ),
                    default_reasoning_effort=(
                        "medium" if m.supports_reasoning else None
                    ),
                    context_window_tokens=m.context_window_tokens,
                )
            )
        # Use the default_model_id from the catalog which is based on settings.model
        default_model = catalog.default_model_id
        # Fallback to first model if default not in list (shouldn't happen)
        if default_model not in [m.id for m in models] and models:
            default_model = models[0].id
        elif not models:
            default_model = Settings().model
        return CodeCatalog(default_model=default_model, models=tuple(models))

    async def prepare(
        self, model: str, reasoning_effort: str | None, mode: str
    ) -> HarnessSelection:
        settings = self._provider_manager.current_settings()
        proxy_root_url = f"http://127.0.0.1:{settings.port}"
        catalog = read_model_catalog(self._provider_manager, settings)
        return _CodexHarnessSelection(
            model,
            reasoning_effort,
            mode,
            self._binary,
            self._env,
            proxy_root_url,
            catalog.models,
        )

    async def open_history(self, cwd: str, sink: EventSink) -> HarnessConnection:
        native = CodexAppServer(
            [self._binary, "app-server"],
            self._env,
            cwd,
            sink,
        )
        await native.start()
        return native
