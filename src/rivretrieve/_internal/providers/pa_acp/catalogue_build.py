"""Panama Canal Authority (``pa_acp``) offline catalogue-build plugin descriptor."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Final

from rivretrieve._internal.acquisition_provenance import RetainedInputReceipt
from rivretrieve._internal.catalogue_origins import OriginDeclarations
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.plugin import (
    BuiltCatalogue,
    CatalogueBuildPlugin,
    EvidenceScopes,
    PreparedCatalogueInputs,
    selection_capture_supporting_inputs_resolver,
)
from rivretrieve._internal.issues import FatalContractError

from .generate_catalogue import build_catalogue, read_catalogue_sources, read_native_sources
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    NATIVE_TABLE_ACQUISITION_IDS,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)
from .plugin import PROVIDER_ID

_OFFICIAL: Final[str] = f"maintenance/catalogue/{PROVIDER_ID}/official"
_SELECTION_PATH: Final[str] = f"{_OFFICIAL}/selection.json"


def _prepare_inputs(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt | None,
    selection_path: str | None,
    *,
    native_path: Path | None = None,
) -> PreparedCatalogueInputs:
    del native_path
    if input_receipt is None:
        raise FatalContractError(f"{PROVIDER_ID} catalogue preparation requires a RetainedInputReceipt")
    sources = read_catalogue_sources(
        evidence_root, selection_path=selection_path or _SELECTION_PATH, input_receipt=input_receipt
    )
    return PreparedCatalogueInputs(
        native_table=sources.native_table,
        native_path=evidence_root / _OFFICIAL / "native.parquet",
        provenance=sources.provenance,
        checked_on=sources.checked_on,
        associations=sources.series,
    )


def _native_only(evidence_root: Path, input_receipt: RetainedInputReceipt, selection_path: str | None) -> NativeTable:
    return read_native_sources(
        evidence_root, selection_path=selection_path or _SELECTION_PATH, input_receipt=input_receipt
    )


def _build(prepared: PreparedCatalogueInputs, origins: Mapping[str, OriginDeclarations]) -> BuiltCatalogue:
    if prepared.checked_on is None or prepared.associations is None:
        raise FatalContractError(f"{PROVIDER_ID} build requires prepared series and a check date")
    return build_catalogue(
        prepared.native_table,
        origins["stations"],
        series=prepared.associations,
        checked_on=prepared.checked_on,
        provenance=prepared.provenance,
    )


CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin] = CatalogueBuildPlugin(
    provider_id=str(PROVIDER_ID),
    origins={"stations": STATION_CATALOGUE_ORIGINS},
    station_metadata_fields=STATION_METADATA_FIELDS,
    station_metadata_notice=STATION_METADATA_NOTICE,
    declaration_locations=CATALOGUE_BUILD_DECLARATIONS,
    private_declarations={_SELECTION_PATH: f"declarations/{PROVIDER_ID}/catalogue.json"},
    native_acquisition_ids=NATIVE_TABLE_ACQUISITION_IDS,
    supporting_inputs_resolver=selection_capture_supporting_inputs_resolver(_SELECTION_PATH),
    metadata_implementation=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py",
        "project_station_metadata",
    ),
    selection_path=_SELECTION_PATH,
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            _OFFICIAL,
            _SELECTION_PATH,
            f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json",
        ),
        native_descriptor_scope=f"{_OFFICIAL}/native.parquet",
    ),
    prepare_inputs=_prepare_inputs,
    build=_build,
    native_only=_native_only,
)
