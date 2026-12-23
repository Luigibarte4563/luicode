import json
from pathlib import Path
from unittest.mock import patch

import pytest

from luicode.application.code_sessions.models import CodeValidationError
from luicode.application.model_metadata import ProviderModelInfo
from luicode.application.ports import (
    ModelCatalogSnapshot,
    RequestRuntimeLease,
    RequestRuntimePort,
)
from luicode.cli.launchers.catalog_http import catalog_models_from_response
from luicode.config.settings import Settings
from luicode.core.json_types import JsonObject
from luicode.core.model_capabilities import ModelInputModality
from luicode.harnesses.codex_model_catalog import build_codex_model_catalog
from luicode.runtime.codex_app_server import CodexHarnessFactory
from luicode.runtime.codex_catalog import (
    CodexModelCatalogPublisher,
    write_codex_model_catalog,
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


class FakeRequestRuntime(RequestRuntimePort):
    def __init__(
        self,
        *,
        settings: Settings,
        cached_infos: tuple[ProviderModelInfo, ...] = (),
    ) -> None:
        self._settings = settings
        self._cached_infos = cached_infos

    async def acquire(
        self, *, include_model_infos: bool = False
    ) -> RequestRuntimeLease:
        del include_model_infos
        raise AssertionError("Catalog publication must not acquire a provider lease.")

    async def wait_for_catalog(self) -> ModelCatalogSnapshot:
        return ModelCatalogSnapshot(self._settings, self._cached_infos)

    def catalog_status(self) -> JsonObject:
        raise AssertionError("Catalog publication must not query startup status.")

    def current_settings(self) -> Settings:
        return self._settings

    def cached_model_info(
        self, provider_id: str, model_id: str
    ) -> ProviderModelInfo | None:
        del provider_id, model_id
        return None

    def cached_prefixed_model_infos(self) -> tuple[ProviderModelInfo, ...]:
        return self._cached_infos


def _runtime() -> FakeRequestRuntime:
    settings = Settings().model_copy(update={"model": "nvidia_nim/configured"})
    return FakeRequestRuntime(
        settings=settings,
        cached_infos=(
            ProviderModelInfo("open_router/discovered", context_window_tokens=100_000),
        ),
    )


def _catalog_slugs(path: Path) -> list[str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [model["slug"] for model in payload["models"]]


@pytest.mark.asyncio
@pytest.mark.tier1
async def test_known_vision_survives_publication_and_browser_preparation(
    tmp_path: Path,
):
    runtime = FakeRequestRuntime(
        settings=Settings().model_copy(update={"model": "nvidia_nim/configured"}),
        cached_infos=(
            ProviderModelInfo(
                "open_router/vision",
                input_modalities=frozenset(
                    {ModelInputModality.TEXT, ModelInputModality.IMAGE}
                ),
                context_window_tokens=131072,
            ),
        ),
    )
    path = tmp_path / "catalog.json"
    CodexModelCatalogPublisher(path).publish(runtime)
    entries = {row["slug"]: row for row in json.loads(path.read_text())["models"]}
    assert entries["open_router/vision"]["input_modalities"] == ["text", "image"]
    selected = await CodexHarnessFactory(runtime, binary="codex").prepare(
        "open_router/vision", None, "config"
    )
    prepared = json.loads(json.dumps(build_codex_model_catalog(selected.models)))
    assert next(
        row for row in prepared["models"] if row["slug"] == "open_router/vision"
    )["input_modalities"] == ["text", "image"]


@pytest.mark.tier1
def test_publisher_projects_the_application_catalog_without_compatibility_ids(
    tmp_path: Path,
) -> None:
    catalog_path = tmp_path / "codex-model-catalog.json"
    publisher = CodexModelCatalogPublisher(catalog_path)

    publisher.publish(_runtime())

    assert _catalog_slugs(catalog_path) == [
        "nvidia_nim/configured",
        "open_router/discovered",
    ]


@pytest.mark.tier1
def test_empty_projection_preserves_existing_catalog(tmp_path: Path) -> None:
    catalog_path = tmp_path / "codex-model-catalog.json"
    catalog_path.write_text("last known good\n", encoding="utf-8")
    publisher = CodexModelCatalogPublisher(catalog_path)

    with (
        patch(
            "luicode.runtime.codex_catalog.build_codex_model_catalog",
            return_value={"models": []},
        ),
        pytest.raises(ValueError, match="no routable models"),
    ):
        publisher.publish(_runtime())

    assert catalog_path.read_text(encoding="utf-8") == "last known good\n"


@pytest.mark.asyncio
@pytest.mark.tier1
async def test_code_picker_and_native_selection_use_the_same_advertised_efforts():
    factory = CodexHarnessFactory(_runtime(), binary="codex")
    advertised = factory.catalog()
    assert advertised.default_model == "nvidia_nim/configured"
    model = advertised.models[1]
    assert advertised.models[0].context_window_tokens is None
    assert model.context_window_tokens == 100_000
    assert model.reasoning_efforts == ("off", "low", "medium", "high", "xhigh", "max")
    selected = await factory.prepare(model.id, None, "config")
    assert selected.model == model.id
    assert selected.reasoning_effort == model.default_reasoning_effort == "medium"
    for effort in model.reasoning_efforts:
        assert (
            await factory.prepare(model.id, effort, "config")
        ).reasoning_effort == effort
    with pytest.raises(CodeValidationError, match="effort"):
        (await factory.prepare(model.id, "unsupported", "config"))
    with pytest.raises(CodeValidationError, match="model"):
        (await factory.prepare("unknown/model", None, "config"))


@pytest.mark.tier1
def test_model_slugs_are_deterministic(tmp_path: Path) -> None:
    catalog_path = tmp_path / "codex-model-catalog.json"
    publisher = CodexModelCatalogPublisher(catalog_path)

    publisher.publish(_runtime())

    assert _catalog_slugs(catalog_path) == [
        "nvidia_nim/configured",
        "open_router/discovered",
    ]


@pytest.mark.tier1
def test_catalog_refresh_preserves_selection_and_behavior_fingerprint(
    tmp_path: Path,
) -> None:
    settings = Settings().model_copy(update={"model": "nvidia_nim/configured"})
    runtime = FakeRequestRuntime(
        settings=settings,
        cached_infos=(
            ProviderModelInfo("open_router/discovered", context_window_tokens=100_000),
        ),
    )
    catalog_path = tmp_path / "codex-model-catalog.json"
    publisher = CodexModelCatalogPublisher(catalog_path)

    publisher.publish(runtime)

    first = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert first["models"][0]["slug"] == "nvidia_nim/configured"
    assert first["models"][1]["slug"] == "open_router/discovered"

    # Simulate a later refresh with different cached infos
    runtime._cached_infos = (
        ProviderModelInfo("open_router/discovered", context_window_tokens=200_000),
    )
    publisher.publish(runtime)

    second = json.loads(catalog_path.read_text(encoding="utf-8"))
    # Model order should be stable: configured first, then discovered
    assert second["models"][0]["slug"] == "nvidia_nim/configured"
    assert second["models"][1]["slug"] == "open_router/discovered"
    # Context window updated
    assert second["models"][1]["context_window_tokens"] == 200_000


@pytest.mark.tier1
def test_codex_model_catalog_respects_manual_overrides(tmp_path: Path) -> None:
    settings = Settings().model_copy(update={"model": "nvidia_nim/configured"})
    runtime = FakeRequestRuntime(
        settings=settings,
        cached_infos=(
            ProviderModelInfo(
                "open_router/override",
                context_window_tokens=99_999,
            ),
        ),
    )
    catalog_path = tmp_path / "codex-model-catalog.json"
    publisher = CodexModelCatalogPublisher(catalog_path)

    publisher.publish(runtime)

    data = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert any(m["slug"] == "open_router/override" for m in data["models"])