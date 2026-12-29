"""Norway NVE HydAPI offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Final

from rivretrieve._internal.acquisition_provenance import (
    RetainedInputReceipt,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations
from rivretrieve._internal.catalogues.native import read_native_table
from rivretrieve._internal.catalogues.plugin import (
    BuiltCatalogue,
    CatalogueBuildPlugin,
    EvidenceScopes,
    PreparedCatalogueInputs,
)
from rivretrieve._internal.catalogues.source_descriptions import content_identified_descriptions

from .catalogue_series import describe_catalogue
from .config import config as source_config
from .generate_catalogue import build_catalogue
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    NATIVE_TABLE_ACQUISITION_IDS,
    NATIVE_TABLE_BYTE_SIZE,
    NATIVE_TABLE_REPOSITORY_PATH,
    NATIVE_TABLE_SHA256,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    build_acquisition_provenance,
)
from .plugin import PROVIDER_ID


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
    return PreparedCatalogueInputs(
        native_table=native_table,
        native_path=chosen_native,
        provenance=build_acquisition_provenance(),
    )


def _verify_inputs_for_publish(prepared: PreparedCatalogueInputs, evidence_root: Path) -> None:
    verify_provenance_statement_recordings(prepared.provenance, evidence_root)


def _build(
    prepared: PreparedCatalogueInputs,
    origins: Mapping[str, OriginDeclarations],
) -> BuiltCatalogue:
    generated = build_catalogue(prepared.native_table, origins["stations"])
    artifact = generated.public_artifact
    source_descriptions = content_identified_descriptions(
        describe_catalogue(artifact, native=prepared.native_table.data)
    )
    return BuiltCatalogue(
        provider_info=dict(artifact.provider_info),
        products=artifact.products,
        stations=artifact.stations,
        station_products=artifact.station_products,
        acquisition_provenance=generated.acquisition_provenance,
        source_descriptions=source_descriptions,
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
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json",
            NATIVE_TABLE_REPOSITORY_PATH,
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
