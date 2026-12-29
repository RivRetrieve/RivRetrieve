"""France Hub'Eau offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

import lzma
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final, cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    RetainedInputReceipt,
    verify_provenance_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations
from rivretrieve._internal.catalogues.native import read_native_table
from rivretrieve._internal.catalogues.plugin import (
    BuiltCatalogue,
    CatalogueBuildPlugin,
    EvidenceScopes,
    GoverningSupportSpec,
    PreparedCatalogueInputs,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError

from .config import SERIES_MAPPINGS
from .config import config as source_config
from .generate_catalogue import (
    HYDRO_PRODUCT_DEFS,
    TEMP_PRODUCT_DEFS,
    FranceAvailability,
    NativeInventoryCapture,
    build_catalogue,
    decode_availability,
    hubeau_availability,
)
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    FRANCE_ORIGIN_DECLARATIONS,
    NATIVE_TABLE_ACQUISITION_IDS,
    NATIVE_TABLE_REPOSITORY_PATH,
    SITE_METADATA_LINEAGE_SHA256,
    SITE_METADATA_MANIFEST_SHA256,
    SITE_METADATA_ROOT,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    build_acquisition_provenance,
    station_metadata_fields,
    station_metadata_supporting_inputs,
    with_station_metadata_sources,
)
from .plugin import PROVIDER_ID
from .station_metadata import (
    StationMetadataSources,
    read_station_metadata_sources,
    verify_adopted_station_metadata,
)

GOVERNING_EVIDENCE_PATH = "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz"
NATIVE_CAPTURE_PATH = "maintenance/catalogue/fr_hubeau/inventory/native_capture.json"


def _resolve_station_metadata_fields(provenance: AcquisitionProvenance) -> tuple[StationMetadataField, ...]:
    recording_ids = tuple(
        entry.recording.recording_id
        for source in provenance.source_records
        if source.source_id == str(PROVIDER_ID)
        for entry in source.evidence
        if entry.recording.repository_path.startswith(SITE_METADATA_ROOT + "/")
    )
    return station_metadata_fields(recording_ids)


def _supporting_inputs_resolver(
    provenance: AcquisitionProvenance,
    evidence_root: Path,
    receipt: RetainedInputReceipt,
) -> Mapping[str, Sequence[str]]:
    del evidence_root, receipt
    by_path: dict[str, list[str]] = {}
    for fact, paths in station_metadata_supporting_inputs(provenance).items():
        if fact in CATALOGUE_SUPPORTING_INPUTS or fact not in provenance.fact_universe:
            continue
        for path in paths:
            by_path.setdefault(path, []).append(fact)
    return by_path


def _prepare_inputs(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt | None,
    selection_path: str | None,
    *,
    native_path: Path | None = None,
) -> PreparedCatalogueInputs:
    del selection_path
    capture = NativeInventoryCapture.model_validate_json((evidence_root / NATIVE_CAPTURE_PATH).read_bytes())
    chosen_native = native_path if native_path is not None else evidence_root / NATIVE_TABLE_REPOSITORY_PATH
    native_table = read_native_table(
        chosen_native,
        expected_sha256=capture.native_table.sha256,
        expected_byte_size=capture.native_table.byte_size,
    )
    availability = decode_availability(lzma.decompress((evidence_root / GOVERNING_EVIDENCE_PATH).read_bytes()))
    metadata_sources: StationMetadataSources | None = None
    if input_receipt is not None:
        metadata_sources = read_station_metadata_sources(
            evidence_root,
            input_receipt=input_receipt,
            site_root=SITE_METADATA_ROOT,
            manifest_sha256=SITE_METADATA_MANIFEST_SHA256,
            lineage_sha256=SITE_METADATA_LINEAGE_SHA256,
        )
    hydro_ids = tuple(
        native_table.data.filter(pl.col("source_endpoint") == "hydrometrie/referentiel/stations")[
            "code_station"
        ].to_list()
    )
    temperature_ids = tuple(
        native_table.data.filter(pl.col("source_endpoint") == "temperature/station")["code_station"].to_list()
    )
    expected_pairs = {(station, d.product_id) for station in hydro_ids for d in HYDRO_PRODUCT_DEFS}
    expected_pairs.update((station, d.product_id) for station in temperature_ids for d in TEMP_PRODUCT_DEFS)
    projected_availability = hubeau_availability(availability, expected_pairs, native_table)
    provenance = build_acquisition_provenance(
        hydrometry_station_ids=hydro_ids,
        temperature_station_ids=temperature_ids,
        availability=projected_availability,
        native_capture=capture,
    )
    if metadata_sources is not None:
        provenance = with_station_metadata_sources(provenance, metadata_sources.site_recordings)
    return PreparedCatalogueInputs(
        native_table=native_table,
        native_path=chosen_native,
        provenance=provenance,
        extra={
            "availability": availability,
            "native_capture": capture,
            "metadata_sources": metadata_sources,
        },
    )


def _verify_inputs_for_publish(prepared: PreparedCatalogueInputs, evidence_root: Path) -> None:
    if prepared.extra.get("metadata_sources") is None:
        raise FatalContractError("France metadata publication requires its selected original site responses")
    verify_provenance_recordings(prepared.provenance, evidence_root)


def _verify_build_inputs(prepared: PreparedCatalogueInputs, build_inputs: CatalogueBuildInputs) -> None:
    metadata_sources = cast("StationMetadataSources | None", prepared.extra.get("metadata_sources"))
    if metadata_sources is None:
        raise FatalContractError("France metadata publication requires its selected original site responses")
    verify_adopted_station_metadata(metadata_sources, build_inputs.inputs)


def _build(
    prepared: PreparedCatalogueInputs,
    origins: Mapping[str, OriginDeclarations],
) -> BuiltCatalogue:
    availability = cast("FranceAvailability", prepared.extra["availability"])
    native_capture = cast("NativeInventoryCapture | None", prepared.extra.get("native_capture"))
    metadata_sources = cast("StationMetadataSources | None", prepared.extra.get("metadata_sources"))
    generated = build_catalogue(
        prepared.native_table,
        origins,
        availability,
        native_capture=native_capture,
        metadata_sources=metadata_sources,
    )
    return BuiltCatalogue(
        provider_info=generated.provider_info,
        products=generated.products,
        stations=generated.stations,
        station_products=generated.station_products,
        acquisition_provenance=generated.acquisition_provenance,
        station_metadata=generated.station_metadata,
        metadata_field_catalog=generated.metadata_field_catalog,
    )


def _governing_support(provenance: AcquisitionProvenance, evidence_root: Path) -> GoverningSupportSpec:
    del evidence_root
    locations: dict[str, tuple[str, ...]] = {}
    for source in provenance.source_records:
        for acquisition in source.acquisitions:
            if not acquisition.acquisition_id.startswith("availability_"):
                continue
            if acquisition.material is None:
                raise FatalContractError("French ledger acquisition has no exact source material locator")
            locations[acquisition.acquisition_id] = (acquisition.material.filename,)
    return GoverningSupportSpec(
        family=str(PROVIDER_ID),
        locations=locations,
        verifier_location=("verification/fr_hubeau/verify_governing_evidence.py", "main"),
    )


CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin] = CatalogueBuildPlugin(
    provider_id=str(PROVIDER_ID),
    origins=FRANCE_ORIGIN_DECLARATIONS,
    station_metadata_fields=STATION_METADATA_FIELDS,
    station_metadata_fields_resolver=_resolve_station_metadata_fields,
    station_metadata_notice=STATION_METADATA_NOTICE,
    declaration_locations=CATALOGUE_BUILD_DECLARATIONS,
    private_declarations={
        f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json",
        GOVERNING_EVIDENCE_PATH: "declarations/fr_hubeau/governing_evidence.json.xz",
        NATIVE_CAPTURE_PATH: "declarations/fr_hubeau/native_capture.json",
    },
    native_acquisition_ids=NATIVE_TABLE_ACQUISITION_IDS,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    supporting_inputs_resolver=_supporting_inputs_resolver,
    metadata_implementation=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py",
        "project_station_metadata",
    ),
    source_config_loader=source_config,
    source_mappings_loader=lambda: SERIES_MAPPINGS,
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            GOVERNING_EVIDENCE_PATH,
            "maintenance/catalogue/fr_hubeau/inventory/hydrometry-stations-2026-09-21.json.xz",
            NATIVE_CAPTURE_PATH,
            "maintenance/catalogue/fr_hubeau/inventory/temperature-stations-2026-09-21.json.xz",
            f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json",
            "maintenance/catalogue/station_metadata/sources/fr_hubeau",
            NATIVE_TABLE_REPOSITORY_PATH,
            "tests/test_data/fr_hubeau_hydrometrie.html",
            "tests/test_data/fr_hubeau_temperature_openapi.json",
            "tests/test_data/fr_hubeau_terms_licence.html",
        ),
        native_descriptor_scope=NATIVE_TABLE_REPOSITORY_PATH,
        uses_input_receipt=True,
        full_verification=("fr_hubeau",),
    ),
    prepare_inputs=_prepare_inputs,
    build=_build,
    verify_inputs_for_publish=_verify_inputs_for_publish,
    verify_build_inputs=_verify_build_inputs,
    governing_support_resolver=_governing_support,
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
