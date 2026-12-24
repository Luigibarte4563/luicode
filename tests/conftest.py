import contextlib
import os
import shutil
import subprocess
import sys

import pytest

from luicode.config import env_migrations, paths
from luicode.config.loader import clear_settings_cache
from tests.providers.support import (
    immediate_admission,
    make_provider_config,
)

# Set deterministic process overrides before any test resolves Settings.
os.environ.setdefault("NVIDIA_NIM_API_KEY", "test_key")
os.environ.setdefault("MODEL", "nvidia_nim/test-model")
os.environ["PTB_TIMEDELTA"] = "1"
# Tests keep proxy authentication disabled unless a case enables it explicitly.
os.environ["ANTHROPIC_AUTH_TOKEN"] = ""

# Ensure uv is on PATH for installer tests and other subprocesses.
# The CI environment installs uv via astral-sh/setup-uv, but the PATH may not
# propagate to subprocesses spawned by pytest. Find uv and prepend its directory.
_uv_path = shutil.which("uv") or (
    subprocess.run(
        [sys.executable, "-m", "uv", "--version"], capture_output=True, text=True
    ).stdout
    and shutil.which("uv")
)
if _uv_path:
    uv_dir = os.path.dirname(_uv_path)
    if uv_dir not in os.environ["PATH"]:
        os.environ["PATH"] = f"{uv_dir}{os.pathsep}{os.environ['PATH']}"


@pytest.fixture(autouse=True)
def _isolate_managed_config(monkeypatch, tmp_path):
    """Keep every test away from real home, checkout, and running-server config.

    Only the monkeypatches that every test needs stay here: redirect the managed
    config directory to a per-test tmp_path, neutralize legacy env discovery so
    consolidate_managed_config never reads the caller's real home or checkout,
    and clear the settings cache around each test. Integration-module path
    monkeypatches live in the harness tests that pass explicit tmp_path roots.
    """

    config_dir = tmp_path / ".luicode"
    monkeypatch.setattr(paths, "config_dir_path", lambda: config_dir)
    monkeypatch.setattr(env_migrations, "legacy_env_paths", lambda: ())
    monkeypatch.setattr(env_migrations, "verified_checkout_env_path", lambda: None)
    clear_settings_cache()
    yield
    clear_settings_cache()


@pytest.fixture
def provider_config():

    return make_provider_config(
        api_key="test_key",
        base_url="https://test.api.nvidia.com/v1",
        rate_limit=10,
        rate_window=60,
        max_concurrency=5,
        http_read_timeout=300.0,
        http_write_timeout=10.0,
        http_connect_timeout=10.0,
        proxy=None,
        log_raw_sse_events=False,
        log_api_error_tracebacks=False,
    )


@pytest.fixture
def nim_provider(provider_config):
    from luicode.config.nim import NimSettings
    from luicode.providers.nvidia_nim import NvidiaNimProvider

    return NvidiaNimProvider(
        provider_config,
        nim_settings=NimSettings(),
        admission=immediate_admission(),
    )


@pytest.fixture
def open_router_provider(provider_config):
    from luicode.providers.open_router import OpenRouterProvider

    return OpenRouterProvider(provider_config, admission=immediate_admission())


@pytest.fixture
def lmstudio_provider(provider_config):
    from luicode.providers.lmstudio import LMStudioProvider

    lmstudio_config = make_provider_config(
        api_key="lm-studio",
        base_url="http://localhost:1234/v1",
        rate_limit=provider_config.rate_limit,
        rate_window=provider_config.rate_window,
        max_concurrency=provider_config.max_concurrency,
        http_read_timeout=provider_config.http_read_timeout,
        http_write_timeout=provider_config.http_write_timeout,
        http_connect_timeout=provider_config.http_connect_timeout,
        proxy=None,
        log_raw_sse_events=False,
        log_api_error_tracebacks=False,
    )
    return LMStudioProvider(lmstudio_config, admission=immediate_admission())


@pytest.fixture
def llamacpp_provider(provider_config):
    from luicode.providers.openai_chat import create_openai_chat_provider

    llamacpp_config = make_provider_config(
        api_key="llamacpp",
        base_url="http://localhost:8080/v1",
        rate_limit=10,
        rate_window=60,
        max_concurrency=5,
        http_read_timeout=300.0,
        http_write_timeout=10.0,
        http_connect_timeout=10.0,
        proxy=None,
        log_raw_sse_events=False,
        log_api_error_tracebacks=False,
    )
    return create_openai_chat_provider(
        "llamacpp",
        llamacpp_config,
        immediate_admission(),
    )


@pytest.fixture(autouse=True)
def _propagate_loguru_to_caplog(caplog):
    """Capture Loguru directly without re-entering the stdlib interceptor."""
    from loguru import logger as loguru_logger

    handler_id = loguru_logger.add(
        caplog.handler,
        format="{message}",
        filter=lambda record: record["level"].no >= caplog.handler.level,
    )
    yield
    with contextlib.suppress(ValueError):
        loguru_logger.remove(
            handler_id
        )  # Handler already removed (e.g. by test_logging_config)
