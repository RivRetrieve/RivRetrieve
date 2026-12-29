"""Thailand ThaiWater offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

import csv
from collections.abc import Mapping
from pathlib import Path
from typing import Final, cast

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    RetainedInputReceipt,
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
from rivretrieve._internal.issues import FatalContractError

from . import generate_catalogue
from .config import SERIES_MAPPINGS
from .config import config as source_config
from .generate_catalogue import GraphAvailabilityEvidence, build_catalogue
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    NATIVE_TABLE_ACQUISITION_IDS,
    NATIVE_TABLE_BYTE_SIZE,
    NATIVE_TABLE_REPOSITORY_PATH,
    NATIVE_TABLE_SHA256,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    build_acquisition_provenance,
)
from .plugin import PROVIDER_ID

AVAILABILITY_EVIDENCE_PATH = "maintenance/catalogue/th_thaiwater/inventory/governing_station_product_evidence.csv"


def _prepare_inputs(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt | None,
    selection_path: str | None,
    *,
    native_path: Path | None = None,
) -> PreparedCatalogueInputs:
    del input_receipt, selection_path
    chosen_native = native_path if native_path is not None else evidence_root / NATIVE_TABLE_REPOSITORY_PATH
    native_table = read_native_table(
        chosen_native,
        expected_sha256=NATIVE_TABLE_SHA256,
        expected_byte_size=NATIVE_TABLE_BYTE_SIZE,
    )
    availability_evidence = GraphAvailabilityEvidence((evidence_root / AVAILABILITY_EVIDENCE_PATH).read_bytes())
    return PreparedCatalogueInputs(
        native_table=native_table,
        native_path=chosen_native,
        provenance=build_acquisition_provenance(native_table, availability_evidence),
        extra={"availability_evidence": availability_evidence},
    )


def _verify_inputs_for_publish(prepared: PreparedCatalogueInputs, evidence_root: Path) -> None:
    generate_catalogue.verify_provenance_recordings(prepared.provenance, evidence_root)


def _build(
    prepared: PreparedCatalogueInputs,
    origins: Mapping[str, OriginDeclarations],
) -> BuiltCatalogue:
    availability_evidence = cast("GraphAvailabilityEvidence", prepared.extra["availability_evidence"])
    generated = build_catalogue(prepared.native_table, origins["stations"], availability_evidence)
    return BuiltCatalogue(
        provider_info=generated.provider_info,
        products=generated.products,
        stations=generated.stations,
        station_products=generated.station_products,
        acquisition_provenance=generated.acquisition_provenance,
    )


def _governing_support(provenance: AcquisitionProvenance, evidence_root: Path) -> GoverningSupportSpec:
    del provenance
    locations: dict[str, tuple[str, str]] = {}
    with (evidence_root / AVAILABILITY_EVIDENCE_PATH).open(encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            pair = (row["evidence_body"], row["evidence_receipt"])
            previous = locations.setdefault(row["request_id"], pair)
            if previous != pair:
                raise FatalContractError("Public ThaiWater ledger has conflicting acquisition support locators")
    return GoverningSupportSpec(
        family=str(PROVIDER_ID),
        locations=locations,
        verifier_location=("verification/th_thaiwater/verify_governing_evidence.py", "main"),
    )


CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin] = CatalogueBuildPlugin(
    provider_id=str(PROVIDER_ID),
    origins={"stations": STATION_CATALOGUE_ORIGINS},
    station_metadata_fields=STATION_METADATA_FIELDS,
    declaration_locations=CATALOGUE_BUILD_DECLARATIONS,
    private_declarations={
        f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json",
        AVAILABILITY_EVIDENCE_PATH: "declarations/th_thaiwater/governing_station_product_evidence.csv",
    },
    native_acquisition_ids=NATIVE_TABLE_ACQUISITION_IDS,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    source_config_loader=source_config,
    source_mappings_loader=lambda: SERIES_MAPPINGS,
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            AVAILABILITY_EVIDENCE_PATH,
            NATIVE_TABLE_REPOSITORY_PATH,
            "tests/test_data/th_thaiwater_official_app.chunk-2026-09-02.js",
            "tests/test_data/th_thaiwater_official_water_wl-2026-09-02.html",
            "tests/test_data/th_thaiwater_terms_licence-1.html",
        ),
        native_descriptor_scope=NATIVE_TABLE_REPOSITORY_PATH,
        uses_input_receipt=False,
        full_verification=("th_thaiwater",),
        adapter_scopes=(
            NATIVE_TABLE_REPOSITORY_PATH,
            AVAILABILITY_EVIDENCE_PATH,
        ),
    ),
    prepare_inputs=_prepare_inputs,
    build=_build,
    verify_inputs_for_publish=_verify_inputs_for_publish,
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
