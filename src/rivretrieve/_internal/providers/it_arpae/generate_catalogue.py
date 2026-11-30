"""Offline catalogue builder for Italy (Emilia-Romagna) ARPAE-SIMC (``it_arpae``)."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    ArchiveMemberReference,
    CatalogueBuildInputs,
    CodeReference,
    FactBinding,
    MaterialIdentity,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputUse,
    SourceStatement,
)
from rivretrieve._internal.catalogue_origins import enforce_catalogue_origins
from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
from rivretrieve._internal.catalogues.evidence import EvidenceHeader
from rivretrieve._internal.catalogues.evidence_encoding import EVIDENCE_FILENAMES, parse_catalogue_evidence
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.publication import build_catalogue_metadata
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
    validate_catalogue,
)
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import MetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.it_arpae.declaration import (
    _DATI_SIMC_POLICY,
    _EVE_REST_POLICY,
    _RT_DATA_POLICY,
)
from rivretrieve._internal.providers.it_arpae.origins import (
    CATALOGUE_DECLARATIONS,
    LICENSE_URL,
    PROVIDER_ID,
    PROVIDER_NAME,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    TRANGES_URL,
    VERIFIED_CITATION,
    VERIFIED_LICENSE,
    build_acquisition_provenance,
)
from rivretrieve._internal.providers.it_arpae.series import (
    PRODUCT_SPECS,
    SPECS_BY_EVE_COLLECTION,
    build_source_descriptions,
    product_native_coordinate,
    product_physical_facts,
)
from rivretrieve._internal.providers.it_arpae.station_metadata import project_station_metadata
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy, resolve_service_policy
from rivretrieve._internal.transport import (
    HttpMethod,
    TransportFailure,
    TransportRequest,
    build_publisher_transport,
    close_transport,
)

# Non-flowing impoundments excluded per Step 1 maintainer scope decision (#1057):
# 4 dam reservoir _ids (Suviana, Invaso) and 7 off-channel flood-detention basin (Cassa) _ids.
EXCLUDED_RESERVOIR_STATIONS: frozenset[str] = frozenset({"3004", "5564", "12519", "12529"})
EXCLUDED_DETENTION_BASIN_STATIONS: frozenset[str] = frozenset(
    {"3108", "3110", "3112", "12517", "53150", "53151", "53237"}
)
EXCLUDED_STATIONS: frozenset[str] = EXCLUDED_RESERVOIR_STATIONS | EXCLUDED_DETENTION_BASIN_STATIONS

EVE_DATASETS_URL = "https://apps.arpae.it/REST/meteo_opendata_stazioni_dataset?max_results=100"
EVE_STATIONS_PAGE_URL = "https://apps.arpae.it/REST/meteo_opendata_stazioni?max_results=1000&page={page}"
RT_STATIONS_URL = "https://simc.arpae.it/meteozen/rt_data/stations"
RT_ARCHIVESUMMARY_URL = "https://simc.arpae.it/meteozen/rt_data/archivesummary"
PORTATA_ISTANTANEA_URL = "https://dati-simc.arpae.it/opendata/osservati/portata_istantanea/portata_istantanea.json"

NATIVE_STATION_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "name": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "height": pl.Float64,
        "basin_name": pl.String,
        "subbasin_name": pl.String,
        "region_name": pl.String,
        "province_name": pl.String,
        "municipality_name": pl.String,
        "owner": pl.String,
        "maintainer": pl.String,
        "river_gauge_datum_m": pl.Float64,
        "dballe_id": pl.String,
        "dballe_network": pl.String,
        "lon_e5": pl.Int64,
        "lat_e5": pl.Int64,
        "portata_istantanea_network": pl.String,
        "portata_istantanea_frequency": pl.String,
        "water_temperature_dballe_id": pl.String,
        "water_temperature_frequency": pl.String,
    }
)


@dataclass(frozen=True)
class GeneratedItArpaeCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    station_metadata: pl.DataFrame
    source_descriptions: SourceDescriptions
    station_codes: dict[str, dict[str, object]]
    acquisition_provenance: AcquisitionProvenance
    native_table: NativeTable


@dataclass(frozen=True)
class CapturedCatalogueInputs:
    datasets_bytes: bytes
    stations_pages: tuple[bytes, ...]
    rt_stations_bytes: bytes
    rt_archivesummary_bytes: bytes
    portata_istantanea_bytes: bytes
    legal_html_bytes: bytes
    tranges_html_bytes: bytes
    retrieved_at: datetime


def _parse_rfc1123_date(raw: object) -> date | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    return parsedate_to_datetime(raw).astimezone(UTC).date()


def _parse_iso_date(raw: object) -> date | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    return date.fromisoformat(raw[:10])


def _extract_portata_istantanea_sites(raw_bytes: bytes) -> dict[tuple[str, int, int], str]:
    """Return ``(network, lon_e5, lat_e5) -> frequency`` ('PT15M' or 'PT30M') from ``portata_istantanea.json``."""
    by_site: dict[tuple[str, int, int], list[datetime]] = {}
    for line in raw_bytes.decode("utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        key = (str(obj["network"]), int(obj["lon"]), int(obj["lat"]))
        raw_date = obj.get("date")
        if isinstance(raw_date, str):
            ts = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
            by_site.setdefault(key, []).append(ts)
    result: dict[tuple[str, int, int], str] = {}
    for key, times in by_site.items():
        unique_times = sorted(set(times))
        diffs = [int((b - a).total_seconds()) for a, b in zip(unique_times, unique_times[1:], strict=False)]
        mode_s = Counter(diffs).most_common(1)[0][0] if diffs else 0
        if mode_s == 900:
            result[key] = "PT15M"
        elif mode_s == 1800:
            result[key] = "PT30M"
        else:
            result[key] = "unknown"
    return result


def build_catalogue_from_inputs(
    captured: CapturedCatalogueInputs,
    *,
    code_revision: str = "HEAD",
) -> GeneratedItArpaeCatalogue:
    """Build deterministic ``it_arpae`` v3 catalogue tables, metadata, and provenance from captured bytes."""
    eve_stations: list[dict[str, object]] = []
    for page_bytes in captured.stations_pages:
        eve_stations.extend(json.loads(page_bytes.decode("utf-8"))["_items"])

    rt_stations_list: list[dict[str, object]] = json.loads(captured.rt_stations_bytes.decode("utf-8"))
    rt_by_id: dict[str, dict[str, object]] = {str(item["id"]): item for item in rt_stations_list}
    rt_coords: list[tuple[float, float, dict[str, object]]] = []
    for item in rt_stations_list:
        geom = item.get("geometry")
        if isinstance(geom, dict):
            coords = cast("dict[str, object]", geom).get("coordinates")
            if isinstance(coords, list) and len(coords) == 2:
                rt_coords.append((float(cast("float", coords[0])), float(cast("float", coords[1])), item))

    archivesummary: list[dict[str, object]] = json.loads(captured.rt_archivesummary_bytes.decode("utf-8"))
    active_rt_daily_q: dict[str, dict[str, object]] = {
        str(row["station"]): row
        for row in archivesummary
        if row.get("variable") == "0,0,86400/1,-,-,-/B13226" and str(row.get("end") or "") >= "2026-01-01"
    }
    active_rt_wt: dict[str, dict[str, object]] = {
        str(row["station"]): row
        for row in archivesummary
        if row.get("variable") == "254,0,0/1,-,-,-/B13082" and str(row.get("end") or "") >= "2026-01-01"
    }
    # Verified active river water-temperature cadences (30 min on Po mainstem simnpr, 15 min on simnbo canals/rivers).
    wt_freq_by_dballe: dict[str, str] = {
        "-/1055893,4490633/simnpr": "PT30M",
        "-/1160807,4488830/simnpr": "PT30M",
        "-/1160363,4488490/simnbo": "PT15M",
        "-/1254549,4405651/simnbo": "PT15M",
    }

    portata_sites = _extract_portata_istantanea_sites(captured.portata_istantanea_bytes)
    portata_by_coord: dict[tuple[int, int], tuple[str, str]] = {
        (lon_e5, lat_e5): (net, freq) for (net, lon_e5, lat_e5), freq in portata_sites.items()
    }

    hydro_hrefs = set(SPECS_BY_EVE_COLLECTION)
    native_rows: list[dict[str, object]] = []
    sp_rows: list[dict[str, object]] = []
    series_triples: list[tuple[str, str, str | None]] = []
    checked_on = captured.retrieved_at.date()
    matched_portata_keys: set[tuple[str, int, int]] = set()

    for st in eve_stations:
        station_id = str(st["_id"])
        if station_id in EXCLUDED_STATIONS:
            continue
        summaries = [
            sm for sm in cast("list[dict[str, object]]", st.get("summaries") or []) if sm.get("href") in hydro_hrefs
        ]
        if not summaries:
            continue

        geom = cast("dict[str, object]", st["geometry"])
        lon, lat = (
            float(cast("list[float]", geom["coordinates"])[0]),
            float(cast("list[float]", geom["coordinates"])[1]),
        )
        is_annali = any("annali_" in str(sm["href"]) for sm in summaries)

        cands = [
            (abs(rlon - lon) + abs(rlat - lat), rv)
            for rlon, rlat, rv in rt_coords
            if abs(rlon - lon) < 2e-5 and abs(rlat - lat) < 2e-5
        ]
        if not cands:
            raise FatalContractError(f"it_arpae station {station_id!r} failed to match rt_data/stations")
        preferred = [c for c in cands if (c[1].get("network") == "idrtl9") == is_annali]
        rt_match = sorted(preferred or cands, key=lambda x: x[0])[0][1]

        dballe_id = str(rt_match["id"])
        dballe_network = str(rt_match["network"])
        lon_e5 = int(cast("int", rt_match["lon"]))
        lat_e5 = int(cast("int", rt_match["lat"]))

        basin_obj = cast("dict[str, object] | None", rt_match.get("basin"))
        subbasin_obj = cast("dict[str, object] | None", rt_match.get("subbasin"))
        region_obj = cast("dict[str, object] | None", rt_match.get("region"))
        province_obj = cast("dict[str, object] | None", rt_match.get("province"))
        muni_obj = cast("dict[str, object] | None", rt_match.get("municipality"))

        # Check Route B (portata_istantanea.json) match for non-annali telemetry Po stations
        pi_net: str | None = None
        pi_freq: str | None = None
        if not is_annali and (lon_e5, lat_e5) in portata_by_coord:
            cand_net, cand_freq = portata_by_coord[(lon_e5, lat_e5)]
            if cand_net == "simnpr":
                pi_net = cand_net
                pi_freq = cand_freq
                matched_portata_keys.add((cand_net, lon_e5, lat_e5))

        # Check Route C (active B13082 water temperature) match for non-annali telemetry stations
        wt_dballe_id: str | None = None
        wt_freq: str | None = None
        if not is_annali:
            for cand_db_id in active_rt_wt:
                rv_wt = rt_by_id.get(cand_db_id)
                if (
                    rv_wt is not None
                    and int(cast("int", rv_wt["lon"])) == lon_e5
                    and int(cast("int", rv_wt["lat"])) == lat_e5
                ):
                    wt_dballe_id = cand_db_id
                    wt_freq = wt_freq_by_dballe.get(cand_db_id)
                    break

        datum_raw = st.get("river_gauge_datum")
        datum_m = float(datum_raw) if isinstance(datum_raw, (int, float)) and not isinstance(datum_raw, bool) else None
        height_raw = st.get("height")
        height_m = (
            float(height_raw) if isinstance(height_raw, (int, float)) and not isinstance(height_raw, bool) else None
        )

        native_rows.append(
            {
                "station_id": station_id,
                "name": str(st["name"]),
                "latitude": lat,
                "longitude": lon,
                "height": height_m,
                "basin_name": str(basin_obj["name"]) if isinstance(basin_obj, dict) and basin_obj.get("name") else None,
                "subbasin_name": (
                    str(subbasin_obj["name"]) if isinstance(subbasin_obj, dict) and subbasin_obj.get("name") else None
                ),
                "region_name": (
                    str(region_obj["name"]) if isinstance(region_obj, dict) and region_obj.get("name") else None
                ),
                "province_name": (
                    str(province_obj["name"]) if isinstance(province_obj, dict) and province_obj.get("name") else None
                ),
                "municipality_name": (
                    str(muni_obj["name"]) if isinstance(muni_obj, dict) and muni_obj.get("name") else None
                ),
                "owner": str(st["owner"]) if st.get("owner") is not None else None,
                "maintainer": str(st["maintainer"]) if st.get("maintainer") is not None else None,
                "river_gauge_datum_m": datum_m,
                "dballe_id": dballe_id,
                "dballe_network": dballe_network,
                "lon_e5": lon_e5,
                "lat_e5": lat_e5,
                "portata_istantanea_network": pi_net,
                "portata_istantanea_frequency": pi_freq,
                "water_temperature_dballe_id": wt_dballe_id,
                "water_temperature_frequency": wt_freq,
            }
        )

        # Station-product rows for Route A (Eve REST)
        for sm in summaries:
            spec = SPECS_BY_EVE_COLLECTION[str(sm["href"])]
            sp_rows.append(
                {
                    "provider_id": PROVIDER_ID,
                    "station_id": station_id,
                    "product_id": spec.product_id,
                    "availability": "available",
                    "availability_reason": None,
                    "published_record_start_date": _parse_rfc1123_date(sm.get("reftime_start")),
                    "published_record_end_date": _parse_rfc1123_date(sm.get("reftime_end")),
                    "last_catalogue_check": checked_on,
                }
            )
            series_triples.append((station_id, spec.product_id, None))

        # Station-product row for Route C rolling daily Q tail (18 active idrtl9 gauges)
        if is_annali and dballe_id in active_rt_daily_q:
            sp_rows.append(
                {
                    "provider_id": PROVIDER_ID,
                    "station_id": station_id,
                    "product_id": "discharge_daily_mean_realtime",
                    "availability": "available",
                    "availability_reason": "Rolling ~15-day Meteozen rt_data window",
                    "published_record_start_date": None,
                    "published_record_end_date": _parse_iso_date(active_rt_daily_q[dballe_id].get("end")),
                    "last_catalogue_check": checked_on,
                }
            )
            series_triples.append((station_id, "discharge_daily_mean_realtime", None))

        # Station-product row for Route B rolling instantaneous Po Q (3 simnpr gauges)
        if pi_net is not None:
            sp_rows.append(
                {
                    "provider_id": PROVIDER_ID,
                    "station_id": station_id,
                    "product_id": "discharge_subdaily_realtime",
                    "availability": "available",
                    "availability_reason": "Rolling ~10-day portata_istantanea.json window",
                    "published_record_start_date": None,
                    "published_record_end_date": checked_on,
                    "last_catalogue_check": checked_on,
                }
            )
            series_triples.append(
                (station_id, "discharge_subdaily_realtime", pi_freq if pi_freq != "unknown" else None)
            )

        # Station-product row for Route C rolling water temperature B13082 (4 active river gauges)
        if wt_dballe_id is not None:
            sp_rows.append(
                {
                    "provider_id": PROVIDER_ID,
                    "station_id": station_id,
                    "product_id": "water_temperature_subdaily_realtime",
                    "availability": "available",
                    "availability_reason": "Rolling ~15-day Meteozen rt_data window (Kelvin -> degC)",
                    "published_record_start_date": None,
                    "published_record_end_date": _parse_iso_date(active_rt_wt[wt_dballe_id].get("end")),
                    "last_catalogue_check": checked_on,
                }
            )
            series_triples.append((station_id, "water_temperature_subdaily_realtime", wt_freq))

    # Add remaining Route B fidupo Po mainstem gauges using their native DB-All.e station IDs.
    for (net, lon_e5, lat_e5), freq in sorted(portata_sites.items()):
        if (net, lon_e5, lat_e5) in matched_portata_keys:
            continue
        dballe_id = f"-/{lon_e5},{lat_e5}/{net}"
        rv = rt_by_id.get(dballe_id)
        if rv is None:
            raise FatalContractError(f"portata_istantanea.json station {dballe_id!r} absent from rt_data/stations")
        geom = cast("dict[str, object]", rv["geometry"])
        lon, lat = (
            float(cast("list[float]", geom["coordinates"])[0]),
            float(cast("list[float]", geom["coordinates"])[1]),
        )
        basin_obj = cast("dict[str, object] | None", rv.get("basin"))
        subbasin_obj = cast("dict[str, object] | None", rv.get("subbasin"))
        region_obj = cast("dict[str, object] | None", rv.get("region"))
        province_obj = cast("dict[str, object] | None", rv.get("province"))
        muni_obj = cast("dict[str, object] | None", rv.get("municipality"))
        owner_obj = cast("dict[str, object] | None", rv.get("owner"))
        mgr_obj = cast("dict[str, object] | None", rv.get("manager"))
        height_raw = rv.get("height")
        height_m = (
            float(height_raw) if isinstance(height_raw, (int, float)) and not isinstance(height_raw, bool) else None
        )
        native_rows.append(
            {
                "station_id": dballe_id,
                "name": str(rv["name"]),
                "latitude": lat,
                "longitude": lon,
                "height": height_m,
                "basin_name": str(basin_obj["name"]) if isinstance(basin_obj, dict) and basin_obj.get("name") else None,
                "subbasin_name": (
                    str(subbasin_obj["name"]) if isinstance(subbasin_obj, dict) and subbasin_obj.get("name") else None
                ),
                "region_name": (
                    str(region_obj["name"]) if isinstance(region_obj, dict) and region_obj.get("name") else None
                ),
                "province_name": (
                    str(province_obj["name"]) if isinstance(province_obj, dict) and province_obj.get("name") else None
                ),
                "municipality_name": (
                    str(muni_obj["name"]) if isinstance(muni_obj, dict) and muni_obj.get("name") else None
                ),
                "owner": str(owner_obj["name"]) if isinstance(owner_obj, dict) and owner_obj.get("name") else None,
                "maintainer": str(mgr_obj["name"]) if isinstance(mgr_obj, dict) and mgr_obj.get("name") else None,
                "river_gauge_datum_m": None,
                "dballe_id": dballe_id,
                "dballe_network": net,
                "lon_e5": lon_e5,
                "lat_e5": lat_e5,
                "portata_istantanea_network": net,
                "portata_istantanea_frequency": freq,
                "water_temperature_dballe_id": None,
                "water_temperature_frequency": None,
            }
        )
        sp_rows.append(
            {
                "provider_id": PROVIDER_ID,
                "station_id": dballe_id,
                "product_id": "discharge_subdaily_realtime",
                "availability": "available",
                "availability_reason": "Rolling ~10-day portata_istantanea.json window",
                "published_record_start_date": None,
                "published_record_end_date": checked_on,
                "last_catalogue_check": checked_on,
            }
        )
        series_triples.append((dballe_id, "discharge_subdaily_realtime", freq if freq != "unknown" else None))

    native_df = pl.DataFrame(native_rows, schema=NATIVE_STATION_SCHEMA).sort("station_id")
    native_table = stamp_native_table(native_df, RetrievedAt(captured.retrieved_at))

    stations = pl.DataFrame(
        {
            "provider_id": [PROVIDER_ID] * native_df.height,
            "station_id": native_df["station_id"].to_list(),
            "latitude": native_df["latitude"].to_list(),
            "longitude": native_df["longitude"].to_list(),
            "crs": ["EPSG:4326"] * native_df.height,
        },
        schema=STATION_CATALOG_SCHEMA.polars_schema,
    ).sort("station_id")

    enforce_catalogue_origins(ProviderId(PROVIDER_ID), STATION_CATALOGUE_ORIGINS, native_table, stations)

    products = pl.DataFrame(
        [
            product_row(
                PROVIDER_ID,
                spec.product_id,
                product_native_coordinate(spec),
                product_physical_facts(spec),
            )
            for spec in PRODUCT_SPECS
        ],
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    ).sort("product_id")

    station_products = pl.DataFrame(
        sp_rows,
        schema={
            "provider_id": pl.String,
            "station_id": pl.String,
            "product_id": pl.String,
            "availability": AvailabilityDtype,
            "availability_reason": pl.String,
            "published_record_start_date": pl.Date,
            "published_record_end_date": pl.Date,
            "last_catalogue_check": pl.Date,
        },
    ).sort(["station_id", "product_id"])

    provider_info: dict[str, object] = {
        "provider_id": PROVIDER_ID,
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": checked_on.isoformat(),
        "license": VERIFIED_LICENSE,
        "citation": VERIFIED_CITATION,
    }

    validate_catalogue(
        pl.DataFrame([provider_info], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema),
        PROVIDER_INFO_CATALOG_SCHEMA,
        on_issue="raise",
    )
    validate_catalogue(products, PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(stations, STATION_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(station_products, STATION_PRODUCT_CATALOG_SCHEMA, on_issue="raise")

    station_metadata = project_station_metadata(native_table, stations)
    source_descriptions = build_source_descriptions(tuple(series_triples))

    station_codes: dict[str, dict[str, object]] = {}
    for row in native_df.iter_rows(named=True):
        entry: dict[str, object] = {
            "dballe_id": row["dballe_id"],
            "dballe_network": row["dballe_network"],
            "lon_e5": int(row["lon_e5"]),
            "lat_e5": int(row["lat_e5"]),
        }
        if row["river_gauge_datum_m"] is not None:
            entry["river_gauge_datum_m"] = float(row["river_gauge_datum_m"])
        if row["portata_istantanea_network"] is not None:
            entry["portata_istantanea_network"] = row["portata_istantanea_network"]
            entry["portata_istantanea_frequency"] = row["portata_istantanea_frequency"]
        if row["water_temperature_dballe_id"] is not None:
            entry["water_temperature_dballe_id"] = row["water_temperature_dballe_id"]
            entry["water_temperature_frequency"] = row["water_temperature_frequency"]
        station_codes[str(row["station_id"])] = entry

    native_buf = BytesIO()
    native_table.data.write_parquet(native_buf)
    native_bytes = native_buf.getvalue()
    native_identity = NativeTableIdentity(
        location_kind="retained",
        repository_path="maintenance/catalogue/it_arpae/native.parquet",
        revision=code_revision,
        sha256=sha256(native_bytes).hexdigest(),
        byte_size=len(native_bytes),
    )

    station_page_ids = tuple(f"it-arpae-eve-stations-p{idx}" for idx in range(1, len(captured.stations_pages) + 1))
    station_page_urls = tuple(
        EVE_STATIONS_PAGE_URL.format(page=idx) for idx in range(1, len(captured.stations_pages) + 1)
    )

    single_specs = [
        (
            "it-arpae-eve-datasets",
            EVE_DATASETS_URL,
            "application/json",
            captured.datasets_bytes,
            ("source.product.eve_datasets",),
        ),
        (
            "it-arpae-rt-stations",
            RT_STATIONS_URL,
            "application/json",
            captured.rt_stations_bytes,
            ("source.station.rt_data_stations",),
        ),
        (
            "it-arpae-rt-archivesummary",
            RT_ARCHIVESUMMARY_URL,
            "application/json",
            captured.rt_archivesummary_bytes,
            ("source.product.rt_data_timeseries",),
        ),
        (
            "it-arpae-portata-istantanea",
            PORTATA_ISTANTANEA_URL,
            "application/x-ndjson",
            captured.portata_istantanea_bytes,
            ("source.product.portata_istantanea",),
        ),
        (
            "it-arpae-legal-terms",
            LICENSE_URL,
            "text/html",
            captured.legal_html_bytes,
            ("source.provider.license", "source.provider.citation"),
        ),
        (
            "it-arpae-dballe-tranges",
            TRANGES_URL,
            "text/html",
            captured.tranges_html_bytes,
            ("source.product.dballe_tranges",),
        ),
    ]

    acquisitions = (
        AcquisitionRecord(
            acquisition_id="it-arpae-eve-stations",
            method="http_campaign",
            instant_type="retrieval",
            description="Paginated ARPAE OpenData station registry from apps.arpae.it/REST/meteo_opendata_stazioni",
            requested_from=station_page_urls,
            retrieved_at_start=captured.retrieved_at,
            recording_ids=station_page_ids,
        ),
        *(
            AcquisitionRecord(
                acquisition_id=acq_id,
                method="http_request",
                instant_type="retrieval",
                description=f"Official ARPAE-SIMC public response captured from {url}",
                requested_from=(url,),
                retrieved_at_start=captured.retrieved_at,
                recording_ids=(acq_id,),
                material=MaterialIdentity(
                    filename=acq_id,
                    byte_count=len(raw),
                    sha256=sha256(raw).hexdigest(),
                ),
            )
            for acq_id, url, _, raw, _ in single_specs
        ),
    )
    recordings = (
        *(
            RecordingReference(
                recording_id=f"it-arpae-eve-stations-p{idx}",
                repository_path=f"maintenance/catalogue/it_arpae/inputs/eve_stations_p{idx}.json",
                source_url=EVE_STATIONS_PAGE_URL.format(page=idx),
                retrieved_at=captured.retrieved_at,
                sha256=sha256(page_bytes).hexdigest(),
                media_type="application/json",
            )
            for idx, page_bytes in enumerate(captured.stations_pages, start=1)
        ),
        *(
            RecordingReference(
                recording_id=acq_id,
                repository_path=f"maintenance/catalogue/it_arpae/inputs/{acq_id}",
                source_url=url,
                retrieved_at=captured.retrieved_at,
                sha256=sha256(raw).hexdigest(),
                media_type=media_type,
            )
            for acq_id, url, media_type, raw, _ in single_specs
        ),
    )
    source_bindings = (
        FactBinding(
            facts=("source.station.eve_stations",),
            source_id=PROVIDER_ID,
            acquisition_id="it-arpae-eve-stations",
            fact_group="source.station.eve_stations",
        ),
        *(
            FactBinding(
                facts=facts,
                source_id=PROVIDER_ID,
                acquisition_id=acq_id,
                fact_group=acq_id,
            )
            for acq_id, _, _, _, facts in single_specs
        ),
    )
    statements = (
        SourceStatement(
            kind="license",
            exact_text=VERIFIED_LICENSE,
            recording_id="it-arpae-legal-terms",
            fact="source.provider.license",
        ),
        SourceStatement(
            kind="citation",
            exact_text=VERIFIED_CITATION,
            recording_id="it-arpae-legal-terms",
            fact="source.provider.citation",
        ),
    )

    provenance = build_acquisition_provenance(
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )
    return GeneratedItArpaeCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        station_metadata=station_metadata,
        source_descriptions=source_descriptions,
        station_codes=station_codes,
        acquisition_provenance=provenance,
        native_table=native_table,
    )


def write_catalogue(
    catalogue: GeneratedItArpaeCatalogue,
    out_dir: Path | str,
    *,
    code_revision: str = "HEAD",
    archive_revision: str | None = None,
    metadata_fields: tuple[MetadataField, ...] = STATION_METADATA_FIELDS,
) -> None:
    """Publish deterministic v3 ``it_arpae`` catalogue tables, metadata, ``station_codes.json``, and descriptor."""
    native_identity = catalogue.acquisition_provenance.native_table
    assert native_identity is not None and native_identity.byte_size is not None
    arch_rev = archive_revision or code_revision
    build_inputs = CatalogueBuildInputs(
        build=CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision=code_revision,
            repository_path="src/rivretrieve/_internal/providers/it_arpae/generate_catalogue.py",
            symbol="write_catalogue",
        ),
        declarations=tuple(
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision=code_revision,
                repository_path=path,
                symbol=symbol,
            )
            for path, symbol in CATALOGUE_DECLARATIONS
        ),
        inputs=(
            RetainedInputUse(
                reference=ArchiveMemberReference(
                    archive_repository="https://github.com/RivRetrieve/verification-evidence",
                    archive_revision=arch_rev,
                    collection_id="it_arpae-catalogue-native-2026-11-30-v1",
                    manifest_sha256=native_identity.sha256,
                    artifact_id="it-arpae-catalogue-native-parquet",
                    sha256=native_identity.sha256,
                    byte_size=native_identity.byte_size,
                    role="derived_input",
                ),
                usage="native_table",
                facts=(
                    "source.station.eve_stations",
                    "source.station.rt_data_stations",
                ),
            ),
        ),
    )
    files: dict[str, bytes] = {
        "provider.json": (json.dumps(catalogue.provider_info, sort_keys=True, separators=(",", ":")) + "\n").encode()
    }
    for name, frame in (
        ("products", catalogue.products),
        ("stations", catalogue.stations),
        ("station_products", catalogue.station_products),
    ):
        buf = BytesIO()
        frame.write_parquet(buf)
        files[f"{name}.parquet"] = buf.getvalue()

    metadata = build_catalogue_metadata(
        catalogue.acquisition_provenance,
        (STATION_CATALOGUE_ORIGINS,),
        files,
        build_inputs=build_inputs,
        native_table=catalogue.native_table,
        metadata_fields=metadata_fields,
        station_metadata=catalogue.station_metadata,
        metadata_implementation=(
            "src/rivretrieve/_internal/providers/it_arpae/station_metadata.py",
            "project_station_metadata",
        ),
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )
    evidence = parse_catalogue_evidence(
        EvidenceHeader.model_validate_json(metadata["provenance.json"]),
        {filename: metadata[filename] for filename in EVIDENCE_FILENAMES.values()},
    )
    metadata["station_codes.json"] = (
        json.dumps(catalogue.station_codes, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    metadata.pop("croissant.json")
    metadata["croissant.json"] = (
        json.dumps(
            build_catalogue_descriptor(
                evidence,
                (STATION_CATALOGUE_ORIGINS,),
                {**files, **metadata},
                station_metadata_notice=STATION_METADATA_NOTICE,
            ),
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    ).encode("utf-8")

    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    for name, content in {**files, **metadata}.items():
        (output / name).write_bytes(content)


def _fetch_bytes(url: str, policy: PublisherServicePolicy) -> bytes:
    transport = build_publisher_transport(resolve_service_policy(policy, provider_ids=(PROVIDER_ID,)))
    try:
        response = transport.send(TransportRequest(method=HttpMethod.GET, url=url))
    finally:
        close_transport(transport)
    if isinstance(response, TransportFailure):
        raise FatalContractError(f"Failed to fetch {url}: {response}")
    if response.status_code != 200:
        raise FatalContractError(f"Unexpected HTTP {response.status_code} fetching {url}")
    return response.content


def capture_live_inputs(raw_dir: Path | None = None) -> CapturedCatalogueInputs:
    """Capture fresh official ARPAE-SIMC catalogue inputs via policy-bound publisher transports."""
    retrieved_at = datetime.now(UTC)
    docs_policy = PublisherServicePolicy(
        service_id="it_arpae.docs",
        host_origins=("https://www.arpae.it", "https://arpa-simc.github.io"),
        operations=("lookup",),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=1.0,
            max_in_flight=1,
            reason="Polite one-off fetch of ARPAE legal terms and DB-All.e tranges documentation.",
        ),
    )
    datasets_bytes = _fetch_bytes(EVE_DATASETS_URL, _EVE_REST_POLICY)
    pages: list[bytes] = []
    page = 1
    while True:
        page_bytes = _fetch_bytes(EVE_STATIONS_PAGE_URL.format(page=page), _EVE_REST_POLICY)
        pages.append(page_bytes)
        items = json.loads(page_bytes.decode("utf-8"))["_items"]
        if len(items) < 1000:
            break
        page += 1
    rt_stations_bytes = _fetch_bytes(RT_STATIONS_URL, _RT_DATA_POLICY)
    rt_archivesummary_bytes = _fetch_bytes(RT_ARCHIVESUMMARY_URL, _RT_DATA_POLICY)
    portata_istantanea_bytes = _fetch_bytes(PORTATA_ISTANTANEA_URL, _DATI_SIMC_POLICY)
    legal_html_bytes = _fetch_bytes(LICENSE_URL, docs_policy)
    tranges_html_bytes = _fetch_bytes(TRANGES_URL, docs_policy)

    if raw_dir is not None:
        raw_dir.mkdir(parents=True, exist_ok=True)
        (raw_dir / "eve_datasets.json").write_bytes(datasets_bytes)
        for idx, page_bytes in enumerate(pages, start=1):
            (raw_dir / f"eve_stations_p{idx}.json").write_bytes(page_bytes)
        (raw_dir / "rt_stations.json").write_bytes(rt_stations_bytes)
        (raw_dir / "rt_archivesummary.json").write_bytes(rt_archivesummary_bytes)
        (raw_dir / "portata_istantanea.json").write_bytes(portata_istantanea_bytes)
        (raw_dir / "note_legali.html").write_bytes(legal_html_bytes)
        (raw_dir / "dballe_tranges.html").write_bytes(tranges_html_bytes)

    return CapturedCatalogueInputs(
        datasets_bytes=datasets_bytes,
        stations_pages=tuple(pages),
        rt_stations_bytes=rt_stations_bytes,
        rt_archivesummary_bytes=rt_archivesummary_bytes,
        portata_istantanea_bytes=portata_istantanea_bytes,
        legal_html_bytes=legal_html_bytes,
        tranges_html_bytes=tranges_html_bytes,
        retrieved_at=retrieved_at,
    )


def read_captured_inputs(raw_dir: Path, *, retrieved_at: datetime | None = None) -> CapturedCatalogueInputs:
    """Read previously captured ARPAE-SIMC catalogue inputs from ``raw_dir``."""
    pages: list[bytes] = []
    idx = 1
    while (page_path := raw_dir / f"eve_stations_p{idx}.json").exists():
        pages.append(page_path.read_bytes())
        idx += 1
    if not pages:
        raise FatalContractError(f"No eve_stations_p*.json files found in {raw_dir}")
    ts = (
        retrieved_at
        if retrieved_at is not None
        else datetime.fromtimestamp((raw_dir / "eve_datasets.json").stat().st_mtime, tz=UTC)
    )
    return CapturedCatalogueInputs(
        datasets_bytes=(raw_dir / "eve_datasets.json").read_bytes(),
        stations_pages=tuple(pages),
        rt_stations_bytes=(raw_dir / "rt_stations.json").read_bytes(),
        rt_archivesummary_bytes=(raw_dir / "rt_archivesummary.json").read_bytes(),
        portata_istantanea_bytes=(raw_dir / "portata_istantanea.json").read_bytes(),
        legal_html_bytes=(raw_dir / "note_legali.html").read_bytes(),
        tranges_html_bytes=(raw_dir / "dballe_tranges.html").read_bytes(),
        retrieved_at=ts,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build packaged v3 catalogue for it_arpae.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).with_name("catalogue"),
        help="Target packaged catalogue directory.",
    )
    parser.add_argument(
        "--from-raw-dir",
        type=Path,
        default=None,
        help="Read already-captured raw inputs from this directory instead of hitting live services.",
    )
    parser.add_argument(
        "--save-raw-dir",
        type=Path,
        default=None,
        help="Optional directory outside the checkout to retain raw captured inputs.",
    )
    parser.add_argument(
        "--code-revision",
        default="HEAD",
        help="Git revision recorded in catalogue provenance build_inputs.",
    )
    args = parser.parse_args(argv)
    captured = (
        read_captured_inputs(args.from_raw_dir)
        if args.from_raw_dir is not None
        else capture_live_inputs(raw_dir=args.save_raw_dir)
    )
    catalogue = build_catalogue_from_inputs(captured, code_revision=args.code_revision)
    write_catalogue(catalogue, args.out_dir, code_revision=args.code_revision)
    print(
        f"Published it_arpae v3 catalogue to {args.out_dir}: "
        f"{catalogue.stations.height} stations, {catalogue.products.height} products, "
        f"{catalogue.station_products.height} station-products."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
