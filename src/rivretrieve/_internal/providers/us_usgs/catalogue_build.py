"""US USGS Water Data offline maintainer and catalogue-build plugin descriptor."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Final, cast

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    RetainedInputReceipt,
    verified_provider_terms,
    verify_provenance_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations
from rivretrieve._internal.catalogues.inputs import verify_retained_input_files
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, read_native_table
from rivretrieve._internal.catalogues.plugin import (
    BuiltCatalogue,
    CatalogueBuildPlugin,
    EvidenceScopes,
    PreparedCatalogueInputs,
)
from rivretrieve._internal.catalogues.source_series import decode_source_descriptions_parquet
from rivretrieve._internal.issues import FatalContractError

from .generate_catalogue import (
    build_modern_catalogue,
    read_modern_metadata,
    read_monitoring_locations,
)
from .origins import (
    CATALOGUE_BUILD_DECLARATIONS,
    CATALOGUE_SUPPORTING_INPUTS,
    SELECTED_SOURCE_ROLES,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    selected_native_acquisition_ids,
    selected_role_inputs,
    selected_station_metadata_fields,
    station_metadata_supporting_inputs,
)
from .plugin import PROVIDER_ID
from .retention import HistoricalRetention, load_historical_features, read_retention
from .station_metadata import project_modern_station_metadata

_PROVIDER = str(PROVIDER_ID)
_HANDOFF_DIR = f"maintenance/catalogue/{_PROVIDER}"
_BASELINE_PATH = f"{_HANDOFF_DIR}/baseline-monitoring-locations.json"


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


def _load_verified_baseline(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt | None,
) -> tuple[Mapping[str, str], str, int]:
    if input_receipt is None or _BASELINE_PATH not in {item.consumer_path for item in input_receipt.inputs}:
        raise FatalContractError("USGS baseline identity requires a selected retained input")
    baseline_entry = next(item for item in input_receipt.inputs if item.consumer_path == _BASELINE_PATH)
    verify_retained_input_files(
        input_receipt.model_copy(update={"inputs": (baseline_entry,), "declaration_inputs": (), "support_inputs": ()}),
        evidence_root,
    )
    baseline_bytes = (evidence_root / _BASELINE_PATH).read_bytes()
    return (
        json.loads(baseline_bytes),
        hashlib.sha256(baseline_bytes).hexdigest(),
        len(baseline_bytes),
    )


def _prepare_inputs(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt | None,
    selection_path: str | None,
    *,
    native_path: Path | None = None,
) -> PreparedCatalogueInputs:
    del selection_path
    handoff = evidence_root / _HANDOFF_DIR
    baseline_locations, baseline_sha256, baseline_byte_size = _load_verified_baseline(evidence_root, input_receipt)

    provenance_path = handoff / "selected-acquisitions.json"
    provenance = AcquisitionProvenance.model_validate_json(provenance_path.read_bytes())
    if provenance.provider_id != _PROVIDER or provenance.native_table is None:
        raise FatalContractError("Modern USGS publication requires explicit matching native identity")

    chosen_native = native_path if native_path is not None else handoff / "modern-native.parquet"
    native_table = read_native_table(
        chosen_native,
        expected_sha256=provenance.native_table.sha256,
        expected_byte_size=provenance.native_table.byte_size,
    )

    retention = read_retention(handoff / "retention.json")
    features, _ = read_modern_metadata(handoff / "modern-metadata")
    locations, _ = read_monitoring_locations(handoff / "monitoring-locations/locations.json")
    historical = load_historical_features(retention, evidence_root)

    return PreparedCatalogueInputs(
        native_table=native_table,
        native_path=chosen_native,
        provenance=provenance,
        extra={
            "features": features,
            "locations": locations,
            "historical_features": historical,
            "retention": retention,
            "baseline_locations": baseline_locations,
            "baseline_sha256": baseline_sha256,
            "baseline_byte_size": baseline_byte_size,
        },
    )


def _native_only(
    evidence_root: Path,
    input_receipt: RetainedInputReceipt,
    selection_path: str | None,
) -> NativeTable:
    del selection_path
    handoff = evidence_root / _HANDOFF_DIR
    retention = read_retention(handoff / "retention.json")
    baseline_locations, _, _ = _load_verified_baseline(evidence_root, input_receipt)
    features, feature_receipts = read_modern_metadata(handoff / "modern-metadata")
    locations, location_receipts = read_monitoring_locations(handoff / "monitoring-locations/locations.json")
    historical = load_historical_features(retention, evidence_root)
    all_receipts = [*feature_receipts, *location_receipts]
    if not all_receipts:
        raise FatalContractError("Modern USGS native preparation requires at least one acquisition receipt")
    retrieved_at = RetrievedAt(max(datetime.fromisoformat(item["retrieved_at"]) for item in all_receipts))
    generated = build_modern_catalogue(
        features,
        locations,
        baseline_locations=baseline_locations,
        retrieved_at=retrieved_at,
        historical_features=historical,
        retained_series_ids=retention.historical_series_ids,
        retained_locations=retention.retained_station_ids,
        origins=STATION_CATALOGUE_ORIGINS,
    )
    return NativeTable(generated.source_native)


def _verify_inputs_for_publish(prepared: PreparedCatalogueInputs, evidence_root: Path) -> None:
    verify_provenance_recordings(prepared.provenance, evidence_root)


def _verify_build_inputs(prepared: PreparedCatalogueInputs, build_inputs: CatalogueBuildInputs) -> None:
    baseline_sha256 = cast("str", prepared.extra["baseline_sha256"])
    baseline_byte_size = cast("int", prepared.extra["baseline_byte_size"])
    baseline_inputs = [
        item
        for item in build_inputs.inputs
        if "source.station.baseline_identity" in item.facts
        and item.reference.sha256 == baseline_sha256
        and item.reference.byte_size == baseline_byte_size
    ]
    if len(baseline_inputs) != 1:
        raise FatalContractError("Publication requires the adopted baseline identity input")


def _build(
    prepared: PreparedCatalogueInputs,
    origins: Mapping[str, OriginDeclarations],
) -> BuiltCatalogue:
    features = cast("Sequence[dict[str, object]]", prepared.extra["features"])
    locations = cast("Sequence[dict[str, object]]", prepared.extra["locations"])
    historical = cast("Sequence[dict[str, object]]", prepared.extra["historical_features"])
    retention = cast("HistoricalRetention", prepared.extra["retention"])
    baseline_locations = cast("Mapping[str, str]", prepared.extra["baseline_locations"])
    max_retrieved = prepared.native_table.data["retrieved_at"].max()
    if not isinstance(max_retrieved, datetime):
        raise FatalContractError("USGS modern native table requires datetime retrieved_at values")
    retrieved_at = RetrievedAt(max_retrieved)

    generated = build_modern_catalogue(
        features,
        locations,
        baseline_locations=baseline_locations,
        retrieved_at=retrieved_at,
        historical_features=historical,
        retained_series_ids=retention.historical_series_ids,
        retained_locations=retention.retained_station_ids,
        origins=origins["stations"],
        acquisition_provenance=prepared.provenance,
    )
    if not prepared.native_table.data.equals(generated.source_native):
        raise FatalContractError("Rebuilt modern stations differ from the adopted native projection")
    if generated.source_descriptions is None:
        raise FatalContractError("Modern USGS publication requires complete modern metadata")
    if generated.retained_series_ids:
        selected_role_inputs(prepared.provenance, "retained_historical_metadata")

    prov_terms = verified_provider_terms(
        prepared.provenance.source_records,
        prepared.provenance.fact_bindings,
        prepared.provenance.withheld_facts,
    )
    provider_info_doc = {
        **generated.provider_info,
        "license": prov_terms.get("license"),
        "citation": prov_terms.get("citation"),
    }
    metadata_fields = selected_station_metadata_fields(prepared.provenance)
    station_metadata, metadata_field_catalog = project_modern_station_metadata(
        prepared.native_table, generated.stations, metadata_fields
    )
    location_map = dict(generated.source_native.select("station_id", "monitoring_location_id").iter_rows())
    return BuiltCatalogue(
        provider_info=provider_info_doc,
        products=generated.products,
        stations=generated.stations,
        station_products=generated.station_products,
        acquisition_provenance=prepared.provenance,
        source_descriptions=generated.source_descriptions,
        station_metadata=station_metadata,
        metadata_field_catalog=metadata_field_catalog,
        catalogue_claims=None,
        extra_files={
            "monitoring_locations.json": (
                json.dumps(location_map, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode()
        },
    )


def _verify_metadata(built: BuiltCatalogue, metadata: Mapping[str, bytes]) -> None:
    if built.source_descriptions is None:
        raise FatalContractError("Modern USGS publication requires complete modern metadata")
    if (
        decode_source_descriptions_parquet(
            metadata["physical_facts.parquet"],
            metadata["source_series.parquet"],
            provider_id=built.source_descriptions.provider_id,
        )
        != built.source_descriptions
    ):
        raise FatalContractError("Source-description encoding changed source definitions")


CATALOGUE_PLUGIN: Final[CatalogueBuildPlugin] = CatalogueBuildPlugin(
    provider_id=_PROVIDER,
    origins={"stations": STATION_CATALOGUE_ORIGINS},
    station_metadata_fields=STATION_METADATA_FIELDS,
    station_metadata_fields_resolver=selected_station_metadata_fields,
    station_metadata_notice=STATION_METADATA_NOTICE,
    extra_packaged_files=("monitoring_locations.json",),
    declaration_locations=CATALOGUE_BUILD_DECLARATIONS,
    private_declarations={
        f"{_HANDOFF_DIR}/station_metadata.json": f"declarations/{_PROVIDER}/station_metadata.json",
        f"{_HANDOFF_DIR}/selected-acquisitions.json": f"declarations/{_PROVIDER}/selected-acquisitions.json",
        f"{_HANDOFF_DIR}/retention.json": f"declarations/{_PROVIDER}/retention.json",
    },
    native_acquisition_ids_resolver=selected_native_acquisition_ids,
    supporting_inputs=CATALOGUE_SUPPORTING_INPUTS,
    supporting_inputs_resolver=_supporting_inputs_resolver,
    metadata_implementation=(
        f"src/rivretrieve/_internal/providers/{_PROVIDER}/station_metadata.py",
        "project_modern_station_metadata",
    ),
    transformation_implementations={
        f"selected_{role}": (
            f"src/rivretrieve/_internal/providers/{_PROVIDER}/origins.py",
            "build_modern_acquisition_provenance",
        )
        for role in SELECTED_SOURCE_ROLES
    },
    evidence_scopes=EvidenceScopes(
        certification_scopes=(
            _HANDOFF_DIR,
            f"{_HANDOFF_DIR}/station_metadata.json",
            f"maintenance/catalogue/station_metadata/sources/{_PROVIDER}",
            "tests/test_data/usgs_nwis_terms_licence-1.html",
            "tests/test_data/usgs_nwis_terms_citation-1.html",
        ),
        native_descriptor_scope=_HANDOFF_DIR,
        uses_input_receipt=True,
        adapter_scopes=(_HANDOFF_DIR,),
    ),
    prepare_inputs=_prepare_inputs,
    build=_build,
    native_only=_native_only,
    verify_inputs_for_publish=_verify_inputs_for_publish,
    verify_build_inputs=_verify_build_inputs,
    verify_metadata=_verify_metadata,
    build_code_reference=(
        f"src/rivretrieve/_internal/providers/{_PROVIDER}/generate_catalogue.py",
        "write_catalogue",
    ),
    builder_declaration=(
        f"src/rivretrieve/_internal/providers/{_PROVIDER}/generate_catalogue.py",
        "build_modern_catalogue",
    ),
    origins_declaration=(
        f"src/rivretrieve/_internal/providers/{_PROVIDER}/origins.py",
        "build_modern_acquisition_provenance",
    ),
    metadata_fields_declaration=(
        f"src/rivretrieve/_internal/providers/{_PROVIDER}/origins.py",
        "STATION_METADATA_FIELDS",
    ),
)
