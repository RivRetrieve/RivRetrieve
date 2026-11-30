"""Offline catalogue transformations for Bulgaria NIMH (``bg_nimh``).

Parses NIMH's 2025 Hydrometric Station Register PDF (``Registar_XMC_NIMH_2025.pdf``)
via ``pypdf`` X-coordinate column extraction and cross-checks its 68 operational
(``оперативна``) stations against ``rekiDataConstB.txt`` (1-to-1 bijection).
"""

from __future__ import annotations

import csv
import io
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from typing import cast

import polars as pl
from pypdf import PdfReader

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    RecordingReference,
    RetainedInputReceipt,
    verified_source_terms,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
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
from rivretrieve._internal.providers.bg_nimh.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
)
from rivretrieve._internal.providers.bg_nimh.series import (
    DIVERSION_CANAL_STATIONS,
    PRODUCT_SPECS,
    physical_facts,
    source_description,
    validate_station_id,
)

PROVIDER_ID = ProviderId("bg_nimh")
PROVIDER_NAME = "National Institute of Meteorology and Hydrology of Bulgaria (NIMH)"
AVAILABILITY_REASON = (
    "Operational NIMH gauge published in daily WEB_stations_HYDRO{YYYYMMDD}.csv "
    "(rolling current month plus 3 prior calendar months)"
)

# Latin lookalikes appearing in Cyrillic text cells of Registar_XMC_NIMH_2025.pdf
# (e.g. 'oперативна', 'c.Пaвел баня', 'Tунджа'). Never applied to ASCII WFD codes.
_HOMOGLYPH_TO_CYRILLIC = str.maketrans("oOcaATeEpPxX", "оОсаАТеЕрРхХ")

STATION_SOURCE_SCHEMA = pl.Schema(
    {
        "station_id": pl.String,
        "legacy_station_id": pl.String,
        "river_name": pl.String,
        "station_name": pl.String,
        "basin_district": pl.String,
        "wfd_water_body_id": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "regime": pl.String,
        "stage_measurement_frequency": pl.String,
        "is_canal": pl.Boolean,
    }
)
STAMPED_STATION_SCHEMA = pl.Schema({**STATION_SOURCE_SCHEMA, "retrieved_at": pl.Datetime("us", "UTC")})


@dataclass(frozen=True)
class GeneratedBgNimhCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions
    station_metadata: pl.DataFrame | None = None


def normalize_cyrillic_homoglyphs(text: str) -> str:
    """Replace Latin homoglyphs embedded in Bulgarian Cyrillic register cells."""
    return " ".join(text.translate(_HOMOGLYPH_TO_CYRILLIC).split())


def _pdf_column_for_x(x: float) -> str:
    if x < 58.0:
        return "row_no"
    if x < 88.0:
        return "hms_id"
    if x < 118.0:
        return "old_hms_id"
    if x < 200.0:
        return "river"
    if x < 310.0:
        return "site"
    if x < 382.0:
        return "wfd"
    if x < 418.0:
        return "lon"
    if x < 454.0:
        return "lat"
    if x < 502.0:
        return "regime"
    return "freq"


def _parse_coord(raw: str, *, label: str, station_id: str, low: float, high: float) -> float:
    try:
        value = float(raw.strip())
    except ValueError as error:
        raise FatalContractError(f"NIMH register station {station_id} has invalid {label}: {raw!r}") from error
    if not math.isfinite(value) or not (low <= value <= high):
        raise FatalContractError(
            f"NIMH register station {station_id} {label}={value!r} outside expected bounds [{low}, {high}]"
        )
    return value


def parse_registar_pdf(pdf_bytes: bytes) -> list[dict[str, object]]:
    """Extract all operational (``оперативна``) station rows from ``Registar_XMC_NIMH_2025.pdf``."""
    reader = PdfReader(BytesIO(pdf_bytes))
    if not reader.pages:
        raise FatalContractError("NIMH Hydrometric Register PDF contains no pages")

    operational: list[dict[str, object]] = []
    seen_ids: set[str] = set()

    for page in reader.pages:
        rows_by_y: dict[float, list[tuple[float, str]]] = defaultdict(list)

        def visitor(
            text: str,
            _cm: object,
            tm: list[float],
            _font_dict: object,
            _font_size: float,
            target: dict[float, list[tuple[float, str]]] = rows_by_y,
        ) -> None:
            stripped = text.strip()
            if stripped:
                target[round(float(tm[5]), 1)].append((round(float(tm[4]), 1), stripped))

        page.extract_text(visitor_text=visitor)
        for y in sorted(rows_by_y, reverse=True):
            cols: dict[str, list[str]] = defaultdict(list)
            for x, token in sorted(rows_by_y[y]):
                cols[_pdf_column_for_x(x)].append(token)
            rec = {key: " ".join(values).strip() for key, values in cols.items()}
            raw_hms = rec.get("hms_id", "")
            if len(raw_hms) < 5 or not raw_hms[:5].isdigit():
                continue
            regime = normalize_cyrillic_homoglyphs(rec.get("regime", "")).lower()
            if "оперативна" not in regime:
                continue
            station_id = validate_station_id(raw_hms)
            if station_id in seen_ids:
                raise FatalContractError(f"Duplicate operational station_id {station_id!r} in NIMH Register PDF")
            seen_ids.add(station_id)

            river_name = normalize_cyrillic_homoglyphs(rec.get("river", ""))
            station_name = normalize_cyrillic_homoglyphs(rec.get("site", ""))
            wfd = rec.get("wfd", "").strip()
            freq = normalize_cyrillic_homoglyphs(rec.get("freq", ""))
            old_hms = rec.get("old_hms_id", "").strip()
            legacy_id = None if old_hms in ("", "-") else old_hms
            if not river_name or not station_name or not wfd or not freq:
                raise FatalContractError(f"Operational NIMH station {station_id} is missing required PDF columns")

            lon = _parse_coord(rec.get("lon", ""), label="longitude", station_id=station_id, low=22.0, high=29.0)
            lat = _parse_coord(rec.get("lat", ""), label="latitude", station_id=station_id, low=41.0, high=44.5)
            operational.append(
                {
                    "station_id": station_id,
                    "legacy_station_id": legacy_id,
                    "river_name": river_name,
                    "station_name": station_name,
                    "wfd_water_body_id": wfd,
                    "latitude": lat,
                    "longitude": lon,
                    "regime": "оперативна",
                    "stage_measurement_frequency": freq,
                    "is_canal": station_id in DIVERSION_CANAL_STATIONS,
                }
            )

    if not operational:
        raise FatalContractError("No operational stations extracted from NIMH Hydrometric Register PDF")
    return operational


def parse_reki_const(csv_bytes: bytes) -> dict[str, dict[str, str]]:
    """Parse ``rekiDataConstB.txt`` static metadata keyed by 5-digit station ID."""
    text = csv_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None or "№ ХМС" not in reader.fieldnames or "БАСЕЙН" not in reader.fieldnames:
        raise FatalContractError(f"Unexpected rekiDataConstB.txt headers: {reader.fieldnames!r}")

    records: dict[str, dict[str, str]] = {}
    for row in reader:
        raw_id = (row.get("№ ХМС") or "").strip()
        if not raw_id:
            continue
        station_id = validate_station_id(raw_id)
        if station_id in records:
            raise FatalContractError(f"Duplicate station_id {station_id!r} in rekiDataConstB.txt")
        basin = normalize_cyrillic_homoglyphs((row.get("БАСЕЙН") or "").strip())
        if not basin:
            raise FatalContractError(f"Missing basin district for station {station_id} in rekiDataConstB.txt")
        records[station_id] = {"basin_district": basin}
    if not records:
        raise FatalContractError("rekiDataConstB.txt contains no station rows")
    return records


def station_native_table(
    registar_pdf_bytes: bytes,
    reki_const_bytes: bytes,
    *,
    retrieved_at: RetrievedAt,
) -> NativeTable:
    """Build the verified 68-station NIMH native table enforcing an exact 1-to-1 bijection."""
    pdf_rows = parse_registar_pdf(registar_pdf_bytes)
    reki_by_id = parse_reki_const(reki_const_bytes)

    pdf_ids = {str(row["station_id"]) for row in pdf_rows}
    reki_ids = set(reki_by_id)
    if pdf_ids != reki_ids:
        only_pdf = sorted(pdf_ids - reki_ids)
        only_reki = sorted(reki_ids - pdf_ids)
        raise FatalContractError(
            f"NIMH Register PDF operational set does not match rekiDataConstB.txt: "
            f"only_in_pdf={only_pdf!r}, only_in_reki={only_reki!r}"
        )

    merged = [
        {
            **row,
            "basin_district": reki_by_id[str(row["station_id"])]["basin_district"],
        }
        for row in pdf_rows
    ]
    frame = pl.DataFrame(merged, schema=STATION_SOURCE_SCHEMA).sort("station_id")
    return stamp_native_table(frame, retrieved_at)


def build_products() -> ProductCatalog:
    rows = [
        product_row(str(PROVIDER_ID), spec.product_id, spec.csv_column, physical_facts(spec)) for spec in PRODUCT_SPECS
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
    for station_id in native_table.data["station_id"].to_list():
        for spec in PRODUCT_SPECS:
            rows.append(
                {
                    "provider_id": str(PROVIDER_ID),
                    "station_id": str(station_id),
                    "product_id": spec.product_id,
                    "availability": "available",
                    "availability_reason": AVAILABILITY_REASON,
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
    descriptions = tuple(
        source_description(str(station_id), spec)
        for station_id in sorted(native_table.data["station_id"].to_list())
        for spec in PRODUCT_SPECS
    )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=descriptions)


def build_provider_info(catalogue_date: date, provenance: AcquisitionProvenance) -> dict[str, object]:
    terms = verified_source_terms(provenance.source_records)
    return {
        "provider_id": str(PROVIDER_ID),
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": (
            "true: daily static multi-station CSV requests (rolling current month + 3 prior calendar months); "
            "co-requested stations and products share one source call per calendar day; "
            "404 reported as no-observations"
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
) -> GeneratedBgNimhCatalogue:
    if native_table.data.is_empty():
        raise FatalContractError("Bulgaria NIMH native table must not be empty")
    products = build_products()
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    station_products = build_station_products(native_table, checked_on=checked_on)
    source_descriptions = build_source_descriptions(native_table)
    provider_info = build_provider_info(checked_on, provenance)

    provider_info_df = pl.DataFrame([provider_info], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema)
    validate_catalogue(provider_info_df, PROVIDER_INFO_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(products, PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(stations, STATION_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(station_products, STATION_PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        on_issue="raise",
    )
    return GeneratedBgNimhCatalogue(
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        acquisition_provenance=provenance,
        source_descriptions=source_descriptions,
        station_metadata=station_metadata,
    )


def write_catalogue(
    catalogue: GeneratedBgNimhCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
    metadata_fields: tuple[MetadataField, ...] = STATION_METADATA_FIELDS,
) -> None:
    """Write all approved packaged catalogue artifacts for ``bg_nimh``."""
    files: dict[str, bytes] = {
        "provider.json": (json.dumps(catalogue.provider_info, sort_keys=True, separators=(",", ":")) + "\n").encode(
            "utf-8"
        )
    }
    for name, frame in (
        ("products", catalogue.products),
        ("stations", catalogue.stations),
        ("station_products", catalogue.station_products),
    ):
        buffer = BytesIO()
        frame.write_parquet(buffer)
        files[f"{name}.parquet"] = buffer.getvalue()

    metadata = build_catalogue_metadata(
        catalogue.acquisition_provenance,
        (STATION_CATALOGUE_ORIGINS,),
        files,
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=metadata_fields,
        station_metadata=catalogue.station_metadata,
        metadata_implementation=(
            "src/rivretrieve/_internal/providers/bg_nimh/station_metadata.py",
            "project_station_metadata",
        )
        if catalogue.station_metadata is not None
        else None,
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_descriptions=catalogue.source_descriptions,
    )
    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    for name, content in {**files, **metadata}.items():
        (output / name).write_bytes(content)


def read_original(evidence_root: Path, reference: RecordingReference, *, input_receipt: RetainedInputReceipt) -> bytes:
    """Verify one explicitly selected publisher body before parsing it."""
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    selected = {item.consumer_path: item for item in input_receipt.inputs}
    member = selected.get(reference.repository_path)
    if member is None:
        raise FatalContractError(
            f"bg_nimh original {reference.repository_path!r} is absent from selected retained inputs"
        )
    if member.sha256 != reference.sha256:
        raise FatalContractError(f"bg_nimh original {reference.repository_path!r} differs from recording identity")
    verify_retained_input_files(
        input_receipt.model_copy(update={"inputs": (member,), "declaration_inputs": (), "support_inputs": ()}),
        evidence_root,
    )
    return (evidence_root / reference.repository_path).read_bytes()


def _read_selection(evidence_root: Path, selection_path: str, input_receipt: RetainedInputReceipt) -> dict[str, object]:
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    declarations = {item.consumer_path: item for item in input_receipt.declaration_inputs}
    if selection_path not in declarations:
        raise FatalContractError(f"NIMH selection {selection_path!r} is absent from declaration_inputs")
    verify_retained_input_files(input_receipt, evidence_root)
    raw = (evidence_root / selection_path).read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("captures"), list):
        raise FatalContractError("NIMH catalogue selection must be a JSON object with explicit captures")
    return cast("dict[str, object]", data)


def _read_selection_and_originals(
    evidence_root: Path,
    *,
    selection_path: str,
    input_receipt: RetainedInputReceipt,
) -> tuple[dict[str, object], tuple[RecordingReference, ...], NativeTable]:
    selection = _read_selection(evidence_root, selection_path, input_receipt)
    recordings: list[RecordingReference] = []
    pdf_bytes: bytes | None = None
    pdf_retrieved_at: datetime | None = None
    reki_bytes: bytes | None = None

    for raw_capture in cast("list[dict[str, object]]", selection["captures"]):
        kind = str(raw_capture["kind"])
        reference = RecordingReference.model_validate(raw_capture["recording"])
        if reference.repository_path != raw_capture["body"]:
            raise FatalContractError(f"bg_nimh selected body disagrees with recording identity for {kind!r}")
        raw = read_original(evidence_root, reference, input_receipt=input_receipt)
        recordings.append(reference)
        if kind == "registar_pdf":
            if pdf_bytes is not None:
                raise FatalContractError("bg_nimh selection requires exactly one registar_pdf capture")
            pdf_bytes = raw
            pdf_retrieved_at = reference.retrieved_at
        elif kind == "reki_const":
            if reki_bytes is not None:
                raise FatalContractError("bg_nimh selection requires exactly one reki_const capture")
            reki_bytes = raw
        elif kind not in {"terms", "hydro_semantics", "daily_csv_schema", "danubehis_crs"}:
            raise FatalContractError(f"Unsupported bg_nimh capture kind {kind!r}")

    if pdf_bytes is None or pdf_retrieved_at is None or reki_bytes is None:
        raise FatalContractError("bg_nimh selection requires both registar_pdf and reki_const captures")

    reconstructed = station_native_table(
        pdf_bytes,
        reki_bytes,
        retrieved_at=RetrievedAt(pdf_retrieved_at),
    )
    return selection, tuple(recordings), reconstructed


def read_native_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> NativeTable:
    """Derive verified NIMH native station table from selected PDF and static metadata."""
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
    station_metadata: pl.DataFrame
    checked_on: date


def read_catalogue_sources(
    evidence_root: Path, *, selection_path: str, input_receipt: RetainedInputReceipt
) -> CatalogueSources:
    """Recompute the 68-station NIMH native table and provenance from verified retained originals."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        SourceStatement,
    )
    from rivretrieve._internal.catalogues.native import read_native_table
    from rivretrieve._internal.providers.bg_nimh.origins import build_acquisition_provenance
    from rivretrieve._internal.providers.bg_nimh.station_metadata import project_station_metadata

    selection, recordings, reconstructed = _read_selection_and_originals(
        evidence_root,
        selection_path=selection_path,
        input_receipt=input_receipt,
    )
    selected = {item.consumer_path: item for item in input_receipt.inputs}

    native_path = selection.get("native_table")
    if not isinstance(native_path, str) or native_path not in selected:
        raise FatalContractError(f"NIMH required input {native_path!r} is absent from selected inputs")

    native_member = selected[native_path]
    native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not native.data.equals(reconstructed.data):
        raise FatalContractError("NIMH retained native table differs from selected original reconstruction")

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
    checked_on = date.fromisoformat(cast("str", selection["checked_on"]))
    stations = build_stations(native)
    return CatalogueSources(native, provenance, project_station_metadata(native, stations), checked_on)


def main(argv: list[str] | None = None) -> int:
    """Compose a derived native candidate or runtime ``bg_nimh`` catalogue outside source checkouts."""
    import argparse

    from rivretrieve._internal.catalogues.native import write_native_table

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/bg_nimh/official/selection.json")
    parser.add_argument("--input-receipt", type=Path, required=True)
    parser.add_argument("--native-only", action="store_true")
    parser.add_argument("--build-inputs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    output = args.out.resolve()
    evidence_root = args.evidence_root.resolve(strict=True)
    if output.exists() or output.is_relative_to(evidence_root) or evidence_root.is_relative_to(output):
        raise FatalContractError("bg_nimh catalogue output must be a new path separate from retained inputs")
    if any((parent / ".git").exists() for parent in (output, *output.parents)):
        raise FatalContractError("bg_nimh catalogue output must stay outside source checkouts")

    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    if args.native_only:
        native = read_native_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
        write_native_table(native, output / "native.parquet")
        return 0

    if args.build_inputs is None:
        raise FatalContractError("bg_nimh catalogue publication requires explicit --build-inputs")

    sources = read_catalogue_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
    catalogue = build_catalogue(
        sources.native_table,
        STATION_CATALOGUE_ORIGINS,
        checked_on=sources.checked_on,
        provenance=sources.provenance,
        station_metadata=sources.station_metadata,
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
