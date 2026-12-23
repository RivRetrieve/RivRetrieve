"""Synthetic, source-independent coverage for the de_pegelonline catalogue builder.

These tests construct small PEGELONLINE-shaped payloads by hand (not read from any
retained fixture) so every expectation is independently worked out from the
published REST API v2 shape, rather than from the implementation under test.
Figures pinned to a fresh live fetch (station totals, per-timeseries counts, the
NEUSTADT collision) live in a separate, evidence-marked test module.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import NativeTableIdentity, RecordingReference
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    validate_catalogue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_pegelonline import generate_catalogue
from rivretrieve._internal.providers.de_pegelonline.origins import (
    STATION_CATALOGUE_ORIGINS,
    build_acquisition_provenance,
)

RETRIEVED_AT = RetrievedAt(datetime(2026, 11, 24, 17, 20, 15, tzinfo=UTC))


def _provenance():
    """A well-formed but placeholder de_pegelonline provenance for schema-only tests.

    These tests check table shapes against hand-built synthetic payloads, not
    the real committed native table, so the archive identity below need not
    match any real registered collection; only `build_catalogue`'s own
    provider_id/fact-universe self-check (now mandatory once de_pegelonline is
    enrolled in `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`) needs satisfying.
    """
    return build_acquisition_provenance(
        stations_retrieved_at=RETRIEVED_AT.value,
        native_identity=NativeTableIdentity(
            repository_path="src/rivretrieve/_internal/providers/de_pegelonline/catalogue/native.parquet",
            revision="0" * 40,
            sha256="0" * 64,
            byte_size=1,
        ),
        terms_recording=RecordingReference(
            recording_id="de_pegelonline-terms",
            repository_path="tests/test_data/de_pegelonline_terms.html",
            source_url="https://pegelonline.wsv.de/gast/nutzungsbedingungen",
            retrieved_at=RETRIEVED_AT.value,
            media_type="text/html; charset=utf-8",
            sha256="1" * 64,
        ),
        license_exact_text="placeholder licence text for schema-only tests",
    )


def _station(
    uuid: str,
    shortname: str,
    *,
    longname: str | None = None,
    agency: str = "VERDEN",
    km: float | None = 1.74,
    remark: str | None = None,
    longitude: float | None = 10.0,
    latitude: float | None = 52.0,
    water_shortname: str = "ALLER",
    water_longname: str = "ALLER",
    timeseries: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    station: dict[str, object] = {
        "uuid": uuid,
        "number": "48300105",
        "shortname": shortname,
        "longname": longname if longname is not None else shortname,
        "km": km,
        "agency": agency,
        "longitude": longitude,
        "latitude": latitude,
        "water": {"shortname": water_shortname, "longname": water_longname},
        "timeseries": timeseries if timeseries is not None else [],
    }
    if remark is not None:
        station["remark"] = remark
    return station


def _w_series(unit: str, *, gauge_zero_value: float | None = None) -> dict[str, object]:
    series: dict[str, object] = {"shortname": "W", "longname": "WASSERSTAND ROHDATEN", "unit": unit, "equidistance": 15}
    series["gaugeZero"] = (
        None if gauge_zero_value is None else {"unit": "m. ü. NN", "value": gauge_zero_value, "validFrom": "1936-11-01"}
    )
    return series


SAMPLE_PAYLOAD = [
    _station(
        "b475386c-30cc-453a-b3b7-1d17ace13595",
        "CELLE",
        timeseries=[
            _w_series("cm", gauge_zero_value=31.82),
            {"shortname": "WT", "longname": "WASSERTEMPERATUR ROHDATEN", "unit": "°C", "equidistance": 15},
            # TRM/TRM_WT are the "Terminwerte" scheduled-reading variants of W/WT,
            # each keeping its own product_id (step 2 vision). They carry no
            # gaugeZero of their own; the shared gauge reference lives on `W`.
            {
                "shortname": "TRM",
                "longname": "TERMINWERTE",
                "unit": "cm",
                "start": "2026-10-24T05:00:00+02:00",
                "end": "2026-11-24T13:00:00+01:00",
            },
            {
                "shortname": "TRM_WT",
                "longname": "TERMINWERTE WASSERTEMPERATUR",
                "unit": "°C",
                "start": "2026-10-24T07:00:00+02:00",
                "end": "2026-11-24T07:00:00+01:00",
            },
        ],
    ),
    _station(
        "2813f196-3404-4ac2-92be-e288fe1607af",
        "AHSEN SCHLEUSE OW",
        agency="DUISBURG-MEIDERICH",
        remark="",
        timeseries=[_w_series("m+NN")],
    ),
    _station(
        "5cdc6555-87d7-4fcd-834d-cbbe24c9d08b",
        "DIEMELTALSPERRE",
        agency="HANN. MUENDEN",
        remark="Example remark",
        timeseries=[_w_series("m+PNP", gauge_zero_value=0.041)],
    ),
    _station(
        "c389c9e2-a5d8-4104-a4cf-510ade44f143",
        "ACHLEITEN",
        agency="VIA DONAU",
        longitude=None,
        latitude=None,
        timeseries=[_w_series("cm", gauge_zero_value=287.7)],
    ),
    _station(
        "0a111111-0000-0000-0000-000000000001",
        "GIMBSHEIM",
        agency="MAINZ",
        timeseries=[{"shortname": "Q", "longname": "DURCHFLUSS", "unit": "m³/s", "equidistance": 15}],
    ),
    # The real NEUSTADT shortname collision: two distinct uuids, different rivers.
    _station(
        "dda39817-d01d-467f-a6a3-7487011a45d1",
        "NEUSTADT",
        water_shortname="LEINE",
        water_longname="LEINE",
        timeseries=[_w_series("cm", gauge_zero_value=50.0)],
    ),
    _station(
        "3f0b6b74-80a9-4576-a3cb-ea967dfc349f",
        "NEUSTADT",
        water_shortname="OSTSEE",
        water_longname="OSTSEE",
        timeseries=[_w_series("cm", gauge_zero_value=0.0)],
    ),
    # Non-hydrological-only station (only DFH/GRU): dropped at native-table derivation.
    _station(
        "99999999-0000-0000-0000-000000000099",
        "ONLY_BRIDGE_CLEARANCE",
        water_shortname="ELBE",
        water_longname="ELBE",
        timeseries=[{"shortname": "DFH", "longname": "DURCHFAHRTSHOEHE", "unit": "cm", "equidistance": 15}],
    ),
]


def _native_table() -> NativeTable:
    return generate_catalogue.station_native_table(SAMPLE_PAYLOAD, retrieved_at=RETRIEVED_AT)


# --- station_native_table ---------------------------------------------------


def test_station_native_table_parses_core_fields_and_flattens_water():
    table = _native_table()
    row = table.data.filter(pl.col("uuid") == "b475386c-30cc-453a-b3b7-1d17ace13595").row(0, named=True)

    assert row["number"] == "48300105"
    assert row["shortname"] == "CELLE"
    assert row["longname"] == "CELLE"
    assert row["km"] == pytest.approx(1.74)
    assert row["agency"] == "VERDEN"
    assert row["remark"] is None
    assert row["water_shortname"] == "ALLER"
    assert row["water_longname"] == "ALLER"
    assert row["w_unit"] == "cm"
    assert row["w_gauge_zero_value"] == pytest.approx(31.82)
    assert row["w_gauge_zero_unit"] == "m. ü. NN"
    assert {entry["shortname"] for entry in row["timeseries"]} == {"W", "WT", "TRM", "TRM_WT"}


def test_station_native_table_captures_per_timeseries_equidistance():
    table = _native_table()
    row = table.data.filter(pl.col("uuid") == "b475386c-30cc-453a-b3b7-1d17ace13595").row(0, named=True)
    by_shortname = {entry["shortname"]: entry["equidistance"] for entry in row["timeseries"]}

    assert by_shortname["W"] == 15
    assert by_shortname["WT"] == 15
    # TRM/TRM_WT never publish an equidistance (they are scheduled products).
    assert by_shortname["TRM"] is None
    assert by_shortname["TRM_WT"] is None


def test_station_native_table_keeps_gauge_zero_unit_distinct_from_timeseries_unit():
    table = _native_table()
    row = table.data.filter(pl.col("uuid") == "5cdc6555-87d7-4fcd-834d-cbbe24c9d08b").row(0, named=True)

    assert row["w_unit"] == "m+PNP"
    assert row["w_gauge_zero_unit"] == "m. ü. NN"


def test_station_native_table_keeps_blank_remark_distinct_from_absent_remark():
    table = _native_table()
    blank = table.data.filter(pl.col("uuid") == "2813f196-3404-4ac2-92be-e288fe1607af").row(0, named=True)
    present = table.data.filter(pl.col("uuid") == "5cdc6555-87d7-4fcd-834d-cbbe24c9d08b").row(0, named=True)
    absent = table.data.filter(pl.col("uuid") == "b475386c-30cc-453a-b3b7-1d17ace13595").row(0, named=True)

    assert blank["remark"] == ""
    assert present["remark"] == "Example remark"
    assert absent["remark"] is None


def test_station_native_table_records_m_nn_series_without_gauge_zero():
    table = _native_table()
    row = table.data.filter(pl.col("uuid") == "2813f196-3404-4ac2-92be-e288fe1607af").row(0, named=True)

    assert row["w_unit"] == "m+NN"
    assert row["w_gauge_zero_value"] is None
    assert row["w_gauge_zero_unit"] is None


def test_station_native_table_keeps_m_pnp_gauge_zero_distinct_from_m_nn():
    table = _native_table()
    row = table.data.filter(pl.col("uuid") == "5cdc6555-87d7-4fcd-834d-cbbe24c9d08b").row(0, named=True)

    assert row["w_unit"] == "m+PNP"
    assert row["w_gauge_zero_value"] == pytest.approx(0.041)


def test_station_native_table_preserves_null_coordinates_together():
    table = _native_table()
    row = table.data.filter(pl.col("uuid") == "c389c9e2-a5d8-4104-a4cf-510ade44f143").row(0, named=True)

    assert row["latitude"] is None
    assert row["longitude"] is None


def test_station_native_table_rejects_duplicate_uuid():
    duplicated = [*SAMPLE_PAYLOAD, _station("b475386c-30cc-453a-b3b7-1d17ace13595", "DUPLICATE")]

    with pytest.raises(FatalContractError, match="uuid"):
        generate_catalogue.station_native_table(duplicated, retrieved_at=RETRIEVED_AT)


def test_station_native_table_rejects_mismatched_coordinate_nullability():
    malformed = [_station("x", "X", longitude=None, latitude=1.0)]

    with pytest.raises(FatalContractError, match="coordinate"):
        generate_catalogue.station_native_table(malformed, retrieved_at=RETRIEVED_AT)


def test_station_native_table_keeps_neustadt_shortname_collision_as_two_uuids():
    table = _native_table()
    neustadt = table.data.filter(pl.col("shortname") == "NEUSTADT")

    assert neustadt.height == 2
    assert set(neustadt["uuid"]) == {
        "dda39817-d01d-467f-a6a3-7487011a45d1",
        "3f0b6b74-80a9-4576-a3cb-ea967dfc349f",
    }
    assert set(neustadt["water_shortname"]) == {"LEINE", "OSTSEE"}


# --- build_catalogue ---------------------------------------------------------


def _catalogue():
    return generate_catalogue.build_catalogue(
        _native_table(), STATION_CATALOGUE_ORIGINS, acquisition_provenance=_provenance()
    )


def test_build_products_returns_all_five_product_ids_with_distinct_observed_properties():
    catalogue = _catalogue()
    products = catalogue.products.sort("product_id")

    assert products["product_id"].to_list() == ["Q", "TRM", "TRM_WT", "W", "WT"]
    assert products["observed_property"].to_list() == [
        "discharge",
        "stage",
        "water_temperature",
        "stage",
        "water_temperature",
    ]
    assert products.filter(pl.col("product_id") == "W")["unit"].item() == "unknown"
    assert products.filter(pl.col("product_id") == "Q")["unit"].item() == "m3/s"
    assert products.filter(pl.col("product_id") == "WT")["unit"].item() == "degC"
    assert products.filter(pl.col("product_id") == "TRM")["unit"].item() == "cm"
    assert products.filter(pl.col("product_id") == "TRM_WT")["unit"].item() == "degC"
    # TRM and TRM_WT are never folded into the raw series they accompany.
    assert products.filter(pl.col("product_id") == "TRM")["observed_property"].item() == "stage"
    assert products.filter(pl.col("product_id") == "TRM_WT")["observed_property"].item() == "water_temperature"
    assert set(products["statistic"]) == {"unknown"}
    assert set(products["frequency"]) == {"unknown"}


def test_build_stations_maps_missing_coordinates_to_unknown_crs_sentinel():
    catalogue = _catalogue()
    stations = catalogue.stations

    no_coords = stations.filter(pl.col("station_id") == "c389c9e2-a5d8-4104-a4cf-510ade44f143").row(0, named=True)
    with_coords = stations.filter(pl.col("station_id") == "b475386c-30cc-453a-b3b7-1d17ace13595").row(0, named=True)

    assert no_coords["crs"] == "unknown"
    assert no_coords["latitude"] is None
    assert no_coords["longitude"] is None
    assert with_coords["crs"] == "EPSG:4326"


def test_build_station_products_availability_matches_listed_timeseries():
    catalogue = _catalogue()
    pairs = catalogue.station_products

    celle = pairs.filter(pl.col("station_id") == "b475386c-30cc-453a-b3b7-1d17ace13595")
    assert celle.filter(pl.col("product_id") == "W")["availability"].item() == "available"
    assert celle.filter(pl.col("product_id") == "WT")["availability"].item() == "available"
    assert celle.filter(pl.col("product_id") == "TRM")["availability"].item() == "available"
    assert celle.filter(pl.col("product_id") == "TRM_WT")["availability"].item() == "available"
    assert celle.filter(pl.col("product_id") == "Q")["availability"].item() == "unknown"

    gimbsheim = pairs.filter(pl.col("station_id") == "0a111111-0000-0000-0000-000000000001")
    assert gimbsheim.filter(pl.col("product_id") == "Q")["availability"].item() == "available"
    assert gimbsheim.filter(pl.col("product_id") == "W")["availability"].item() == "unknown"

    assert set(pairs["published_record_start_date"]) == {None}
    assert set(pairs["published_record_end_date"]) == {None}


def test_build_provider_info_uses_the_settled_licence_and_live_flags():
    catalogue = _catalogue()
    info = catalogue.provider_info

    assert info["license"] == "placeholder licence text for schema-only tests"
    assert info["live_stations"] is True
    assert info["live_products"] is True
    assert info["live_station_products"] is True
    assert info["bulk_observations"] == "none"
    assert info["catalogue_version"] == "2026-11-24"


def test_build_catalogue_validates_against_all_four_schemas():
    catalogue = _catalogue()
    provider_info_df = pl.DataFrame([catalogue.provider_info], schema=PROVIDER_INFO_CATALOG_SCHEMA.polars_schema)

    validate_catalogue(provider_info_df, PROVIDER_INFO_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(catalogue.products, PRODUCT_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(catalogue.stations, STATION_CATALOG_SCHEMA, on_issue="raise")
    validate_catalogue(catalogue.station_products, STATION_PRODUCT_CATALOG_SCHEMA, on_issue="raise")


def test_build_catalogue_is_gated_on_origins():
    broken = dict(STATION_CATALOGUE_ORIGINS)
    del broken["longitude"]

    with pytest.raises(
        FatalContractError, match=r"de_pegelonline\.longitude: canonical column has no origin declaration"
    ):
        generate_catalogue.build_catalogue(_native_table(), broken, acquisition_provenance=_provenance())


# --- describe_station_products (source_series.parquet) ------------------------


def test_describe_station_products_groups_stations_sharing_identical_facts():
    """CELLE, ACHLEITEN, NEUSTADT (LEINE), and NEUSTADT (OSTSEE) all publish
    `W` as `cm` with the same shared `gaugeZero.unit` text, so they collapse into
    one description rather than being repeated per station."""
    descriptions = generate_catalogue.describe_station_products(_native_table())
    w_cm = next(d for d in descriptions.descriptions if d.product_id == "W" and d.facts[0].source_unit.value == "cm")

    assert set(w_cm.station_ids) == {
        "b475386c-30cc-453a-b3b7-1d17ace13595",  # CELLE
        "c389c9e2-a5d8-4104-a4cf-510ade44f143",  # ACHLEITEN
        "dda39817-d01d-467f-a6a3-7487011a45d1",  # NEUSTADT (LEINE)
        "3f0b6b74-80a9-4576-a3cb-ea967dfc349f",  # NEUSTADT (OSTSEE)
    }


def test_describe_station_products_keeps_m_nn_and_m_pnp_regimes_distinct_from_cm():
    descriptions = generate_catalogue.describe_station_products(_native_table())
    w_descriptions = [d for d in descriptions.descriptions if d.product_id == "W"]
    units = {d.facts[0].source_unit.value for d in w_descriptions}

    assert units == {"cm", "m+NN", "m+PNP"}
    m_nn = next(d for d in w_descriptions if d.facts[0].source_unit.value == "m+NN")
    assert m_nn.station_ids == ("2813f196-3404-4ac2-92be-e288fe1607af",)  # AHSEN


def test_describe_station_products_trm_inherits_w_gauge_zero_unit_text():
    """TRM never carries its own `gaugeZero`; it must inherit CELLE's `W`
    vertical-datum text rather than leaving its vertical datum source-silent."""
    descriptions = generate_catalogue.describe_station_products(_native_table())
    trm = next(d for d in descriptions.descriptions if d.product_id == "TRM")

    assert trm.facts[0].vertical_datum.value == "m. ü. NN"
    assert trm.station_ids == ("b475386c-30cc-453a-b3b7-1d17ace13595",)  # CELLE


def test_station_native_table_drops_non_hydrological_only_stations():
    table = _native_table()
    uuids = set(table.data["uuid"].to_list())
    assert "99999999-0000-0000-0000-000000000099" not in uuids
    assert table.data.height == len(SAMPLE_PAYLOAD) - 1


def test_describe_station_products_order_is_deterministic_across_fact_segments():
    nhn_station = _station(
        "11111111-2222-3333-4444-555555555555",
        "WALTROP_NHN",
        timeseries=[
            {
                "shortname": "W",
                "longname": "WASSERSTAND ROHDATEN",
                "unit": "cm",
                "equidistance": 15,
                "gaugeZero": {"unit": "m. ü. NHN", "value": 40.0, "validFrom": "2000-01-01"},
            }
        ],
    )
    payload = [*SAMPLE_PAYLOAD, nhn_station]
    forward = generate_catalogue.describe_station_products(
        generate_catalogue.station_native_table(payload, retrieved_at=RETRIEVED_AT)
    )
    reversed_table = generate_catalogue.station_native_table(list(reversed(payload)), retrieved_at=RETRIEVED_AT)
    backward = generate_catalogue.describe_station_products(reversed_table)
    assert forward == backward
    w_cm_keys = [
        (d.product_id, d.identity.namespace, d.identity.published_id or "", tuple(f.facts_id for f in d.facts))
        for d in forward.descriptions
        if d.product_id == "W" and d.facts[0].source_unit.value == "cm"
    ]
    assert len(w_cm_keys) == 2
    assert w_cm_keys == sorted(w_cm_keys)


def test_describe_station_products_covers_every_product_and_excludes_dropped_stations():
    descriptions = generate_catalogue.describe_station_products(_native_table())

    assert {d.product_id for d in descriptions.descriptions} == {"W", "WT", "TRM", "TRM_WT", "Q"}
    all_station_ids = {station_id for d in descriptions.descriptions for station_id in d.station_ids}
    assert "99999999-0000-0000-0000-000000000099" not in all_station_ids


def test_describe_station_products_is_provider_scoped():
    descriptions = generate_catalogue.describe_station_products(_native_table())

    assert descriptions.provider_id == "de_pegelonline"


# --- station metadata ---------------------------------------------------------


def test_station_metadata_projects_names_and_the_w_vertical_datum_regime():
    from rivretrieve._internal.catalogue_origins import Field
    from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
    from rivretrieve._internal.providers.de_pegelonline.origins import STATION_METADATA_FIELDS

    table = _native_table()
    stations = generate_catalogue.build_stations(table)
    station_origin = STATION_CATALOGUE_ORIGINS["station_id"]
    assert isinstance(station_origin, Field)
    metadata, catalog = build_station_metadata_v4(
        "de_pegelonline", table, stations, station_origin, STATION_METADATA_FIELDS
    )

    celle = metadata.filter(pl.col("station_id") == "b475386c-30cc-453a-b3b7-1d17ace13595").row(0, named=True)
    assert celle["elevation_m"] == 31.82
    assert celle["elevation_datum"] == "m. ü. NN"
    assert celle["station_name"] is not None
    assert "shortname" in metadata.columns

    elev_entry = next(entry for entry in catalog if entry["source_field"] == "w_gauge_zero_value")
    assert elev_entry["source_unit"] == "m"
    assert elev_entry["datum_column"] == "w_gauge_zero_unit"
    assert elev_entry["datum_support_fact"] is not None

    m_nn = metadata.filter(pl.col("station_id") == "2813f196-3404-4ac2-92be-e288fe1607af").row(0, named=True)
    assert m_nn["elevation_m"] is None
    assert m_nn["elevation_datum"] is None

    water = metadata.filter(pl.col("station_id") == "dda39817-d01d-467f-a6a3-7487011a45d1").row(0, named=True)
    assert water["water_body_name"] == "LEINE"
    assert water["water_shortname"] == "LEINE"


# --- acquisition provenance ---------------------------------------------------


def test_build_acquisition_provenance_is_internally_closed():
    from rivretrieve._internal.acquisition_provenance import NativeTableIdentity, RecordingReference
    from rivretrieve._internal.providers.de_pegelonline.origins import build_acquisition_provenance

    terms_recording = RecordingReference(
        recording_id="de_pegelonline-terms",
        repository_path="tests/test_data/de_pegelonline_terms.html",
        source_url="https://pegelonline.wsv.de/gast/nutzungsbedingungen",
        retrieved_at=datetime(2026, 11, 24, 17, 27, 46, tzinfo=UTC),
        media_type="text/html; charset=utf-8",
        sha256="d5e9194b6fb981df5eba1032c3d76d068a04123d05242a9549cb7b09e0013981",
    )
    provenance = build_acquisition_provenance(
        stations_retrieved_at=RETRIEVED_AT.value,
        native_identity=NativeTableIdentity(
            repository_path="src/rivretrieve/_internal/providers/de_pegelonline/catalogue/native.parquet",
            revision="0" * 40,
            sha256="1" * 64,
            byte_size=123,
        ),
        terms_recording=terms_recording,
        license_exact_text=(
            "Informationen, Produkte oder Dienste, die Sie von dieser Website erhalten, dürfen übernommen "
            "werden. Dies geschieht auf der Grundlage der Lizenz DL-DE->Zero-2.0"
        ),
    )

    assert provenance.provider_id == "de_pegelonline"
    assert {statement.kind for source in provenance.source_records for statement in source.statements} == {"license"}


def test_read_catalogue_sources_and_main_cli_compose_offline(tmp_path: Path):
    import hashlib
    import json

    from rivretrieve._internal.acquisition_provenance import (
        ArchiveMemberReference,
        AuthoredDeclarationInput,
        CatalogueBuildInputs,
        CodeReference,
        RetainedInputReceipt,
        RetainedInputReference,
        RetainedInputUse,
    )
    from rivretrieve._internal.catalogues.native import write_native_table

    evidence_root = tmp_path / "evidence"
    official_dir = evidence_root / "maintenance/catalogue/de_pegelonline/official"
    official_dir.mkdir(parents=True)

    stations_path = official_dir / "stations.json"
    stations_bytes = json.dumps(SAMPLE_PAYLOAD).encode("utf-8")
    stations_path.write_bytes(stations_bytes)

    terms_path = official_dir / "terms.html"
    terms_bytes = (
        b"<html><body><p>Informationen, Produkte oder Dienste, die Sie von dieser Website erhalten, "
        b"d&uuml;rfen &uuml;bernommen werden. Dies geschieht auf der Grundlage der Lizenz "
        b'<a href="https://www.govdata.de/dl-de/zero-2-0">DL-DE-&gt;Zero-2.0</a></p></body></html>'
    )
    terms_path.write_bytes(terms_bytes)

    native_path = official_dir / "native.parquet"
    native = generate_catalogue.station_native_table(
        SAMPLE_PAYLOAD,
        retrieved_at=RetrievedAt(generate_catalogue.ATTESTED_STATIONS_RETRIEVED_AT),
    )
    write_native_table(native, native_path)
    native_bytes = native_path.read_bytes()

    rev = "a" * 40
    manifest_sha = "b" * 64

    def _ref(rel: str, data: bytes, role: str, art_id: str) -> RetainedInputReference:
        return RetainedInputReference(
            consumer_path=rel,
            archive_repository="https://github.com/RivRetrieve/verification-evidence",
            archive_revision=rev,
            collection_id="de_pegelonline-catalogue-2026-11-30-v1",
            manifest_sha256=manifest_sha,
            artifact_id=art_id,
            sha256=hashlib.sha256(data).hexdigest(),
            byte_size=len(data),
            role=role,
        )

    native_ref = _ref(
        "maintenance/catalogue/de_pegelonline/official/native.parquet", native_bytes, "derived_input", "native"
    )
    stations_ref = _ref(
        "maintenance/catalogue/de_pegelonline/official/stations.json", stations_bytes, "publisher_original", "stations"
    )
    terms_ref = _ref(
        "maintenance/catalogue/de_pegelonline/official/terms.html", terms_bytes, "publisher_original", "terms"
    )

    review_path = evidence_root / "maintenance/catalogue/de_pegelonline/station_metadata.json"
    review_path.parent.mkdir(parents=True, exist_ok=True)
    review_bytes = b'{"provider_id":"de_pegelonline"}'
    review_path.write_bytes(review_bytes)
    review_decl = CodeReference(
        repository="https://github.com/RivRetrieve/verification-evidence",
        revision=rev,
        repository_path="declarations/de_pegelonline/station_metadata.json",
        symbol=None,
    )

    receipt = RetainedInputReceipt(
        schema_version=3,
        archive_code_revision=rev,
        code_revision=rev,
        declaration_revision=rev,
        inputs=(native_ref, stations_ref, terms_ref),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path="maintenance/catalogue/de_pegelonline/station_metadata.json",
                declaration=review_decl,
                sha256=hashlib.sha256(review_bytes).hexdigest(),
                byte_size=len(review_bytes),
            ),
        ),
    )
    receipt_file = tmp_path / "receipt.json"
    receipt_file.write_text(receipt.model_dump_json(), encoding="utf-8")

    sources = generate_catalogue.read_catalogue_sources(evidence_root, input_receipt=receipt)
    assert sources.checked_on.isoformat() == "2026-11-24"
    assert sources.provenance.native_table is not None
    assert sources.provenance.native_table.location_kind == "retained"

    from rivretrieve._internal.providers.de_pegelonline.origins import NATIVE_TABLE_REVISION

    assert sources.provenance.native_table.revision == NATIVE_TABLE_REVISION

    other_rev = "c" * 40
    receipt_other_archive = receipt.model_copy(
        update={
            "archive_code_revision": other_rev,
            "declaration_revision": other_rev,
            "inputs": tuple(item.model_copy(update={"archive_revision": other_rev}) for item in receipt.inputs),
        }
    )
    sources_other = generate_catalogue.read_catalogue_sources(evidence_root, input_receipt=receipt_other_archive)
    assert sources_other.provenance.native_table is not None
    assert sources_other.provenance.native_table.revision == NATIVE_TABLE_REVISION

    def _archive_member(r: RetainedInputReference) -> ArchiveMemberReference:
        return ArchiveMemberReference(
            archive_repository=r.archive_repository,
            archive_revision=r.archive_revision,
            collection_id=r.collection_id,
            manifest_sha256=r.manifest_sha256,
            artifact_id=r.artifact_id,
            sha256=r.sha256,
            byte_size=r.byte_size,
            role=r.role,
        )

    from rivretrieve._internal.providers.de_pegelonline.origins import CATALOGUE_BUILD_DECLARATIONS

    build_inputs = CatalogueBuildInputs(
        build=CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision=rev,
            repository_path="src/rivretrieve/_internal/providers/de_pegelonline/generate_catalogue.py",
            symbol="write_catalogue",
        ),
        declarations=tuple(
            review_decl
            if symbol is None
            else CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve",
                revision=rev,
                repository_path=path,
                symbol=symbol,
            )
            for path, symbol in CATALOGUE_BUILD_DECLARATIONS
        ),
        inputs=(
            RetainedInputUse(
                reference=_archive_member(native_ref),
                usage="native_table",
                facts=(
                    "source.station.native_identity",
                    "source.station.native_geometry",
                    "source.station.documented_crs",
                    "source.product.native_timeseries_shortnames",
                    "source.product.temporal_meaning",
                    "source.station_product.native_timeseries_listing",
                    "source.station.timeseries_entry",
                    "source.station.gauge_zero",
                    "source.station.timeseries_equidistance",
                ),
            ),
            RetainedInputUse(
                reference=_archive_member(stations_ref),
                usage="recording",
                facts=(
                    "source.station.native_identity",
                    "source.station.native_geometry",
                    "source.station.documented_crs",
                    "source.product.native_timeseries_shortnames",
                    "source.product.temporal_meaning",
                    "source.station_product.native_timeseries_listing",
                    "source.station.timeseries_entry",
                    "source.station.gauge_zero",
                    "source.station.timeseries_equidistance",
                ),
            ),
            RetainedInputUse(
                reference=_archive_member(terms_ref),
                usage="recording",
                facts=("source.de_pegelonline.license_statement",),
            ),
        ),
    )
    build_inputs_file = tmp_path / "build-inputs.json"
    build_inputs_file.write_text(build_inputs.model_dump_json(), encoding="utf-8")

    # Refuse writing inside a .git checkout
    git_checkout = tmp_path / "repo"
    (git_checkout / ".git").mkdir(parents=True)
    with pytest.raises(FatalContractError, match="outside source checkouts"):
        generate_catalogue.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_file),
                "--build-inputs",
                str(build_inputs_file),
                "--out",
                str(git_checkout / "out"),
            ]
        )

    out_dir = tmp_path / "candidate"
    assert (
        generate_catalogue.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_file),
                "--build-inputs",
                str(build_inputs_file),
                "--out",
                str(out_dir),
            ]
        )
        == 0
    )
    assert (out_dir / "provider.json").is_file()
    assert (out_dir / "croissant.json").is_file()
    assert not (out_dir / "native.parquet").exists()

    # Refuse recomputed native mismatch (drop a kept hydrological station)
    altered = [*SAMPLE_PAYLOAD[:-2]]
    stations_path.write_bytes(json.dumps(altered).encode("utf-8"))
    altered_bytes = stations_path.read_bytes()
    receipt2 = receipt.model_copy(
        update={
            "inputs": (
                native_ref,
                stations_ref.model_copy(
                    update={"sha256": hashlib.sha256(altered_bytes).hexdigest(), "byte_size": len(altered_bytes)}
                ),
                terms_ref,
            )
        }
    )
    with pytest.raises(FatalContractError, match="recomputed native table differs"):
        generate_catalogue.read_catalogue_sources(evidence_root, input_receipt=receipt2)

    stations_path.write_bytes(json.dumps(SAMPLE_PAYLOAD).encode("utf-8"))
    bad_terms = b"<html><body><p>Paraphrased DL-DE-Zero license</p></body></html>"
    (evidence_root / "maintenance/catalogue/de_pegelonline/official/terms.html").write_bytes(bad_terms)
    receipt3 = receipt.model_copy(
        update={
            "inputs": (
                native_ref,
                stations_ref,
                terms_ref.model_copy(
                    update={"sha256": hashlib.sha256(bad_terms).hexdigest(), "byte_size": len(bad_terms)}
                ),
            )
        }
    )
    with pytest.raises(FatalContractError, match="quotation is absent from recorded bytes"):
        generate_catalogue.read_catalogue_sources(evidence_root, input_receipt=receipt3)
