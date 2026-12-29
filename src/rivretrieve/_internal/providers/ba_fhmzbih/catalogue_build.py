"""Bosnia and Herzegovina AVP Sava offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Final, cast

from pydantic import TypeAdapter

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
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
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.recordings import read_recording

from .config import SERIES_MAPPINGS
from .config import config as source_config
from .generate_catalogue import METADATA_URL, build_catalogue, source_series_claims
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    NATIVE_TABLE_ACQUISITION_IDS,
    NATIVE_TABLE_BYTE_SIZE,
    NATIVE_TABLE_REPOSITORY_PATH,
    NATIVE_TABLE_SHA256,
    SERIES_RECORDING_SHA256,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    WorkbookAccessLedger,
    build_acquisition_provenance,
)
from .plugin import PROVIDER_ID

WORKBOOK_ACCESS_LEDGER_PATH = "maintenance/catalogue/ba_fhmzbih/inventory/baseline_workbook_access.json"
SERIES_RECORDING_PATH = "tests/test_data/ba_fhmzbih_metadata_index.recording.json"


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
    ledger_path = evidence_root / WORKBOOK_ACCESS_LEDGER_PATH
    workbook_access = TypeAdapter(WorkbookAccessLedger).validate_json(ledger_path.read_bytes())
    return PreparedCatalogueInputs(
        native_table=native_table,
        native_path=chosen_native,
        provenance=build_acquisition_provenance(workbook_access),
        extra={
            "workbook_access": workbook_access,
            "series_recording_path": evidence_root / SERIES_RECORDING_PATH,
        },
    )


def _verify_inputs_for_publish(prepared: PreparedCatalogueInputs, evidence_root: Path) -> None:
    verify_provenance_recordings(prepared.provenance, evidence_root)
    series_recording_path = cast("Path", prepared.extra["series_recording_path"])
    if hashlib.sha256(series_recording_path.read_bytes()).hexdigest() != SERIES_RECORDING_SHA256:
        raise FatalContractError("Bosnia source-series recording differs from the governing acquisition")
    series_recording = read_recording(series_recording_path)
    if series_recording.request.url != METADATA_URL:
        raise FatalContractError("Bosnia series recording must identify the layer-20 source")


def _build(
    prepared: PreparedCatalogueInputs,
    origins: Mapping[str, OriginDeclarations],
) -> BuiltCatalogue:
    workbook_access = cast("WorkbookAccessLedger", prepared.extra["workbook_access"])
    generated = build_catalogue(prepared.native_table, origins["stations"], workbook_access)
    series_recording_path = cast("Path", prepared.extra["series_recording_path"])
    series_recording = read_recording(series_recording_path)
    claims = source_series_claims(
        json.loads(series_recording.content),
        generated.stations,
        evidence=f"catalogue:{PROVIDER_ID}:source.series.layer20_discharge_identity",
    )
    return BuiltCatalogue(
        provider_info=generated.provider_info,
        products=generated.products,
        stations=generated.stations,
        station_products=generated.station_products,
        acquisition_provenance=generated.acquisition_provenance,
        catalogue_claims=claims,
    )


def _governing_support(provenance: AcquisitionProvenance, evidence_root: Path) -> GoverningSupportSpec:
    del provenance
    ledger = json.loads((evidence_root / WORKBOOK_ACCESS_LEDGER_PATH).read_text(encoding="utf-8"))
    locations = {
        f"workbook:{pair['station_no']}:{pair['product_id']}": (pair["response_file"],) for pair in ledger["pairs"]
    }
    return GoverningSupportSpec(
        family=str(PROVIDER_ID),
        locations=locations,
        verifier_location=("verification/ba_fhmzbih/verify_evidence.py", "main"),
    )


CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin] = CatalogueBuildPlugin(
    provider_id=str(PROVIDER_ID),
    origins={"stations": STATION_CATALOGUE_ORIGINS},
    station_metadata_fields=STATION_METADATA_FIELDS,
    station_metadata_notice=STATION_METADATA_NOTICE,
    declaration_locations=CATALOGUE_BUILD_DECLARATIONS,
    private_declarations={
        f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json",
        WORKBOOK_ACCESS_LEDGER_PATH: "declarations/ba_fhmzbih/baseline_workbook_access.json",
    },
    native_acquisition_ids=NATIVE_TABLE_ACQUISITION_IDS,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    source_config_loader=source_config,
    source_mappings_loader=lambda: SERIES_MAPPINGS,
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            WORKBOOK_ACCESS_LEDGER_PATH,
            NATIVE_TABLE_REPOSITORY_PATH,
            "tests/test_data/ba_fhmzbih_4024_H_1Y.recording.json",
            "tests/test_data/ba_fhmzbih_4024_Q_1Y.recording.json",
            "tests/test_data/ba_fhmzbih_4110_Tvode_1Y.recording.json",
            SERIES_RECORDING_PATH,
            "tests/test_data/ba_fhmzbih_terms_absence.html",
        ),
        native_descriptor_scope=NATIVE_TABLE_REPOSITORY_PATH,
        uses_input_receipt=False,
        full_verification=("ba_fhmzbih",),
        adapter_scopes=(
            NATIVE_TABLE_REPOSITORY_PATH,
            WORKBOOK_ACCESS_LEDGER_PATH,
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
