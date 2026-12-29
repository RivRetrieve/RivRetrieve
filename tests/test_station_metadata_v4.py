from __future__ import annotations

from datetime import date, datetime

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from rivretrieve._internal.catalogue_origins import Field, NativeColumn
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.station_metadata import (
    QuantityParseRule,
    StationMetadataField,
    build_station_metadata_v4,
    merge_scoped_station_metadata,
    metadata_field_support_fact,
    scope_native_station_metadata,
    validate_station_metadata_fields,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.station_metadata import (
    CORE_METADATA_SCHEMA,
    CORE_METADATA_STORAGE_COLUMNS,
    METADATA_FIELDS_SCHEMA,
)


def _keys(provider_id: str, station_ids: list[str]) -> pl.DataFrame:
    return pl.DataFrame(
        {"provider_id": [provider_id] * len(station_ids), "station_id": station_ids},
        schema={"provider_id": pl.String, "station_id": pl.String},
    )


def _native(df: pl.DataFrame) -> NativeTable:
    return NativeTable(
        data=df.with_columns(pl.lit("2026-01-01T00:00:00Z").str.to_datetime(time_zone="UTC").alias("retrieved_at"))
    )


def test_core_and_field_guide_schemas_match_v4_contract() -> None:
    assert list(CORE_METADATA_SCHEMA.items()) == [
        ("provider_id", pl.String),
        ("station_id", pl.String),
        ("station_name", pl.String),
        ("water_body_name", pl.String),
        ("latitude", pl.Float64),
        ("longitude", pl.Float64),
        ("crs", pl.String),
        ("drainage_area_km2", pl.Float64),
        ("elevation_m", pl.Float64),
        ("elevation_datum", pl.String),
    ]
    assert CORE_METADATA_STORAGE_COLUMNS == (
        "provider_id",
        "station_id",
        "station_name",
        "water_body_name",
        "drainage_area_km2",
        "elevation_m",
        "elevation_datum",
    )
    assert list(METADATA_FIELDS_SCHEMA.items()) == [
        ("provider_id", pl.String),
        ("column", pl.String),
        ("source_field", pl.String),
        ("core_column", pl.String),
        ("in_extra", pl.Boolean),
        ("dtype", pl.String),
        ("source_unit", pl.String),
        ("datum", pl.String),
        ("datum_column", pl.String),
        ("source_scope", pl.String),
        ("support_fact", pl.String),
        ("datum_support_fact", pl.String),
        ("description", pl.String),
        ("reference_url", pl.String),
    ]


def test_declaration_validation_rejects_invalid_units_dtypes_and_urls() -> None:
    with pytest.raises(ValueError, match="Int128|dtype"):
        StationMetadataField("x", dtype="Int128")
    with pytest.raises(ValueError, match="unit"):
        StationMetadataField("Area_Drenagem", dtype="Float64", core_column="drainage_area_km2", source_unit=None)
    with pytest.raises(ValueError, match="unit"):
        StationMetadataField("Area_Drenagem", dtype="Float64", core_column="drainage_area_km2", source_unit="furlongs")
    with pytest.raises(ValueError, match="String"):
        StationMetadataField("station_nm", dtype="Int64", core_column="station_name")
    with pytest.raises(ValueError, match="parse_rule"):
        StationMetadataField(
            "area",
            dtype="Float64",
            core_column="drainage_area_km2",
            source_unit="km2",
            parse_rule=QuantityParseRule(decimal_separator=","),
        )
    with pytest.raises(ValueError, match="datum"):
        StationMetadataField("name", dtype="String", core_column="station_name", datum="NAVD88", datum_support=("f",))
    with pytest.raises(ValueError, match="mutually exclusive"):
        StationMetadataField(
            "alt",
            dtype="Float64",
            core_column="elevation_m",
            source_unit="m",
            datum="NAVD88",
            datum_field="alt_datum",
            datum_support=("f",),
        )
    with pytest.raises(ValueError, match="datum_support"):
        StationMetadataField("alt", dtype="Float64", core_column="elevation_m", source_unit="m", datum="NAVD88")
    with pytest.raises(ValueError, match="description"):
        StationMetadataField("x", dtype="String", description="TBD")
    with pytest.raises(ValueError, match="URL"):
        StationMetadataField("x", dtype="String", reference_url="ftp://example.org/spec")

    valid_optional = StationMetadataField("x", dtype=pl.Datetime("us"))
    assert valid_optional.dtype == "Datetime"
    assert valid_optional.description is None
    assert valid_optional.reference_url is None
    assert metadata_field_support_fact("x") == "metadata.x"
    assert metadata_field_support_fact("x", "scope_a") == "metadata.scope_a.x"


def test_build_v4_handles_lossless_dedup_types_and_null_elevation_datum() -> None:
    native = _native(
        pl.DataFrame(
            {
                "id": ["15046", "39001"],
                "name": ["Station A", "Thames at Kingston"],
                "river": ["River A", "Thames"],
                "catchment-area": [10.5, 9948.0],
                "station-level": [None, 4.77],
                "station_altitude_datum": ["Ordnance Datum", "Ordnance Datum"],
                "opening-date": [date(1975, 1, 1), date(1883, 1, 1)],
                "updated_at": [datetime(2026, 1, 2, 3, 4, 5), None],
            },
            schema={
                "id": pl.String,
                "name": pl.String,
                "river": pl.String,
                "catchment-area": pl.Float64,
                "station-level": pl.Float64,
                "station_altitude_datum": pl.String,
                "opening-date": pl.Date,
                "updated_at": pl.Datetime("us"),
            },
        )
    )
    fields = (
        StationMetadataField("name", "String", core_column="station_name"),
        StationMetadataField("river", "String", core_column="water_body_name"),
        StationMetadataField("catchment-area", "Float64", core_column="drainage_area_km2", source_unit="km²"),
        StationMetadataField(
            "station-level",
            "Float64",
            core_column="elevation_m",
            source_unit="m",
            datum_field="station_altitude_datum",
            datum_dtype="String",
            datum_support=("source.datum",),
        ),
        StationMetadataField("opening-date", "Date"),
        StationMetadataField("updated_at", "Datetime"),
    )
    table, catalog = build_station_metadata_v4(
        "uk_nrfa",
        native,
        _keys("uk_nrfa", ["15046", "39001"]),
        Field(NativeColumn("id")),
        fields,
    )
    assert table.columns == [*CORE_METADATA_STORAGE_COLUMNS, "opening-date", "updated_at"]
    assert table["elevation_m"].to_list() == [None, 4.77]
    assert table["elevation_datum"].to_list() == ["Ordnance Datum", "Ordnance Datum"]
    assert table.schema["opening-date"] == pl.Date
    assert table.schema["updated_at"] == pl.Datetime("us")

    by_col = {entry["column"]: entry for entry in catalog}
    assert by_col["name"]["in_extra"] is False
    assert by_col["river"]["in_extra"] is False
    assert by_col["catchment-area"]["in_extra"] is False
    assert by_col["station-level"]["in_extra"] is False
    assert by_col["station_altitude_datum"]["in_extra"] is False
    assert by_col["station_altitude_datum"]["core_column"] == "elevation_datum"
    assert by_col["opening-date"]["in_extra"] is True
    assert by_col["updated_at"]["in_extra"] is True
    assert by_col["updated_at"]["dtype"] == "Datetime"

    validate_station_metadata_fields("uk_nrfa", table, catalog, fields)


def test_build_v4_declarative_parsing_unit_conversion_and_list_values() -> None:
    native = _native(
        pl.DataFrame(
            {
                "id": ["s1", "s2", "s3"],
                "drain_area_va": ["1,000.0", "100.0", "ND"],
                "contrib_drain_area_va": ["900.0", "80.0", None],
                "alt_va": [" 100.0", "0.00", "ca. 50"],
                "alt_datum_cd": ["NAVD88", "NGVD29", ""],
                "inline_area": ["1088.00 km²", "ND", "50.5 km²"],
                "de_area": ["4654,41", "1.234,56", ""],
                "riverName": [["Thames"], ["Severn", "Wye"], []],
                "unknown_area": [42.0, None, 10.0],
            },
            schema={
                "id": pl.String,
                "drain_area_va": pl.String,
                "contrib_drain_area_va": pl.String,
                "alt_va": pl.String,
                "alt_datum_cd": pl.String,
                "inline_area": pl.String,
                "de_area": pl.String,
                "riverName": pl.List(pl.String),
                "unknown_area": pl.Float64,
            },
        )
    )
    fields = (
        StationMetadataField(
            "drain_area_va",
            "String",
            core_column="drainage_area_km2",
            source_unit="sq mi",
            parse_rule=QuantityParseRule(thousands_separator=","),
        ),
        StationMetadataField("contrib_drain_area_va", "String", source_unit="sq mi"),
        StationMetadataField(
            "alt_va",
            "String",
            core_column="elevation_m",
            source_unit="feet",
            parse_rule=QuantityParseRule(strip_whitespace=True),
            datum_field="alt_datum_cd",
            datum_dtype="String",
            datum_support=("source.datum",),
        ),
        StationMetadataField("riverName", "List(String)", core_column="water_body_name"),
        StationMetadataField("unknown_area", "Float64"),
    )
    table, catalog = build_station_metadata_v4(
        "pilot_us",
        native,
        _keys("pilot_us", ["s1", "s2", "s3"]),
        Field(NativeColumn("id")),
        fields,
    )
    assert table["drainage_area_km2"].to_list() == [
        pytest.approx(1000.0 * 2.589988110336),
        pytest.approx(100.0 * 2.589988110336),
        None,
    ]
    assert table["elevation_m"].to_list() == [pytest.approx(100.0 * 0.3048), 0.0, None]
    assert table["elevation_datum"].to_list() == ["NAVD88", "NGVD29", ""]
    assert table["water_body_name"].to_list() == ["Thames", None, None]
    assert table["riverName"].to_list() == [["Thames"], ["Severn", "Wye"], []]
    assert table["drain_area_va"].to_list() == ["1,000.0", "100.0", "ND"]
    assert table["alt_va"].to_list() == [" 100.0", "0.00", "ca. 50"]
    assert table["unknown_area"].to_list() == [42.0, None, 10.0]

    by_col = {entry["column"]: entry for entry in catalog}
    assert by_col["drain_area_va"]["in_extra"] is True
    assert by_col["alt_va"]["in_extra"] is True
    assert by_col["alt_datum_cd"]["in_extra"] is False
    assert by_col["riverName"]["in_extra"] is True
    assert by_col["unknown_area"]["core_column"] is None

    parsed_inline, _ = build_station_metadata_v4(
        "pilot_parse",
        native,
        _keys("pilot_parse", ["s1", "s2", "s3"]),
        Field(NativeColumn("id")),
        (
            StationMetadataField(
                "inline_area",
                "String",
                core_column="drainage_area_km2",
                source_unit="km²",
                parse_rule=QuantityParseRule(inline_suffix="km²"),
            ),
        ),
    )
    assert parsed_inline["drainage_area_km2"].to_list() == [1088.0, None, 50.5]
    assert parsed_inline["inline_area"].to_list() == ["1088.00 km²", "ND", "50.5 km²"]

    parsed_de, _ = build_station_metadata_v4(
        "pilot_de",
        native,
        _keys("pilot_de", ["s1", "s2", "s3"]),
        Field(NativeColumn("id")),
        (
            StationMetadataField(
                "de_area",
                "String",
                core_column="drainage_area_km2",
                source_unit="km²",
                parse_rule=QuantityParseRule(thousands_separator=".", decimal_separator=","),
            ),
        ),
    )
    assert parsed_de["drainage_area_km2"].to_list() == [4654.41, 1234.56, None]
    assert parsed_de["de_area"].to_list() == ["4654,41", "1.234,56", ""]


def test_build_v4_blank_string_keeps_extra_and_alias_recovers_name() -> None:
    native = _native(
        pl.DataFrame(
            {
                "id": ["1", "2"],
                "longname": ["VOSSWINKEL OP", "   "],
                "shortname": ["VOßWINKEL OP", "SHORT"],
            }
        )
    )
    table, catalog = build_station_metadata_v4(
        "de_pegelonline",
        native,
        _keys("de_pegelonline", ["1", "2"]),
        Field(NativeColumn("id")),
        (
            StationMetadataField("longname", "String", core_column="station_name"),
            StationMetadataField("shortname", "String"),
        ),
    )
    assert table["station_name"].to_list() == ["VOSSWINKEL OP", None]
    assert table["longname"].to_list() == ["VOSSWINKEL OP", "   "]
    assert table["shortname"].to_list() == ["VOßWINKEL OP", "SHORT"]
    by_col = {entry["column"]: entry for entry in catalog}
    assert by_col["longname"]["in_extra"] is True
    assert by_col["shortname"]["in_extra"] is True


def test_merge_scoped_v4_qualifies_collisions_nulls_conflicts_and_tracks_source_scopes() -> None:
    s1 = _native(
        pl.DataFrame(
            {
                "id": ["A", "B", "C"],
                "libelle_station": ["Alpha", "Beta 1", None],
                "altitude_ref_alti_station": [10.0, 20.0, None],
                "code_systeme_alti_site": [1, 1, None],
            },
            schema={
                "id": pl.String,
                "libelle_station": pl.String,
                "altitude_ref_alti_station": pl.Float64,
                "code_systeme_alti_site": pl.Int64,
            },
        )
    )
    s2 = _native(
        pl.DataFrame(
            {
                "id": ["B", "D"],
                "libelle_station": ["Beta 2", "Delta"],
            }
        )
    )
    f1 = (
        StationMetadataField("libelle_station", "String", core_column="station_name", source_scope="stations"),
        StationMetadataField(
            "altitude_ref_alti_station",
            "Float64",
            core_column="elevation_m",
            source_unit="m",
            source_scope="stations",
            datum_field="code_systeme_alti_site",
            datum_dtype="Int64",
            datum_support=("source.datum",),
        ),
    )
    f2 = (StationMetadataField("libelle_station", "String", core_column="station_name", source_scope="temperature"),)
    merged, catalog = merge_scoped_station_metadata(
        "fr_pilot",
        _keys("fr_pilot", ["A", "B", "C", "D"]),
        (
            ("stations", s1, Field(NativeColumn("id")), f1),
            ("temperature", s2, Field(NativeColumn("id")), f2),
        ),
        include_source_scopes=True,
    )
    assert merged["station_id"].to_list() == ["A", "B", "C", "D"]
    assert merged["station_name"].to_list() == ["Alpha", None, None, "Delta"]
    assert merged["elevation_datum"].to_list() == ["1", "1", None, None]
    assert merged["source_scopes"].to_list() == [
        ["stations"],
        ["stations", "temperature"],
        ["stations"],
        ["temperature"],
    ]
    assert merged["stations.libelle_station"].to_list() == ["Alpha", "Beta 1", None, None]
    assert merged["temperature.libelle_station"].to_list() == [None, "Beta 2", None, "Delta"]
    assert merged["code_systeme_alti_site"].to_list() == [1, 1, None, None]
    assert merged.schema["code_systeme_alti_site"] == pl.Int64

    by_col = {entry["column"]: entry for entry in catalog}
    assert by_col["stations.libelle_station"]["in_extra"] is True
    assert by_col["temperature.libelle_station"]["in_extra"] is True
    assert by_col["code_systeme_alti_site"]["in_extra"] is True
    assert by_col["code_systeme_alti_site"]["core_column"] == "elevation_datum"
    assert by_col["source_scopes"]["dtype"] == "List(String)"
    assert by_col["source_scopes"]["in_extra"] is True

    validate_station_metadata_fields("fr_pilot", merged, catalog, (*f1, *f2), allow_source_scopes=True)


def test_build_v4_zero_fields_and_core_name_collision_suffix() -> None:
    empty_native = _native(pl.DataFrame({"id": ["1", "2"]}))
    empty_table, empty_catalog = build_station_metadata_v4(
        "fr_hydroportail", empty_native, _keys("fr_hydroportail", ["1", "2"]), Field(NativeColumn("id")), ()
    )
    assert empty_table.columns == list(CORE_METADATA_STORAGE_COLUMNS)
    assert empty_table.height == 2
    assert empty_catalog == []

    colliding_native = _native(pl.DataFrame({"id": ["1"], "elevation_m": [10]}))
    colliding_table, colliding_catalog = build_station_metadata_v4(
        "colliding",
        colliding_native,
        _keys("colliding", ["1"]),
        Field(NativeColumn("id")),
        (StationMetadataField("elevation_m", "Int64", core_column="elevation_m", source_unit="m"),),
    )
    assert colliding_table["elevation_m"].to_list() == [10.0]
    assert colliding_table["elevation_m__source"].to_list() == [10]
    assert colliding_catalog[0]["column"] == "elevation_m__source"
    assert colliding_catalog[0]["in_extra"] is True


def test_build_v4_rejects_missing_station_or_bad_dtype() -> None:
    native = _native(pl.DataFrame({"id": ["1"], "val": [1.0]}))
    with pytest.raises(FatalContractError):
        build_station_metadata_v4(
            "p",
            native,
            _keys("p", ["1", "2"]),
            Field(NativeColumn("id")),
            (StationMetadataField("val", "Float64"),),
        )
    with pytest.raises(FatalContractError):
        build_station_metadata_v4(
            "p",
            native,
            _keys("p", ["1"]),
            Field(NativeColumn("id")),
            (StationMetadataField("val", "String"),),
        )


def _write_v4_catalogue(
    out_dir,
    *,
    provider_id: str,
    stations_df: pl.DataFrame,
    native_df: pl.DataFrame,
    metadata_fields: tuple[StationMetadataField, ...],
    explicit_metadata: pl.DataFrame | None = None,
    explicit_catalog: list[dict] | None = None,
    metadata_implementation: tuple[str, str] | None = None,
    extra_source_facts: tuple[str, ...] = (),
    station_metadata_notice: str | None = None,
) -> dict[str, bytes]:
    import json
    from datetime import UTC
    from io import BytesIO

    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionProvenance,
        AcquisitionRecord,
        ArchiveMemberReference,
        CatalogueBuildInputs,
        CodeReference,
        ExternalFactReference,
        FactBinding,
        NativeTableIdentity,
        RetainedInputUse,
        SourceRecord,
        Transformation,
        complete_transformed_fact_universe,
    )
    from rivretrieve._internal.catalogue_origins import NativeColumn
    from rivretrieve._internal.catalogues.artifact import CATALOGUE_FORMAT_VERSION
    from rivretrieve._internal.catalogues.publication import build_catalogue_metadata
    from rivretrieve._internal.catalogues.schemas import (
        PRODUCT_CATALOG_SCHEMA,
        PROVIDER_INFO_CATALOG_SCHEMA,
        STATION_CATALOG_SCHEMA,
        STATION_PRODUCT_CATALOG_SCHEMA,
    )
    from rivretrieve._internal.catalogues.source_series import SourceDescriptions

    provider = {
        "provider_id": provider_id,
        "name": f"Pilot {provider_id}",
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": "2026-12-20",
        "license": None,
        "citation": None,
    }
    products = pl.DataFrame(schema=PRODUCT_CATALOG_SCHEMA.polars_schema)
    pairs = pl.DataFrame(schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema)
    files: dict[str, bytes] = {"provider.json": json.dumps(provider).encode("utf-8")}
    for name, df in (("stations", stations_df), ("products", products), ("station_products", pairs)):
        buf = BytesIO()
        df.write_parquet(buf)
        files[f"{name}.parquet"] = buf.getvalue()

    source_facts = ("native.latitude", *extra_source_facts)
    acq_time = datetime(2026, 1, 1, tzinfo=UTC)
    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id=provider_id,
        native_table=NativeTableIdentity(
            repository_path=f"src/rivretrieve/_internal/providers/{provider_id}/catalogue/native.parquet",
            revision="a" * 40,
            sha256="b" * 64,
            byte_size=12,
        ),
        source_records=(
            SourceRecord(
                source_id="issuer",
                issuer="Pilot Agency",
                acquisitions=(
                    AcquisitionRecord(
                        acquisition_id="cap",
                        method="http_request",
                        instant_type="retrieval",
                        description="Pilot capture",
                        requested_from=("https://example.org/stations",),
                        retrieved_at_start=acq_time,
                    ),
                ),
            ),
        ),
        fact_bindings=(
            FactBinding(fact_group="direct", facts=source_facts, source_id="issuer", acquisition_id="cap"),
            FactBinding(
                fact_group="canonical",
                facts=("canonical.station_identity",),
                source_id=None,
                acquisition_id=None,
                transformation=Transformation(
                    name="pilot_transform",
                    external_inputs=(ExternalFactReference(source_id="issuer", fact="native.latitude"),),
                ),
            ),
        ),
        fact_universe=(*source_facts, "canonical.station_identity"),
    )
    all_facts = tuple(
        f"{carrier}.{col}"
        for carrier, schema in (
            ("provider", PROVIDER_INFO_CATALOG_SCHEMA),
            ("station", STATION_CATALOG_SCHEMA),
            ("product", PRODUCT_CATALOG_SCHEMA),
            ("station_product", STATION_PRODUCT_CATALOG_SCHEMA),
        )
        for col in schema.polars_schema
    )
    provenance = complete_transformed_fact_universe(
        provenance,
        all_facts,
        transformation=provenance.fact_bindings[1].transformation,
    )
    declarations = [
        CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision="a" * 40,
            repository_path=f"src/rivretrieve/_internal/providers/{provider_id}/generate_catalogue.py",
            symbol="build_catalogue",
        ),
        CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision="a" * 40,
            repository_path=f"src/rivretrieve/_internal/providers/{provider_id}/origins.py",
            symbol="build_acquisition_provenance",
        ),
        CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision="a" * 40,
            repository_path=f"src/rivretrieve/_internal/providers/{provider_id}/origins.py",
            symbol="STATION_METADATA_FIELDS",
        ),
    ]
    if metadata_implementation is not None:
        declarations.append(
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision="a" * 40,
                repository_path=metadata_implementation[0],
                symbol=metadata_implementation[1],
            )
        )
    build_inputs = CatalogueBuildInputs(
        build=CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision="a" * 40,
            repository_path=f"src/rivretrieve/_internal/providers/{provider_id}/generate_catalogue.py",
            symbol="write_catalogue",
        ),
        inputs=(
            RetainedInputUse(
                reference=ArchiveMemberReference(
                    archive_repository="https://github.com/RivRetrieve/verification-evidence",
                    archive_revision="c" * 40,
                    collection_id="pilot-collection",
                    manifest_sha256="d" * 64,
                    artifact_id="native-table",
                    sha256="b" * 64,
                    byte_size=12,
                    role="derived_input",
                ),
                usage="native_table",
                facts=source_facts,
            ),
        ),
        declarations=tuple(declarations),
    )
    origins = ({col: Field(NativeColumn(col)) for col in stations_df.columns},)
    metadata = build_catalogue_metadata(
        provenance,
        origins,
        files,
        build_inputs=build_inputs,
        native_table=_native(native_df),
        metadata_fields=metadata_fields,
        station_metadata=explicit_metadata,
        metadata_field_catalog=explicit_catalog,
        metadata_implementation=metadata_implementation,
        station_metadata_notice=station_metadata_notice,
        source_descriptions=SourceDescriptions(provider_id=provider_id, descriptions=()),
    )
    assert json.loads(metadata["format.json"])["catalogue_format_version"] == CATALOGUE_FORMAT_VERSION
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in {**files, **metadata}.items():
        (out_dir / name).write_bytes(payload)
    return metadata


def _pilot_stations(provider_id: str, station_ids: list[str]) -> pl.DataFrame:
    n = len(station_ids)
    return pl.DataFrame(
        {
            "provider_id": [provider_id] * n,
            "station_id": station_ids,
            "latitude": [51.0 + i for i in range(n)],
            "longitude": [0.0 + i for i in range(n)],
            "crs": ["EPSG:4326"] * n,
        },
        schema={
            "provider_id": pl.String,
            "station_id": pl.String,
            "latitude": pl.Float64,
            "longitude": pl.Float64,
            "crs": pl.String,
        },
    )


def _pilot_selection(provider_id: str, station_ids: list[str]):
    from rivretrieve._internal.selection import StationLocation, _Selection
    from rivretrieve._internal.source_series import PhysicalFacts, SeriesScope, SourceIdentity, SourceSeries

    stations = _pilot_stations(provider_id, station_ids)
    locations = tuple(
        StationLocation(
            provider_id=row["provider_id"],
            station_id=row["station_id"],
            latitude=row["latitude"],
            longitude=row["longitude"],
            crs=row["crs"],
        )
        for row in stations.iter_rows(named=True)
    )
    series = tuple(
        SourceSeries(
            series_id=f"{provider_id}:{sid}:q",
            provider_id=provider_id,
            station_id=sid,
            product_id="q",
            identity=SourceIdentity(namespace=provider_id, published_id=sid, origin="catalogue", evidence=("pilot",)),
            facts=(PhysicalFacts(facts_id=f"{provider_id}:{sid}:f"),),
        )
        for sid in station_ids
    )
    return _Selection(scope=SeriesScope(), known_series=series, locations=locations)


def test_end_to_end_v4_build_croissant_rdflib_and_public_api_pilots(tmp_path, monkeypatch) -> None:
    import json
    import sys

    import mlcroissant as mlc
    from rdflib import Graph

    import rivretrieve as rr
    from rivretrieve._internal import discovery
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.catalogues.descriptor import _context

    _ = _context
    pilot_a_dir = tmp_path / "pilot_a"
    pilot_a_stations = _pilot_stations("pilot_a", ["1", "2", "3"])
    pilot_a_native = pl.DataFrame(
        {
            "station_id": ["1", "2", "3"],
            "name": ["Alpha", "Beta", "Gamma"],
            "riverName": [["Thames"], ["Severn", "Wye"], []],
            "drain_area_va": ["1,000.0", "100.0", "ND"],
            "contrib_drain_area_va": ["900.0", "80.0", None],
            "alt_va": [" 100.0", "0.00", "ca. 50"],
            "alt_datum_cd": ["NAVD88", "NGVD29", ""],
            "dateOpened": [date(1975, 1, 1), date(1990, 6, 15), None],
            "updatedAt": [datetime(2026, 5, 1, 12, 30, 0), None, None],
            "status": ["Active", "Closed", "Active"],
            "inline_area": ["1088.00 km²", "50.5km²", "ND"],
            "de_area": ["4654,41", "1.234,56", ""],
            "unknown_area": [42.0, None, 10.0],
        },
        schema={
            "station_id": pl.String,
            "name": pl.String,
            "riverName": pl.List(pl.String),
            "drain_area_va": pl.String,
            "contrib_drain_area_va": pl.String,
            "alt_va": pl.String,
            "alt_datum_cd": pl.String,
            "dateOpened": pl.Date,
            "updatedAt": pl.Datetime("us"),
            "status": pl.String,
            "inline_area": pl.String,
            "de_area": pl.String,
            "unknown_area": pl.Float64,
        },
    )
    pilot_a_fields = (
        StationMetadataField("name", "String", core_column="station_name"),
        StationMetadataField("riverName", "List(String)", core_column="water_body_name"),
        StationMetadataField(
            "drain_area_va",
            "String",
            core_column="drainage_area_km2",
            source_unit="sq mi",
            parse_rule=QuantityParseRule(thousands_separator=","),
        ),
        StationMetadataField("contrib_drain_area_va", "String", source_unit="sq mi"),
        StationMetadataField(
            "alt_va",
            "String",
            core_column="elevation_m",
            source_unit="feet",
            parse_rule=QuantityParseRule(strip_whitespace=True),
            datum_field="alt_datum_cd",
            datum_dtype="String",
            datum_support=("source.datum",),
        ),
        StationMetadataField("dateOpened", "Date", description="Station opening date."),
        StationMetadataField("updatedAt", "Datetime", reference_url="https://example.org/docs"),
        StationMetadataField("status", "String"),
        StationMetadataField("inline_area", "String", source_unit="km²"),
        StationMetadataField("de_area", "String", source_unit="km²"),
        StationMetadataField("unknown_area", "Float64"),
    )
    _write_v4_catalogue(
        pilot_a_dir,
        provider_id="pilot_a",
        stations_df=pilot_a_stations,
        native_df=pilot_a_native,
        metadata_fields=pilot_a_fields,
        extra_source_facts=("source.datum",),
        station_metadata_notice="Pilot A verbatim notice.",
    )

    pilot_b_dir = tmp_path / "pilot_b"
    pilot_b_stations = _pilot_stations("pilot_b", ["A", "B", "C"])
    s1 = _native(
        pl.DataFrame(
            {
                "station_id": ["A", "B"],
                "libelle_station": ["Alpha", "Beta 1"],
                "altitude_ref_alti_station": [10.0, 20.0],
                "code_systeme_alti_site": [1, 1],
            },
            schema={
                "station_id": pl.String,
                "libelle_station": pl.String,
                "altitude_ref_alti_station": pl.Float64,
                "code_systeme_alti_site": pl.Int64,
            },
        )
    )
    s2 = _native(pl.DataFrame({"station_id": ["B", "C"], "libelle_station": ["Beta 2", "Gamma"]}))
    f1 = (
        StationMetadataField(
            "libelle_station",
            "String",
            core_column="station_name",
            source_scope="stations",
            source_facts=("source.stations",),
        ),
        StationMetadataField(
            "altitude_ref_alti_station",
            "Float64",
            core_column="elevation_m",
            source_unit="m",
            source_scope="stations",
            source_facts=("source.stations",),
            datum_field="code_systeme_alti_site",
            datum_dtype="Int64",
            datum_support=("source.datum",),
        ),
    )
    f2 = (
        StationMetadataField(
            "libelle_station",
            "String",
            core_column="station_name",
            source_scope="temperature",
            source_facts=("source.temp",),
        ),
    )
    merged_b, catalog_b = merge_scoped_station_metadata(
        "pilot_b",
        pilot_b_stations.select("provider_id", "station_id"),
        (
            ("stations", s1, Field(NativeColumn("station_id")), f1),
            ("temperature", s2, Field(NativeColumn("station_id")), f2),
        ),
        include_source_scopes=True,
    )
    _write_v4_catalogue(
        pilot_b_dir,
        provider_id="pilot_b",
        stations_df=pilot_b_stations,
        native_df=pl.DataFrame({"station_id": ["A", "B", "C"]}),
        metadata_fields=(*f1, *f2),
        explicit_metadata=merged_b,
        explicit_catalog=catalog_b,
        metadata_implementation=("src/rivretrieve/_internal/providers/pilot_b/station_metadata.py", "project"),
        extra_source_facts=("source.stations", "source.temp", "source.datum"),
    )

    pilot_empty_dir = tmp_path / "pilot_empty"
    pilot_empty_stations = _pilot_stations("pilot_empty", ["Z1"])
    _write_v4_catalogue(
        pilot_empty_dir,
        provider_id="pilot_empty",
        stations_df=pilot_empty_stations,
        native_df=pl.DataFrame({"station_id": ["Z1"]}),
        metadata_fields=(),
    )

    for cat_dir, expected_notice in (
        (pilot_a_dir, "Pilot A verbatim notice."),
        (pilot_b_dir, None),
        (pilot_empty_dir, None),
    ):
        artifact = load_packaged_catalogue_artifact(cat_dir, on_issue="raise")
        assert artifact.stations.height >= 1
        desc = json.loads((cat_dir / "croissant.json").read_text(encoding="utf-8"))
        assert "metadata_fields.json" in {d["contentUrl"] for d in desc["distribution"]}
        meta_rs = next(rs for rs in desc["recordSet"] if rs["@id"] == "station_metadata")
        assert meta_rs.get("description") == expected_notice
        dataset = mlc.Dataset(cat_dir / "croissant.json")
        rows = list(dataset.records("station_metadata"))
        assert len(rows) == artifact.stations.height
        graph = Graph().parse(data=json.dumps(desc), format="json-ld", publicID="https://example.org/")
        assert len(graph) > 0

    dirs = {"pilot_a": pilot_a_dir, "pilot_b": pilot_b_dir, "pilot_empty": pilot_empty_dir}
    orig_dir_fn = discovery._catalogue_dir_for_provider
    monkeypatch.setattr(discovery, "_catalogue_dir_for_provider", lambda p: dirs[p] if p in dirs else orig_dir_fn(p))
    monkeypatch.setattr(discovery._registry, "list_provider_ids", lambda: sorted(dirs))

    prov_opens: list[str] = []

    def audit(event, args):
        if event == "open" and args and "provenance" in str(args[0]).rsplit("/", 1)[-1]:
            prov_opens.append(str(args[0]))

    sys.addaudithook(audit)

    sel_a = _pilot_selection("pilot_a", ["1", "2", "3"])
    sel_b = _pilot_selection("pilot_b", ["A", "B", "C"])
    sel_e = _pilot_selection("pilot_empty", ["Z1"])
    sel_multi = _pilot_selection("pilot_a", ["1", "2"])
    from rivretrieve._internal.selection import _Selection
    from rivretrieve._internal.source_series import SeriesScope

    combined = _Selection(
        scope=SeriesScope(),
        known_series=(*sel_multi.known_series, *sel_b.known_series, *sel_e.known_series),
        locations=(*sel_multi.locations, *sel_b.locations, *sel_e.locations),
    )
    empty_sel = _Selection(scope=SeriesScope())

    assert_frame_equal(rr.metadata(empty_sel), pl.DataFrame(schema=CORE_METADATA_SCHEMA))
    assert rr.metadata_by_provider(empty_sel) == {}
    assert_frame_equal(rr.metadata_fields(empty_sel), pl.DataFrame(schema=METADATA_FIELDS_SCHEMA))

    core_multi = rr.metadata(combined)
    assert core_multi.schema == CORE_METADATA_SCHEMA
    assert core_multi.height == 6
    assert_frame_equal(rr.metadata(combined, extra=[]), core_multi)

    with pytest.raises(discovery.MultiProviderSelectionError, match="metadata_by_provider"):
        rr.metadata(combined, extra=True)
    with pytest.raises(TypeError):
        rr.metadata(sel_a, view="source")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        rr.metadata(sel_a, extra=123)  # type: ignore[arg-type]

    extra_a = rr.metadata(sel_a, extra=True)
    assert extra_a["station_name"].to_list() == ["Alpha", "Beta", "Gamma"]
    assert extra_a["water_body_name"].to_list() == ["Thames", None, None]
    assert extra_a["riverName"].to_list() == [["Thames"], ["Severn", "Wye"], []]
    assert extra_a["drainage_area_km2"].to_list() == [
        pytest.approx(1000.0 * 2.589988110336),
        pytest.approx(100.0 * 2.589988110336),
        None,
    ]
    assert extra_a["elevation_m"].to_list() == [pytest.approx(100.0 * 0.3048), 0.0, None]
    assert extra_a["elevation_datum"].to_list() == ["NAVD88", "NGVD29", ""]
    assert "name" not in extra_a.columns
    assert "alt_datum_cd" not in extra_a.columns
    assert extra_a.schema["dateOpened"] == pl.Date
    assert extra_a.schema["updatedAt"] == pl.Datetime("us")

    subset_a = rr.metadata(sel_a, extra=["status", "dateOpened", "status"])
    assert subset_a.columns == [*CORE_METADATA_SCHEMA.names(), "status", "dateOpened"]

    with pytest.raises(ValueError, match="station_name"):
        rr.metadata(sel_a, extra="name")
    with pytest.raises(ValueError, match="Unknown extra"):
        rr.metadata(sel_a, extra="nonexistent")

    by_prov = rr.metadata_by_provider(combined)
    assert list(by_prov.keys()) == ["pilot_a", "pilot_b", "pilot_empty"]
    assert "riverName" in by_prov["pilot_a"].columns
    assert by_prov["pilot_b"]["source_scopes"].to_list() == [["stations"], ["stations", "temperature"], ["temperature"]]
    assert by_prov["pilot_b"]["station_name"].to_list() == ["Alpha", None, "Gamma"]
    assert by_prov["pilot_b"]["elevation_datum"].to_list() == ["1", "1", None]
    assert by_prov["pilot_b"].schema["code_systeme_alti_site"] == pl.Int64
    assert by_prov["pilot_empty"].columns == list(CORE_METADATA_SCHEMA.names())
    with pytest.raises(ValueError, match="Unknown extra"):
        rr.metadata_by_provider(combined, extra="status")

    fields_a = rr.metadata_fields("pilot_a")
    assert fields_a.schema == METADATA_FIELDS_SCHEMA
    assert fields_a.filter(pl.col("column") == "dateOpened")["description"].item() == "Station opening date."
    assert fields_a.filter(pl.col("column") == "updatedAt")["reference_url"].item() == "https://example.org/docs"
    assert rr.metadata_fields("pilot_empty").is_empty()
    assert rr.metadata_fields(sel_b).height == 5
    with pytest.raises(discovery.UnknownProviderError):
        rr.metadata_fields("does_not_exist")
    with pytest.raises(TypeError):
        rr.metadata_fields(123)  # type: ignore[arg-type]

    assert prov_opens == []


def test_v4_failure_isolation_on_malformed_files(tmp_path, monkeypatch) -> None:
    import json

    import rivretrieve as rr
    from rivretrieve._internal import discovery

    good_dir = tmp_path / "good"
    _write_v4_catalogue(
        good_dir,
        provider_id="pilot_bad",
        stations_df=_pilot_stations("pilot_bad", ["1"]),
        native_df=pl.DataFrame({"station_id": ["1"], "label": ["One"]}),
        metadata_fields=(StationMetadataField("label", "String"),),
    )
    sel = _pilot_selection("pilot_bad", ["1"])
    orig_dir_fn = discovery._catalogue_dir_for_provider
    monkeypatch.setattr(
        discovery, "_catalogue_dir_for_provider", lambda p: good_dir if p == "pilot_bad" else orig_dir_fn(p)
    )

    (good_dir / "metadata_fields.json").write_text("{not-json", encoding="utf-8")
    with pytest.raises(FatalContractError):
        rr.metadata(sel)

    (good_dir / "metadata_fields.json").write_text(json.dumps({"not": "a list"}), encoding="utf-8")
    with pytest.raises(FatalContractError):
        rr.metadata(sel)

    (good_dir / "metadata_fields.json").unlink()
    with pytest.raises(FatalContractError):
        rr.metadata(sel)

    (good_dir / "format.json").write_text(json.dumps({"catalogue_format_version": 5}), encoding="utf-8")
    with pytest.raises(FatalContractError):
        rr.metadata(sel)

    symlink_dir = tmp_path / "sym"
    _write_v4_catalogue(
        symlink_dir,
        provider_id="pilot_bad",
        stations_df=_pilot_stations("pilot_bad", ["1"]),
        native_df=pl.DataFrame({"station_id": ["1"], "label": ["One"]}),
        metadata_fields=(StationMetadataField("label", "String"),),
    )
    real_json = tmp_path / "real_fields.json"
    real_json.write_bytes((symlink_dir / "metadata_fields.json").read_bytes())
    (symlink_dir / "metadata_fields.json").unlink()
    (symlink_dir / "metadata_fields.json").symlink_to(real_json)
    monkeypatch.setattr(
        discovery, "_catalogue_dir_for_provider", lambda p: symlink_dir if p == "pilot_bad" else orig_dir_fn(p)
    )
    with pytest.raises(FatalContractError):
        rr.metadata(sel)

    bad_row_dir = tmp_path / "bad_row"
    _write_v4_catalogue(
        bad_row_dir,
        provider_id="pilot_bad",
        stations_df=_pilot_stations("pilot_bad", ["1"]),
        native_df=pl.DataFrame({"station_id": ["1"], "label": ["One"]}),
        metadata_fields=(StationMetadataField("label", "String"),),
    )
    pl.read_parquet(bad_row_dir / "station_metadata.parquet").head(0).write_parquet(
        bad_row_dir / "station_metadata.parquet"
    )
    monkeypatch.setattr(
        discovery, "_catalogue_dir_for_provider", lambda p: bad_row_dir if p == "pilot_bad" else orig_dir_fn(p)
    )
    with pytest.raises(FatalContractError):
        rr.metadata(sel)


def test_metadata_discovery_does_not_import_fetch_or_store_modules() -> None:
    import subprocess
    import sys

    script = """
import sys
import rivretrieve as rr
sel = rr.find(provider="uk_nrfa", station="39001")
before = set(sys.modules)
_ = rr.metadata(sel, extra=True)
_ = rr.metadata_by_provider(sel)
_ = rr.metadata_fields("uk_nrfa")
added = sorted(set(sys.modules) - before)
forbidden = [
    m for m in added
    if any(tok in m for tok in ("_internal.store.", "_internal.transport", "_internal.providers.uk_nrfa.fetch", "_internal.providers.uk_nrfa.parse"))
]
assert not forbidden, f"Unexpected imports: {forbidden}"
"""
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_trailing_decimal_point_quantities_and_usgs_coverage() -> None:
    import rivretrieve as rr

    plain = QuantityParseRule()
    assert plain.parse_float("1002.") == 1002.0
    assert plain.parse_float("0.") == 0.0
    assert plain.parse_float("-1.") == -1.0
    assert plain.parse_float(".") is None
    assert plain.parse_float("-.") is None
    assert plain.parse_float("") is None
    assert plain.parse_float("ND") is None
    ws = QuantityParseRule(strip_whitespace=True)
    assert ws.parse_float(" 100.") == 100.0
    assert ws.parse_float(" -1.") == -1.0
    grouped = QuantityParseRule(thousands_separator=",")
    assert grouped.parse_float("1,002.") == 1002.0
    assert grouped.parse_float("1,02.") is None

    usgs = rr.metadata(rr.find(provider="usgs_nwis"), extra=True)
    assert usgs.schema["drainage_area"] == pl.Float64
    assert usgs.schema["altitude"] == pl.Float64
    drain_non_null = usgs.filter(pl.col("drainage_area").is_not_null())
    assert drain_non_null.height >= 24_000
    assert drain_non_null["drainage_area_km2"].null_count() == 0
    alt_non_null = usgs.filter(pl.col("altitude").is_not_null())
    assert alt_non_null.height >= 23_500
    assert alt_non_null["elevation_m"].null_count() == 0


def test_validate_station_metadata_fields_datum_and_link_invariants() -> None:
    from datetime import UTC, datetime

    from rivretrieve._internal.catalogues.native import RetrievedAt, stamp_native_table
    from rivretrieve._internal.catalogues.station_metadata import (
        build_station_metadata_v4,
        validate_station_metadata_fields,
    )

    native = stamp_native_table(
        pl.DataFrame({"station_id": ["1"], "elev": [12.0], "datum_cd": pl.Series([4], dtype=pl.Int64)}),
        RetrievedAt(datetime(2026, 1, 1, tzinfo=UTC)),
    )
    fields = (
        StationMetadataField(
            "elev",
            "Float64",
            core_column="elevation_m",
            source_unit="m",
            datum_field="datum_cd",
            datum_dtype="Int64",
            datum_support=("source.datum",),
        ),
    )
    table, catalog = build_station_metadata_v4(
        "p_datum",
        native,
        pl.DataFrame({"station_id": ["1"]}),
        Field(NativeColumn("station_id")),
        fields,
    )
    validate_station_metadata_fields("p_datum", table, catalog, fields)

    bad_datum_extra = [
        {**entry, "in_extra": False} if entry["core_column"] == "elevation_datum" else dict(entry) for entry in catalog
    ]
    with pytest.raises(FatalContractError):
        validate_station_metadata_fields("p_datum", table.drop("datum_cd"), bad_datum_extra, fields)

    bad_datum_unit = [
        {**entry, "source_unit": "m"} if entry["core_column"] == "elevation_datum" else dict(entry) for entry in catalog
    ]
    with pytest.raises(FatalContractError):
        validate_station_metadata_fields("p_datum", table, bad_datum_unit, fields)

    bad_link = [
        {**entry, "datum_column": "wrong_col"} if entry["source_field"] == "elev" else dict(entry) for entry in catalog
    ]
    with pytest.raises(FatalContractError):
        validate_station_metadata_fields("p_datum", table, bad_link, fields)


def test_exact_stations_and_constant_datum_subject_of(tmp_path) -> None:
    import json
    from io import BytesIO

    from rivretrieve._internal.catalogue_origins import Field
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.station_metadata import validate_v4_metadata_table

    out = tmp_path / "const_datum"
    stations_df = _pilot_stations("pilot_const", ["1"])
    fields = (
        StationMetadataField(
            "elev",
            "Float64",
            core_column="elevation_m",
            source_unit="m",
            datum="NAVD88",
            datum_support=("source.datum",),
        ),
    )
    _write_v4_catalogue(
        out,
        provider_id="pilot_const",
        stations_df=stations_df,
        native_df=pl.DataFrame({"station_id": ["1"], "elev": [10.0]}),
        metadata_fields=fields,
        extra_source_facts=("source.datum",),
    )
    artifact = load_packaged_catalogue_artifact(out)
    assert artifact.acquisition_provenance is not None
    descriptor = json.loads((out / "croissant.json").read_text(encoding="utf-8"))
    meta_record = next(item for item in descriptor["recordSet"] if item["@id"] == "station_metadata")
    datum_field = next(item for item in meta_record["field"] if item["@id"] == "station_metadata/elevation_datum")
    assert datum_field.get("subjectOf") is not None

    catalog = json.loads((out / "metadata_fields.json").read_text(encoding="utf-8"))
    meta_df = pl.read_parquet(out / "station_metadata.parquet")
    with pytest.raises(FatalContractError):
        validate_v4_metadata_table(
            "pilot_const",
            meta_df,
            catalog,
            expected_stations=pl.DataFrame(schema={"provider_id": pl.String, "station_id": pl.String}),
            exact_stations=True,
        )
    extra_row = pl.concat([meta_df, meta_df.with_columns(pl.lit("999").alias("station_id"))])
    with pytest.raises(FatalContractError):
        validate_v4_metadata_table(
            "pilot_const",
            extra_row,
            catalog,
            expected_stations=stations_df.select("provider_id", "station_id"),
            exact_stations=True,
        )
    files = {p.name: p.read_bytes() for p in out.iterdir() if p.is_file() and p.name != "croissant.json"}
    buf = BytesIO()
    extra_row.write_parquet(buf)
    files["station_metadata.parquet"] = buf.getvalue()
    origins = ({col: Field(NativeColumn(col)) for col in stations_df.columns},)
    with pytest.raises(FatalContractError):
        build_catalogue_descriptor(artifact.acquisition_provenance, origins, files)


def test_v4_symlink_corrupt_catalog_and_unprojected_dtype_mismatch(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil
    from importlib.resources import files
    from pathlib import Path

    import rivretrieve as rr
    import rivretrieve._internal.discovery as discovery

    v4_src = Path(str(files("rivretrieve._internal.providers").joinpath("uk_nrfa", "catalogue")))
    v4_sym = tmp_path / "uk_nrfa_sym"
    shutil.copytree(v4_src, v4_sym)
    real_meta = tmp_path / "real_v4.parquet"
    real_meta.write_bytes((v4_sym / "station_metadata.parquet").read_bytes())
    (v4_sym / "station_metadata.parquet").unlink()
    (v4_sym / "station_metadata.parquet").symlink_to(real_meta)

    orig_dir_fn = discovery._catalogue_dir_for_provider
    monkeypatch.setattr(
        discovery, "_catalogue_dir_for_provider", lambda p: v4_sym if p == "uk_nrfa" else orig_dir_fn(p)
    )
    with pytest.raises(FatalContractError, match="symlink"):
        rr.metadata(rr.find(provider="uk_nrfa", station="39001"))

    v4_bad_cat = tmp_path / "uk_nrfa_bad_cat"
    shutil.copytree(v4_src, v4_bad_cat)
    (v4_bad_cat / "metadata_fields.json").write_text('{"wrong": 1}', encoding="utf-8")
    monkeypatch.setattr(
        discovery, "_catalogue_dir_for_provider", lambda p: v4_bad_cat if p == "uk_nrfa" else orig_dir_fn(p)
    )
    with pytest.raises(FatalContractError):
        rr.metadata_fields("uk_nrfa")

    v4_dir = tmp_path / "v4_bad_dtype"
    _write_v4_catalogue(
        v4_dir,
        provider_id="pilot_dtype",
        stations_df=_pilot_stations("pilot_dtype", ["1"]),
        native_df=pl.DataFrame({"station_id": ["1"], "label": ["One"]}),
        metadata_fields=(StationMetadataField("label", "String"),),
    )
    pl.read_parquet(v4_dir / "station_metadata.parquet").with_columns(
        pl.lit(1, dtype=pl.Int64).alias("label")
    ).write_parquet(v4_dir / "station_metadata.parquet")
    monkeypatch.setattr(
        discovery, "_catalogue_dir_for_provider", lambda p: v4_dir if p == "pilot_dtype" else orig_dir_fn(p)
    )
    with pytest.raises(FatalContractError):
        rr.metadata(_pilot_selection("pilot_dtype", ["1"]), extra=False)


def test_scope_native_station_metadata_validates_identities_and_semi_joins() -> None:
    native = _native(
        pl.DataFrame(
            {
                "hzbnr": ["100", "200", "300"],
                "in_owf": [True, False, True],
                "label": ["A", "B", "C"],
            }
        )
    )
    stations = _keys("at_ehyd", ["100", "300"])
    scoped = scope_native_station_metadata(
        "at_ehyd",
        native,
        stations,
        native_key="hzbnr",
        required_columns=("in_owf",),
    )
    assert scoped["hzbnr"].to_list() == ["100", "300"]
    assert scoped["label"].to_list() == ["A", "C"]

    stations_without_provider = pl.DataFrame({"station_id": ["100"]})
    scoped_no_provider = scope_native_station_metadata(
        "at_ehyd",
        native,
        stations_without_provider,
        native_key="hzbnr",
    )
    assert scoped_no_provider["hzbnr"].to_list() == ["100"]


def test_scope_native_station_metadata_rejects_invalid_inputs() -> None:
    native = _native(
        pl.DataFrame(
            {
                "station_id": ["1", "2"],
                "flag": [True, False],
            }
        )
    )
    with pytest.raises(FatalContractError):
        scope_native_station_metadata("", native, _keys("p", ["1"]))
    with pytest.raises(FatalContractError):
        scope_native_station_metadata("p", native, pl.DataFrame({"station_id": [1]}))
    with pytest.raises(FatalContractError):
        scope_native_station_metadata("p", native, _keys("other", ["1"]))
    with pytest.raises(FatalContractError):
        scope_native_station_metadata("p", native, pl.DataFrame({"provider_id": [1], "station_id": ["1"]}))
    with pytest.raises(FatalContractError):
        scope_native_station_metadata(
            "p",
            native,
            pl.DataFrame(
                {"provider_id": [None], "station_id": ["1"]}, schema={"provider_id": pl.String, "station_id": pl.String}
            ),
        )
    with pytest.raises(FatalContractError):
        scope_native_station_metadata("p", native, _keys("p", [""]))
    with pytest.raises(FatalContractError):
        scope_native_station_metadata(
            "p",
            native,
            pl.DataFrame(
                {"provider_id": ["p"], "station_id": [None]}, schema={"provider_id": pl.String, "station_id": pl.String}
            ),
        )
    with pytest.raises(FatalContractError):
        scope_native_station_metadata("p", native, _keys("p", ["1", "1"]))
    with pytest.raises(FatalContractError):
        scope_native_station_metadata("p", native, _keys("p", ["1"]), required_columns=("missing_col",))
    with pytest.raises(FatalContractError):
        scope_native_station_metadata("p", native, _keys("p", ["1"]), native_key="absent_key")
    with pytest.raises(FatalContractError):
        scope_native_station_metadata(
            "p",
            _native(pl.DataFrame({"station_id": [1, 2]})),
            _keys("p", ["1"]),
        )
    with pytest.raises(FatalContractError):
        scope_native_station_metadata("p", native, _keys("p", ["1", "999"]))
    with pytest.raises(FatalContractError):
        scope_native_station_metadata(
            "p",
            _native(pl.DataFrame({"station_id": ["1", "1"]})),
            _keys("p", ["1", "2"]),
        )
