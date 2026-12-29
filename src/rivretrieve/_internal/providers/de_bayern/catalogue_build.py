"""Germany (Bavaria) LfU GKD Bayern offline maintainer and catalogue-build plugin descriptor."""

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
)
from rivretrieve._internal.issues import FatalContractError

from .generate_catalogue import (
    build_catalogue,
    read_catalogue_sources,
    read_native_sources,
    serialize_station_codes_json,
)
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    NATIVE_TABLE_ACQUISITION_IDS,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)
from .plugin import PROVIDER_ID

_SELECTION_PATH: Final[str] = f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json"


def _prepare_inputs(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt | None,
    selection_path: str | None,
    *,
    native_path: Path | None = None,
) -> PreparedCatalogueInputs:
    del native_path
    if input_receipt is None:
        raise FatalContractError(f"{PROVIDER_ID} catalogue preparation requires RetainedInputReceipt")
    chosen_selection = selection_path or _SELECTION_PATH
    sources = read_catalogue_sources(
        evidence_root,
        selection_path=chosen_selection,
        input_receipt=input_receipt,
    )
    return PreparedCatalogueInputs(
        native_table=sources.native_table,
        native_path=evidence_root / f"maintenance/catalogue/{PROVIDER_ID}/official/native.parquet",
        provenance=sources.provenance,
        checked_on=sources.checked_on,
        station_metadata=sources.station_metadata,
        metadata_field_catalog=sources.metadata_field_catalog,
    )


def _native_only(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt,
    selection_path: str | None,
) -> NativeTable:
    return read_native_sources(
        evidence_root,
        selection_path=selection_path or _SELECTION_PATH,
        input_receipt=input_receipt,
    )


def _build(
    prepared: PreparedCatalogueInputs,
    origins: Mapping[str, OriginDeclarations],
) -> BuiltCatalogue:
    assert prepared.checked_on is not None
    field_catalog = (
        [dict(entry) for entry in prepared.metadata_field_catalog]
        if prepared.metadata_field_catalog is not None
        else None
    )
    generated = build_catalogue(
        prepared.native_table,
        origins["stations"],
        checked_on=prepared.checked_on,
        provenance=prepared.provenance,
        station_metadata=prepared.station_metadata,
        metadata_field_catalog=field_catalog,
    )
    return BuiltCatalogue(
        provider_info=generated.provider_info,
        products=generated.products,
        stations=generated.stations,
        station_products=generated.station_products,
        acquisition_provenance=generated.acquisition_provenance,
        source_descriptions=generated.source_descriptions,
        station_metadata=generated.station_metadata,
        metadata_field_catalog=generated.metadata_field_catalog,
        extra_files={"station_codes.json": serialize_station_codes_json(prepared.native_table)},
    )


CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin] = CatalogueBuildPlugin(
    provider_id=str(PROVIDER_ID),
    origins={"stations": STATION_CATALOGUE_ORIGINS},
    station_metadata_fields=STATION_METADATA_FIELDS,
    station_metadata_notice=STATION_METADATA_NOTICE,
    declaration_locations=CATALOGUE_BUILD_DECLARATIONS,
    private_declarations={
        _SELECTION_PATH: f"declarations/{PROVIDER_ID}/catalogue.json",
        f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json",
    },
    native_acquisition_ids=NATIVE_TABLE_ACQUISITION_IDS,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    extra_packaged_files=("station_codes.json",),
    metadata_implementation=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py",
        "project_station_metadata",
    ),
    selection_path=_SELECTION_PATH,
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            f"maintenance/catalogue/{PROVIDER_ID}/official",
            _SELECTION_PATH,
            f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json",
        ),
        native_descriptor_scope=f"maintenance/catalogue/{PROVIDER_ID}/official/native.parquet",
        uses_input_receipt=True,
    ),
    prepare_inputs=_prepare_inputs,
    build=_build,
    native_only=_native_only,
    build_code_reference=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py",
        "write_catalogue",
    ),
    builder_declaration=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py",
        "build_catalogue",
    ),
    origins_declaration=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py",
        "build_acquisition_provenance",
    ),
    metadata_fields_declaration=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py",
        "STATION_METADATA_FIELDS",
    ),
)
