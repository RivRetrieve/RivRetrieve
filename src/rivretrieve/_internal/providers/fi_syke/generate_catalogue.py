"""SYKE catalogue maintenance : build(NativeTable × OriginDeclarations) -> GeneratedFiSykeCatalogue."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

if TYPE_CHECKING:
    from pyproj import Transformer

    from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
    from rivretrieve._internal.catalogues.source_series import SourceDescriptions

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    RetainedInputReceipt,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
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
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.fi_syke.series import PRODUCT_DEFINITIONS, SUURE_ID_TO_PRODUCT

PROVIDER_ID = ProviderId("fi_syke")
PROVIDER_NAME = "Finnish Environment Institute (Syke), Hydrologiarajapinta"

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "Paikka_Id": pl.String,
        "Nro": pl.String,
        "Nimi": pl.String,
        "KuntaNimi": pl.String,
        "VesalNimi": pl.String,
        "PaaVesalNimi": pl.String,
        "JarviNimi": pl.String,
        "JarviNro": pl.String,
        "Tila_Id": pl.Int64,
        "KoordErTmIta": pl.Int64,
        "KoordErTmPohj": pl.Int64,
        "KoordYkIta": pl.Int64,
        "KoordYkPohj": pl.Int64,
        "KoordLat": pl.String,
        "KoordLong": pl.String,
        "latitude_etrs89": pl.Float64,
        "longitude_etrs89": pl.Float64,
    }
)
NATIVE_SCHEMA = pl.Schema({**NATIVE_SOURCE_SCHEMA, "retrieved_at": pl.Datetime(time_unit="us", time_zone="UTC")})

ASSOCIATION_SCHEMA = pl.Schema({"Paikka_Id": pl.String, "product_id": pl.String})


@dataclass(frozen=True)
class GeneratedFiSykeCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance


def station_native_table(
    paikka_rows: list[dict[str, object]], *, retrieved_at: RetrievedAt
) -> tuple[NativeTable, pl.DataFrame]:
    """One native row per Paikka row: station identity is Paikka_Id, not Nro.

    SYKE's own public WFS (inspire_ef, INSPIRE Environmental Monitoring Facilities)
    confirms this independently of the OData service: each quantity publishes its
    own separate layer (HydrologisetHavaintopaikat_Virtaama_Q,
    _Vedenkorkeus_W, _Pintaveden_lampotila_T, each with a "_lopetetut" discontinued
    variant), one feature per Paikka_Id, with Paikka_Id baked directly into the
    public feature id (e.g. "EF.HydrologisetHavaintopaikat_Virtaama_Q.894"). Nro
    (SYKE's "tunnus") is a secondary code, not a stable per-installation identity:
    checked live 2026-11-07, Nro 6701910 names a discharge site discontinued in
    1958 in the _lopetetut layer and an unrelated, still-active stage site about
    27 km away in the live layer -- the same administrative code reused across
    unrelated monitoring points over SYKE's ~70-year record, not two sensors at
    one gauge. CAMELS-Finland was independently confirmed to use Paikka_Id too.
    """
    native_rows: list[dict[str, object]] = []
    assoc_rows: list[dict[str, object]] = []
    for row in paikka_rows:
        paikka_id = row["Paikka_Id"]
        if isinstance(paikka_id, bool) or not isinstance(paikka_id, int):
            raise FatalContractError("fi_syke Paikka row has an invalid Paikka_Id")
        station_id = str(paikka_id)
        product_id = SUURE_ID_TO_PRODUCT.get(_required_int(row["Suure_Id"]))
        if product_id is None:
            raise FatalContractError(f"fi_syke Paikka row has an unadmitted Suure_Id: {row['Suure_Id']!r}")
        native_rows.append(
            {
                "Paikka_Id": station_id,
                "Nro": row["Nro"],
                "Nimi": row["Nimi"],
                "KuntaNimi": row["KuntaNimi"],
                "VesalNimi": row["VesalNimi"],
                "PaaVesalNimi": row["PaaVesalNimi"],
                "JarviNimi": row.get("JarviNimi"),
                "JarviNro": row.get("JarviNro"),
                "Tila_Id": _optional_int(row.get("Tila_Id"), "Tila_Id"),
                "KoordErTmIta": row["KoordErTmIta"],
                "KoordErTmPohj": row["KoordErTmPohj"],
                "KoordYkIta": row["KoordYkIta"],
                "KoordYkPohj": row["KoordYkPohj"],
                "KoordLat": row["KoordLat"],
                "KoordLong": row["KoordLong"],
                "latitude_etrs89": _ertm_to_etrs89_latitude(row["KoordErTmIta"], row["KoordErTmPohj"]),
                "longitude_etrs89": _ertm_to_etrs89_longitude(row["KoordErTmIta"], row["KoordErTmPohj"]),
            }
        )
        assoc_rows.append({"Paikka_Id": station_id, "product_id": product_id})
    if not native_rows:
        raise FatalContractError("fi_syke Paikka rows produced no stations")

    source = pl.DataFrame(native_rows, schema=NATIVE_SOURCE_SCHEMA).sort("Paikka_Id")
    associations = pl.DataFrame(assoc_rows, schema=ASSOCIATION_SCHEMA)
    return stamp_native_table(source, retrieved_at), associations


def _required_int(value: object) -> int:
    if not isinstance(value, bool) and isinstance(value, int):
        return value
    raise FatalContractError(f"fi_syke Paikka row has a non-integer Suure_Id: {value!r}")


def _optional_int(value: object, field_name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, bool) and isinstance(value, int):
        return value
    raise FatalContractError(f"fi_syke Paikka row has a non-integer {field_name}: {value!r}")


def _ertm_to_etrs89_latitude(easting: object, northing: object) -> float:
    return _ertm_to_etrs89(easting, northing)[1]


def _ertm_to_etrs89_longitude(easting: object, northing: object) -> float:
    return _ertm_to_etrs89(easting, northing)[0]


@cache
def _ertm_to_etrs89_transformer() -> Transformer:
    from pyproj import Transformer

    return Transformer.from_crs("EPSG:3067", "EPSG:4258", always_xy=True)


def _ertm_to_etrs89(easting: object, northing: object) -> tuple[float, float]:
    """Inverse-project ETRS-TM35FIN (EPSG:3067) to geographic ETRS89 (EPSG:4258).

    Finland's current national standard, not a reprojection to a different datum
    (WGS84): confirmed by direct numerical cross-check against the source's own
    legacy KKJ-family coordinates, see origins.py's module docstring and the
    station catalogue vision.
    """
    if (
        isinstance(easting, bool)
        or not isinstance(easting, int)
        or isinstance(northing, bool)
        or not isinstance(northing, int)
    ):
        raise FatalContractError("fi_syke ETRS-TM35FIN coordinates must be integers")
    longitude, latitude = _ertm_to_etrs89_transformer().transform(easting, northing)
    return float(longitude), float(latitude)


def build_products() -> ProductCatalog:
    rows = [
        product_row(
            PROVIDER_ID,
            d.product_id,
            d.native_id,
            observed_property=d.observed_property,
            unit=d.canonical_unit,
            frequency=d.frequency,
            statistic=d.statistic,
        )
        for d in PRODUCT_DEFINITIONS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_stations(native_table: NativeTable) -> StationCatalog:
    rows = [
        {
            "provider_id": PROVIDER_ID,
            "station_id": row["Paikka_Id"],
            "latitude": row["latitude_etrs89"],
            "longitude": row["longitude_etrs89"],
            "crs": "EPSG:4258" if row["KoordErTmIta"] is not None else "unknown",
        }
        for row in native_table.data.iter_rows(named=True)
    ]
    return pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")


def build_station_products(
    *,
    station_ids: list[str],
    associations: pl.DataFrame,
    catalogue_date: date,
) -> StationProductCatalog:
    witnessed = {(row["Paikka_Id"], row["product_id"]) for row in associations.iter_rows(named=True)}
    rows = [
        {
            "provider_id": PROVIDER_ID,
            "station_id": station_id,
            "product_id": d.product_id,
            "availability": "available" if (station_id, d.product_id) in witnessed else "unknown",
            "availability_reason": None
            if (station_id, d.product_id) in witnessed
            else "Not witnessed in SYKE's Paikka site list for this quantity",
            "published_record_start_date": None,
            "published_record_end_date": None,
            "last_catalogue_check": catalogue_date,
        }
        for station_id in station_ids
        for d in PRODUCT_DEFINITIONS
    ]
    return pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema).with_columns(
        pl.col("availability").cast(AvailabilityDtype)
    )


def build_provider_info(
    catalogue_date: date, *, license_text: str | None, citation_text: str | None
) -> dict[str, object]:
    return {
        "provider_id": PROVIDER_ID,
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": (
            "false: one Hydrologiarajapinta OData request per station-product, paginated via "
            "odata.nextLink (never $top, which would suppress it); no shared or batched request "
            "across products"
        ),
        "catalogue_version": catalogue_date.isoformat(),
        "license": license_text,
        "citation": citation_text,
    }


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    associations: pl.DataFrame,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedFiSykeCatalogue:
    """Assemble the official Finland SYKE offline station and product catalogue."""
    if native_table.data.schema != NATIVE_SCHEMA:
        raise FatalContractError("fi_syke native table does not have the exact required schema")
    if native_table.data.is_empty():
        raise FatalContractError("fi_syke native table must not be empty")
    products = build_products()
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    station_products = build_station_products(
        station_ids=stations["station_id"].to_list(), associations=associations, catalogue_date=checked_on
    )
    if provenance is None or provenance.provider_id != "fi_syke":
        raise FatalContractError("Official fi_syke catalogue requires its selected acquisition provenance")
    statements = {
        statement.kind: statement.exact_text for source in provenance.source_records for statement in source.statements
    }
    provider_info = build_provider_info(
        checked_on, license_text=statements.get("license"), citation_text=statements.get("citation")
    )
    from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components

    packaged_catalogue_artifact_from_components(
        provider_info, products, stations, station_products, acquisition_provenance=provenance, on_issue="raise"
    )
    return GeneratedFiSykeCatalogue(provider_info, products, stations, station_products, provenance)


def describe_catalogue(artifact: PackagedCatalogArtifact) -> SourceDescriptions:
    """Build explicit source-series descriptions for packaged fi_syke products."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
    from rivretrieve._internal.providers.fi_syke.series import CATALOGUE_IDENTITY_EVIDENCE, physical_facts
    from rivretrieve._internal.source_series import SourceIdentity

    descriptions = [
        SourceDescription(
            product_id=row["product_id"],
            native_coordinate=row["native_id"],
            identity=SourceIdentity(
                namespace=f"fi_syke/{row['product_id']}",
                origin="catalogue",
                description=(
                    "SYKE Hydrologiarajapinta entity set; per-station series identity is resolved by "
                    "station_id (Paikka_Id), which witnesses exactly one product per row"
                ),
                evidence=CATALOGUE_IDENTITY_EVIDENCE,
            ),
            facts=(physical_facts(row["product_id"]),),
        )
        for row in artifact.products.iter_rows(named=True)
    ]
    return SourceDescriptions(provider_id="fi_syke", descriptions=tuple(descriptions))


def write_catalogue(
    catalogue: GeneratedFiSykeCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
) -> None:
    """Publish candidate runtime tables through the shared evidence-aware publication path."""
    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
    from rivretrieve._internal.providers.fi_syke.origins import (
        STATION_CATALOGUE_ORIGINS,
        STATION_METADATA_FIELDS,
        STATION_METADATA_NOTICE,
    )

    publish_catalogue_dir(
        Path(out_dir),
        provider_info=catalogue.provider_info,
        products=catalogue.products,
        stations=catalogue.stations,
        station_products=catalogue.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        source_describer=describe_catalogue,
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=STATION_METADATA_FIELDS,
        station_metadata_notice=STATION_METADATA_NOTICE,
    )


@dataclass(frozen=True)
class CatalogueSources:
    native_table: NativeTable
    associations: pl.DataFrame
    checked_on: date
    provenance: AcquisitionProvenance


def read_catalogue_sources(
    evidence_root: Path,
    *,
    selection_path: str = "maintenance/catalogue/fi_syke/official/catalogue.json",
    input_receipt: RetainedInputReceipt,
) -> CatalogueSources:
    """Read an explicitly selected offline build after exact member verification.

    The reviewed declaration (``selection_path``, read from ``evidence_root``)
    names the 6 Paikka page captures, 3 reference-table captures, 1 terms-page
    capture, and one separately retained derived ``native_table``, each checked
    against ``input_receipt`` before use -- matching ``au_bom``'s and ``ch_foen``'s
    own ``read_catalogue_sources`` shape. The native table and associations are
    independently recomputed from the 6 Paikka page captures
    (``station_native_table``) and checked against the separately retained
    ``native_table`` member with exact schema, order, null/NaN, and value parity
    on all non-projected columns and a ``1e-12`` degree absolute tolerance on the
    ``pyproj``-computed ``latitude_etrs89`` and ``longitude_etrs89`` columns
    (associations have no independent retained identity). The SHA-256-verified
    retained native table is returned so downstream catalogue coordinates stay
    bit-for-bit identical across platforms.
    """
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        RecordingReference,
        SourceStatement,
    )
    from rivretrieve._internal.catalogues.inputs import (
        require_selection_native_revision,
        verify_retained_input_files,
    )
    from rivretrieve._internal.catalogues.native import (
        PYPROJ_COORDINATE_ABS_TOL,
        frames_equivalent,
        read_native_table,
    )
    from rivretrieve._internal.providers.fi_syke import origins

    if selection_path not in {item.consumer_path for item in input_receipt.declaration_inputs}:
        raise FatalContractError("fi_syke selection requires a selected authored declaration")
    verify_retained_input_files(input_receipt, evidence_root)
    selection = json.loads((evidence_root / selection_path).read_bytes())
    selected = {item.consumer_path: item for item in input_receipt.inputs}
    captures = {capture["kind"]: capture for capture in selection["captures"]}

    def body(kind: str) -> bytes:
        capture = captures[kind]
        reference = RecordingReference.model_validate(capture["recording"])
        if reference.repository_path != capture["body"]:
            raise FatalContractError("fi_syke selected body disagrees with recording identity")
        member = selected.get(capture["body"])
        if member is None or member.sha256 != reference.sha256:
            raise FatalContractError("fi_syke original is absent from selected retained inputs")
        return (evidence_root / capture["body"]).read_bytes()

    paikka_rows: list[dict[str, object]] = []
    paikka_retrieved_at: list[datetime] = []
    for i in range(1, 7):
        kind = f"paikka-page-{i:02d}"
        doc = json.loads(body(kind))
        paikka_rows.extend(doc["value"])
        paikka_retrieved_at.append(RecordingReference.model_validate(captures[kind]["recording"]).retrieved_at)

    checked_on_date = date.fromisoformat(selection["checked_on"])
    native, associations = station_native_table(
        paikka_rows,
        retrieved_at=RetrievedAt(max(paikka_retrieved_at)),
    )

    native_path = selection["native_table"]
    native_revision = require_selection_native_revision(selection, provider="fi_syke")
    native_member = selected.get(native_path)
    if native_member is None:
        raise FatalContractError("fi_syke native table is absent from selected inputs")
    retained_native = read_native_table(
        evidence_root / native_path,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    if not frames_equivalent(
        native.data,
        retained_native.data,
        approx_float_columns=("latitude_etrs89", "longitude_etrs89"),
        abs_tol=PYPROJ_COORDINATE_ABS_TOL,
    ):
        raise FatalContractError("fi_syke recomputed native table differs from its separately retained identity")

    provenance = origins.build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_path,
            revision=native_revision,
            sha256=native_member.sha256,
            byte_size=native_member.byte_size,
        ),
        tuple(RecordingReference.model_validate(capture["recording"]) for capture in selection["captures"]),
        acquisitions=tuple(AcquisitionRecord.model_validate(item) for item in selection["publication_acquisitions"]),
        source_bindings=tuple(FactBinding.model_validate(item) for item in selection["source_bindings"]),
        statements=tuple(SourceStatement.model_validate(item) for item in selection["statements"]),
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    return CatalogueSources(retained_native, associations, checked_on_date, provenance)


def main(argv: list[str] | None = None) -> int:
    """Compose a selected, offline official fi_syke catalogue candidate outside source checkouts."""
    import argparse

    from rivretrieve._internal.acquisition_provenance import RetainedInputReceipt
    from rivretrieve._internal.catalogues.inputs import guard_catalogue_output_dir
    from rivretrieve._internal.providers.fi_syke.origins import STATION_CATALOGUE_ORIGINS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--selection", default="maintenance/catalogue/fi_syke/official/catalogue.json")
    parser.add_argument("--input-receipt", type=Path, required=True)
    parser.add_argument("--build-inputs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    output = guard_catalogue_output_dir(args.out, args.evidence_root)
    evidence_root = args.evidence_root.resolve(strict=True)
    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    sources = read_catalogue_sources(evidence_root, selection_path=args.selection, input_receipt=receipt)
    catalogue = build_catalogue(
        sources.native_table,
        STATION_CATALOGUE_ORIGINS,
        associations=sources.associations,
        checked_on=sources.checked_on,
        provenance=sources.provenance,
    )
    write_catalogue(
        catalogue,
        output,
        build_inputs=CatalogueBuildInputs.model_validate_json(args.build_inputs.read_bytes()),
        native_table=sources.native_table,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
