"""Offline station catalogue and metadata builder for Germany (Rhineland-Palatinate) LfU RLP (``de_rlp``)."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

import polars as pl
from pyproj import Transformer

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
    selected_supporting_inputs_from_captures,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, read_native_table, stamp_native_table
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
from rivretrieve._internal.catalogues.station_metadata import MetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.de_rlp.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)

__all__ = [
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "DeRlpCatalogueSources",
    "GeneratedDeRlpCatalogue",
    "ProductSpec",
    "build_catalogue",
    "main",
    "parse_pnp",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
    "write_catalogue",
]

PROVIDER_ID = ProviderId("de_rlp")
PROVIDER_NAME = "Landesamt für Umwelt Rheinland-Pfalz (LfU RLP), Wasserportal RLP"

_RLP_LON_BOUNDS = (5.8, 8.8)
_RLP_LAT_BOUNDS = (48.7, 51.1)

_UTM32_TO_WGS84_TRANSFORMER = Transformer.from_crs("EPSG:25832", "EPSG:4326", always_xy=True)
_PNP_PATTERN = re.compile(r"^(\d+(?:,\d+)?)\(([^)]+)\)$")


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
        product_id="P15_Q",
        observed_property="discharge",
        unit="m3/s",
        native_id="P15/Q",
        membership_column="has_p15_q",
        available_reason="Non-null 15-minute discharge witnessed in retained REST v01 P15/Q full-rolling-span captures.",
        unknown_reason="No non-null 15-minute discharge witnessed in retained REST v01 P15/Q full-rolling-span captures.",
    ),
    ProductSpec(
        product_id="P15_W",
        observed_property="stage",
        unit="m",
        native_id="P15/W",
        membership_column="has_p15_w",
        available_reason="Non-null 15-minute stage witnessed in retained REST v01 P15/W full-rolling-span captures.",
        unknown_reason="No non-null 15-minute stage witnessed in retained REST v01 P15/W full-rolling-span captures.",
    ),
    ProductSpec(
        product_id="PTM_Q",
        observed_property="discharge",
        unit="m3/s",
        native_id="PTM/Q",
        membership_column="has_ptm_q",
        available_reason="Non-null daily discharge witnessed in retained REST v01 PTM/Q full-rolling-span capture.",
        unknown_reason="No non-null daily discharge witnessed in retained REST v01 PTM/Q full-rolling-span capture.",
    ),
    ProductSpec(
        product_id="PTM_W",
        observed_property="stage",
        unit="m",
        native_id="PTM/W",
        membership_column="has_ptm_w",
        available_reason="Non-null daily stage witnessed in retained REST v01 PTM/W full-rolling-span capture.",
        unknown_reason="No non-null daily stage witnessed in retained REST v01 PTM/W full-rolling-span capture.",
    ),
)

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "id": pl.Int64,
        "messstelleNr": pl.String,
        "messstelle": pl.String,
        "gewaesser": pl.String,
        "pnp": pl.String,
        "pnp_value_m": pl.Float64,
        "pnp_datum": pl.String,
        "rechtswert": pl.Float64,
        "hochwert": pl.Float64,
        "has_ptm_q": pl.Boolean,
        "has_ptm_w": pl.Boolean,
        "has_p15_q": pl.Boolean,
        "has_p15_w": pl.Boolean,
    }
)


@dataclass(frozen=True, slots=True)
class GeneratedDeRlpCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


@dataclass(frozen=True, slots=True)
class DeRlpCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def parse_pnp(raw: object) -> tuple[float | None, str | None]:
    """Parse LfU RLP ``pnp`` text (e.g. ``165,451(DHHN2016)`` or ``153,06(-)``).

    Preserves numeric values verbatim (including upstream missing-comma outliers such as
    ``88977(DHHN2016)``) and maps unstated ``(-)`` datum markers to ``None``.
    """
    if raw is None:
        return None, None
    if not isinstance(raw, str):
        raise FatalContractError(f"de_rlp station pnp must be a string or null, got {type(raw).__name__}")
    text = raw.strip()
    if not text:
        return None, None
    match = _PNP_PATTERN.fullmatch(text)
    if match is None:
        raise FatalContractError(f"de_rlp station pnp has unrecognized format: {raw!r}")
    value = float(match.group(1).replace(",", "."))
    if not math.isfinite(value):
        raise FatalContractError(f"de_rlp station pnp value must be finite: {raw!r}")
    datum_raw = match.group(2).strip()
    datum = None if datum_raw in ("", "-") else datum_raw
    return value, datum


def _required_str(row: dict[str, object], field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value.strip():
        raise FatalContractError(f"de_rlp station requires a nonblank string field {field!r}")
    return value.strip()


def _required_float(row: dict[str, object], field: str) -> float:
    value = row.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise FatalContractError(f"de_rlp station requires a finite numeric field {field!r}")
    return float(value)


def station_native_table(
    messstellen_payload: object,
    *,
    ptm_q_ids: frozenset[str],
    ptm_w_ids: frozenset[str],
    p15_q_ids: frozenset[str],
    p15_w_ids: frozenset[str],
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the deterministic native table from ``/P/info/messstellen`` and verified membership sets."""
    if not isinstance(messstellen_payload, list) or not messstellen_payload:
        raise FatalContractError("de_rlp /P/info/messstellen response must be a non-empty JSON array")

    parsed: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    for item in messstellen_payload:
        if not isinstance(item, dict):
            raise FatalContractError("de_rlp /P/info/messstellen entry must be a JSON object")
        row = cast("dict[str, object]", item)
        station_id = _required_str(row, "messstelleNr")
        raw_id = row.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int):
            raise FatalContractError(f"de_rlp station {station_id!r} requires an integer 'id'")
        if str(raw_id) != station_id:
            raise FatalContractError(f"de_rlp station id {raw_id!r} does not match messstelleNr {station_id!r}")
        if station_id in seen_ids:
            raise FatalContractError(f"de_rlp duplicate station_id: {station_id!r}")
        seen_ids.add(station_id)

        messstelle = _required_str(row, "messstelle")
        gewaesser = _required_str(row, "gewaesser")
        raw_pnp = row.get("pnp")
        if raw_pnp is not None and not isinstance(raw_pnp, str):
            raise FatalContractError(f"de_rlp station {station_id!r} pnp must be string or null")
        pnp_value_m, pnp_datum = parse_pnp(raw_pnp)

        rechtswert = _required_float(row, "rechtswert")
        hochwert = _required_float(row, "hochwert")
        lon, lat = _UTM32_TO_WGS84_TRANSFORMER.transform(rechtswert, hochwert)
        if not (_RLP_LON_BOUNDS[0] <= lon <= _RLP_LON_BOUNDS[1] and _RLP_LAT_BOUNDS[0] <= lat <= _RLP_LAT_BOUNDS[1]):
            raise FatalContractError(
                f"de_rlp station {station_id!r} reprojected outside Rhineland-Palatinate bounds: ({lat}, {lon})"
            )

        parsed.append(
            {
                "station_id": station_id,
                "id": raw_id,
                "messstelleNr": station_id,
                "messstelle": messstelle,
                "gewaesser": gewaesser,
                "pnp": raw_pnp,
                "pnp_value_m": pnp_value_m,
                "pnp_datum": pnp_datum,
                "rechtswert": rechtswert,
                "hochwert": hochwert,
                "has_ptm_q": station_id in ptm_q_ids,
                "has_ptm_w": station_id in ptm_w_ids,
                "has_p15_q": station_id in p15_q_ids,
                "has_p15_w": station_id in p15_w_ids,
            }
        )

    frame = pl.DataFrame(parsed, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def _build_products() -> ProductCatalog:
    rows = [
        {
            "provider_id": str(PROVIDER_ID),
            "product_id": spec.product_id,
            "observed_property": spec.observed_property,
            "frequency": "unknown",
            "statistic": "unknown",
            "period_type": "unknown",
            "period_anchor": "unknown",
            "unit": spec.unit,
            "native_id": spec.native_id,
        }
        for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def _build_stations(native_table: NativeTable) -> StationCatalog:
    rows: list[dict[str, object]] = []
    for row in native_table.data.iter_rows(named=True):
        rechtswert = row["rechtswert"]
        hochwert = row["hochwert"]
        if rechtswert is None or hochwert is None:
            lat, lon, crs = None, None, "unknown"
        else:
            lon_val, lat_val = _UTM32_TO_WGS84_TRANSFORMER.transform(float(rechtswert), float(hochwert))
            lat, lon, crs = float(lat_val), float(lon_val), "EPSG:4326"
        rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": row["station_id"],
                "latitude": lat,
                "longitude": lon,
                "crs": crs,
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
) -> GeneratedDeRlpCatalogue:
    """Build validated format-v3 ``de_rlp`` catalogue tables from ``native_table``."""
    stations = _build_stations(native_table)
    enforce_catalogue_origins(
        PROVIDER_ID,
        station_origins,
        native_table,
        stations,
    )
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
    return GeneratedDeRlpCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def write_catalogue(
    catalogue: GeneratedDeRlpCatalogue,
    destination: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: Sequence[MetadataField] = STATION_METADATA_FIELDS,
) -> None:
    """Publish verified format-v3 ``de_rlp`` catalogue artifacts to ``destination``."""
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


def _extract_non_null_stations(payload: object) -> set[str]:
    if not isinstance(payload, list):
        return set()
    stations: set[str] = set()
    for row in payload:
        if isinstance(row, Mapping):
            record = cast("Mapping[str, object]", row)
            if record.get("Station") is not None and record.get("Value") is not None:
                stations.add(str(record["Station"]))
    return stations


def _read_selection_and_originals(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="de_rlp"),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    messstellen_payload: object | None = None
    messstellen_retrieved_at: RetrievedAt | None = None
    ptm_q_ids: set[str] = set()
    ptm_w_ids: set[str] = set()
    p15_q_ids: set[str] = set()
    p15_w_ids: set[str] = set()

    for cap in captures:
        kind = str(cap["kind"])
        rec = RecordingReference.model_validate(cap["recording"])
        if rec.repository_path != cap["body"]:
            raise FatalContractError(f"de_rlp selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label="de_rlp original",
        )
        recordings.append(rec)
        if kind == "messstellen":
            if messstellen_payload is not None:
                raise FatalContractError("de_rlp selection requires exactly one 'messstellen' capture")
            messstellen_payload = json.loads(body_bytes)
            messstellen_retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind == "ptm_q_full":
            ptm_q_ids.update(_extract_non_null_stations(json.loads(body_bytes)))
        elif kind == "ptm_w_full":
            ptm_w_ids.update(_extract_non_null_stations(json.loads(body_bytes)))
        elif kind in ("p15_q_p14d", "p15_q_station"):
            parsed = json.loads(body_bytes)
            p15_q_ids.update(_extract_non_null_stations(parsed))
        elif kind in ("p15_w_p14d", "p15_w_station"):
            parsed = json.loads(body_bytes)
            p15_w_ids.update(_extract_non_null_stations(parsed))
        elif kind not in ("license_page", "rest_docs"):
            raise FatalContractError(f"Unsupported de_rlp capture kind {kind!r}")

    if messstellen_payload is None or messstellen_retrieved_at is None:
        raise FatalContractError("de_rlp selection requires a 'messstellen' capture")

    reconstructed = station_native_table(
        messstellen_payload,
        ptm_q_ids=frozenset(ptm_q_ids),
        ptm_w_ids=frozenset(ptm_w_ids),
        p15_q_ids=frozenset(p15_q_ids),
        p15_w_ids=frozenset(p15_w_ids),
        retrieved_at=messstellen_retrieved_at,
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
) -> DeRlpCatalogueSources:
    """Read an explicitly selected offline ``de_rlp`` build after exact member verification."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.providers.de_rlp.origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"de_rlp required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("de_rlp retained native table differs from selected original reconstruction")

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
    return DeRlpCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``de_rlp`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=False,
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``de_rlp`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/de_rlp/official/selection.json")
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
        raise FatalContractError("de_rlp catalogue publication requires explicit --build-inputs")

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
