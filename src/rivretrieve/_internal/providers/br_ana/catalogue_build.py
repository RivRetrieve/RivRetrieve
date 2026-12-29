"""Brazil ANA offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Final, cast

from rivretrieve._internal.acquisition_provenance import (
    RetainedInputReceipt,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations
from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.catalogues.native import read_native_table
from rivretrieve._internal.catalogues.plugin import (
    BuiltCatalogue,
    CatalogueBuildPlugin,
    EvidenceScopes,
    PreparedCatalogueInputs,
)
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.recordings import read_recording

from .capture import (
    AdoptedTelemetryEvidence,
    ConventionalDailyEvidence,
    parse_adopted_telemetry_evidence,
    parse_conventional_daily_evidence,
    read_capture_record,
    verify_native_identity,
)
from .catalogue_series import describe_catalogue
from .config import config as source_config
from .generate_catalogue import build_catalogue, project_stations
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    NATIVE_TABLE_ACQUISITION_IDS,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    build_acquisition_provenance,
    with_observation_products,
)
from .plugin import PROVIDER_ID

NATIVE_TABLE_REPOSITORY_PATH = "src/rivretrieve/_internal/providers/br_ana/catalogue/native.parquet"
DEFAULT_CAPTURE_RECORD_PATH = "tests/test_data/br_ana_inventory/capture.json"
_DAILY_DOCUMENT_NAMES = (
    "hidro-1.4-conventional-dictionary-derived.json",
    "hidro-sqlserver-selected-views-derived.json",
    "hidro-extraction-manifest.json",
    "daily-source-comparison-report.md",
    "daily-correspondence-identities.json",
    "paired-stage-2020-comparison.json",
    "paired-stage-2024-comparison.json",
    "paired-discharge-2020-comparison.json",
    "paired-discharge-2024-comparison.json",
)


def _describe_catalogue(artifact: PackagedCatalogArtifact) -> SourceDescriptions:
    return describe_catalogue(artifact, config=source_config())


def _prepare_inputs(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt | None,
    selection_path: str | None,
    *,
    native_path: Path | None = None,
) -> PreparedCatalogueInputs:
    del input_receipt
    if selection_path is not None:
        candidate = Path(selection_path)
        capture_path = candidate if candidate.is_absolute() else evidence_root / candidate
    else:
        capture_path = evidence_root / DEFAULT_CAPTURE_RECORD_PATH
    capture = read_capture_record(capture_path)
    chosen_native = native_path if native_path is not None else evidence_root / capture.native_table.repository_path
    native = read_native_table(
        chosen_native,
        expected_sha256=capture.native_table.sha256,
        expected_byte_size=capture.native_table.byte_size,
    )
    verify_native_identity(capture, chosen_native.read_bytes(), native)
    recordings_dir = evidence_root / "tests/recordings/br_ana"
    recording_path = recordings_dir / "telemetry_15400000_2024-01-04_DIAS_30.recording.json"
    telemetry = parse_adopted_telemetry_evidence(
        (recordings_dir / "manual-page11-acquisition.json").read_bytes(),
        (recordings_dir / "manual-page11-derived.txt").read_bytes(),
        read_recording(recording_path),
        str(recording_path.relative_to(evidence_root)),
    )
    daily = parse_conventional_daily_evidence(
        {name: (recordings_dir / name).read_bytes() for name in _DAILY_DOCUMENT_NAMES},
        tuple(
            (str(path.relative_to(evidence_root)), read_recording(path))
            for path in (
                recordings_dir / f"{endpoint}_15400000_{start}_{stop}.recording.json"
                for endpoint in ("HidroSerieCotas", "HidroSerieVazao")
                for start, stop in (
                    ("2020-01-01", "2020-01-31"),
                    ("2024-01-01", "2024-01-31"),
                    ("2024-02-01", "2024-02-29"),
                )
            )
        ),
        tuple(
            (str(path.relative_to(evidence_root)), read_recording(path))
            for path in sorted((recordings_dir / "correspondence").glob("*.recording.json"))
        ),
    )
    provenance = with_observation_products(
        build_acquisition_provenance(capture),
        capture,
        project_stations(native).data,
        telemetry,
        daily,
    )
    return PreparedCatalogueInputs(
        native_table=native,
        native_path=chosen_native,
        provenance=provenance,
        extra={"telemetry": telemetry, "daily": daily},
    )


def _verify_inputs_for_publish(prepared: PreparedCatalogueInputs, evidence_root: Path) -> None:
    verify_provenance_statement_recordings(prepared.provenance, evidence_root)


def _build(
    prepared: PreparedCatalogueInputs,
    origins: Mapping[str, OriginDeclarations],
) -> BuiltCatalogue:
    telemetry = cast("AdoptedTelemetryEvidence", prepared.extra["telemetry"])
    daily = cast("ConventionalDailyEvidence", prepared.extra["daily"])
    generated = build_catalogue(
        prepared.native_table,
        origins["stations"],
        prepared.provenance,
        telemetry=telemetry,
        daily=daily,
    )
    return BuiltCatalogue(
        provider_info=generated.provider_info,
        products=generated.products,
        stations=generated.stations,
        station_products=generated.station_products,
        acquisition_provenance=generated.acquisition_provenance,
    )


CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin] = CatalogueBuildPlugin(
    provider_id=str(PROVIDER_ID),
    origins={"stations": STATION_CATALOGUE_ORIGINS},
    station_metadata_fields=STATION_METADATA_FIELDS,
    station_metadata_notice=STATION_METADATA_NOTICE,
    declaration_locations=CATALOGUE_BUILD_DECLARATIONS,
    private_declarations={
        f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json",
    },
    native_acquisition_ids=NATIVE_TABLE_ACQUISITION_IDS,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    source_config_loader=source_config,
    source_describer=_describe_catalogue,
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            NATIVE_TABLE_REPOSITORY_PATH,
            DEFAULT_CAPTURE_RECORD_PATH,
            "tests/recordings/br_ana",
        ),
        native_descriptor_scope=NATIVE_TABLE_REPOSITORY_PATH,
        uses_input_receipt=False,
        adapter_scopes=(
            NATIVE_TABLE_REPOSITORY_PATH,
            DEFAULT_CAPTURE_RECORD_PATH,
            "tests/recordings/br_ana",
        ),
        recording_scopes=(
            "tests/test_data/br_ana_inventory",
            "tests/recordings/br_ana",
        ),
    ),
    prepare_inputs=_prepare_inputs,
    build=_build,
    verify_inputs_for_publish=_verify_inputs_for_publish,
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
