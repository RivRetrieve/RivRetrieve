"""Offline catalogue transformations for Argentina SSRH SNIH (``ar_snih``)."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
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
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.ar_snih.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)
from rivretrieve._internal.providers.ar_snih.series import (
    EXCLUDED_STUB_NETWORK_ID,
    HISTORICAL_CODIGOS,
    PRODUCT_SPECS,
    ArSnihProductSpec,
    physical_facts,
    source_description,
    validate_station_id,
)

PROVIDER_ID = ProviderId("ar_snih")
PROVIDER_NAME = "Argentina SSRH — Sistema Nacional de Información Hídrica (SNIH)"
ACTIVE_BAJA_SENTINEL = "/Date(7289578800000)/"
ACTIVE_BAJA_DATE = date(2200, 12, 31)

_DOTNET_DATE_RE = re.compile(r"^/Date\((-?\d+)\)/$")
_PROVINCIA_JS_RE = re.compile(r'Codigo:\s*(\d+),\s*Nombre:\s*"([^"]+)"')

AVAILABILITY_HISTORICAL_REASON = (
    "Advertised in SNIH MuestraDatos.aspx/LeerListaAsociaciones snapshot; "
    "does not guarantee non-empty observations for every station or period"
)
AVAILABILITY_TELEMETRY_REASON = (
    "Telemetric station (Transmision='T') with code 1 (Altura) advertised in SNIH "
    "LeerListaAsociaciones; raw unvalidated LeerUltimosRegistros route"
)
UNLISTED_REASON = "Not advertised for this station in retained SNIH LeerListaAsociaciones snapshot"
NON_TELEMETRIC_REASON = "Station Transmision is not 'T' (conventional) or lacks code 1 in LeerListaAsociaciones"

STATION_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "Descripcion": pl.String,
        "Rio": pl.String,
        "Area": pl.Float64,
        "Cota": pl.Float64,
        "Red": pl.Int64,
        "snih_leer_lista_redes.Descripcion": pl.String,
        "Provincia": pl.Int64,
        "snih_filtros_js_provincias.Nombre": pl.String,
        "Sistema": pl.Int64,
        "snih_leer_lista_sistemas.Descripcion": pl.String,
        "Cuenca": pl.Int64,
        "snih_leer_lista_cuencas.Nombre": pl.String,
        "Subcuenca": pl.String,
        "AfluenteDe": pl.String,
        "Departamento": pl.String,
        "Poblado": pl.String,
        "Lugar": pl.String,
        "MesHidrologico": pl.Int64,
        "Tipo": pl.String,
        "Transmision": pl.String,
        "Alta": pl.Date,
        "Baja": pl.Date,
        "Latitud": pl.Float64,
        "Longitud": pl.Float64,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "CeroEscala": pl.Float64,
        "SistemaCota": pl.Int64,
        "associated_codigos": pl.String,
    }
)


@dataclass(frozen=True)
class GeneratedArSnihCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions
    station_routing_json: bytes
    station_metadata: pl.DataFrame | None = None


def _decode_d_list(raw: bytes, label: str) -> list[dict[str, object]]:
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FatalContractError(f"SNIH {label} payload is not valid UTF-8 JSON") from exc
    if not isinstance(decoded, dict) or not isinstance(decoded.get("d"), list):
        raise FatalContractError(f"SNIH {label} payload must contain a JSON object with list 'd'")
    rows = decoded["d"]
    if any(not isinstance(item, dict) for item in rows):
        raise FatalContractError(f"SNIH {label} payload 'd' entries must be JSON objects")
    return cast("list[dict[str, object]]", rows)


def _require_int(row: dict[str, object], key: str, ctx: str) -> int:
    val = row.get(key)
    if isinstance(val, bool) or not isinstance(val, int):
        raise FatalContractError(f"SNIH {ctx} field {key!r} must be an integer, got {val!r}")
    return val


def _require_float(row: dict[str, object], key: str, ctx: str) -> float:
    val = row.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise FatalContractError(f"SNIH {ctx} field {key!r} must be a finite number, got {val!r}")
    return float(val)


def _require_nonempty_str(row: dict[str, object], key: str, ctx: str) -> str:
    val = row.get(key)
    if not isinstance(val, str) or not val.strip():
        raise FatalContractError(f"SNIH {ctx} missing non-empty {key!r}")
    return val


def _optional_str(row: dict[str, object], key: str, ctx: str) -> str | None:
    val = row.get(key)
    if not isinstance(val, str):
        raise FatalContractError(f"SNIH {ctx} field {key!r} must be a string, got {val!r}")
    return None if val == "" else val


def _parse_dotnet_utc_date(row: dict[str, object], key: str, ctx: str) -> date:
    val = row.get(key)
    if not isinstance(val, str):
        raise FatalContractError(f"SNIH {ctx} field {key!r} must be a .NET date string, got {val!r}")
    match = _DOTNET_DATE_RE.fullmatch(val.strip())
    if match is None:
        raise FatalContractError(f"SNIH {ctx} field {key!r} has unexpected .NET date format: {val!r}")
    dt = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=int(match.group(1)))
    return dt.date()


def _parse_provincias_js(filtros_js_bytes: bytes) -> dict[int, str]:
    text = filtros_js_bytes.decode("utf-8", errors="replace")
    provincias: dict[int, str] = {}
    for code_str, escaped_name in _PROVINCIA_JS_RE.findall(text):
        code = int(code_str)
        name = bytes(escaped_name, "utf-8").decode("unicode_escape")
        if not name.strip():
            raise FatalContractError(f"SNIH Script/Filtros.js provincia {code} has blank name")
        provincias[code] = name
    if not provincias:
        raise FatalContractError("SNIH Script/Filtros.js missing listaProvincias entries")
    return provincias


def station_native_table(
    estaciones_bytes: bytes,
    redes_bytes: bytes,
    sistemas_bytes: bytes,
    cuencas_bytes: bytes,
    filtros_js_bytes: bytes,
    asociaciones_bytes: bytes,
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the verified SNIH verbatim v4 native station table from retained captures."""
    redes_rows = _decode_d_list(redes_bytes, "leerListaRedes")
    red_names: dict[int, str] = {}
    for row in redes_rows:
        rid = _require_int(row, "Codigo", "leerListaRedes")
        red_names[rid] = _require_nonempty_str(row, "Descripcion", f"leerListaRedes {rid}")

    sistemas_rows = _decode_d_list(sistemas_bytes, "leerListaSistemas")
    sistema_names: dict[int, str] = {}
    for row in sistemas_rows:
        sid_int = _require_int(row, "Codigo", "leerListaSistemas")
        sistema_names[sid_int] = _require_nonempty_str(row, "Descripcion", f"leerListaSistemas {sid_int}")

    cuencas_rows = _decode_d_list(cuencas_bytes, "leerListaCuencas")
    cuenca_names: dict[int, str] = {}
    for row in cuencas_rows:
        cid_int = _require_int(row, "Codigo", "leerListaCuencas")
        cuenca_names[cid_int] = _require_nonempty_str(row, "Nombre", f"leerListaCuencas {cid_int}")

    provincia_names = _parse_provincias_js(filtros_js_bytes)

    asoc_rows = _decode_d_list(asociaciones_bytes, "LeerListaAsociaciones")
    codigos_by_station: dict[int, set[int]] = {}
    seen_pairs: set[tuple[int, int]] = set()
    for row in asoc_rows:
        est_id = _require_int(row, "Estacion", "LeerListaAsociaciones")
        cod_id = _require_int(row, "Codigo", "LeerListaAsociaciones")
        pair = (est_id, cod_id)
        if pair in seen_pairs:
            raise FatalContractError(f"Duplicate (Estacion, Codigo) pair {pair} in LeerListaAsociaciones")
        seen_pairs.add(pair)
        if cod_id in HISTORICAL_CODIGOS:
            codigos_by_station.setdefault(est_id, set()).add(cod_id)

    est_rows = _decode_d_list(estaciones_bytes, "LeerEstaciones")
    records_by_id: dict[str, dict[str, object]] = {}
    for row in est_rows:
        red_id = _require_int(row, "Red", "LeerEstaciones")
        if red_id == EXCLUDED_STUB_NETWORK_ID:
            continue
        codigo = _require_int(row, "Codigo", "LeerEstaciones")
        if codigo // 10_000 != red_id:
            raise FatalContractError(f"SNIH station {codigo} violates Codigo // 10000 == Red ({red_id})")
        station_id = validate_station_id(str(codigo))
        if station_id in records_by_id:
            raise FatalContractError(f"Duplicate non-stub SNIH station Codigo {station_id!r}")
        if red_id not in red_names:
            raise FatalContractError(f"SNIH station {station_id} references unknown Red {red_id}")

        assoc = codigos_by_station.get(codigo)
        if not assoc:
            continue

        ctx = f"station {station_id}"
        provincia_id = _require_int(row, "Provincia", ctx)
        if provincia_id not in provincia_names:
            raise FatalContractError(f"SNIH station {station_id} references unknown Provincia {provincia_id}")
        sistema_id = _require_int(row, "Sistema", ctx)
        if sistema_id not in sistema_names:
            raise FatalContractError(f"SNIH station {station_id} references unknown Sistema {sistema_id}")
        cuenca_id = _require_int(row, "Cuenca", ctx)

        lat_raw = _require_float(row, "Latitud", ctx)
        lon_raw = _require_float(row, "Longitud", ctx)
        if not (20.0 <= lat_raw <= 60.0) or not (52.0 <= lon_raw <= 76.0):
            raise FatalContractError(
                f"SNIH station {station_id} raw coordinates ({lat_raw}, {lon_raw}) outside Argentina bounds"
            )

        trans = _require_nonempty_str(row, "Transmision", ctx)
        if trans not in ("T", "M", "A"):
            raise FatalContractError(f"SNIH station {station_id} unexpected Transmision {trans!r}")

        records_by_id[station_id] = {
            "station_id": station_id,
            "Descripcion": _require_nonempty_str(row, "Descripcion", ctx),
            "Rio": _require_nonempty_str(row, "Rio", ctx),
            "Area": _require_float(row, "Area", ctx),
            "Cota": _require_float(row, "Cota", ctx),
            "Red": red_id,
            "snih_leer_lista_redes.Descripcion": red_names[red_id],
            "Provincia": provincia_id,
            "snih_filtros_js_provincias.Nombre": provincia_names[provincia_id],
            "Sistema": sistema_id,
            "snih_leer_lista_sistemas.Descripcion": sistema_names[sistema_id],
            "Cuenca": cuenca_id,
            "snih_leer_lista_cuencas.Nombre": cuenca_names.get(cuenca_id),
            "Subcuenca": _optional_str(row, "Subcuenca", ctx),
            "AfluenteDe": _optional_str(row, "AfluenteDe", ctx),
            "Departamento": _optional_str(row, "Departamento", ctx),
            "Poblado": _optional_str(row, "Poblado", ctx),
            "Lugar": _require_nonempty_str(row, "Lugar", ctx),
            "MesHidrologico": _require_int(row, "MesHidrologico", ctx),
            "Tipo": _require_nonempty_str(row, "Tipo", ctx),
            "Transmision": trans,
            "Alta": _parse_dotnet_utc_date(row, "Alta", ctx),
            "Baja": _parse_dotnet_utc_date(row, "Baja", ctx),
            "Latitud": lat_raw,
            "Longitud": lon_raw,
            "latitude": -lat_raw,
            "longitude": -lon_raw,
            "CeroEscala": _require_float(row, "CeroEscala", ctx),
            "SistemaCota": _require_int(row, "SistemaCota", ctx),
            "associated_codigos": ",".join(str(c) for c in sorted(assoc)),
        }

    if not records_by_id:
        raise FatalContractError("No in-scope SNIH stations found")
    frame = pl.DataFrame(list(records_by_id.values()), schema=STATION_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def _parsed_codigos(raw: str) -> set[int]:
    if not raw:
        return set()
    return {int(tok) for tok in raw.split(",")}


def _is_product_available(spec: ArSnihProductSpec, codigos: set[int], transmision: str) -> tuple[bool, str]:
    if spec.route == "historical":
        if spec.codigo in codigos:
            return True, AVAILABILITY_HISTORICAL_REASON
        return False, UNLISTED_REASON
    if spec.codigo in codigos and transmision == "T":
        return True, AVAILABILITY_TELEMETRY_REASON
    return False, NON_TELEMETRIC_REASON


def build_products() -> ProductCatalog:
    rows = [
        product_row(str(PROVIDER_ID), spec.product_id, spec.native_id, physical_facts(spec)) for spec in PRODUCT_SPECS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_stations(native_table: NativeTable) -> StationCatalog:
    rows = [
        {
            "provider_id": str(PROVIDER_ID),
            "station_id": str(row["station_id"]),
            "latitude": float(row["latitude"]),
            "longitude": float(row["longitude"]),
            "crs": "EPSG:4326",
        }
        for row in native_table.data.iter_rows(named=True)
    ]
    return pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")


def build_station_products(native_table: NativeTable, *, checked_on: date) -> StationProductCatalog:
    rows = []
    for row in native_table.data.iter_rows(named=True):
        sid = str(row["station_id"])
        codigos = _parsed_codigos(str(row["associated_codigos"]))
        trans = str(row["Transmision"])
        for spec in PRODUCT_SPECS:
            avail, reason = _is_product_available(spec, codigos, trans)
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": sid,
                    "product_id": spec.product_id,
                    "availability": "available" if avail else "unknown",
                    "availability_reason": reason,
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


def build_source_descriptions(native_table: NativeTable) -> SourceDescriptions:
    descriptions = []
    for row in native_table.data.sort("station_id").iter_rows(named=True):
        sid = str(row["station_id"])
        codigos = _parsed_codigos(str(row["associated_codigos"]))
        trans = str(row["Transmision"])
        for spec in PRODUCT_SPECS:
            avail, _ = _is_product_available(spec, codigos, trans)
            if avail:
                descriptions.append(source_description(sid, spec))
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=tuple(descriptions))


def build_station_routing_json(native_table: NativeTable) -> bytes:
    """Serialize compact deterministic per-station routing metadata for runtime ``validados`` and annotations."""
    mapping = {
        str(row["station_id"]): {
            "red_id": int(row["Red"]),
            "red_name": str(row["snih_leer_lista_redes.Descripcion"]),
            "mes_hidrologico": int(row["MesHidrologico"]),
        }
        for row in native_table.data.sort("station_id").iter_rows(named=True)
    }
    return (json.dumps(mapping, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def build_provider_info(catalogue_date: date, provenance: AcquisitionProvenance) -> dict[str, object]:
    terms = verified_source_terms(provenance.source_records)
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": (
            "false: per-station, per-parameter stateless JSON POST requests to "
            "MuestraDatos.aspx/LeerDatosHistoricos (365-day sub-daily stage, 3650-day other products) "
            "and LeerUltimosRegistros (365-day raw telemetry stage)"
        ),
        "catalogue_version": catalogue_date.isoformat(),
        "license": terms.get("license"),
        "citation": terms.get("citation"),
    }


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
    station_metadata: pl.DataFrame | None = None,
) -> GeneratedArSnihCatalogue:
    if native_table.data.is_empty():
        raise FatalContractError("Argentina SNIH native table must not be empty")
    products = build_products()
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    station_products = build_station_products(native_table, checked_on=checked_on)
    source_descriptions = build_source_descriptions(native_table)
    provider_info = build_provider_info(checked_on, provenance)
    routing_json = build_station_routing_json(native_table)

    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    return GeneratedArSnihCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        station_routing_json=routing_json,
        station_metadata=station_metadata,
    )


def write_catalogue(
    catalogue: GeneratedArSnihCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: tuple[StationMetadataField, ...] = STATION_METADATA_FIELDS,
) -> None:
    """Write all approved packaged catalogue artifacts for ``ar_snih``."""
    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
    from rivretrieve._internal.providers.ar_snih.station_metadata import project_station_metadata

    station_metadata, field_catalog = project_station_metadata(native_table, catalogue.stations)
    publish_catalogue_dir(
        Path(out_dir),
        provider_info=catalogue.provider_info,
        products=catalogue.products,
        stations=catalogue.stations,
        station_products=catalogue.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=metadata_fields,
        station_metadata=station_metadata,
        metadata_field_catalog=field_catalog,
        metadata_implementation=(
            "src/rivretrieve/_internal/providers/ar_snih/station_metadata.py",
            "project_station_metadata",
        ),
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
        extra_files={"station_codes.json": catalogue.station_routing_json},
    )


def read_original(evidence_root: Path, reference: RecordingReference, *, input_receipt: RetainedInputReceipt) -> bytes:
    """Verify one explicitly selected publisher body before parsing it."""
    from rivretrieve._internal.catalogues.inputs import read_original_recording

    return read_original_recording(evidence_root, reference, input_receipt=input_receipt, label="ar_snih original")


def _read_selection_and_originals(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    from rivretrieve._internal.catalogues.inputs import read_selection_document

    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="SNIH"),
    )
    recordings: list[RecordingReference] = []
    est_bytes: bytes | None = None
    est_retrieved_at: datetime | None = None
    redes_bytes: bytes | None = None
    sistemas_bytes: bytes | None = None
    cuencas_bytes: bytes | None = None
    filtros_js_bytes: bytes | None = None
    asoc_bytes: bytes | None = None

    for raw_capture in cast("list[dict[str, object]]", selection["captures"]):
        kind = str(raw_capture["kind"])
        reference = RecordingReference.model_validate(raw_capture["recording"])
        if reference.repository_path != raw_capture["body"]:
            raise FatalContractError(f"ar_snih selected body disagrees with recording identity for {kind!r}")
        raw = read_original(evidence_root, reference, input_receipt=input_receipt)
        recordings.append(reference)
        if kind == "leer_estaciones":
            est_bytes = raw
            est_retrieved_at = reference.retrieved_at
        elif kind == "leer_lista_redes":
            redes_bytes = raw
        elif kind == "leer_lista_sistemas":
            sistemas_bytes = raw
        elif kind == "leer_lista_cuencas":
            cuencas_bytes = raw
        elif kind == "filtros_js":
            filtros_js_bytes = raw
        elif kind == "leer_lista_asociaciones":
            asoc_bytes = raw
        elif kind == "codigos_medicion":
            cod_rows = {
                _require_int(r, "Codigo", "LeerCodigosMedicion"): r for r in _decode_d_list(raw, "LeerCodigosMedicion")
            }
            for spec in PRODUCT_SPECS:
                if spec.route != "historical":
                    continue
                if spec.codigo not in cod_rows:
                    raise FatalContractError(f"SNIH LeerCodigosMedicion missing code {spec.codigo}")
                unit = str(cod_rows[spec.codigo].get("Unidad") or "").strip()
                if unit != spec.source_unit:
                    raise FatalContractError(
                        f"SNIH code {spec.codigo} unit {unit!r} disagrees with expected {spec.source_unit!r}"
                    )
        elif kind not in {
            "terms",
            "home_root",
            "mapa_js",
            "muestradatos_js",
            "met_est_hid_pdf",
            "met_an_hid_pdf",
            "qmm_station_pdf",
            "temporal_witness",
            "stage_witness",
        }:
            raise FatalContractError(f"Unsupported ar_snih capture kind {kind!r}")

    if (
        est_bytes is None
        or est_retrieved_at is None
        or redes_bytes is None
        or sistemas_bytes is None
        or cuencas_bytes is None
        or filtros_js_bytes is None
        or asoc_bytes is None
    ):
        raise FatalContractError(
            "ar_snih selection requires leer_estaciones, leer_lista_redes, leer_lista_sistemas, "
            "leer_lista_cuencas, filtros_js, and leer_lista_asociaciones"
        )

    reconstructed = station_native_table(
        est_bytes,
        redes_bytes,
        sistemas_bytes,
        cuencas_bytes,
        filtros_js_bytes,
        asoc_bytes,
        retrieved_at=RetrievedAt(est_retrieved_at),
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Derive verified SNIH native station table from selected retained JSON responses."""
    _, _, native_table = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    return native_table


@dataclass(frozen=True)
class CatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> CatalogueSources:
    """Recompute the SNIH native table and provenance from verified retained originals."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.catalogues.native import read_native_table
    from rivretrieve._internal.providers.ar_snih.origins import build_acquisition_provenance

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}

    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"SNIH required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("SNIH retained native table differs from selected original reconstruction")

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
    return CatalogueSources(native, provenance, checked_on)


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``ar_snih`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.inputs import guard_catalogue_output_dir
    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/ar_snih/official/selection.json")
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
        raise FatalContractError("ar_snih catalogue publication requires explicit --build-inputs")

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
