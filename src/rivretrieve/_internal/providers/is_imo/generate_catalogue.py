"""Generate and certify the Iceland IMO WISKI Web X (``is_imo``) offline station catalogue."""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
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
    selected_supporting_inputs_from_captures,
)
from rivretrieve._internal.catalogues.native import (
    NativeTable,
    RetrievedAt,
    read_native_table,
    stamp_native_table,
)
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
from rivretrieve._internal.providers.is_imo.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)

__all__ = [
    "EXCLUDED_NON_RIVER_STATIONS",
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "GeneratedIsImoCatalogue",
    "IsImoCatalogueSources",
    "ProductSpec",
    "build_catalogue",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
    "write_catalogue",
]

PROVIDER_ID = ProviderId("is_imo")
PROVIDER_NAME = "Icelandic Meteorological Office (Veðurstofa Íslands)"

# Iceland bounding box sanity guardrail (degrees WGS84).
_ICELAND_LAT_BOUNDS = (63.0, 67.0)
_ICELAND_LON_BOUNDS = (-25.0, -13.0)

EXCLUDED_NON_RIVER_STATIONS: frozenset[str] = frozenset(
    {
        "V459",  # Kleifarvatn; Syðri-Stapi (Lake Kleifarvatn)
        "V416",  # Jökulsárlón II (Jökulsárlón glacial lagoon)
    }
)

_RIVER_PLACEHOLDERS: frozenset[str] = frozenset({"---"})


@dataclass(frozen=True, slots=True)
class ProductSpec:
    product_id: str
    observed_property: str
    unit: str
    stationparameter_name: str
    ts_shortname: str
    native_id: str
    available_reason: str
    unavailable_reason: str

    @property
    def status_column(self) -> str:
        return f"status_{self.product_id}"

    @property
    def start_column(self) -> str:
        return f"start_{self.product_id}"

    @property
    def end_column(self) -> str:
        return f"end_{self.product_id}"


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="Q_U_FULL_STATION",
        observed_property="discharge",
        unit="m3/s",
        stationparameter_name="Q.U",
        ts_shortname="Cmd_U_FULL_STATION",
        native_id="Q.U/Cmd_U_FULL_STATION",
        available_reason="Non-null published record bounds in retained IMO surface_water_discharge.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_discharge.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="Q_U_FULL_SITE",
        observed_property="discharge",
        unit="m3/s",
        stationparameter_name="Q.U",
        ts_shortname="Cmd_U_FULL_SITE",
        native_id="Q.U/Cmd_U_FULL_SITE",
        available_reason="Non-null published site-level discharge bounds in retained IMO surface_water_discharge.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_discharge.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_U_FULL_STATION",
        observed_property="stage",
        unit="m",
        stationparameter_name="W.U",
        ts_shortname="Cmd_U_FULL_STATION",
        native_id="W.U/Cmd_U_FULL_STATION",
        available_reason="Non-null compiled stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_BR_S",
        observed_property="stage",
        unit="m",
        stationparameter_name="W",
        ts_shortname="Cmd_L_BR_S",
        native_id="W/Cmd_L_BR_S",
        available_reason="Non-null raw stilling-well sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_LB_S",
        observed_property="stage",
        unit="m",
        stationparameter_name="W",
        ts_shortname="Cmd_L_LB_S",
        native_id="W/Cmd_L_LB_S",
        available_reason="Non-null raw bubbler sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_LB_S1",
        observed_property="stage",
        unit="m",
        stationparameter_name="W",
        ts_shortname="Cmd_L_LB_S1",
        native_id="W/Cmd_L_LB_S1",
        available_reason="Non-null raw bubbler sensor 1 stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_LB_S2",
        observed_property="stage",
        unit="m",
        stationparameter_name="W",
        ts_shortname="Cmd_L_LB_S2",
        native_id="W/Cmd_L_LB_S2",
        available_reason="Non-null raw bubbler sensor 2 stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_RD",
        observed_property="stage",
        unit="m",
        stationparameter_name="W",
        ts_shortname="Cmd_L_RD",
        native_id="W/Cmd_L_RD",
        available_reason="Non-null raw radar sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_SK",
        observed_property="stage",
        unit="m",
        stationparameter_name="W",
        ts_shortname="Cmd_L_SK",
        native_id="W/Cmd_L_SK",
        available_reason="Non-null raw sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="W_L_SK2",
        observed_property="stage",
        unit="m",
        stationparameter_name="W",
        ts_shortname="Cmd_L_SK2",
        native_id="W/Cmd_L_SK2",
        available_reason="Non-null secondary raw sensor stage bounds in retained IMO surface_water_level.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_level.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
    ProductSpec(
        product_id="TWATER_L",
        observed_property="water_temperature",
        unit="degC",
        stationparameter_name="TWater",
        ts_shortname="Cmd_L",
        native_id="TWater/Cmd_L",
        available_reason="Non-null water temperature bounds in retained IMO surface_water_temperature.parquet (external_web_visible == true).",
        unavailable_reason="Listed publicly in IMO surface_water_temperature.parquet with null ts_first_timestamp (empty shape=[0] Zarr store).",
    ),
)

_SPEC_BY_PAIR: dict[tuple[str, str], ProductSpec] = {
    (spec.stationparameter_name, spec.ts_shortname): spec for spec in PRODUCT_SPECS
}

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_no": pl.String,
        "site_no": pl.String,
        "station_name": pl.String,
        "river": pl.String,
        "station_latitude": pl.Float64,
        "station_longitude": pl.Float64,
        "owner": pl.String,
        "station_type": pl.String,
        "active": pl.String,
        **{
            col: dtype
            for spec in PRODUCT_SPECS
            for col, dtype in (
                (spec.status_column, pl.String),
                (spec.start_column, pl.Date),
                (spec.end_column, pl.Date),
            )
        },
    }
)


@dataclass(frozen=True, slots=True)
class IsImoCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


@dataclass(frozen=True, slots=True)
class GeneratedIsImoCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


def _normalize_river(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise FatalContractError(f"is_imo river must be string or null, got {type(value).__name__}")
    stripped = value.strip()
    if not stripped or stripped in _RIVER_PLACEHOLDERS:
        return None
    return stripped


def _to_date(value: object, *, label: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise FatalContractError(f"is_imo {label} must be datetime/date/null, got {type(value).__name__}")


def station_native_table(
    discharge_df: pl.DataFrame,
    level_df: pl.DataFrame,
    temperature_df: pl.DataFrame,
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Reconstruct the derived ``is_imo`` river-station native table from the 3 filter Parquets."""
    required_cols = {
        "station_no",
        "site_no",
        "station_name",
        "station_latitude",
        "station_longitude",
        "river",
        "owner",
        "station_type",
        "active",
        "external_web_visible",
        "stationparameter_name",
        "ts_shortname",
        "ts_first_timestamp",
        "ts_last_timestamp",
    }
    frames = [("discharge", discharge_df), ("level", level_df), ("temperature", temperature_df)]
    stations: dict[str, dict[str, object]] = {}
    seen_series: set[tuple[str, str, str]] = set()

    for label, df in frames:
        missing = sorted(required_cols - set(df.columns))
        if missing:
            raise FatalContractError(f"is_imo {label} filter Parquet missing required columns: {', '.join(missing)}")
        pub = df.filter(pl.col("external_web_visible") == True)  # noqa: E712
        for row in pub.iter_rows(named=True):
            station_no = row["station_no"]
            if not isinstance(station_no, str) or not station_no.strip():
                raise FatalContractError(f"is_imo {label} row has invalid station_no: {station_no!r}")
            if station_no in EXCLUDED_NON_RIVER_STATIONS:
                continue

            param = row["stationparameter_name"]
            short = row["ts_shortname"]
            if not isinstance(param, str) or not isinstance(short, str):
                raise FatalContractError(f"is_imo station {station_no!r} has non-string parameter/shortname")
            spec = _SPEC_BY_PAIR.get((param, short))
            if spec is None:
                raise FatalContractError(
                    f"is_imo station {station_no!r} has unrecognized series pair ({param!r}, {short!r})"
                )

            series_key = (station_no, param, short)
            if series_key in seen_series:
                raise FatalContractError(f"is_imo duplicate series pair {series_key!r}")
            seen_series.add(series_key)

            station_name = row["station_name"]
            if not isinstance(station_name, str) or not station_name.strip():
                raise FatalContractError(f"is_imo station {station_no!r} has blank station_name")
            lat_raw = row["station_latitude"]
            lon_raw = row["station_longitude"]
            if lat_raw is None or lon_raw is None:
                raise FatalContractError(f"is_imo station {station_no!r} is missing coordinates")
            lat = float(lat_raw)
            lon = float(lon_raw)
            if not (
                _ICELAND_LAT_BOUNDS[0] <= lat <= _ICELAND_LAT_BOUNDS[1]
                and _ICELAND_LON_BOUNDS[0] <= lon <= _ICELAND_LON_BOUNDS[1]
            ):
                raise FatalContractError(
                    f"is_imo station {station_no!r} coordinates outside Iceland bounds: ({lat}, {lon})"
                )

            base_attrs: dict[str, object] = {
                "station_no": station_no,
                "site_no": str(row["site_no"]) if row["site_no"] is not None else None,
                "station_name": station_name,
                "river": _normalize_river(row["river"]),
                "station_latitude": lat,
                "station_longitude": lon,
                "owner": str(row["owner"]) if row["owner"] is not None else None,
                "station_type": str(row["station_type"]) if row["station_type"] is not None else None,
                "active": str(row["active"]) if row["active"] is not None else None,
            }

            existing = stations.get(station_no)
            if existing is None:
                record: dict[str, object] = dict(base_attrs)
                for pspec in PRODUCT_SPECS:
                    record[pspec.status_column] = None
                    record[pspec.start_column] = None
                    record[pspec.end_column] = None
                stations[station_no] = record
                existing = record
            else:
                for attr_name, attr_val in base_attrs.items():
                    if existing[attr_name] != attr_val:
                        raise FatalContractError(
                            f"is_imo station {station_no!r} has inconsistent {attr_name!r} across filter Parquets: "
                            f"{existing[attr_name]!r} != {attr_val!r}"
                        )

            start_d = _to_date(row["ts_first_timestamp"], label="ts_first_timestamp")
            end_d = _to_date(row["ts_last_timestamp"], label="ts_last_timestamp")
            if (start_d is None) != (end_d is None):
                raise FatalContractError(
                    f"is_imo station {station_no!r} product {spec.product_id!r} has partial record bounds: "
                    f"start={start_d!r}, end={end_d!r}"
                )
            if start_d is not None and end_d is not None:
                if start_d > end_d:
                    raise FatalContractError(
                        f"is_imo station {station_no!r} product {spec.product_id!r} has start > end: {start_d} > {end_d}"
                    )
                existing[spec.status_column] = "available"
                existing[spec.start_column] = start_d
                existing[spec.end_column] = end_d
            else:
                existing[spec.status_column] = "unavailable"
                existing[spec.start_column] = None
                existing[spec.end_column] = None

    frame = pl.DataFrame(list(stations.values()), schema=NATIVE_SOURCE_SCHEMA).sort("station_no")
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
    rows = [
        {
            "provider_id": str(PROVIDER_ID),
            "station_id": row["station_no"],
            "latitude": float(row["station_latitude"]),
            "longitude": float(row["station_longitude"]),
            "crs": "EPSG:4326",
        }
        for row in native_table.data.iter_rows(named=True)
    ]
    return pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")


def _build_station_products(native_table: NativeTable, checked_on: date) -> StationProductCatalog:
    rows: list[dict[str, object]] = []
    for row in native_table.data.iter_rows(named=True):
        station_id = row["station_no"]
        for spec in PRODUCT_SPECS:
            status = row[spec.status_column]
            if status is None:
                continue
            if status == "available":
                rows.append(
                    {
                        "provider_id": str(PROVIDER_ID),
                        "station_id": station_id,
                        "product_id": spec.product_id,
                        "availability": "available",
                        "availability_reason": spec.available_reason,
                        "published_record_start_date": row[spec.start_column],
                        "published_record_end_date": row[spec.end_column],
                        "last_catalogue_check": checked_on,
                    }
                )
            elif status == "unavailable":
                rows.append(
                    {
                        "provider_id": str(PROVIDER_ID),
                        "station_id": station_id,
                        "product_id": spec.product_id,
                        "availability": "unavailable",
                        "availability_reason": spec.unavailable_reason,
                        "published_record_start_date": None,
                        "published_record_end_date": None,
                        "last_catalogue_check": checked_on,
                    }
                )
            else:
                raise FatalContractError(f"is_imo unexpected status {status!r} for {station_id!r} {spec.product_id!r}")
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
) -> GeneratedIsImoCatalogue:
    """Build validated format-v3 ``is_imo`` catalogue tables from ``native_table``."""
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
    return GeneratedIsImoCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def write_catalogue(
    catalogue: GeneratedIsImoCatalogue,
    destination: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: Sequence[MetadataField] = STATION_METADATA_FIELDS,
) -> None:
    """Publish verified format-v3 ``is_imo`` catalogue artifacts to ``destination``."""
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
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="is_imo"),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    discharge_df: pl.DataFrame | None = None
    level_df: pl.DataFrame | None = None
    temperature_df: pl.DataFrame | None = None
    retrieved_at: RetrievedAt | None = None

    for cap in captures:
        kind = str(cap["kind"])
        rec = RecordingReference.model_validate(cap["recording"])
        if rec.repository_path != cap["body"]:
            raise FatalContractError(f"is_imo selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label="is_imo original",
        )
        recordings.append(rec)
        if kind == "filter_discharge":
            if discharge_df is not None:
                raise FatalContractError("is_imo selection requires exactly one 'filter_discharge' capture")
            discharge_df = pl.read_parquet(io.BytesIO(body_bytes))
            retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind == "filter_level":
            if level_df is not None:
                raise FatalContractError("is_imo selection requires exactly one 'filter_level' capture")
            level_df = pl.read_parquet(io.BytesIO(body_bytes))
        elif kind == "filter_temperature":
            if temperature_df is not None:
                raise FatalContractError("is_imo selection requires exactly one 'filter_temperature' capture")
            temperature_df = pl.read_parquet(io.BytesIO(body_bytes))
        elif kind not in ("config_json", "qualities"):
            raise FatalContractError(f"Unsupported is_imo capture kind {kind!r}")

    if discharge_df is None or level_df is None or temperature_df is None or retrieved_at is None:
        raise FatalContractError(
            "is_imo selection requires 'filter_discharge', 'filter_level', and 'filter_temperature' captures"
        )

    reconstructed = station_native_table(
        discharge_df,
        level_df,
        temperature_df,
        retrieved_at=retrieved_at,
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
) -> IsImoCatalogueSources:
    """Read an explicitly selected offline ``is_imo`` build after exact member verification."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.providers.is_imo.origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"is_imo required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("is_imo retained native table differs from selected original reconstruction")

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
    return IsImoCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``is_imo`` acquisition receipts with the facts of their original bodies."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=False,
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``is_imo`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/is_imo/official/selection.json")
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
        raise FatalContractError("is_imo catalogue publication requires explicit --build-inputs")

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
