"""Peru SENAMHI offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Final

from rivretrieve._internal.acquisition_provenance import AcquisitionProvenance, RetainedInputReceipt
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
    CATALOGUE_SUPPORTING_INPUTS,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)
from .plugin import PROVIDER_ID

_SELECTION_PATH: Final[str] = f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json"


def _native_acquisition_ids(provenance: AcquisitionProvenance) -> tuple[str, ...]:
    return tuple(
        binding.acquisition_id
        for binding in provenance.fact_bindings
        if "source.station.registry" in binding.facts
        and binding.transformation is None
        and binding.acquisition_id is not None
    )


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
        associations=sources.associations,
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
    assert prepared.associations is not None
    assert prepared.checked_on is not None
    generated = build_catalogue(
        prepared.native_table,
        origins["stations"],
        associations=prepared.associations,
        checked_on=prepared.checked_on,
        provenance=prepared.provenance,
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
    native_acquisition_ids_resolver=_native_acquisition_ids,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    supporting_inputs_resolver=selection_capture_supporting_inputs_resolver(_SELECTION_PATH, require_receipt=True),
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
        native_descriptor_scope=f"maintenance/catalogue/{PROVIDER_ID}/official",
        uses_input_receipt=True,
    ),
    prepare_inputs=_prepare_inputs,
    build=_build,
    native_only=_native_only,
    build_code_reference=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py",
        "write_catalogue",
    ),
    builder_declaration=(f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    origins_declaration=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py",
        "build_acquisition_provenance",
    ),
    metadata_fields_declaration=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py",
        "STATION_METADATA_FIELDS",
    ),
)
