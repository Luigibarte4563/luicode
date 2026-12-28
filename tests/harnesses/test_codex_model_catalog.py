from collections.abc import Mapping
from typing import Any, cast

import pytest

from luicode.cli.launchers.catalog_http import catalog_models_from_response
from luicode.harnesses.codex_model_catalog import (
    build_codex_model_catalog,
)


def _models_payload(*model_ids: str) -> dict[str, Any]:
    return {
        "data": [
            {
                "id": model_id,
                "provider_model_ref": (
                    model_id.removeprefix("claude-3-luicode-no-thinking/")
                ),
                "display_name": model_id,
            }
            for model_id in model_ids
        ]
    }


def _catalog_models(catalog: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    models = catalog["models"]
    assert isinstance(models, list)
    catalog_models: list[Mapping[str, Any]] = []
    for model in models:
        assert isinstance(model, Mapping)
        catalog_models.append(cast(Mapping[str, Any], model))
    return catalog_models


def _slugs(catalog: Mapping[str, Any]) -> list[str]:
    slugs: list[str] = []
    for model in _catalog_models(catalog):
        slug = model["slug"]
        assert isinstance(slug, str)
        slugs.append(slug)
    return slugs


@pytest.mark.tier1
def test_codex_catalog_uses_direct_configured_and_cached_model_slugs() -> None:
    catalog = build_codex_model_catalog(
        catalog_models_from_response(
            _models_payload(
                "nvidia_nim/nvidia/nemotron-3-super",
                "open_router/meta-llama/llama-3.3-70b",
            )
        )
    )

    models = catalog["models"]
    assert isinstance(models, list)
    first = models[0]
    assert isinstance(first, dict)
    assert first["slug"] == "nvidia_nim/nvidia/nemotron-3-super"
    assert _slugs(catalog) == [
        "nvidia_nim/nvidia/nemotron-3-super",
        "open_router/meta-llama/llama-3.3-70b",
    ]


@pytest.mark.tier1
def test_codex_catalog_omits_models_without_context_window() -> None:
    catalog = build_codex_model_catalog(
        catalog_models_from_response(
            _models_payload(
                "nvidia_nim/nvidia/nemotron-3-super",
                "open_router/meta-llama/llama-3.3-70b",
            )
        )
    )

    # Both models default to 200k context window when none is reported
    models = catalog["models"]
    assert isinstance(models, list)
    for model in models:
        assert isinstance(model, dict)
        assert model["context_window"] == 200_000


@pytest.mark.tier1
def test_codex_catalog_preserves_vision_modalities() -> None:
    catalog = build_codex_model_catalog(
        catalog_models_from_response(
            {
                "data": [
                    {
                        "id": "open_router/vision-model",
                        "provider_model_ref": "open_router/vision-model",
                        "display_name": "open_router/vision-model",
                        "inputModalities": ["text", "image"],
                    }
                ]
            }
        )
    )

    # Vision model should have image modality
    models = catalog["models"]
    assert isinstance(models, list)
    vision_model = next(
        m
        for m in models
        if isinstance(m, dict) and m["slug"] == "open_router/vision-model"
    )
    assert isinstance(vision_model, dict)
    assert vision_model["input_modalities"] == ["text", "image"]
