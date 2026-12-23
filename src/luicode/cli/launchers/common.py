"""Shared process helpers for installed client CLI launchers."""

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

from luicode.cli.local_http import open_local_request
from luicode.cli.process_registry import (
    kill_pid_tree_best_effort,
    register_pid,
    unregister_pid,
)

PROXY_PREFLIGHT_PATH = "/health"
PROXY_PREFLIGHT_TIMEOUT_SECONDS = 0.5
PROXY_PREFLIGHT_MAX_WAIT_SECONDS = 10.0

# Cache directory for health check results (shared between launcher processes)
HEALTH_CACHE_DIR = Path.home() / ".luicode" / "cache"
HEALTH_CACHE_FILE = HEALTH_CACHE_DIR / "health.json"
HEALTH_CACHE_TTL_SECONDS = 30.0


def _read_health_cache(proxy_root_url: str) -> bool:
    """Read health check cache, return True if cached and valid."""
    if not HEALTH_CACHE_FILE.exists():
        return False
    try:
        content = HEALTH_CACHE_FILE.read_text(encoding="utf-8")
        cached = json.loads(content)
        # Verify the cache is for the same proxy URL
        if cached.get("proxy_root_url") != proxy_root_url:
            return False
        cached_time = cached.get("cached_at", 0)
        if time.time() - cached_time > HEALTH_CACHE_TTL_SECONDS:
            return False
        if cached.get("status") == "healthy":
            return True
    except (OSError, json.JSONDecodeError, KeyError, ValueError):
        pass
    return False


def _write_health_cache(proxy_root_url: str) -> None:
    """Write health check cache."""
    try:
        HEALTH_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cached_data = {
            "proxy_root_url": proxy_root_url,
            "cached_at": time.time(),
            "status": "healthy",
        }
        HEALTH_CACHE_FILE.write_text(json.dumps(cached_data), encoding="utf-8")
    except (OSError, TypeError):
        pass  # Best effort caching


def preflight_proxy(proxy_root_url: str) -> str | None:
    """Return an error message when the local proxy health check is unreachable.

    Checks file-based cache first to avoid polling on repeated launches.
    """

    # Check cache first - if recently healthy, skip polling
    if _read_health_cache(proxy_root_url):
        return None

    url = f"{proxy_root_url.rstrip('/')}{PROXY_PREFLIGHT_PATH}"
    request = Request(url, method="GET")
    deadline = time.monotonic() + PROXY_PREFLIGHT_MAX_WAIT_SECONDS
    while True:
        try:
            with open_local_request(
                request,
                timeout=min(
                    PROXY_PREFLIGHT_TIMEOUT_SECONDS,
                    max(0.001, deadline - time.monotonic()),
                ),
            ) as response:
                status_code = response.status
        except HTTPError as exc:
            return f"returned HTTP {exc.code}"
        except (URLError, OSError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            # A reserved listener can accept TCP while the HTTP app is loading.
            # Refusals and other failures still return the normal launch hint.
            if isinstance(reason, TimeoutError) and time.monotonic() < deadline:
                continue
            return str(reason)
        if not 200 <= status_code < 300:
            return f"returned HTTP {status_code}"

        # Success - write cache for future launches
        _write_health_cache(proxy_root_url)
        return None


def resolve_client_binary(
    *,
    binary_name: str,
    display_name: str,
    install_hint: str,
) -> str:
    """Resolve an installed client binary or exit with a user-facing hint."""

    client_command = shutil.which(binary_name)
    if client_command is None:
        print(
            f"Could not find {display_name} command: {binary_name}",
            file=sys.stderr,
        )
        print(install_hint, file=sys.stderr)
        raise SystemExit(127)
    return client_command


def run_client_process(
    *,
    command: list[str],
    env: Mapping[str, str],
    binary_name: str,
    display_name: str,
    install_hint: str,
) -> None:
    """Run a client CLI command and mirror its exit code."""

    process: subprocess.Popen[bytes] | None = None
    try:
        process = subprocess.Popen(command, env=dict(env))
        if process.pid:
            register_pid(process.pid)
        return_code = process.wait()
    except FileNotFoundError:
        print(
            f"Could not find {display_name} command: {binary_name}",
            file=sys.stderr,
        )
        print(install_hint, file=sys.stderr)
        raise SystemExit(127) from None
    except KeyboardInterrupt:
        if process is not None and process.pid:
            kill_pid_tree_best_effort(process.pid)
            process.wait()
        raise
    finally:
        if process is not None and process.pid:
            unregister_pid(process.pid)

    raise SystemExit(return_code)
