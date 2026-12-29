"""Brazil catalogue : NativeTable × OriginDeclarations × AcquisitionProvenance → GeneratedBrAnaCatalogue."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    verified_provider_terms,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.artifact import (
    PackagedCatalogArtifact,
    packaged_catalogue_artifact_from_components,
)
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.issues import FatalContractError

from .capture import AdoptedTelemetryEvidence, ConventionalDailyEvidence
from .config import BrAnaDailySourceCoordinates, BrAnaSourceCoordinates, config
from .plugin import PROVIDER_ID

PROVIDER_NAME = "ANA Hidroweb — Brazilian National Water and Sanitation Agency"


@dataclass(frozen=True, slots=True)
class GeneratedBrAnaCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance
    public_artifact: PackagedCatalogArtifact
    origins: OriginDeclarations
    acquired_station_count: int
    pluviometric_station_count: int


def project_stations(native_table: NativeTable) -> NativeTable:
    """Select the river-gauge scope without altering the retained acquired inventory."""
    data = native_table.data
    if "Tipo_Estacao" not in data.columns:
        raise FatalContractError("br_ana native inventory lacks Tipo_Estacao")
    kinds = data["Tipo_Estacao"]
    if kinds.dtype != pl.String or kinds.null_count() or not set(kinds.to_list()) <= {"Fluviometrica", "Pluviometrica"}:
        raise FatalContractError("br_ana native inventory has an unexpected Tipo_Estacao")
    return NativeTable(data.filter(pl.col("Tipo_Estacao") == "Fluviometrica"))


def build_stations(native_table: NativeTable) -> StationCatalog:
    projected = project_stations(native_table)
    try:
        return projected.data.select(
            pl.lit(PROVIDER_ID).cast(pl.String).alias("provider_id"),
            pl.col("codigoestacao").cast(pl.String, strict=True).alias("station_id"),
            pl.col("Latitude").cast(pl.Float64, strict=True).alias("latitude"),
            pl.col("Longitude").cast(pl.Float64, strict=True).alias("longitude"),
            pl.lit("unknown").cast(pl.String).alias("crs"),
        ).sort("station_id")
    except pl.exceptions.PolarsError as exc:
        raise FatalContractError("br_ana native station identity or coordinates are invalid") from exc


def build_products(daily: ConventionalDailyEvidence | None = None) -> ProductCatalog:
    """Project established adopted-field and daily-mean facts at access-route grain."""
    rows = []
    for product, definition in config().products.items():
        coordinates = definition.coordinates.value
        if isinstance(coordinates, BrAnaDailySourceCoordinates):
            if daily is None:
                continue
            stage = coordinates.field_prefix == "Cota"
            native_id = (
                f"{coordinates.endpoint}/v1:{coordinates.field_prefix}_01..31;Mediadiaria=1;"
                f"{'nivelconsistencia' if stage else 'Nivel_Consistencia'}={coordinates.consistency}"
            )
        elif isinstance(coordinates, BrAnaSourceCoordinates):
            stage = coordinates.field == "Cota_Adotada"
            native_id = f"HidroinfoanaSerieTelemetricaAdotada/v1:{coordinates.field}"
        else:
            raise FatalContractError("ANA catalogue source coordinates are unsupported")
        daily_product = isinstance(coordinates, BrAnaDailySourceCoordinates)
        rows.append(
            product_row(
                PROVIDER_ID,
                product,
                native_id,
                observed_property="stage" if stage else "discharge",
                frequency="P1D" if daily_product else "unknown",
                statistic="mean" if daily_product else "unknown",
                period_type="daily" if daily_product else "unknown",
                period_anchor="unknown",
                unit="m" if stage else "m3/s",
            )
        )
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_station_products(
    native: NativeTable, telemetry: AdoptedTelemetryEvidence, daily: ConventionalDailyEvidence | None = None
) -> StationProductCatalog:
    """Fluviometric inventory candidates × observed evidence → truthful availability rows."""
    rows = []
    for station, retrieved_at in native.data.select("codigoestacao", "retrieved_at").iter_rows():
        if not isinstance(station, str) or not isinstance(retrieved_at, datetime):
            raise FatalContractError("ANA station-product candidate identity or acquisition time is invalid")
        for product, definition in config().products.items():
            is_telemetry = isinstance(definition.coordinates.value, BrAnaSourceCoordinates)
            if not is_telemetry and daily is None:
                continue
            observed = (
                (station, product) in telemetry.available_pairs
                if is_telemetry
                else daily is not None and (station, product) in daily.available_pairs
            )
            checked_at = telemetry.observations.retrieved_at
            if not is_telemetry and daily is not None and observed:
                checked_at = max(ref.retrieved_at for ref, pairs in daily.observations if (station, product) in pairs)
            rows.append(
                {
                    "provider_id": PROVIDER_ID,
                    "station_id": station,
                    "product_id": product,
                    "availability": "available" if observed else "unknown",
                    "availability_reason": (
                        (
                            "Non-null numbered day slot with Mediadiaria=1 and exact source consistency variant; no other variant, continuity or complete record implied"
                            if observed
                            else "Fluviometrica inventory candidate; exact daily source variant availability is unacquired, not source silence"
                        )
                        if not is_telemetry
                        else (
                            "Non-null adopted measurements present in the retained source request; this establishes neither continuous nor complete record"
                            if observed
                            else "Fluviometrica inventory candidate; inventory membership does not establish adopted-endpoint product availability; per-station endpoint evidence is not acquired"
                        )
                    ),
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": max(retrieved_at, checked_at).date() if observed else retrieved_at.date(),
                }
            )
    return pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema).sort("station_id", "product_id")


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    provenance: AcquisitionProvenance,
    telemetry: AdoptedTelemetryEvidence | None = None,
    daily: ConventionalDailyEvidence | None = None,
) -> GeneratedBrAnaCatalogue:
    """Build attested identity and geometry, plus products with supplied reviewed source evidence."""
    if daily is not None and telemetry is None:
        raise FatalContractError("ANA daily catalogue extension requires the certified telemetry evidence")
    projected = project_stations(native_table)
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, projected, stations)
    maximum = native_table.data["retrieved_at"].max()
    if not isinstance(maximum, datetime):
        raise FatalContractError("br_ana native inventory has no retrieval instant")
    terms = verified_provider_terms(provenance.source_records, provenance.fact_bindings, provenance.withheld_facts)
    provider_info: dict[str, object] = {
        "provider_id": PROVIDER_ID,
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": (
            "false: authenticated adopted telemetry and conventional daily Bruto/Consistido means; temperature unsupported"
            if daily is not None
            else "false: authenticated adopted telemetry; conventional daily and temperature unsupported pending source semantics"
            if telemetry is not None
            else "false: catalogue-only; observation product semantics remain withheld"
        ),
        "catalogue_version": maximum.date().isoformat(),
        "license": terms.get("license"),
        "citation": terms.get("citation"),
    }
    products = pl.DataFrame(schema=PRODUCT_CATALOG_SCHEMA.polars_schema)
    station_products = pl.DataFrame(schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
    if telemetry is not None:
        products = build_products(daily)
        station_products = build_station_products(projected, telemetry, daily)
    artifact = packaged_catalogue_artifact_from_components(
        provider_info, products, stations, station_products, acquisition_provenance=provenance, on_issue="raise"
    )
    return GeneratedBrAnaCatalogue(
        provider_info,
        products,
        stations,
        station_products,
        provenance,
        artifact,
        origins,
        native_table.data.height,
        native_table.data.height - projected.data.height,
    )


def write_catalogue(
    catalogue: GeneratedBrAnaCatalogue,
    out_dir: Path,
    *,
    build_inputs: CatalogueBuildInputs | None = None,
    native_table: NativeTable | None = None,
) -> None:
    """Write a catalogue using adopted build inputs and its verified native table."""
    from functools import partial

    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir

    from .catalogue_series import describe_catalogue
    from .config import config as source_config
    from .origins import STATION_METADATA_FIELDS, STATION_METADATA_NOTICE

    if build_inputs is None or native_table is None:
        raise FatalContractError("Catalogue publication requires explicit build_inputs and native_table")

    artifact = catalogue.public_artifact
    publish_catalogue_dir(
        out_dir,
        provider_info=artifact.provider_info,
        products=artifact.products,
        stations=artifact.stations,
        station_products=artifact.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(catalogue.origins,),
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=STATION_METADATA_FIELDS,
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_config=source_config(),
        source_describer=partial(describe_catalogue, config=source_config()),
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the ANA catalogue offline from its attested native inventory.", allow_abbrev=False
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--native", type=Path)
    source.add_argument("--materialize-record", type=Path)
    parser.add_argument("--capture-record", type=Path)
    parser.add_argument("--native-out", type=Path)
    parser.add_argument(
        "--evidence-root",
        "--repository-root",
        dest="evidence_root",
        type=Path,
        required=True,
        help="External retained inputs in repository-relative layout",
    )
    parser.add_argument("--out", type=Path)
    parser.add_argument("--build-inputs", type=Path, help="Reviewed adopted catalogue build inputs JSON.")
    args = parser.parse_args(argv)
    if args.materialize_record is not None:
        from rivretrieve._internal.catalogues.native import write_native_table

        from .capture import (
            materialize_captured_native_table,
            read_capture_record,
        )

        if args.native_out is None or args.out is not None or args.capture_record is not None:
            parser.error("--materialize-record requires --native-out and cannot use --out or --capture-record")
        capture = read_capture_record(args.materialize_record)
        native = materialize_captured_native_table(capture, args.evidence_root)
        write_native_table(native, args.native_out)
        return 0
    if args.out is None or args.native_out is not None:
        parser.error("--native requires --out and cannot use --native-out")
    if args.build_inputs is None:
        parser.error("--out requires --build-inputs")
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli

    from .catalogue_build import CATALOGUE_PLUGIN

    cli_args = [
        "--evidence-root",
        str(args.evidence_root),
        "--native",
        str(args.native),
        "--out",
        str(args.out),
        "--build-inputs",
        str(args.build_inputs),
    ]
    if args.capture_record is not None:
        cli_args.extend(("--selection", str(args.capture_record.resolve())))
    return run_catalogue_cli(CATALOGUE_PLUGIN, cli_args)


if __name__ == "__main__":
    raise SystemExit(main())
