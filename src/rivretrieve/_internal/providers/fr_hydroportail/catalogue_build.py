"""France HydroPortail offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

import hashlib
import json
import lzma
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Final, cast
from urllib.parse import urlencode  # noqa: TID251 -- catalogue build URL composition, no transport

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    EvidenceReference,
    NativeTableIdentity,
    RecordingReference,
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
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError

from .config import SERIES_MAPPINGS, VARIANTS, series_mapping
from .config import config as source_config
from .generate_catalogue import (
    PRODUCTS,
    HistoricalAvailability,
    build_catalogue,
    decode_availability,
    project_availability,
    read_inventory,
)
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    NATIVE_TABLE_ACQUISITION_IDS,
    NATIVE_TABLE_REPOSITORY_PATH,
    NATIVE_TABLE_REVISION,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    build_acquisition_provenance,
)
from .plugin import PROVIDER_ID
from .station_metadata import project_station_metadata

EVIDENCE_DIR = "maintenance/catalogue/fr_hydroportail/evidence"
GOVERNING_EVIDENCE_PATH = "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz"
_EVIDENCE_DOCUMENTS = (
    ("about", "HydroPortail publication and PHyC platform"),
    ("legal", "HydroPortail public access and operator; reuse licence not established"),
    ("chunk-8529.fdb00780.js", "Module 71324 emits station x/y directly as GeoJSON longitude/latitude"),
)


def _prepare_inputs(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt | None,
    selection_path: str | None,
    *,
    native_path: Path | None = None,
) -> PreparedCatalogueInputs:
    del input_receipt, selection_path
    chosen_native = native_path if native_path is not None else evidence_root / NATIVE_TABLE_REPOSITORY_PATH
    native_bytes = chosen_native.read_bytes()
    native_identity = NativeTableIdentity(
        repository_path=NATIVE_TABLE_REPOSITORY_PATH,
        revision=NATIVE_TABLE_REVISION,
        sha256=hashlib.sha256(native_bytes).hexdigest(),
        byte_size=len(native_bytes),
    )
    native_table = read_native_table(
        chosen_native,
        expected_sha256=native_identity.sha256,
        expected_byte_size=native_identity.byte_size,
    )
    evidence = evidence_root / EVIDENCE_DIR
    receipt = json.loads((evidence / "national-tests.receipt.json").read_bytes())
    documents = []
    for name, description in _EVIDENCE_DOCUMENTS:
        record = json.loads((evidence / f"{name}.receipt.json").read_bytes())
        documents.append(
            EvidenceReference(
                evidence_id=name,
                description=description,
                recording=RecordingReference(
                    recording_id=name,
                    repository_path=f"{EVIDENCE_DIR}/{name}.body",
                    source_url=record["url"],
                    retrieved_at=datetime.fromisoformat(record["retrieved_at"]),
                    media_type=record["content_type"],
                    sha256=record["sha256"],
                ),
            )
        )
    documents_tuple = tuple(documents)
    historical = decode_availability(lzma.decompress((evidence_root / GOVERNING_EVIDENCE_PATH).read_bytes()))
    pairs = project_availability(tuple(native_table.data["bookmarkCode"].to_list()), historical)
    provenance = build_acquisition_provenance(
        native_table,
        pairs,
        receipt,
        documents_tuple,
        native_identity,
        receipt["url"] + "?" + urlencode(receipt["params"]),
    )
    return PreparedCatalogueInputs(
        native_table=native_table,
        native_path=chosen_native,
        provenance=provenance,
        extra={
            "historical": historical,
            "receipt": receipt,
            "documents": documents_tuple,
            "native_identity": native_identity,
            "native_bytes": native_bytes,
        },
    )


def _verify_inputs_for_publish(prepared: PreparedCatalogueInputs, evidence_root: Path) -> None:
    evidence = evidence_root / EVIDENCE_DIR
    captured, _ = read_inventory(evidence / "national-tests.body", evidence / "national-tests.receipt.json")
    if not prepared.native_table.data.equals(captured.data):
        raise ValueError("retained native table differs from captured publisher inventory")
    verify_provenance_recordings(prepared.provenance, evidence_root)


def _build(
    prepared: PreparedCatalogueInputs,
    origins: Mapping[str, OriginDeclarations],
) -> BuiltCatalogue:
    historical = cast("HistoricalAvailability", prepared.extra["historical"])
    receipt = cast("dict", prepared.extra["receipt"])
    documents = cast("tuple[EvidenceReference, ...]", prepared.extra["documents"])
    native_identity = cast("NativeTableIdentity", prepared.extra["native_identity"])
    native_bytes = cast("bytes", prepared.extra["native_bytes"])
    generated = build_catalogue(
        prepared.native_table,
        origins["stations"],
        historical,
        receipt,
        documents,
        native_identity,
        native_bytes=native_bytes,
    )
    station_metadata, field_catalog = project_station_metadata(prepared.native_table, generated.stations)
    source_descriptions = SourceDescriptions(
        provider_id=str(PROVIDER_ID),
        descriptions=tuple(
            SourceDescription(
                product_id=product,
                native_coordinate="Q" if product == "discharge_instantaneous" else "H",
                identity=series_mapping(product, variant).identity(),
                variant=variant,
                facts=(series_mapping(product, variant).physical_facts(),),
            )
            for product in PRODUCTS
            for variant in VARIANTS
        ),
    )
    return BuiltCatalogue(
        provider_info=generated.provider_info,
        products=generated.products,
        stations=generated.stations,
        station_products=generated.station_products,
        acquisition_provenance=generated.acquisition_provenance,
        source_descriptions=source_descriptions,
        station_metadata=station_metadata,
        metadata_field_catalog=field_catalog,
        provider_json_bytes=(json.dumps(generated.provider_info, ensure_ascii=False) + "\n").encode("utf-8"),
    )


def _governing_support(provenance: AcquisitionProvenance, evidence_root: Path) -> GoverningSupportSpec:
    del evidence_root
    locations: dict[str, tuple[str, ...]] = {}
    for source in provenance.source_records:
        for acquisition in source.acquisitions:
            if not acquisition.acquisition_id.startswith("history_"):
                continue
            if acquisition.material is None:
                raise FatalContractError("French ledger acquisition has no exact source material locator")
            locations[acquisition.acquisition_id] = (acquisition.material.filename,)
    return GoverningSupportSpec(
        family="fr_hubeau",
        locations=locations,
        verifier_location=("verification/fr_hubeau/verify_governing_evidence.py", "main"),
    )


CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin] = CatalogueBuildPlugin(
    provider_id=str(PROVIDER_ID),
    origins={"stations": STATION_CATALOGUE_ORIGINS},
    station_metadata_fields=STATION_METADATA_FIELDS,
    station_metadata_notice=STATION_METADATA_NOTICE,
    declaration_locations=CATALOGUE_BUILD_DECLARATIONS,
    private_declarations={
        f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json": f"declarations/{PROVIDER_ID}/station_metadata.json",
        GOVERNING_EVIDENCE_PATH: "declarations/fr_hubeau/governing_evidence.json.xz",
    },
    native_acquisition_ids=NATIVE_TABLE_ACQUISITION_IDS,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    metadata_implementation=(
        f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/station_metadata.py",
        "project_station_metadata",
    ),
    source_config_loader=source_config,
    source_mappings_loader=lambda: SERIES_MAPPINGS,
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            GOVERNING_EVIDENCE_PATH,
            NATIVE_TABLE_REPOSITORY_PATH,
            EVIDENCE_DIR,
        ),
        native_descriptor_scope=NATIVE_TABLE_REPOSITORY_PATH,
        uses_input_receipt=False,
        full_verification=("fr_hubeau",),
        adapter_scopes=(
            NATIVE_TABLE_REPOSITORY_PATH,
            EVIDENCE_DIR,
            GOVERNING_EVIDENCE_PATH,
        ),
        recording_scopes=(EVIDENCE_DIR,),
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
