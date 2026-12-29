"""Corrupt public evidence bytes refuse artifact loading and atomic registration."""

from __future__ import annotations

from pathlib import Path

import pytest

from rivretrieve._internal.catalogues.artifact import CorruptCatalogArtifactError, load_packaged_catalogue_artifact
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.plugin import ProviderPlugin, register_plugins
from rivretrieve._internal.providers.registration import CatalogueOnly
from rivretrieve._internal.registry import ProviderRegistry
from tests._synthetic import SyntheticProviderFixture, catalogue_only_spec


def _corrupt_catalogue(synthetic_provider: SyntheticProviderFixture, provider_id: str = "zz_corrupt") -> Path:
    path = synthetic_provider.catalogue_dir(catalogue_only_spec(provider_id))
    evidence_file = path / "provenance_facts.parquet"
    evidence_file.write_bytes(evidence_file.read_bytes() + b"corrupt")
    return path


def test_corrupt_evidence_bytes_raise_artifact_contract_error(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    path = _corrupt_catalogue(synthetic_provider)
    with pytest.raises(CorruptCatalogArtifactError, match="provenance_facts.parquet"):
        load_packaged_catalogue_artifact(path, on_issue="raise")


def test_corrupt_unrelated_evidence_refuses_complete_manifest_with_context(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    healthy_path = synthetic_provider.catalogue_dir(catalogue_only_spec("zz_healthy"))
    corrupt_path = _corrupt_catalogue(synthetic_provider, "zz_corrupt")
    registry = ProviderRegistry()
    plugins = {
        "zz_healthy": ProviderPlugin("zz_healthy", ("NOR",), healthy_path, CatalogueOnly()),
        "zz_corrupt": ProviderPlugin("zz_corrupt", ("NOR",), corrupt_path, CatalogueOnly()),
    }
    with pytest.raises(FatalContractError, match="Provider zz_corrupt catalogue") as error:
        register_plugins(registry, ("zz_healthy", "zz_corrupt"), plugin_loader=plugins.__getitem__)
    assert str(corrupt_path) in str(error.value)
    assert "provenance_facts.parquet" in str(error.value)
    assert isinstance(error.value.__cause__, CorruptCatalogArtifactError)
    assert registry.iter_records() == ()
