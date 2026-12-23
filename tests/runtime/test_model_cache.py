import pytest

from luicode.application.model_metadata import ProviderModelInfo
from luicode.core.model_capabilities import ModelInputModality
from luicode.providers.runtime.model_cache import ProviderModelCache


@pytest.mark.tier1
def test_model_cache_returns_and_prefixes_complete_model_metadata() -> None:
    cache = ProviderModelCache(("open_router",))
    info = ProviderModelInfo(
        model_id="vendor/model",
        supports_thinking=False,
        input_modalities=frozenset({ModelInputModality.TEXT, ModelInputModality.IMAGE}),
        context_window_tokens=131072,
        max_output_tokens=8192,
    )

    cache.cache_model_infos("open_router", (info,))

    assert cache.cached_model_info("open_router", "vendor/model") == info
    assert cache.cached_model_info("open_router", "missing") is None


@pytest.mark.tier1
def test_model_cache_returns_and_prefixes_complete_model_metadata_with_reasoning() -> (
    None
):
    cache = ProviderModelCache(("open_router",))
    info = ProviderModelInfo(
        model_id="vendor/model",
        supports_thinking=True,
        input_modalities=frozenset({ModelInputModality.TEXT, ModelInputModality.IMAGE}),
        context_window_tokens=131072,
        max_output_tokens=8192,
    )

    cache.cache_model_infos("open_router", (info,))

    assert cache.cached_model_info("open_router", "vendor/model") == info
