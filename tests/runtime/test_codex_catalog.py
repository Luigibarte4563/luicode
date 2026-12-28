"""Codex model-catalog publication and serialization tests."""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from luicode.application.model_catalog import CatalogModel
from luicode.application.model_metadata import ProviderModelInfo
from luicode.application.ports import ModelCatalogPort
from luicode.config.settings import Settings
from luicode.core.model_capabilities import ModelInputModality
from luicode.harnesses.codex_model_catalog import build_codex_model_catalog


@dataclass
class FakeRequestRuntime:
    """Minimal ModelCatalogPort double for publication tests.

    Also imported by e2e/test_code_sessions.py for the model-picker test.
    """

    settings: Settings
    cached_infos: tuple[ProviderModelInfo, ...] = ()

    def current_settings(self) -> Settings:
        return self.settings

    def cached_model_info(
        self, provider_id: str, model_id: str
    ) -> ProviderModelInfo | None:
        del provider_id, model_id
        return None

    def cached_prefixed_model_infos(self) -> tuple[ProviderModelInfo, ...]:
        return self.cached_infos


def test_known_vision_survives_publication_and_browser_preparation(
    tmp_path: Path,
):
    """A cached vision model keeps its image modality through publication."""
    from luicode.runtime.codex_catalog import CodexModelCatalogPublisher

    runtime: ModelCatalogPort = FakeRequestRuntime(
        settings=Settings(),
        cached_infos=(
            ProviderModelInfo(
                "open_router/vision",
                input_modalities=frozenset(
                    {ModelInputModality.TEXT, ModelInputModality.IMAGE}
                ),
                context_window_tokens=100_000,
            ),
        ),
    )
    path = tmp_path / "catalog.json"
    CodexModelCatalogPublisher(path).publish(runtime)
    entries = {row["slug"]: row for row in json.loads(path.read_text())["models"]}
    assert entries["open_router/vision"]["input_modalities"] == ["text", "image"]


@pytest.mark.tier1
def test_build_codex_model_catalog_accepts_catalog_models():
    """build_codex_model_catalog serializes a CatalogModel sequence."""
    model = CatalogModel(
        wire_slug="open_router/selected",
        provider_model_ref="open_router/selected",
        display_name="open_router/selected",
        supports_reasoning=False,
        context_window_tokens=32_000,
    )
    advertised = build_codex_model_catalog([model])
    models = advertised["models"]
    assert isinstance(models, list) and len(models) == 1
    entry = models[0]
    assert isinstance(entry, dict)
    assert entry["slug"] == "open_router/selected"
    assert entry["context_window"] == 32_000
    # supports_reasoning is False, so no reasoning levels are advertised
    assert entry["supported_reasoning_levels"] == []


@pytest.mark.tier1
def test_publication_falls_back_to_configured_model(tmp_path: Path):
    """With an empty cache, publication still emits the configured model."""
    from luicode.runtime.codex_catalog import CodexModelCatalogPublisher

    runtime: ModelCatalogPort = FakeRequestRuntime(settings=Settings())
    path = tmp_path / "catalog.json"
    CodexModelCatalogPublisher(path).publish(runtime)
    models = json.loads(path.read_text())["models"]
    slugs = [model["slug"] for model in models]
    assert len(slugs) >= 1
    assert "nvidia_nim/nvidia/nemotron-3-super-120b-a12b" in slugs
