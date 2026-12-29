"""Official Swiss FOEN / BAFU offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Final

from rivretrieve._internal.acquisition_provenance import AcquisitionProvenance, RetainedInputReceipt
from rivretrieve._internal.catalogue_origins import OriginDeclarations
from rivretrieve._internal.catalogues.inputs import verify_retained_input_files
from rivretrieve._internal.catalogues.plugin import (
    BuiltCatalogue,
    CatalogueBuildPlugin,
    EvidenceScopes,
    PreparedCatalogueInputs,
)
from rivretrieve._internal.issues import FatalContractError

from .generate_catalogue import build_catalogue, read_catalogue_sources, selected_supporting_inputs
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    STATION_PAGE_ROOT,
)
from .plugin import PROVIDER_ID

_SELECTION_PATH: Final[str] = f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json"


def _native_acquisition_ids(provenance: AcquisitionProvenance) -> tuple[str, ...]:
    return tuple(
        binding.acquisition_id
        for binding in provenance.fact_bindings
        if "source.station.native_identity" in binding.facts
        and binding.transformation is None
        and binding.acquisition_id is not None
    )


def _supporting_inputs_resolver(
    provenance: AcquisitionProvenance,
    evidence_root: Path,
    receipt: RetainedInputReceipt,
) -> Mapping[str, Sequence[str]]:
    resolved: dict[str, list[str]] = {}
    page_fact = "source.station.foen_reference_altitude_and_catchment"
    if page_fact in provenance.fact_universe:
        page_prefix = f"{STATION_PAGE_ROOT}/"
        source_id = f"{PROVIDER_ID}.foen_station_reference"
        for source in provenance.source_records:
            if source.source_id != source_id:
                continue
            for item in source.evidence:
                if item.recording.repository_path.startswith(page_prefix):
                    receipt_path = str(PurePosixPath(item.recording.repository_path).with_name("receipt.json"))
                    resolved.setdefault(receipt_path, []).append(page_fact)

    declaration = next(
        (item for item in receipt.declaration_inputs if item.consumer_path == _SELECTION_PATH),
        None,
    )
    if declaration is None:
        raise FatalContractError(
            f"{provenance.provider_id} build support requires selected declaration {_SELECTION_PATH!r}"
        )
    verify_retained_input_files(
        receipt.model_copy(update={"inputs": (), "declaration_inputs": (declaration,), "support_inputs": ()}),
        evidence_root,
    )
    selection = json.loads((evidence_root / _SELECTION_PATH).read_bytes())
    if (
        not isinstance(selection, dict)
        or not isinstance(selection.get("captures"), list)
        or not isinstance(selection.get("prior_live"), dict)
        or not isinstance(selection.get("prior_support"), list)
    ):
        raise FatalContractError(
            f"{provenance.provider_id} selection declaration must be a JSON object with captures, prior_live, and prior_support"
        )
    for path, facts in selected_supporting_inputs(provenance, selection).items():
        resolved.setdefault(path, []).extend(facts)
    return {path: tuple(dict.fromkeys(facts)) for path, facts in resolved.items()}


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
        station_metadata=sources.station_metadata,
        metadata_field_catalog=sources.metadata_field_catalog,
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
        station_metadata=prepared.station_metadata,
        metadata_field_catalog=prepared.metadata_field_catalog,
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
        _SELECTION_PATH: f"declarations/{PROVIDER_ID}/official_catalogue.json",
        f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json",
    },
    native_acquisition_ids_resolver=_native_acquisition_ids,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    supporting_inputs_resolver=_supporting_inputs_resolver,
    metadata_implementation=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py",
        "project_official_station_metadata",
    ),
    selection_path=_SELECTION_PATH,
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            f"maintenance/catalogue/{PROVIDER_ID}/official",
            f"maintenance/catalogue/station_metadata/sources/{PROVIDER_ID}",
            f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json",
        ),
        native_descriptor_scope=f"maintenance/catalogue/{PROVIDER_ID}/official/native.parquet",
        uses_input_receipt=True,
    ),
    prepare_inputs=_prepare_inputs,
    build=_build,
    native_only=None,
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
