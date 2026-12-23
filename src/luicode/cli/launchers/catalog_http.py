"""Authenticated local catalog acquisition for terminal launchers."""

import hashlib
import json
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from urllib.request import Request

from luicode.application.model_catalog import CatalogModel, ModelCatalog
from luicode.cli.local_http import open_local_request
from luicode.config.settings import Settings
from luicode.core.json_types import JsonValue
from luicode.core.model_capabilities import ModelInputModality

CATALOG_TIMEOUT_SECONDS = 35.0

# Default cache directory
CATALOG_CACHE_DIR = Path.home() / ".luicode" / "catalog_cache"


def _get_catalog_cache_path(proxy_root_url: str, view: str, auth_token: str) -> Path:
    """Get the cache file path for a given proxy URL, view, and auth token."""
    # Create a safe filename from the proxy URL
    safe_url = proxy_root_url.replace("://", "_").replace("/", "_").replace(":", "_")
    # Include hash of auth token to invalidate cache on token change
    token_hash = hashlib.sha256(auth_token.encode()).hexdigest()[:16]
    return CATALOG_CACHE_DIR / f"catalog_{safe_url}_{view}_{token_hash}.json"


def _read_cached_catalog(cache_path: Path, ttl: int) -> ModelCatalog | None:
    """Read cached catalog if it exists and is not expired."""
    if ttl <= 0:
        return None
    if not cache_path.exists():
        return None
    try:
        content = cache_path.read_text(encoding="utf-8")
        cached = json.loads(content)
        cached_time = cached.get("cached_at", 0)
        if time.time() - cached_time > ttl:
            return None
        return model_catalog_from_response(cached["catalog"])
    except (OSError, json.JSONDecodeError, KeyError, ValueError):
        return None


def _write_cached_catalog(cache_path: Path, catalog: ModelCatalog) -> None:
    """Write catalog to cache file."""
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        # Convert catalog back to response format
        import json as json_module
        from luicode.application.model_catalog import ModelCatalog as ModelCatalogType
        # We'll serialize the catalog data
        cached_data = {
            "cached_at": time.time(),
            "catalog": {
                "data": [
                    {
                        "id": model.wire_slug,
                        "provider_model_ref": model.provider_model_ref,
                        "display_name": model.display_name,
                        "supportsReasoning": model.supports_reasoning,
                        "inputModalities": [m.value for m in model.input_modalities] if model.input_modalities else [],
                        "contextWindow": model.context_window_tokens,
                        "maxCompletionTokens": model.max_output_tokens,
                    }
                    for model in catalog.models
                ],
                "default_model_id": catalog.default_model_id,
            }
        }
        cache_path.write_text(json_module.dumps(cached_data), encoding="utf-8")
    except (OSError, TypeError):
        pass  # Best effort caching


def fetch_proxy_model_catalog(
    proxy_root_url: str,
    auth_token: str,
    view: Literal["messages", "responses"] = "responses",
    settings: Settings | None = None,
) -> ModelCatalog:
    """Fetch the authenticated LUICODE-local `/v1/models` response directly."""

    # Try to use cached catalog first
    if settings is not None:
        cache_path = _get_catalog_cache_path(proxy_root_url, view, auth_token)
        cached = _read_cached_catalog(cache_path, settings.catalog_cache_ttl)
        if cached is not None:
            return cached

    url = f"{proxy_root_url.rstrip('/')}/v1/models?view={view}"
    request = Request(
        url,
        headers={"Authorization": f"Bearer {auth_token}"},
        method="GET",
    )
    with open_local_request(request, timeout=CATALOG_TIMEOUT_SECONDS) as response:
        payload: JsonValue = json.loads(response.read().decode("utf-8"))

    if not isinstance(payload, dict):
        raise ValueError("model list response was not a JSON object")
    catalog = model_catalog_from_response(payload)

    # Cache the result
    if settings is not None:
        cache_path = _get_catalog_cache_path(proxy_root_url, view, auth_token)
        _write_cached_catalog(cache_path, catalog)

    return catalog


def model_catalog_from_response(payload: Mapping[str, JsonValue]) -> ModelCatalog:
    models = catalog_models_from_response(payload)
    if not models:
        raise ValueError("model catalog contains no routable models")
    default_model_id = _nonempty_string(payload.get("default_model_id"))
    if default_model_id is None:
        raise ValueError(
            "model catalog is missing its default; restart the LUICODE server after updating"
        )
    if not any(model.wire_slug == default_model_id for model in models):
        raise ValueError("model catalog default is not a routable model")
    return ModelCatalog(models, default_model_id)


def catalog_models_from_response(
    models_response: Mapping[str, JsonValue],
) -> tuple[CatalogModel, ...]:
    """Project an LUICODE `/v1/models` response into direct client model records."""

    models: list[CatalogModel] = []
    seen_slugs: set[str] = set()

    for candidate in _catalog_candidates(models_response):
        if candidate.wire_slug in seen_slugs:
            continue
        seen_slugs.add(candidate.wire_slug)
        models.append(candidate)

    return tuple(models)


def _catalog_candidates(
    models_response: Mapping[str, JsonValue],
) -> list[CatalogModel]:
    data = models_response.get("data")
    if not isinstance(data, list):
        return []

    candidates: list[CatalogModel] = []
    for item in data:
        if not isinstance(item, Mapping):
            continue
        model_id = _nonempty_string(item.get("id"))
        if model_id is None:
            continue
        provider_model_ref = _provider_model_ref(item.get("provider_model_ref"))
        if provider_model_ref is None:
            continue
        candidates.append(
            CatalogModel(
                wire_slug=model_id,
                provider_model_ref=provider_model_ref,
                display_name=_nonempty_string(item.get("display_name")) or model_id,
                supports_reasoning=_optional_boolean(item.get("supportsReasoning")),
                input_modalities=_input_modalities(item.get("inputModalities")),
                context_window_tokens=_optional_positive_int(item.get("contextWindow")),
                max_output_tokens=_optional_positive_int(
                    item.get("maxCompletionTokens")
                ),
            )
        )
    return candidates


def _nonempty_string(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return value if value.strip() else None


def _optional_boolean(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _optional_positive_int(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None


def _input_modalities(value: object) -> frozenset[ModelInputModality] | None:
    if not isinstance(value, list) or not value:
        return None
    try:
        modalities = frozenset(ModelInputModality(item) for item in value)
    except TypeError, ValueError:
        return None
    if ModelInputModality.TEXT not in modalities:
        return None
    return modalities


def _provider_model_ref(value: object) -> str | None:
    ref = _nonempty_string(value)
    if ref is None:
        return None
    provider_id, separator, model_id = ref.partition("/")
    if not separator or not provider_id or not model_id:
        return None
    return ref