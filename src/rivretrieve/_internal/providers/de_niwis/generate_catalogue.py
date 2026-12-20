"""Offline station catalogue and Format v4 metadata builder for Germany BfG/LAWA NIWIS (``de_niwis``)."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    RecordingReference,
    RetainedInputReceipt,
    verified_source_terms,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.inputs import (
    guard_catalogue_output_dir,
    read_original_recording,
    read_selection_document,
    read_verified_input_bytes,
    selected_supporting_inputs_from_captures,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, read_native_table, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.catalogues.source_descriptions import generic_source_descriptions
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.de_niwis.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)

__all__ = [
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "DeNiwisCatalogueSources",
    "GeneratedDeNiwisCatalogue",
    "ProductSpec",
    "build_catalogue",
    "has_valid_observation",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
    "write_catalogue",
]

PROVIDER_ID = ProviderId("de_niwis")
PROVIDER_NAME = "Bundesanstalt für Gewässerkunde (BfG) / LAWA NIWIS"
_SURFACE_WATER_PARAMS = frozenset({"Abfluss", "Wasserstand"})
_MISSING_SENTINEL = -777.0


@dataclass(frozen=True, slots=True)
class ProductSpec:
    product_id: str
    observed_property: str
    unit: str
    native_id: str
    membership_column: str
    available_reason: str
    unknown_reason: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="abfluss",
        observed_property="discharge",
        unit="m3/s",
        native_id="abfluss",
        membership_column="has_abfluss",
        available_reason="Non-sentinel daily discharge witnessed in retained NIWIS two-pass /api/daten/abfluss captures.",
        unknown_reason="No finite non-sentinel discharge witnessed in retained NIWIS two-pass /api/daten/abfluss captures.",
    ),
    ProductSpec(
        product_id="wasserstand",
        observed_property="stage",
        unit="m",
        native_id="wasserstand",
        membership_column="has_wasserstand",
        available_reason="Non-sentinel daily stage witnessed in retained NIWIS two-pass /api/daten/wasserstand captures.",
        unknown_reason="No finite non-sentinel stage witnessed in retained NIWIS two-pass /api/daten/wasserstand captures.",
    ),
)

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "messstelleNr": pl.String,
        "name": pl.String,
        "landcode": pl.String,
        "lizenz": pl.String,
        "gewaesser": pl.String,
        "ezgGroesse": pl.Float64,
        "hoehePnp": pl.Float64,
        "hoehensystem": pl.String,
        "breite": pl.Float64,
        "laenge": pl.Float64,
        "institution": pl.String,
        "betreiber": pl.String,
        "urlInstitution": pl.String,
        "urlBetreiber": pl.String,
        "urlMessstelle": pl.String,
        "gkz": pl.Int64,
        "lageGewaesser": pl.String,
        "bemerkung": pl.String,
        "messstelle_messgroesse": pl.String,
        "stammdaten_messgroesse": pl.String,
        "has_abfluss": pl.Boolean,
        "has_wasserstand": pl.Boolean,
    }
)


@dataclass(frozen=True, slots=True)
class GeneratedDeNiwisCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


@dataclass(frozen=True, slots=True)
class DeNiwisCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def has_valid_observation(payload: object) -> bool:
    """Return True iff ``payload`` contains at least one finite numeric value distinct from ``-777.0``."""
    if not isinstance(payload, list):
        return False
    for row in payload:
        if not isinstance(row, Mapping):
            continue
        value = row.get("messwert")
        if value is None or isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            fval = float(value)
            if math.isfinite(fval) and fval != _MISSING_SENTINEL:
                return True
    return False


def _required_str(row: Mapping[str, object], field: str, *, context: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value.strip():
        raise FatalContractError(f"de_niwis {context} requires nonblank string {field!r}")
    return value


def _optional_str(row: Mapping[str, object], field: str, *, context: str) -> str | None:
    value = row.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise FatalContractError(f"de_niwis {context} field {field!r} must be string or null, got {type(value).__name__}")
    return value


def _optional_float(row: Mapping[str, object], field: str, *, context: str) -> float | None:
    value = row.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise FatalContractError(f"de_niwis {context} field {field!r} must be finite numeric or null, got {value!r}")
    return float(value)


def _optional_int(row: Mapping[str, object], field: str, *, context: str) -> int | None:
    value = row.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise FatalContractError(f"de_niwis {context} field {field!r} must be integer or null, got {value!r}")
    return int(value)


def _join_messgroesse(raw: object, *, context: str) -> str:
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise FatalContractError(f"de_niwis {context} requires string list 'messgroesse'")
    return ",".join(sorted(raw))


def station_native_table(
    messstelle_payload: object,
    stammdaten_by_station: Mapping[str, Mapping[str, object]],
    *,
    abfluss_ids: frozenset[str],
    wasserstand_ids: frozenset[str],
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the deterministic surface-water native table from ``/messstelle``, ``/stammdaten``, and membership sets."""
    if not isinstance(messstelle_payload, list) or not messstelle_payload:
        raise FatalContractError("de_niwis /api/daten/messstelle response must be a non-empty JSON array")

    parsed: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    for item in messstelle_payload:
        if not isinstance(item, Mapping):
            raise FatalContractError("de_niwis /api/daten/messstelle entry must be a JSON object")
        row = cast("Mapping[str, object]", item)
        mg = row.get("messgroesse")
        if not isinstance(mg, list) or not all(isinstance(v, str) for v in mg):
            raise FatalContractError("de_niwis /api/daten/messstelle entry requires string list 'messgroesse'")
        if not any(v in _SURFACE_WATER_PARAMS for v in mg):
            continue

        station_id = _required_str(row, "messstelleNr", context="/messstelle")
        if station_id in seen_ids:
            raise FatalContractError(f"de_niwis duplicate surface-water station_id: {station_id!r}")
        seen_ids.add(station_id)

        stamm = stammdaten_by_station.get(station_id)
        if stamm is None:
            raise FatalContractError(f"de_niwis station {station_id!r} missing stammdaten payload")
        stamm_id = _required_str(stamm, "messstelleNr", context=f"stammdaten[{station_id}]")
        if stamm_id != station_id:
            raise FatalContractError(f"de_niwis stammdaten messstelleNr {stamm_id!r} != {station_id!r}")

        ctx = f"stammdaten[{station_id}]"
        parsed.append(
            {
                "station_id": station_id,
                "messstelleNr": station_id,
                "name": _required_str(stamm, "name", context=ctx),
                "landcode": _required_str(stamm, "landcode", context=ctx),
                "lizenz": _required_str(stamm, "lizenz", context=ctx),
                "gewaesser": _optional_str(stamm, "gewaesser", context=ctx),
                "ezgGroesse": _optional_float(stamm, "ezgGroesse", context=ctx),
                "hoehePnp": _optional_float(stamm, "hoehePnp", context=ctx),
                "hoehensystem": _optional_str(stamm, "hoehensystem", context=ctx),
                "breite": _optional_float(stamm, "breite", context=ctx),
                "laenge": _optional_float(stamm, "laenge", context=ctx),
                "institution": _optional_str(stamm, "institution", context=ctx),
                "betreiber": _optional_str(stamm, "betreiber", context=ctx),
                "urlInstitution": _optional_str(stamm, "urlInstitution", context=ctx),
                "urlBetreiber": _optional_str(stamm, "urlBetreiber", context=ctx),
                "urlMessstelle": _optional_str(stamm, "urlMessstelle", context=ctx),
                "gkz": _optional_int(stamm, "gkz", context=ctx),
                "lageGewaesser": _optional_str(stamm, "lageGewaesser", context=ctx),
                "bemerkung": _optional_str(stamm, "bemerkung", context=ctx),
                "messstelle_messgroesse": _join_messgroesse(mg, context=f"/messstelle[{station_id}]"),
                "stammdaten_messgroesse": _join_messgroesse(stamm.get("messgroesse"), context=ctx),
                "has_abfluss": station_id in abfluss_ids,
                "has_wasserstand": station_id in wasserstand_ids,
            }
        )

    if not parsed:
        raise FatalContractError("de_niwis /api/daten/messstelle yielded zero surface-water stations")
    frame = pl.DataFrame(parsed, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def _build_products() -> ProductCatalog:
    rows = [
        product_row(
            PROVIDER_ID,
            spec.product_id,
            observed_property=spec.observed_property,
            unit=spec.unit,
            native_id=spec.native_id,
        )
        for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def _build_stations(native_table: NativeTable) -> StationCatalog:
    rows: list[dict[str, object]] = []
    for row in native_table.data.iter_rows(named=True):
        rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": row["station_id"],
                "latitude": row["breite"],
                "longitude": row["laenge"],
                "crs": "unknown",
            }
        )
    return pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")


def _build_station_products(native_table: NativeTable, checked_on: date) -> StationProductCatalog:
    rows: list[dict[str, object]] = []
    for row in native_table.data.iter_rows(named=True):
        station_id = row["station_id"]
        for spec in PRODUCT_SPECS:
            available = bool(row[spec.membership_column])
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": station_id,
                    "product_id": spec.product_id,
                    "availability": "available" if available else "unknown",
                    "availability_reason": spec.available_reason if available else spec.unknown_reason,
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": checked_on,
                }
            )
    return (
        pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort(["station_id", "product_id"])
    )


def _build_provider_info(checked_on: date, provenance: AcquisitionProvenance) -> dict[str, object]:
    terms = verified_source_terms(provenance.source_records)
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": terms.get("license"),
        "citation": terms.get("citation"),
    }


def build_catalogue(
    native_table: NativeTable,
    station_origins: OriginDeclarations,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedDeNiwisCatalogue:
    """Build validated Format v4 ``de_niwis`` catalogue tables from ``native_table``."""
    stations = _build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, station_origins, native_table, stations)
    products = _build_products()
    station_products = _build_station_products(native_table, checked_on)
    provider_info = _build_provider_info(checked_on, provenance)
    base_artifact = packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        on_issue="raise",
    )
    source_descriptions = generic_source_descriptions(base_artifact, None)
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    return GeneratedDeNiwisCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def write_catalogue(
    catalogue: GeneratedDeNiwisCatalogue,
    destination: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: Sequence[StationMetadataField] = STATION_METADATA_FIELDS,
) -> None:
    """Publish verified Format v4 ``de_niwis`` catalogue artifacts to ``destination``."""
    publish_catalogue_dir(
        Path(destination),
        provider_info=catalogue.provider_info,
        products=catalogue.products,
        stations=catalogue.stations,
        station_products=catalogue.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=tuple(metadata_fields),
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )


def _read_selection_and_originals(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="de_niwis"),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    messstelle_payload: object | None = None
    messstelle_retrieved_at: RetrievedAt | None = None

    for cap in captures:
        kind = str(cap["kind"])
        rec = RecordingReference.model_validate(cap["recording"])
        if rec.repository_path != cap["body"]:
            raise FatalContractError(f"de_niwis selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label="de_niwis original",
        )
        recordings.append(rec)
        if kind == "messstelle":
            if messstelle_payload is not None:
                raise FatalContractError("de_niwis selection requires exactly one 'messstelle' capture")
            messstelle_payload = json.loads(body_bytes)
            messstelle_retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind not in ("terms_nutzungsbedingungen", "terms_datenquellen_lizenzen", "api_docs", "glossar", "ui_chunk"):
            raise FatalContractError(f"Unsupported de_niwis capture kind {kind!r}")

    if messstelle_payload is None or messstelle_retrieved_at is None:
        raise FatalContractError("de_niwis selection requires a 'messstelle' capture")

    station_captures = cast("dict[str, object]", selection["station_captures"])
    stammdaten_paths = cast("dict[str, str]", station_captures["stammdaten"])
    abfluss_paths = cast("dict[str, list[str]]", station_captures["abfluss"])
    wasserstand_paths = cast("dict[str, list[str]]", station_captures["wasserstand"])

    stammdaten_by_station: dict[str, Mapping[str, object]] = {}
    for station_id, consumer_path in sorted(stammdaten_paths.items()):
        raw = read_verified_input_bytes(
            evidence_root,
            consumer_path,
            input_receipt=input_receipt,
            label=f"de_niwis stammdaten {station_id}",
        )
        parsed = json.loads(raw)
        if not isinstance(parsed, Mapping):
            raise FatalContractError(f"de_niwis stammdaten for {station_id!r} must be a JSON object")
        stammdaten_by_station[station_id] = cast("Mapping[str, object]", parsed)

    abfluss_ids: set[str] = set()
    for station_id, paths in sorted(abfluss_paths.items()):
        for consumer_path in paths:
            raw = read_verified_input_bytes(
                evidence_root,
                consumer_path,
                input_receipt=input_receipt,
                label=f"de_niwis abfluss availability {station_id}",
            )
            if has_valid_observation(json.loads(raw)):
                abfluss_ids.add(station_id)
                break

    wasserstand_ids: set[str] = set()
    for station_id, paths in sorted(wasserstand_paths.items()):
        for consumer_path in paths:
            raw = read_verified_input_bytes(
                evidence_root,
                consumer_path,
                input_receipt=input_receipt,
                label=f"de_niwis wasserstand availability {station_id}",
            )
            if has_valid_observation(json.loads(raw)):
                wasserstand_ids.add(station_id)
                break

    reconstructed = station_native_table(
        messstelle_payload,
        stammdaten_by_station,
        abfluss_ids=frozenset(abfluss_ids),
        wasserstand_ids=frozenset(wasserstand_ids),
        retrieved_at=messstelle_retrieved_at,
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Reconstruct ``native.parquet`` offline from verified selected originals."""
    _, _, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return reconstructed


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> DeNiwisCatalogueSources:
    """Read an explicitly selected offline ``de_niwis`` build after exact member verification."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.providers.de_niwis.origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"de_niwis required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("de_niwis retained native table differs from selected original reconstruction")

    acquisitions = tuple(
        AcquisitionRecord.model_validate(item) for item in cast("list[object]", selection["publication_acquisitions"])
    )
    source_bindings = tuple(
        FactBinding.model_validate(item) for item in cast("list[object]", selection["source_bindings"])
    )
    statements = tuple(SourceStatement.model_validate(item) for item in cast("list[object]", selection["statements"]))

    provenance = build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_path,
            revision=cast("str", selection["native_revision"]),
            sha256=native_member.sha256,
            byte_size=native_member.byte_size,
        ),
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    checked_on = date.fromisoformat(cast("str", selection["checked_on"]))
    return DeNiwisCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``de_niwis`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=False,
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``de_niwis`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/de_niwis/official/selection.json")
    parser.add_argument("--input-receipt", type=Path, required=True)
    parser.add_argument("--native-only", action="store_true")
    parser.add_argument("--build-inputs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    evidence_root = args.evidence_root.resolve(strict=True)
    output = guard_catalogue_output_dir(args.out, evidence_root)

    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    if args.native_only:
        native = read_native_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
        write_native_table(native, output / "native.parquet")
        return 0

    if args.build_inputs is None:
        raise FatalContractError("de_niwis catalogue publication requires explicit --build-inputs")

    sources = read_catalogue_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
    catalogue = build_catalogue(
        sources.native_table,
        STATION_CATALOGUE_ORIGINS,
        checked_on=sources.checked_on,
        provenance=sources.provenance,
    )
    write_catalogue(
        catalogue,
        output,
        build_inputs=CatalogueBuildInputs.model_validate_json(args.build_inputs.read_bytes()),
        native_table=sources.native_table,
        metadata_fields=STATION_METADATA_FIELDS,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
