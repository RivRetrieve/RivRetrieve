"""Offline station catalogue and Format v4 metadata builder for Regione Umbria (``it_umbria``)."""

from __future__ import annotations

import csv
import io
import math
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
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
    read_original_recording,
    read_selection_document,
    selected_supporting_inputs_from_captures,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, read_native_table, stamp_native_table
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
from rivretrieve._internal.issues import FatalContractError

from .origins import (
    CRS_CONVERSION,
    LAT_CONVERSION,
    LON_CONVERSION,
    PROVIDER_NAME,
    STATION_CATALOGUE_ORIGINS,
    build_acquisition_provenance,
)
from .plugin import PROVIDER_ID
from .series import SERIES_SPECS, SeriesSpec, product_facts
from .series import source_descriptions as it_umbria_source_descriptions

__all__ = [
    "EXCLUDED_NON_RIVER_IDS",
    "NATIVE_SOURCE_SCHEMA",
    "PRODUCT_SPECS",
    "GeneratedItUmbriaCatalogue",
    "ItUmbriaCatalogueSources",
    "build_catalogue",
    "main",
    "read_catalogue_sources",
    "read_native_sources",
    "selected_supporting_inputs",
    "station_native_table",
]

# Five verified non-river stage-only stations inside livello-storico:
# 3 Lake Trasimeno gauges, 1 hydroelectric diversion canal/tunnel, 1 flood-retention basin.
EXCLUDED_NON_RIVER_IDS: frozenset[str] = frozenset(
    {
        "74200",   # Polvese 1 (Isola Polvese pier, Lake Trasimeno)
        "75000",   # S.Savino (Lake Trasimeno shoreline)
        "485300",  # Monte del Lago (Lake Trasimeno shoreline)
        "151800",  # Canale Medio Nera (hydroelectric diversion canal/tunnel)
        "407200",  # Cassa Molino di Bagni (flood-retention basin)
    }
)

PRODUCT_SPECS: tuple[SeriesSpec, ...] = SERIES_SPECS

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "NOME_STAZIONE": pl.String,
        "COMUNE": pl.String,
        "PROVINCIA": pl.String,
        "LOCALITA": pl.String,
        "LATITUDINE": pl.Float64,
        "LONGITUDINE": pl.Float64,
        "has_portata": pl.Boolean,
        "has_livello": pl.Boolean,
    }
)


@dataclass(frozen=True, slots=True)
class ItUmbriaCatalogueSources:
    """Verified offline inputs needed to build the ``it_umbria`` catalogue."""

    native_table: NativeTable
    provenance: AcquisitionProvenance
    checked_on: date


@dataclass(frozen=True, slots=True)
class GeneratedItUmbriaCatalogue:
    """In-memory canonical Format v4 ``it_umbria`` catalogue components."""

    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions


def _read_single_csv_from_zip(zip_bytes: bytes, *, label: str) -> list[dict[str, str]]:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = [info.filename for info in zf.infolist() if not info.is_dir()]
        if len(names) != 1:
            raise FatalContractError(f"{label}: expected 1 CSV member inside ZIP, found {names!r}")
        raw = zf.read(names[0])
    text = raw.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def _parse_finite_float(raw: str, *, label: str) -> float:
    try:
        value = float(raw.strip())
    except ValueError as err:
        raise FatalContractError(f"{label}: non-numeric coordinate {raw!r}") from err
    if not math.isfinite(value):
        raise FatalContractError(f"{label}: non-finite coordinate {raw!r}")
    return value


def _extract_zip_stations(
    zip_bytes: bytes, *, label: str
) -> dict[str, tuple[str, str, float, float]]:
    rows = _read_single_csv_from_zip(zip_bytes, label=label)
    stations: dict[str, tuple[str, str, float, float]] = {}
    for row in rows:
        sid = row["ID_STAZIONE"].strip()
        if not sid:
            raise FatalContractError(f"{label}: blank ID_STAZIONE")
        name = row["NOME_STAZIONE"].strip()
        comune = row["COMUNE"].strip()
        lat = _parse_finite_float(row["LATITUDINE"], label=f"{label}:{sid}:LATITUDINE")
        lon = _parse_finite_float(row["LONGITUDINE"], label=f"{label}:{sid}:LONGITUDINE")
        entry = (name, comune, lat, lon)
        existing = stations.get(sid)
        if existing is not None and existing != entry:
            raise FatalContractError(
                f"{label}: conflicting station metadata for {sid!r}: {existing!r} vs {entry!r}"
            )
        stations[sid] = entry
    return stations


def _parse_elenco_stazioni(csv_bytes: bytes) -> dict[str, dict[str, str]]:
    text = csv_bytes.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    by_id: dict[str, dict[str, str]] = {}
    for row in rows:
        sid = row["ID_STAZIONE"].strip()
        if not sid:
            raise FatalContractError("Elenco Stazioni contains blank ID_STAZIONE")
        if sid in by_id:
            raise FatalContractError(f"Duplicate ID_STAZIONE {sid!r} in Elenco Stazioni")
        by_id[sid] = row
    return by_id


def station_native_table(
    portata_zip_bytes: bytes,
    livello_zip_bytes: bytes,
    elenco_stazioni_bytes: bytes,
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the deterministic Step 2 native table from verified daily storico ZIPs and Elenco Stazioni."""
    portata_stations = _extract_zip_stations(portata_zip_bytes, label="portata_storico")
    livello_stations = _extract_zip_stations(livello_zip_bytes, label="livello_storico")
    elenco_by_id = _parse_elenco_stazioni(elenco_stazioni_bytes)

    all_ids = set(portata_stations) | set(livello_stations)
    for sid in sorted(all_ids, key=int):
        if (
            sid in portata_stations
            and sid in livello_stations
            and portata_stations[sid] != livello_stations[sid]
        ):
            raise FatalContractError(
                f"it_umbria station {sid!r} disagrees between portata and livello ZIPs: "
                f"{portata_stations[sid]!r} vs {livello_stations[sid]!r}"
            )

    kept_rows: list[dict[str, object]] = []
    for sid in sorted(all_ids, key=int):
        if sid in EXCLUDED_NON_RIVER_IDS:
            if sid in portata_stations:
                raise FatalContractError(f"Excluded non-river station {sid!r} unexpectedly has discharge")
            continue
        name, comune, lat, lon = livello_stations.get(sid) or portata_stations[sid]
        reg = elenco_by_id.get(sid)
        provincia: str | None = None
        localita: str | None = None
        if reg is not None:
            reg_name = reg["NOME_STAZIONE"].strip()
            if reg_name != name:
                raise FatalContractError(
                    f"it_umbria station {sid!r} name mismatch: ZIP {name!r} vs Elenco Stazioni {reg_name!r}"
                )
            reg_lat = _parse_finite_float(reg["LAT"], label=f"elenco_stazioni:{sid}:LAT")
            reg_lon = _parse_finite_float(reg["LON"], label=f"elenco_stazioni:{sid}:LON")
            if reg_lat != lat or reg_lon != lon:
                raise FatalContractError(
                    f"it_umbria station {sid!r} coordinate mismatch: ZIP ({lat}, {lon}) "
                    f"vs Elenco Stazioni ({reg_lat}, {reg_lon})"
                )
            raw_prov = reg["PROVINCIA"].strip()
            provincia = raw_prov if raw_prov else None
            raw_loc = reg["LOCALITA"].strip()
            localita = raw_loc if raw_loc else None

        kept_rows.append(
            {
                "station_id": sid,
                "NOME_STAZIONE": name,
                "COMUNE": comune,
                "PROVINCIA": provincia,
                "LOCALITA": localita,
                "LATITUDINE": lat,
                "LONGITUDINE": lon,
                "has_portata": sid in portata_stations,
                "has_livello": sid in livello_stations,
            }
        )

    df = pl.DataFrame(kept_rows, schema=NATIVE_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(df, retrieved_at=retrieved_at)


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations = STATION_CATALOGUE_ORIGINS,
    *,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedItUmbriaCatalogue:
    """Build canonical Format v4 ``it_umbria`` catalogue tables from the verified native table."""
    lat_col = NativeColumn("LATITUDINE")
    lon_col = NativeColumn("LONGITUDINE")

    station_rows: list[dict[str, object]] = []
    sp_rows: list[dict[str, object]] = []
    for row in native_table.data.to_dicts():
        sid = str(row["station_id"])
        station_rows.append(
            {
                "provider_id": str(PROVIDER_ID),
                "station_id": sid,
                "latitude": LAT_CONVERSION.apply("latitude", lat_col, row),
                "longitude": LON_CONVERSION.apply("longitude", lon_col, row),
                "crs": CRS_CONVERSION.apply("crs", lat_col, row),
            }
        )
        for spec in PRODUCT_SPECS:
            present = bool(row["has_portata"]) if spec.quantity == "discharge" else bool(row["has_livello"])
            if not present:
                continue
            archive_name = "portata-storico" if spec.quantity == "discharge" else "livello-storico"
            sp_rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": sid,
                    "product_id": spec.product_id,
                    "availability": "available",
                    "availability_reason": (
                        f"Empirical daily rows retained in Regione Umbria {archive_name} ZIP archive "
                        f"({spec.value_column})"
                    ),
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

    source_descriptions = it_umbria_source_descriptions()
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )

    return GeneratedItUmbriaCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
    )


def _read_selection_and_originals(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = cast(
        "dict[str, object]",
        read_selection_document(evidence_root, selection_path, input_receipt=input_receipt, label=str(PROVIDER_ID)),
    )
    captures = cast("list[dict[str, object]]", selection["captures"])

    recordings: list[RecordingReference] = []
    portata_zip_bytes: bytes | None = None
    livello_zip_bytes: bytes | None = None
    elenco_stazioni_bytes: bytes | None = None
    retrieved_at: RetrievedAt | None = None

    allowed_support_kinds = frozenset(
        {
            "terms_notelegali",
            "ckan_portata_storico",
            "ckan_livello_storico",
            "ckan_sir_stazioni_meteo",
            "tracciato_portata",
            "tracciato_livello",
            "tracciato_stazioni",
            "elenco_sensori",
            "sir_stazioni_meteo_rdf",
            "sir_stazioni_meteo_kml",
        }
    )

    for cap in captures:
        kind = str(cap["kind"])
        rec = RecordingReference.model_validate(cap["recording"])
        if rec.repository_path != cap["body"]:
            raise FatalContractError(f"it_umbria selected body disagrees with recording identity for {kind!r}")
        body_bytes = read_original_recording(
            evidence_root,
            rec,
            input_receipt=input_receipt,
            label=f"{PROVIDER_ID} original",
        )
        recordings.append(rec)
        if kind == "portata_storico_daily_zip":
            portata_zip_bytes = body_bytes
            retrieved_at = RetrievedAt(rec.retrieved_at)
        elif kind == "livello_storico_daily_zip":
            livello_zip_bytes = body_bytes
        elif kind == "elenco_stazioni":
            elenco_stazioni_bytes = body_bytes
        elif kind not in allowed_support_kinds:
            raise FatalContractError(f"Unsupported it_umbria capture kind {kind!r}")

    if (
        retrieved_at is None
        or portata_zip_bytes is None
        or livello_zip_bytes is None
        or elenco_stazioni_bytes is None
    ):
        raise FatalContractError("it_umbria selection missing required storico ZIP or Elenco Stazioni captures")

    native = station_native_table(
        portata_zip_bytes,
        livello_zip_bytes,
        elenco_stazioni_bytes,
        retrieved_at=retrieved_at,
    )
    return selection, tuple(recordings), native


def read_native_sources(
    evidence_root: Path,
    *,
    selection_path: str = f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> NativeTable:
    """Reconstruct ``it_umbria``'s derived native table strictly from retained originals."""
    _, _, native = _read_selection_and_originals(
        evidence_root, selection_path=selection_path, input_receipt=input_receipt
    )
    return native


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str = f"maintenance/catalogue/{PROVIDER_ID}/official/selection.json",
    input_receipt: RetainedInputReceipt,
) -> ItUmbriaCatalogueSources:
    """Verify retained native table parity against selected originals and construct provenance."""
    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"it_umbria required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("it_umbria retained native table differs from selected original reconstruction")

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
    return ItUmbriaCatalogueSources(native_table=native, provenance=provenance, checked_on=checked_on)


def selected_supporting_inputs(
    provenance: AcquisitionProvenance, selection: dict[str, object]
) -> dict[str, tuple[str, ...]]:
    """Associate selected ``it_umbria`` captures with their provenance source facts."""
    return dict(
        sorted(
            selected_supporting_inputs_from_captures(
                provenance,
                cast("list[dict[str, object]]", selection["captures"]),
                require_receipt=False,
            ).items()
        )
    )


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``it_umbria`` catalogue outside source checkouts."""
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    return run_catalogue_cli(CATALOGUE_PLUGIN, argv)


if __name__ == "__main__":
    raise SystemExit(main())
