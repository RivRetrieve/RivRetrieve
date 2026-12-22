"""Offline station catalogue and Format v4 metadata builder for Regione Toscana SIR (``it_sir``)."""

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
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.it_sir.annotations import MISSING_FLAG
from rivretrieve._internal.providers.it_sir.origins import (
    PROVIDER_NAME,
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    SirMixedCoordinateConversion,
    SirMixedCrsConversion,
    build_acquisition_provenance,
)
from rivretrieve._internal.providers.it_sir.series import (
    product_facts,
)
from rivretrieve._internal.providers.it_sir.series import (
    source_descriptions as it_sir_source_descriptions,
)

__all__ = [
    "EXCLUDED_NON_RIVER_IDS",
    "IN_SCOPE_ARCHIVE_IDS",
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "GeneratedItSirCatalogue",
    "ItSirCatalogueSources",
    "ProductSpec",
    "build_catalogue",
    "csv_has_observations",
    "main",
    "parse_census_products",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
    "write_catalogue",
]

PROVIDER_ID = ProviderId("it_sir")

# Twelve non-river hysto=1 stations inside SIR's 263-station REG-TOS + SIM-PI archive inventory:
# 4 marine/harbour, 4 Orbetello Lagoon internal gauges, 3 lakes, 1 karst cave (Equi Grotte).
EXCLUDED_NON_RIVER_IDS: frozenset[str] = frozenset(
    {
        "TOS01005441",  # Portoferraio (Mare)
        "TOS01005981",  # Livorno Mareografo (Mare)
        "TOS02004055",  # Forte dei Marmi (Mare / mareografo)
        "TOS03006000",  # Giglio Porto (harbour)
        "TOS13000007",  # Fibia interna (Orbetello Lagoon)
        "TOS13000008",  # Nassa interna (Orbetello Lagoon)
        "TOS13000009",  # Ansedonia interna (Orbetello Lagoon)
        "TOS13000010",  # Diga (Orbetello Lagoon)
        "TOS02004081",  # Torre del Lago (Lago Massaciuccoli)
        "TOS02004085",  # Padule Massaciuccoli (Lago Massaciuccoli)
        "TOS03004508",  # Sbarchino (Lago di Chiusi)
        "TOS13000016",  # Equi Grotte (karst cave)
    }
)

IN_SCOPE_ARCHIVE_IDS: tuple[str, ...] = ("idro_p", "idro_l", "idro_h12")
ALLOWED_MANAGERS: frozenset[str] = frozenset({"REG-TOS", "SIM-PI"})

_COMUNE_RE = re.compile(r"<b>Com\.</b>\s*([^<]+?)\s*\(([A-Z]{2})\)")
_FIUME_RE = re.compile(r"<b>Fiume</b>\s*([^<]+)")
_QUOTA_RE = re.compile(r"<b>Quota staz\. slm \[m\]</b>\s*([^<]*)")
_GET_DATA_DETAIL_RE = re.compile(r"getDataDetail\('([^']+)'")
_CSV_ROW_RE = re.compile(r"^\d{2}/\d{2}/\d{4};")


@dataclass(frozen=True, slots=True)
class ProductSpec:
    product_id: str
    native_id: str
    listed_col: str
    witnessed_col: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec("discharge_daily", "idro_p", "listed_idro_p", "witnessed_idro_p"),
    ProductSpec("stage_daily", "idro_l", "listed_idro_l", "witnessed_idro_l"),
    ProductSpec("stage_daily_historical", "idro_h12", "listed_idro_h12", "witnessed_idro_h12"),
)

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "name": pl.String,
        "fiume": pl.String,
        "quota": pl.Float64,
        "quota_raw": pl.Float64,
        "sup_kmq": pl.Float64,
        "zero_idrometrico": pl.Float64,
        "comune": pl.String,
        "provincia": pl.String,
        "gc": pl.String,
        "zona": pl.String,
        "wfs_x_epsg3003": pl.Float64,
        "wfs_y_epsg3003": pl.Float64,
        "ajax_lat": pl.Float64,
        "ajax_lon": pl.Float64,
        "listed_idro_p": pl.Boolean,
        "listed_idro_l": pl.Boolean,
        "listed_idro_h12": pl.Boolean,
        "witnessed_idro_p": pl.Boolean,
        "witnessed_idro_l": pl.Boolean,
        "witnessed_idro_h12": pl.Boolean,
    }
)


@dataclass(frozen=True, slots=True)
class GeneratedItSirCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


@dataclass(frozen=True, slots=True)
class ItSirCatalogueSources:
    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


def parse_census_products(stazione_full_bytes: bytes, legend_bytes: bytes | None) -> frozenset[str]:
    """Extract the in-scope SIR archive product codes listed in ``stazione_full.php`` and ``LEGEND=1``."""
    found: set[str] = set()
    full_text = stazione_full_bytes.decode("utf-8", errors="replace")
    for match in _GET_DATA_DETAIL_RE.findall(full_text):
        found.add(match.strip())
    if legend_bytes is not None:
        legend_text = legend_bytes.decode("utf-8", errors="replace")
        for match in _GET_DATA_DETAIL_RE.findall(legend_text):
            found.add(match.strip())
    return frozenset(p for p in found if p in IN_SCOPE_ARCHIVE_IDS)


def csv_has_observations(raw_bytes: bytes) -> bool:
    """Return True iff a SIR archive CSV contains at least one measured observation row.

    Rows flagged ``@`` (*dato mancante*) are excluded even when a numeric value string is present.
    """
    text = raw_bytes.decode("utf-8", errors="replace")
    lines = text.splitlines()
    header_idx: int | None = None
    for idx, line in enumerate(lines):
        if line.startswith('"gg/mm/aaaa";'):
            header_idx = idx
            break
    if header_idx is None:
        raise FatalContractError("it_sir CSV witness missing expected '\"gg/mm/aaaa\";' table header")
    for line in lines[header_idx + 1 :]:
        if not _CSV_ROW_RE.match(line):
            continue
        parts = line.split(";")
        if len(parts) < 2 or not parts[1].strip():
            continue
        flag = parts[2].strip() if len(parts) >= 3 else ""
        if flag == MISSING_FLAG:
            continue
        return True
    return False


def _decode_ajax_json(raw_bytes: bytes, *, label: str) -> list[dict[str, object]]:
    # ajax_stations.php can emit raw Windows-1252 bytes (e.g. 0xf2 -> ò, 0x92 -> ’) despite application/json header.
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = raw_bytes.decode("cp1252")
    payload = json.loads(text)
    if not isinstance(payload, dict) or not isinstance(payload.get("features"), list):
        raise FatalContractError(f"it_sir {label} must contain a JSON object with a 'features' list")
    return cast("list[dict[str, object]]", payload["features"])


def _optional_finite_float(value: object, *, label: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise FatalContractError(f"it_sir {label} must be finite numeric or null, got {value!r}")
    return float(value)


def _optional_trimmed_str(value: object, *, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise FatalContractError(f"it_sir {label} must be string or null, got {value!r}")
    trimmed = value.strip()
    return trimmed or None


def _parse_description(description: str, *, station_id: str) -> tuple[str, str, str | None, float | None, float | None]:
    com_match = _COMUNE_RE.search(description)
    if com_match is None:
        raise FatalContractError(f"it_sir station {station_id} description missing municipality/province")
    comune = com_match.group(1).strip()
    provincia = com_match.group(2).strip()

    fiume_match = _FIUME_RE.search(description)
    fiume = fiume_match.group(1).strip() if fiume_match and fiume_match.group(1).strip() else None

    quota_match = _QUOTA_RE.search(description)
    quota_str = quota_match.group(1).strip() if quota_match else ""
    if quota_str:
        quota_val = float(quota_str.replace(",", "."))
        if not math.isfinite(quota_val):
            raise FatalContractError(f"it_sir station {station_id} quota must be finite, got {quota_str!r}")
        quota_raw: float | None = quota_val
        # Mask missing-elevation sentinel 0.0 to null while preserving negative coastal-plain elevations.
        quota: float | None = None if quota_raw == 0.0 else quota_raw
    else:
        quota_raw = None
        quota = None
    return comune, provincia, fiume, quota, quota_raw


def station_native_table(
    ajax_sir_bytes: bytes,
    ajax_trad_bytes: bytes,
    wfs_idrometri_payload: Mapping[str, object],
    wfs_bacini_payload: Mapping[str, object],
    *,
    census_products: Mapping[str, frozenset[str]],
    witnessed_nonempty: set[tuple[str, str]] | frozenset[tuple[str, str]],
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the deterministic ``it_sir`` native table from retained Step 1 and Step 2 originals."""
    sir_features = _decode_ajax_json(ajax_sir_bytes, label="ajax_stations_idro_sir.json")
    trad_features = _decode_ajax_json(ajax_trad_bytes, label="ajax_stations_idro_trad.json")

    sir_by_id = {str(f["id"]): f for f in sir_features}
    trad_by_id = {str(f["id"]): f for f in trad_features}
    if len(sir_by_id) != len(sir_features) or len(trad_by_id) != len(trad_features):
        raise FatalContractError("it_sir ajax station inventory contains duplicate station IDs")
    if overlap := set(sir_by_id) & set(trad_by_id):
        raise FatalContractError(f"it_sir automatic and traditional inventories overlap: {sorted(overlap)}")

    combined = {**sir_by_id, **trad_by_id}
    for sid, feat in combined.items():
        manager = str(feat.get("manager") or "").strip()
        if manager not in ALLOWED_MANAGERS:
            raise FatalContractError(f"it_sir inventory contains non-SIR manager {manager!r} on station {sid!r}")
    kept_ids = sorted(
        sid for sid, feat in combined.items() if feat.get("hysto") == 1 and sid not in EXCLUDED_NON_RIVER_IDS
    )
    if not kept_ids:
        raise FatalContractError("it_sir retained inventories produced zero kept river stations")

    if missing_census := set(kept_ids) - set(census_products):
        raise FatalContractError(f"it_sir census missing kept stations: {sorted(missing_census)[:10]}")

    # Validate observation witnesses belong to kept stations and listed census products
    for sid, archive_id in sorted(witnessed_nonempty):
        if archive_id not in IN_SCOPE_ARCHIVE_IDS:
            raise FatalContractError(f"Unsupported it_sir witness archive product {archive_id!r}")
        if sid not in census_products or archive_id not in census_products[sid]:
            raise FatalContractError(f"it_sir witness ({sid}, {archive_id}) absent from station census")

    wfs_idro_feats = cast("list[dict[str, object]]", wfs_idrometri_payload.get("features", []))
    wfs_by_id: dict[str, dict[str, object]] = {}
    for feat in wfs_idro_feats:
        props = cast("dict[str, object]", feat["properties"])
        sid = str(props["id_stazione"])
        if sid in wfs_by_id:
            raise FatalContractError(f"it_sir WFS geo:cf_idrometri duplicates station {sid!r}")
        wfs_by_id[sid] = feat

    wfs_bacini_feats = cast("list[dict[str, object]]", wfs_bacini_payload.get("features", []))
    bacini_by_id: dict[str, float] = {}
    for feat in wfs_bacini_feats:
        props = cast("dict[str, object]", feat["properties"])
        sid = str(props["id_stazion"])
        if sid in bacini_by_id:
            raise FatalContractError(f"it_sir WFS geo:cf_bacini_sottesi_2022 duplicates id_stazion {sid!r}")
        area = _optional_finite_float(props.get("sup_kmq"), label=f"bacini[{sid}].sup_kmq")
        if area is not None:
            bacini_by_id[sid] = area

    rows: list[dict[str, object]] = []
    for sid in kept_ids:
        feat = combined[sid]
        name = str(feat["name"]).strip()
        if not name:
            raise FatalContractError(f"it_sir station {sid} has blank name")
        desc = str(feat.get("description") or "")
        comune, provincia, fiume, quota, quota_raw = _parse_description(desc, station_id=sid)

        ajax_lat = _optional_finite_float(feat.get("lat"), label=f"ajax[{sid}].lat")
        ajax_lon = _optional_finite_float(feat.get("lon"), label=f"ajax[{sid}].lon")

        wfs_feat = wfs_by_id.get(sid)
        if wfs_feat is not None:
            geom = cast("dict[str, object]", wfs_feat["geometry"])
            coords = cast("list[object]", geom["coordinates"])
            wfs_x = _optional_finite_float(coords[0], label=f"wfs[{sid}].x")
            wfs_y = _optional_finite_float(coords[1], label=f"wfs[{sid}].y")
            wprops = cast("dict[str, object]", wfs_feat["properties"])
            wfs_name = _optional_trimmed_str(wprops.get("nome"), label=f"wfs[{sid}].nome")
            if wfs_name is not None and wfs_name != name:
                raise FatalContractError(f"it_sir WFS/AJAX name mismatch on {sid!r}: {wfs_name!r} != {name!r}")
            wfs_comune = _optional_trimmed_str(wprops.get("comune"), label=f"wfs[{sid}].comune")
            if wfs_comune is not None and wfs_comune != comune:
                raise FatalContractError(f"it_sir WFS/AJAX comune mismatch on {sid!r}: {wfs_comune!r} != {comune!r}")
            wfs_prov = _optional_trimmed_str(wprops.get("provincia"), label=f"wfs[{sid}].provincia")
            if wfs_prov is not None and wfs_prov != provincia:
                raise FatalContractError(
                    f"it_sir WFS/AJAX provincia mismatch on {sid!r}: {wfs_prov!r} != {provincia!r}"
                )
            zero_idr = _optional_finite_float(wprops.get("zero_idrometrico"), label=f"wfs[{sid}].zero_idrometrico")
            gc = _optional_trimmed_str(wprops.get("gc"), label=f"wfs[{sid}].gc")
            zona = _optional_trimmed_str(wprops.get("zona"), label=f"wfs[{sid}].zona")
        else:
            wfs_x = None
            wfs_y = None
            zero_idr = None
            gc = None
            zona = None

        sup_kmq = bacini_by_id.get(sid)
        listed = census_products[sid]

        rows.append(
            {
                "station_id": sid,
                "name": name,
                "fiume": fiume,
                "quota": quota,
                "quota_raw": quota_raw,
                "sup_kmq": sup_kmq,
                "zero_idrometrico": zero_idr,
                "comune": comune,
                "provincia": provincia,
                "gc": gc,
                "zona": zona,
                "wfs_x_epsg3003": wfs_x,
                "wfs_y_epsg3003": wfs_y,
                "ajax_lat": ajax_lat,
                "ajax_lon": ajax_lon,
                "listed_idro_p": "idro_p" in listed,
                "listed_idro_l": "idro_l" in listed,
                "listed_idro_h12": "idro_h12" in listed,
                "witnessed_idro_p": (sid, "idro_p") in witnessed_nonempty,
                "witnessed_idro_l": (sid, "idro_l") in witnessed_nonempty,
                "witnessed_idro_h12": (sid, "idro_h12") in witnessed_nonempty,
            }
        )

    df = pl.DataFrame(rows, schema=NATIVE_SOURCE_SCHEMA)
    return stamp_native_table(df, retrieved_at=retrieved_at)


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations = STATION_CATALOGUE_ORIGINS,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedItSirCatalogue:
    """Build canonical Format v4 ``it_sir`` catalogue tables from the verified native table."""
    coord_conv = SirMixedCoordinateConversion()
    crs_conv = SirMixedCrsConversion()
    x_col = NativeColumn("wfs_x_epsg3003")
    y_col = NativeColumn("wfs_y_epsg3003")

    station_rows: list[dict[str, object]] = []
    sp_rows: list[dict[str, object]] = []
    for row in native_table.data.to_dicts():
        sid = str(row["station_id"])
        station_rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": sid,
                "latitude": coord_conv.apply("latitude", y_col, row),
                "longitude": coord_conv.apply("longitude", x_col, row),
                "crs": crs_conv.apply("crs", x_col, row),
            }
        )
        for spec in PRODUCT_SPECS:
            if not row[spec.listed_col]:
                continue
            if row[spec.witnessed_col]:
                availability = "available"
                reason = f"Empirical non-empty SIR {spec.native_id} CSV observation witness retained"
            else:
                availability = "unknown"
                reason = (
                    f"Listed in SIR archive metadata census ({spec.native_id}); "
                    "non-empty observation rows not yet witnessed"
                )
            sp_rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": sid,
                    "product_id": spec.product_id,
                    "availability": availability,
                    "availability_reason": reason,
                    "published_record_start_date": None,
                    "published_record_end_date": None,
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
                product_facts(spec.product_id),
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

    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)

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

    source_descriptions = it_sir_source_descriptions()
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )

    return GeneratedItSirCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def write_catalogue(
    catalogue: GeneratedItSirCatalogue,
    destination: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: Sequence[StationMetadataField] = STATION_METADATA_FIELDS,
) -> None:
    """Publish verified Format v4 ``it_sir`` catalogue artifacts to ``destination``."""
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
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label="it_sir"),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    ajax_sir_bytes: bytes | None = None
    ajax_trad_bytes: bytes | None = None
    wfs_idrometri: dict[str, object] | None = None
    wfs_bacini: dict[str, object] | None = None
    retrieved_at: RetrievedAt | None = None

    allowed_support_kinds = frozenset(
        {
            "terms_licenze",
            "doc_strati_gis",
            "doc_consistenza_rete",
            "doc_criteri_validazione",
            "monitoraggio_stazioni",
            "excl_idro_l_15_form",
            "wfs_describe_idrometri",
            "wfs_describe_bacini",
            "opentoscana_idrometri",
            "opentoscana_zone_allerta",
            "legend_idro_p",
            "legend_idro_l",
            "legend_idro_h12",
            "witness_hysto0_full",
            "witness_hysto0_csv",
            "series_doc_annali_idrologici",
            "series_view_idro_h12",
            "series_view_idro_p_legacy_a",
            "series_view_idro_l_anomalous",
            "series_witness_idro_p",
            "series_witness_idro_l",
            "series_witness_idro_h12",
            "series_witness_idro_h12_empty",
        }
    )

    for cap in captures:
        kind = str(cap["kind"])
        rec = RecordingReference.model_validate(cap["recording"])
        if rec.repository_path != cap["body"]:
            raise FatalContractError(f"it_sir selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label="it_sir original",
        )
        recordings.append(rec)
        if kind == "ajax_idro_sir":
            ajax_sir_bytes = body_bytes
            retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind == "ajax_idro_trad":
            ajax_trad_bytes = body_bytes
        elif kind == "wfs_cf_idrometri":
            wfs_idrometri = cast("dict[str, object]", json.loads(body_bytes))
        elif kind == "wfs_cf_bacini_sottesi_2022":
            wfs_bacini = cast("dict[str, object]", json.loads(body_bytes))
        elif kind not in allowed_support_kinds:
            raise FatalContractError(f"Unsupported it_sir capture kind {kind!r}")

    if (
        retrieved_at is None
        or ajax_sir_bytes is None
        or ajax_trad_bytes is None
        or wfs_idrometri is None
        or wfs_bacini is None
    ):
        raise FatalContractError("it_sir selection missing required AJAX or WFS station captures")

    census_dir = cast("str", selection["census_root"])
    census_entries = cast("list[dict[str, object]]", selection["census_stations"])
    census_products: dict[str, frozenset[str]] = {}
    for entry in census_entries:
        sid = str(entry["station_id"])
        full_rel = f"{census_dir}/{entry['stazione_full']}"
        full_bytes = read_verified_input_bytes(
            evidence_root, full_rel, input_receipt=input_receipt, label=f"it_sir census full {sid}"
        )
        legend_name = entry.get("legend")
        if isinstance(legend_name, str) and legend_name:
            legend_rel = f"{census_dir}/{legend_name}"
            legend_bytes: bytes | None = read_verified_input_bytes(
                evidence_root, legend_rel, input_receipt=input_receipt, label=f"it_sir census legend {sid}"
            )
        else:
            legend_bytes = None
        census_products[sid] = parse_census_products(full_bytes, legend_bytes)

    witnesses = cast("list[dict[str, object]]", selection.get("observation_witnesses", []))
    witnessed_nonempty: set[tuple[str, str]] = set()
    for item in witnesses:
        sid = str(item["station_id"])
        archive_id = str(item["archive_id"])
        if archive_id not in IN_SCOPE_ARCHIVE_IDS:
            raise FatalContractError(f"Unsupported it_sir witness archive_id {archive_id!r}")
        raw = read_verified_input_bytes(
            evidence_root,
            str(item["body"]),
            input_receipt=input_receipt,
            label=f"it_sir observation witness {archive_id}/{sid}",
        )
        if csv_has_observations(raw):
            witnessed_nonempty.add((sid, archive_id))

    native = station_native_table(
        ajax_sir_bytes,
        ajax_trad_bytes,
        wfs_idrometri,
        wfs_bacini,
        census_products=census_products,
        witnessed_nonempty=witnessed_nonempty,
        retrieved_at=retrieved_at,
    )
    return selection, tuple(recordings), native


def read_native_sources(
    evidence_root: Path,
    *,
    selection_path: str = "maintenance/catalogue/it_sir/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> NativeTable:
    """Reconstruct ``it_sir``'s derived native table strictly from retained originals."""
    _, _, native = _read_selection_and_originals(
        evidence_root, selection_path=selection_path, input_receipt=input_receipt
    )
    return native


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str = "maintenance/catalogue/it_sir/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> ItSirCatalogueSources:
    """Verify retained native table parity against selected originals and construct provenance."""
    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"it_sir required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("it_sir retained native table differs from selected original reconstruction")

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
    return ItSirCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``it_sir`` captures, census files, and observation witnesses with their facts."""
    supporting = selected_supporting_inputs_from_captures(
        provenance,
        cast("list[dict[str, object]]", selection["captures"]),
        require_receipt=False,
    )
    census_dir = selection.get("census_root")
    census_entries = selection.get("census_stations")
    if isinstance(census_dir, str) and isinstance(census_entries, list):
        for raw_entry in census_entries:
            if isinstance(raw_entry, dict):
                entry = cast("dict[str, object]", raw_entry)
                full_name = entry.get("stazione_full")
                if isinstance(full_name, str) and full_name:
                    supporting[f"{census_dir}/{full_name}"] = ("source.station_product.census",)
                leg_name = entry.get("legend")
                if isinstance(leg_name, str) and leg_name:
                    supporting[f"{census_dir}/{leg_name}"] = ("source.station_product.census",)
    witnesses = selection.get("observation_witnesses")
    if isinstance(witnesses, list):
        for raw_witness in witnesses:
            if isinstance(raw_witness, dict):
                witness = cast("dict[str, object]", raw_witness)
                body_path = witness.get("body")
                if isinstance(body_path, str):
                    supporting[body_path] = ("source.station_product.observation_witnesses",)
    return dict(sorted(supporting.items()))


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``it_sir`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/it_sir/official/selection.json")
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
        raise FatalContractError("it_sir catalogue publication requires explicit --build-inputs")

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
