from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as distribution_version

import pytest

import luicode.core.version as version_module


def test_entrypoint_version_e2e(capsys) -> None:
    """The installed luicode serve entrypoint reports the package version."""
    from luicode.cli.entrypoints import serve

    serve(["--version"])
    out = capsys.readouterr().out
    assert f"luicode {version_module.package_version()}" in out


def test_entrypoint_server_e2e(monkeypatch) -> None:
    """The installed luicode serve entrypoint delegates to the server runner."""
    from luicode.cli.entrypoints import serve

    called = []

    def fake_run_server():
        called.append(True)

    monkeypatch.setattr("luicode.cli.commands.serve", fake_run_server)
    serve([])
    assert called == [True]


@pytest.mark.tier1
def test_package_version_uses_installed_distribution_metadata() -> None:
    assert version_module.package_version() == distribution_version("luicode")


@pytest.mark.tier1
def test_package_version_has_explicit_uninstalled_source_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(_distribution_name: str) -> str:
        raise PackageNotFoundError("luicode")

    monkeypatch.setattr(version_module, "distribution_version", missing)

    assert version_module.package_version() == "0+unknown"


@pytest.mark.tier1
def test_package_version_does_not_hide_invalid_installed_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def invalid(_distribution_name: str) -> str:
        raise ValueError("invalid metadata")

    monkeypatch.setattr(version_module, "distribution_version", invalid)

    with pytest.raises(ValueError, match="invalid metadata"):
        version_module.package_version()
