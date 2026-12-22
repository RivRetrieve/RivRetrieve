"""Generate and certify the Spain (Catalonia) ACA (``es_aca``) offline Format v4 station catalogue."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    CatalogueBuildInputs,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputReceipt,
    SourceStatement,
    verified_source_terms,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import NativeColumn, OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
from rivretrieve._internal.catalogues.inputs import (
    guard_catalogue_output_dir,
    read_original_recording,
    read_selection_document,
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
from rivretrieve._internal.providers.es_aca.origins import (
    ETRS89_UTM31N_TO_WGS84,
    PROVIDER_ID,
    PROVIDER_NAME,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    build_acquisition_provenance,
)

_RESERVOIR_CODE_RE = re.compile(r"^E\d+$")
_DRAINAGE_AREA_CONSTANT = "Superfície de conca drenada"
_CATALONIA_LAT_BOUNDS = (40.5, 42.9)
_CATALONIA_LON_BOUNDS = (0.1, 3.4)


@dataclass(frozen=True, slots=True)
class ProductSpec:
    product_id: str
    native_id: str
    tipus_variable: str
    observed_property: str
    unit: str
    avail_col: str
    start_col: str
    end_col: str
    reason_prefix: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="daily_discharge",
        native_id="hprm-xuw7:Cabal riu",
        tipus_variable="Cabal riu",
        observed_property="discharge",
        unit="m3/s",
        avail_col="daily_discharge_available",
        start_col="daily_discharge_start",
        end_col="daily_discharge_end",
        reason_prefix="Empirical hprm-xuw7 daily census (Cabal riu)",
    ),
    ProductSpec(
        product_id="daily_stage",
        native_id="hprm-xuw7:Nivell riu",
        tipus_variable="Nivell riu",
        observed_property="stage",
        unit="m",
        avail_col="daily_stage_available",
        start_col="daily_stage_start",
        end_col="daily_stage_end",
        reason_prefix="Empirical hprm-xuw7 daily census (Nivell riu)",
    ),
    ProductSpec(
        product_id="5min_discharge",
        native_id="mmzz-keb8+9evs-b5nk:Cabal riu",
        tipus_variable="Cabal riu",
        observed_property="discharge",
        unit="m3/s",
        avail_col="5min_discharge_available",
        start_col="5min_discharge_start",
        end_col="5min_discharge_end",
        reason_prefix="Empirical mmzz-keb8/9evs-b5nk 5-min census (Cabal riu)",
    ),
    ProductSpec(
        product_id="5min_stage",
        native_id="mmzz-keb8+9evs-b5nk:Nivell riu",
        tipus_variable="Nivell riu",
        observed_property="stage",
        unit="m",
        avail_col="5min_stage_available",
        start_col="5min_stage_start",
        end_col="5min_stage_end",
        reason_prefix="Empirical mmzz-keb8/9evs-b5nk 5-min census (Nivell riu)",
    ),
)

NATIVE_SCHEMA = pl.Schema(
    {
        "COD_ESTACION_USR": pl.String,
        "DESC_ESTACION": pl.String,
        "DESC_CUENCA": pl.String,
        "DESC_SUBCUENCA": pl.String,
        "DESC_TERMINO_MUNICIPAL": pl.String,
        "DESC_TIPO_ESTACION": pl.String,
        "VALOR_UTM_X": pl.Float64,
        "VALOR_UTM_Y": pl.Float64,
        _DRAINAGE_AREA_CONSTANT: pl.Float64,
        "daily_discharge_available": pl.Boolean,
        "daily_discharge_start": pl.Date,
        "daily_discharge_end": pl.Date,
        "daily_stage_available": pl.Boolean,
        "daily_stage_start": pl.Date,
        "daily_stage_end": pl.Date,
        "5min_discharge_available": pl.Boolean,
        "5min_discharge_start": pl.Date,
        "5min_discharge_end": pl.Date,
        "5min_stage_available": pl.Boolean,
        "5min_stage_start": pl.Date,
        "5min_stage_end": pl.Date,
    }
)


@dataclass(frozen=True, slots=True)
class EsAcaCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


@dataclass(frozen=True, slots=True)
class GeneratedEsAcaCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


def _require_nonblank_str(value: object, *, field: str, code: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FatalContractError(f"es_aca station {code!r} missing non-blank {field}")
    return value.strip()


def _require_finite_float(value: object, *, field: str, code: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise FatalContractError(f"es_aca station {code!r} has invalid numeric {field}: {value!r}")
    return float(value)


def _parse_socrata_date(value: object, *, field: str, code: str) -> date:
    if not isinstance(value, str) or len(value) < 10:
        raise FatalContractError(f"es_aca station {code!r} has invalid Socrata date {field}: {value!r}")
    try:
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise FatalContractError(f"es_aca station {code!r} has unparseable date {field}: {value!r}") from exc


def _parse_positive_count(value: object, *, field: str, code: str) -> int:
    if isinstance(value, bool):
        raise FatalContractError(f"es_aca station {code!r} has boolean {field}: {value!r}")
    if isinstance(value, int):
        count = value
    elif isinstance(value, str) and value.strip().isdigit():
        count = int(value.strip())
    else:
        raise FatalContractError(f"es_aca station {code!r} has invalid {field}: {value!r}")
    if count <= 0:
        raise FatalContractError(f"es_aca station {code!r} has non-positive {field}: {count}")
    return count


def _merge_span(
    spans: dict[tuple[str, str], tuple[date, date]],
    *,
    code: str,
    variable: str,
    start: date,
    end: date,
) -> None:
    if end < start:
        raise FatalContractError(f"es_aca station {code!r} {variable!r} has end {end} < start {start}")
    key = (code, variable)
    prev = spans.get(key)
    if prev is None:
        spans[key] = (start, end)
    else:
        spans[key] = (min(prev[0], start), max(prev[1], end))


def _index_wfs_stations(wfs_geojson: Any) -> dict[str, dict[str, object]]:
    if not isinstance(wfs_geojson, dict) or not isinstance(wfs_geojson.get("features"), list):
        raise FatalContractError("es_aca WFS payload must be a GeoJSON FeatureCollection object")
    raw_crs = wfs_geojson.get("crs")
    raw_props = raw_crs.get("properties") if isinstance(raw_crs, dict) else None
    crs_name = str(raw_props.get("name", "")) if isinstance(raw_props, dict) else ""
    if "25831" not in crs_name:
        raise FatalContractError(f"es_aca WFS payload expected EPSG:25831 CRS, got {crs_name!r}")

    grouped: dict[str, list[dict[str, Any]]] = {}
    for feat in wfs_geojson["features"]:
        if not isinstance(feat, dict) or not isinstance(feat.get("properties"), dict):
            raise FatalContractError("es_aca WFS feature missing properties mapping")
        props = feat["properties"]
        code = props.get("COD_ESTACION_USR")
        if not isinstance(code, str) or not code.strip():
            continue
        grouped.setdefault(code.strip(), []).append(props)

    indexed: dict[str, dict[str, object]] = {}
    for code, rows in grouped.items():
        if not code.startswith("EA"):
            continue
        tuples: set[tuple[str, str, str, str, str, float, float]] = set()
        areas: set[float] = set()
        for props in rows:
            const_type = props.get("DESC_TIPO_CONSTANTE")
            if const_type is not None and const_type != _DRAINAGE_AREA_CONSTANT:
                raise FatalContractError(
                    f"es_aca station {code!r} has unexpected WFS DESC_TIPO_CONSTANTE {const_type!r}"
                )
            unit_code = props.get("COD_UNIDAD_MEDIDA")
            if unit_code is not None:
                raise FatalContractError(
                    f"es_aca station {code!r} unexpectedly populated WFS COD_UNIDAD_MEDIDA={unit_code!r}"
                )
            tuples.add(
                (
                    _require_nonblank_str(props.get("DESC_ESTACION"), field="DESC_ESTACION", code=code),
                    _require_nonblank_str(props.get("DESC_CUENCA"), field="DESC_CUENCA", code=code),
                    _require_nonblank_str(props.get("DESC_SUBCUENCA"), field="DESC_SUBCUENCA", code=code),
                    _require_nonblank_str(
                        props.get("DESC_TERMINO_MUNICIPAL"), field="DESC_TERMINO_MUNICIPAL", code=code
                    ),
                    _require_nonblank_str(props.get("DESC_TIPO_ESTACION"), field="DESC_TIPO_ESTACION", code=code),
                    _require_finite_float(props.get("VALOR_UTM_X"), field="VALOR_UTM_X", code=code),
                    _require_finite_float(props.get("VALOR_UTM_Y"), field="VALOR_UTM_Y", code=code),
                )
            )
            if const_type == _DRAINAGE_AREA_CONSTANT and props.get("VALOR") is not None:
                areas.add(_require_finite_float(props.get("VALOR"), field="VALOR", code=code))
        if len(tuples) != 1:
            raise FatalContractError(f"es_aca WFS station {code!r} has conflicting station metadata tuples: {tuples!r}")
        if len(areas) > 1:
            raise FatalContractError(f"es_aca WFS station {code!r} has conflicting drainage area values: {areas!r}")
        desc_est, desc_cuenca, desc_sub, desc_muni, desc_tipo, utm_x, utm_y = next(iter(tuples))
        indexed[code] = {
            "COD_ESTACION_USR": code,
            "DESC_ESTACION": desc_est,
            "DESC_CUENCA": desc_cuenca,
            "DESC_SUBCUENCA": desc_sub,
            "DESC_TERMINO_MUNICIPAL": desc_muni,
            "DESC_TIPO_ESTACION": desc_tipo,
            "VALOR_UTM_X": utm_x,
            "VALOR_UTM_Y": utm_y,
            _DRAINAGE_AREA_CONSTANT: next(iter(areas)) if areas else None,
        }
    return indexed


def station_native_table(
    hprm_summary_rows: Any,
    wfs_geojson: Any,
    mmzz_census_rows: Any,
    nineevs_census_rows: Any,
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Reconstruct the verified ``EA*`` river-gauge native table from retained Socrata and WFS originals."""
    if (
        not isinstance(hprm_summary_rows, list)
        or not isinstance(mmzz_census_rows, list)
        or not isinstance(nineevs_census_rows, list)
    ):
        raise FatalContractError("es_aca Socrata census inputs must decode as JSON lists")

    allowed_vars = {"Cabal riu", "Nivell riu"}
    ea_codes: set[str] = set()
    daily_spans: dict[tuple[str, str], tuple[date, date]] = {}

    for row in hprm_summary_rows:
        if not isinstance(row, dict):
            raise FatalContractError("es_aca hprm-xuw7 summary entry must be an object")
        code = _require_nonblank_str(row.get("codi_estacio"), field="codi_estacio", code="<unknown>")
        if _RESERVOIR_CODE_RE.fullmatch(code):
            continue
        if not code.startswith("EA"):
            raise FatalContractError(f"es_aca hprm-xuw7 contains unexpected non-EA non-reservoir code: {code!r}")
        variable = _require_nonblank_str(row.get("tipus_variable"), field="tipus_variable", code=code)
        if variable not in allowed_vars:
            raise FatalContractError(f"es_aca hprm-xuw7 station {code!r} has unexpected tipus_variable {variable!r}")
        _parse_positive_count(row.get("n"), field="n", code=code)
        start = _parse_socrata_date(row.get("dmin"), field="dmin", code=code)
        end = _parse_socrata_date(row.get("dmax"), field="dmax", code=code)
        ea_codes.add(code)
        _merge_span(daily_spans, code=code, variable=variable, start=start, end=end)

    if not ea_codes:
        raise FatalContractError("es_aca hprm-xuw7 summary yielded zero EA* river stations")

    five_min_spans: dict[tuple[str, str], tuple[date, date]] = {}
    expected_units = {"Cabal riu": "m³/s", "Nivell riu": "m"}
    for label, census_rows in (("mmzz-keb8", mmzz_census_rows), ("9evs-b5nk", nineevs_census_rows)):
        for row in census_rows:
            if not isinstance(row, dict):
                raise FatalContractError(f"es_aca {label} census entry must be an object")
            code = _require_nonblank_str(row.get("codi_estacio"), field="codi_estacio", code="<unknown>")
            if _RESERVOIR_CODE_RE.fullmatch(code):
                continue
            if code not in ea_codes:
                raise FatalContractError(
                    f"es_aca {label} census contains station outside hprm-xuw7 EA* universe: {code!r}"
                )
            variable = _require_nonblank_str(row.get("tipus_variable"), field="tipus_variable", code=code)
            if variable not in allowed_vars:
                raise FatalContractError(f"es_aca {label} station {code!r} has unexpected tipus_variable {variable!r}")
            unit = row.get("unitat_mesura")
            if unit is not None and (not isinstance(unit, str) or unit.strip() != expected_units[variable]):
                raise FatalContractError(
                    f"es_aca {label} station {code!r} has unexpected unitat_mesura {unit!r} for {variable!r}"
                )
            _parse_positive_count(row.get("n"), field="n", code=code)
            start = _parse_socrata_date(row.get("dmin"), field="dmin", code=code)
            end = _parse_socrata_date(row.get("dmax"), field="dmax", code=code)
            _merge_span(five_min_spans, code=code, variable=variable, start=start, end=end)

    wfs_by_code = _index_wfs_stations(wfs_geojson)

    native_rows: list[dict[str, object]] = []
    for code in sorted(ea_codes):
        wfs = wfs_by_code.get(code)
        if wfs is None:
            raise FatalContractError(f"es_aca EA* station {code!r} missing from WFS AIGUA_XARXES_CONTROL_AUTO")
        dq = daily_spans.get((code, "Cabal riu"))
        dh = daily_spans.get((code, "Nivell riu"))
        fq = five_min_spans.get((code, "Cabal riu"))
        fh = five_min_spans.get((code, "Nivell riu"))
        native_rows.append(
            {
                **wfs,
                "daily_discharge_available": dq is not None,
                "daily_discharge_start": dq[0] if dq is not None else None,
                "daily_discharge_end": dq[1] if dq is not None else None,
                "daily_stage_available": dh is not None,
                "daily_stage_start": dh[0] if dh is not None else None,
                "daily_stage_end": dh[1] if dh is not None else None,
                "5min_discharge_available": fq is not None,
                "5min_discharge_start": fq[0] if fq is not None else None,
                "5min_discharge_end": fq[1] if fq is not None else None,
                "5min_stage_available": fh is not None,
                "5min_stage_start": fh[0] if fh is not None else None,
                "5min_stage_end": fh[1] if fh is not None else None,
            }
        )

    frame = pl.DataFrame(native_rows, schema=NATIVE_SCHEMA).sort("COD_ESTACION_USR")
    return stamp_native_table(frame, retrieved_at=retrieved_at)


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedEsAcaCatalogue:
    """Build canonical ``es_aca`` catalogue tables and verify origin and provenance contracts."""
    station_rows: list[dict[str, object]] = []
    sp_rows: list[dict[str, object]] = []

    for row in native_table.data.sort("COD_ESTACION_USR").to_dicts():
        sid = str(row["COD_ESTACION_USR"])
        lat = ETRS89_UTM31N_TO_WGS84.apply("latitude", NativeColumn("VALOR_UTM_Y"), row)
        lon = ETRS89_UTM31N_TO_WGS84.apply("longitude", NativeColumn("VALOR_UTM_X"), row)
        if not isinstance(lat, float) or not isinstance(lon, float) or not (math.isfinite(lat) and math.isfinite(lon)):
            raise FatalContractError(f"es_aca failed to reproject EPSG:25831 coordinates for {sid!r}")
        if not (
            _CATALONIA_LAT_BOUNDS[0] <= lat <= _CATALONIA_LAT_BOUNDS[1]
            and _CATALONIA_LON_BOUNDS[0] <= lon <= _CATALONIA_LON_BOUNDS[1]
        ):
            raise FatalContractError(f"es_aca station {sid!r} coordinates out of Catalonia bounds: ({lat}, {lon})")
        station_rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": sid,
                "latitude": lat,
                "longitude": lon,
                "crs": "EPSG:4326",
            }
        )
        for spec in PRODUCT_SPECS:
            if not bool(row[spec.avail_col]):
                continue
            sp_rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": sid,
                    "product_id": spec.product_id,
                    "availability": "available",
                    "availability_reason": spec.reason_prefix,
                    "published_record_start_date": row[spec.start_col],
                    "published_record_end_date": row[spec.end_col],
                    "last_catalogue_check": checked_on,
                }
            )

    stations: StationCatalog = pl.DataFrame(station_rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort(
        "station_id"
    )
    products: ProductCatalog = pl.DataFrame(
        [
            product_row(
                str(PROVIDER_ID),
                spec.product_id,
                spec.native_id,
                observed_property=spec.observed_property,
                unit=spec.unit,
            )
            for spec in PRODUCT_SPECS
        ],
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    ).sort("product_id")
    station_products: StationProductCatalog = (
        pl.DataFrame(sp_rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
        .with_columns(pl.col("availability").cast(AvailabilityDtype))
        .sort(["station_id", "product_id"])
    )

    enforce_catalogue_origins(ProviderId(PROVIDER_ID), origins, native_table, stations)

    terms = verified_source_terms(provenance.source_records)
    provider_info: dict[str, object] = {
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

    artifact = packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
    )
    source_descriptions = generic_source_descriptions(artifact, None)
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )

    return GeneratedEsAcaCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def write_catalogue(
    catalogue: GeneratedEsAcaCatalogue,
    destination: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: Sequence[StationMetadataField] = STATION_METADATA_FIELDS,
) -> None:
    """Publish verified Format v4 ``es_aca`` catalogue artifacts to ``destination``."""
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
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="es_aca"),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    hprm_rows: list[object] | None = None
    wfs_geojson: dict[str, object] | None = None
    mmzz_rows: list[object] = []
    nineevs_rows: list[object] = []
    mmzz_batches = 0
    nineevs_batches = 0
    retrieved_at: RetrievedAt | None = None
    zero_extra_verified: set[str] = set()

    allowed_support_kinds = frozenset(
        {
            "view_hprm_xuw7",
            "view_mmzz_keb8",
            "view_9evs_b5nk",
            "terms_avis_legal",
            "terms_llicencies",
            "publisher_aca_inici",
            "wfs_robots",
            "wfs_capabilities",
            "wfs_describe_control_auto",
            "crs_witness_2bwe_vgpr",
        }
    )

    for cap in captures:
        kind = str(cap["kind"])
        rec = RecordingReference.model_validate(cap["recording"])
        if rec.repository_path != cap["body"]:
            raise FatalContractError(f"es_aca selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label="es_aca original",
        )
        recordings.append(rec)
        if kind == "hprm_summary_stations":
            hprm_rows = cast("list[object]", json.loads(body_bytes))
        elif kind == "wfs_control_auto":
            wfs_geojson = cast("dict[str, object]", json.loads(body_bytes))
            retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind == "census_mmzz":
            batch = json.loads(body_bytes)
            if not isinstance(batch, list):
                raise FatalContractError("es_aca census_mmzz batch must decode as a JSON list")
            mmzz_rows.extend(batch)
            mmzz_batches += 1
        elif kind == "census_9evs":
            batch = json.loads(body_bytes)
            if not isinstance(batch, list):
                raise FatalContractError("es_aca census_9evs batch must decode as a JSON list")
            nineevs_rows.extend(batch)
            nineevs_batches += 1
        elif kind in {"census_mmzz_not_in_hprm", "census_9evs_not_in_hprm"}:
            extra = json.loads(body_bytes)
            if extra != []:
                raise FatalContractError(f"es_aca {kind} expected empty list [], got {len(extra)} entries")
            zero_extra_verified.add(kind)
        elif kind not in allowed_support_kinds:
            raise FatalContractError(f"Unsupported es_aca capture kind {kind!r}")

    if (
        retrieved_at is None
        or hprm_rows is None
        or wfs_geojson is None
        or mmzz_batches == 0
        or nineevs_batches == 0
        or zero_extra_verified != {"census_mmzz_not_in_hprm", "census_9evs_not_in_hprm"}
    ):
        raise FatalContractError("es_aca selection missing required Socrata, WFS, or 5-minute census captures")

    native = station_native_table(
        hprm_rows,
        wfs_geojson,
        mmzz_rows,
        nineevs_rows,
        retrieved_at=retrieved_at,
    )
    return selection, tuple(recordings), native


def read_native_sources(
    evidence_root: Path,
    *,
    selection_path: str = "maintenance/catalogue/es_aca/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> NativeTable:
    """Reconstruct ``es_aca``'s derived native table strictly from retained originals."""
    _, _, native = _read_selection_and_originals(
        evidence_root, selection_path=selection_path, input_receipt=input_receipt
    )
    return native


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str = "maintenance/catalogue/es_aca/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> EsAcaCatalogueSources:
    """Verify retained native table parity against selected originals and construct provenance."""
    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"es_aca required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("es_aca retained native table differs from selected original reconstruction")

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
    return EsAcaCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``es_aca`` capture receipts with their provenance facts."""
    return selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=True,
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``es_aca`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/es_aca/official/selection.json")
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
        raise FatalContractError("es_aca catalogue publication requires explicit --build-inputs")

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
