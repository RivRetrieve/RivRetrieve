"""Poland IMGW offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Final

from rivretrieve._internal.acquisition_provenance import (
    RetainedInputReceipt,
    verify_acquisition_provenance_statements,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations
from rivretrieve._internal.catalogues.native import read_native_table
from rivretrieve._internal.catalogues.plugin import (
    BuiltCatalogue,
    CatalogueBuildPlugin,
    EvidenceScopes,
    PreparedCatalogueInputs,
)
from rivretrieve._internal.issues import FatalContractError

from .config import config as source_config
from .generate_catalogue import build_catalogue, describe_catalogue
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    NATIVE_TABLE_ACQUISITION_IDS,
    NATIVE_TABLE_BYTE_SIZE,
    NATIVE_TABLE_REPOSITORY_PATH,
    NATIVE_TABLE_SHA256,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    WORKBOOK_CONSUMER_PATH,
    build_acquisition_provenance,
)
from .plugin import PROVIDER_ID
from .station_metadata import GaugeZeroElevation, build_station_metadata, read_workbook_elevations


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
    workbook_path = evidence_root / WORKBOOK_CONSUMER_PATH
    extra: dict[str, object] = {}
    if workbook_path.is_file():
        extra["elevations"] = read_workbook_elevations(workbook_path)
    return PreparedCatalogueInputs(
        native_table=native_table,
        native_path=chosen_native,
        provenance=build_acquisition_provenance(),
        extra=extra,
    )


def _verify_inputs_for_publish(prepared: PreparedCatalogueInputs, evidence_root: Path) -> None:
    terms_path = evidence_root / f"tests/test_data/{PROVIDER_ID}_terms_regulations.html"
    try:
        terms_bytes = terms_path.read_bytes()
    except OSError as exc:
        raise FatalContractError(f"{PROVIDER_ID} source-statement recording cannot be read") from exc
    verify_acquisition_provenance_statements(
        prepared.provenance,
        {f"{PROVIDER_ID}_terms_regulations": terms_bytes},
    )
    elevations = prepared.extra.get("elevations")
    if elevations is None:
        raise FatalContractError(
            f"{PROVIDER_ID} catalogue publication requires retained GRDC workbook at {WORKBOOK_CONSUMER_PATH}"
        )


def _build(
    prepared: PreparedCatalogueInputs,
    origins: Mapping[str, OriginDeclarations],
) -> BuiltCatalogue:
    generated = build_catalogue(prepared.native_table, origins["stations"])
    raw_elevations = prepared.extra.get("elevations")
    station_metadata = None
    metadata_field_catalog = None
    if raw_elevations is not None:
        elevations: tuple[GaugeZeroElevation, ...] = raw_elevations
        station_metadata, metadata_field_catalog = build_station_metadata(
            prepared.native_table,
            generated.stations,
            elevations,
        )
    return BuiltCatalogue(
        provider_info=generated.provider_info,
        products=generated.products,
        stations=generated.stations,
        station_products=generated.station_products,
        acquisition_provenance=generated.acquisition_provenance,
        station_metadata=station_metadata,
        metadata_field_catalog=metadata_field_catalog,
    )


CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin] = CatalogueBuildPlugin(
    provider_id=str(PROVIDER_ID),
    origins={"stations": STATION_CATALOGUE_ORIGINS},
    station_metadata_fields=STATION_METADATA_FIELDS,
    declaration_locations=CATALOGUE_BUILD_DECLARATIONS,
    private_declarations={
        f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json",
    },
    native_acquisition_ids=NATIVE_TABLE_ACQUISITION_IDS,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    metadata_implementation=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py",
        "build_station_metadata",
    ),
    source_config_loader=lambda: source_config,
    source_describer=describe_catalogue,
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json",
            NATIVE_TABLE_REPOSITORY_PATH,
            f"tests/test_data/{PROVIDER_ID}_annual",
            f"tests/test_data/{PROVIDER_ID}_terms_regulations.html",
            WORKBOOK_CONSUMER_PATH,
        ),
        native_descriptor_scope=NATIVE_TABLE_REPOSITORY_PATH,
        uses_input_receipt=False,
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
