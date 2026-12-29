from __future__ import annotations

from collections.abc import Callable

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.discovery import products
from rivretrieve._internal.issues import IssuePolicyError
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.registry import UnknownProviderError, _registry
from rivretrieve._internal.results import CatalogResult


def _issue_policy_error_chain(exc: BaseException) -> list[IssuePolicyError]:
    found = []
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, IssuePolicyError):
            found.append(current)
        if current.__cause__ is not None:
            stack.append(current.__cause__)
        if current.__context__ is not None:
            stack.append(current.__context__)
    return found


def _disable_default_provider_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discovery, "_DEFAULT_PROVIDER_REGISTRATION_ENABLED", False)
    _registry.clear()


def test_providers_empty_registry_returns_default_providers() -> None:
    result = rr.providers()
    assert result.get_column("provider_id").to_list() == list(BUILTIN_PROVIDER_IDS)
    required_credentials = dict(result.select("provider_id", "required_credentials").iter_rows())
    optional_credentials = dict(result.select("provider_id", "optional_credentials").iter_rows())
    assert required_credentials["no_nve"] == ["NVE_API_KEY"]
    assert required_credentials["br_ana"] == ["ANA_IDENTIFICADOR", "ANA_SENHA"]
    assert optional_credentials["us_usgs"] == ["USGS_API_KEY"]


def test_providers_sorted_independent_of_registration_order(
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    _disable_default_provider_registration(monkeypatch)
    _registry.register("z_provider", stub_packaged_catalogue_artifact("z_provider"))
    _registry.register("a_provider", stub_packaged_catalogue_artifact("a_provider"))

    assert rr.providers().get_column("provider_id").to_list() == ["a_provider", "z_provider"]


def test_global_products_returns_sorted_deduplicated_vocabulary(
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    _disable_default_provider_registration(monkeypatch)
    _registry.register("z_provider", stub_packaged_catalogue_artifact("z_provider"))
    _registry.register("a_provider", stub_packaged_catalogue_artifact("a_provider"))

    assert products() == ["level"]


def test_global_discovery_disabled_defaults_empty_registry_distinguishes_result_kinds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _disable_default_provider_registration(monkeypatch)
    product_result = products()

    assert product_result == []
    assert type(product_result) is list


def test_products_matches_discovered_packaged_products_tables() -> None:
    plugins = load_all_provider_plugins()
    assert [plugin.provider_id for plugin in plugins] == rr.providers().get_column("provider_id").to_list()
    expected_by_provider: dict[str, list[str]] = {}
    for plugin in plugins:
        table = pl.read_parquet(plugin.catalogue / "products.parquet")
        expected_by_provider[plugin.provider_id] = sorted(table["product_id"].unique().to_list())
    expected_union = sorted({pid for product_ids in expected_by_provider.values() for pid in product_ids})
    assert rr.products() == expected_union
    for provider_id, expected in expected_by_provider.items():
        actual = rr.products(provider=provider_id)
        assert actual == expected
        assert type(actual) is list
        assert actual == sorted(actual)
        assert set(actual) <= set(expected_union)


def test_products_result_is_not_a_catalogue_or_dataframe() -> None:
    result = rr.products()
    assert type(result) is list
    assert not isinstance(result, CatalogResult)
    assert not isinstance(result, pl.DataFrame)


def test_products_unknown_provider_raises_loudly() -> None:
    with pytest.raises(UnknownProviderError) as exc_info:
        rr.products(provider="missing_provider")

    assert str(exc_info.value) == "Provider is not registered: missing_provider"
    assert exc_info.value.provider_id == "missing_provider"
    assert _issue_policy_error_chain(exc_info.value) == []
