"""test catalogue access : ProviderDeclaration → CatalogueReader."""

import hashlib
import json
from collections.abc import Callable, Collection
from functools import lru_cache
from importlib import import_module
from pathlib import Path

import polars as pl
from polars.testing import assert_frame_equal

from rivretrieve._internal.catalogue_reader import CatalogueReader
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.native import frames_equivalent
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.provider_info import ProviderInfo
from rivretrieve._internal.providers.registration import ProviderDeclaration


def declaration(provider_id: str) -> ProviderDeclaration:
    """Return one built-in provider declaration."""
    value = import_module(f"rivretrieve._internal.providers.{provider_id}.declaration").declaration
    assert isinstance(value, ProviderDeclaration)
    return value


def catalogue_path(provider_id: str) -> Path:
    """Return one built-in provider's declared catalogue path."""
    return declaration(provider_id).catalogue


@lru_cache
def catalogue_reader(provider_id: str) -> CatalogueReader:
    """Load one built-in provider's declared catalogue through the shared reader."""
    artifact = load_packaged_catalogue_artifact(catalogue_path(provider_id), on_issue="raise")
    return CatalogueReader(artifact, ProviderId(provider_id))


def provider_info(provider_id: str) -> ProviderInfo:
    """Parse one built-in provider's packaged provider information."""
    return ProviderInfo.from_row(catalogue_reader(provider_id).artifact.provider_info)


def catalogue_content_without_build_identity(name: str, content: bytes) -> object:
    """Compare content while excluding only selected build code and archive identities."""
    if name not in {"provenance.json", "croissant.json"}:
        return content
    document = json.loads(content)
    if name == "provenance.json":
        document.pop("build_inputs", None)
        for transformation in document["transformations"]:
            transformation.pop("executable", None)
            transformation.pop("declaration", None)
    else:
        for distribution in document["distribution"]:
            if distribution["@id"] in {"provenance.json", "format.json"} or distribution["@id"].endswith(".parquet"):
                distribution.pop("sha256", None)
                distribution.pop("contentSize", None)
    return document


def assert_catalogue_file_equivalent(
    name: str,
    rebuilt_path: Path,
    committed_path: Path,
    *,
    normalize_json: Callable[[bytes], object] | None = None,
    approx_float_columns: Collection[str] = (),
    abs_tol: float = 0.0,
) -> None:
    """Compare a rebuilt catalogue file to its committed counterpart."""
    approx_set = frozenset(approx_float_columns)
    if approx_set and not name.endswith(".parquet"):
        raise ValueError(f"approx_float_columns is only valid for .parquet files, got {name!r}")
    if name.endswith(".parquet"):
        rebuilt = pl.read_parquet(rebuilt_path)
        committed = pl.read_parquet(committed_path)
        if not approx_set:
            assert_frame_equal(
                rebuilt,
                committed,
                check_row_order=True,
                check_column_order=True,
                check_dtypes=True,
                check_exact=True,
            )
            return
        assert rebuilt.columns == committed.columns
        assert rebuilt.schema == committed.schema
        exact_columns = [column for column in rebuilt.columns if column not in approx_set]
        if exact_columns:
            assert_frame_equal(
                rebuilt.select(exact_columns),
                committed.select(exact_columns),
                check_row_order=True,
                check_column_order=True,
                check_dtypes=True,
                check_exact=True,
            )
        assert frames_equivalent(
            rebuilt,
            committed,
            approx_float_columns=approx_set,
            abs_tol=abs_tol,
        ), f"{name} differed beyond abs_tol={abs_tol} on approximate columns {sorted(approx_set)}"
    elif name.endswith(".json") and normalize_json is not None:
        assert normalize_json(rebuilt_path.read_bytes()) == normalize_json(committed_path.read_bytes())
    else:
        assert rebuilt_path.read_bytes() == committed_path.read_bytes()


def verify_croissant_distribution_digests(catalogue_dir: Path) -> None:
    """Verify every distribution entry in croissant.json matches its on-disk file digest and size."""
    document = json.loads((catalogue_dir / "croissant.json").read_bytes())
    distribution = document["distribution"]
    assert isinstance(distribution, list) and distribution
    for entry in distribution:
        target = catalogue_dir / entry["contentUrl"]
        assert target.is_file() and not target.is_symlink()
        raw = target.read_bytes()
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
        assert entry["contentSize"] == f"{len(raw)} B"


def catalogue_recording_paths(provider_id: str) -> tuple[str, ...]:
    """Declare public recording paths without opening retained source bodies."""
    header = json.loads((catalogue_path(provider_id) / "provenance.json").read_text())
    return tuple(
        sorted(
            {
                entry["recording"]["repository_path"]
                for source in header["source_records"]
                for entry in source["evidence"]
            }
        )
    )
