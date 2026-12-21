"""Synthetic unit tests for au_bom's catalogue-building logic."""

from __future__ import annotations

from datetime import UTC, datetime

import polars as pl
import pytest

from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.au_bom.generate_catalogue import (
    build_products,
    river_gauge_native_table,
    station_native_table,
    timeseries_list_associations,
)
from rivretrieve._internal.providers.au_bom.origins import GEOREFSYSTEM_TO_EPSG_CONVERSION, NativeColumn


def _station_doc(rows: list[list[str]]) -> list[list[str]]:
    header = [
        "station_no",
        "station_name",
        "station_longname",
        "station_latitude",
        "station_longitude",
        "station_georefsystem",
        "site_no",
        "DATA_OWNER",
        "DATA_OWNER_NAME",
        "WDTF_REGULATION",
        "REGULATION_NAME",
    ]
    padded = [row + [""] * (len(header) - len(row)) for row in rows]
    return [header, *padded]


def test_station_native_table_dedupes_within_and_across_lists() -> None:
    discharge = _station_doc(
        [
            ["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84 (3D)"],
            # A duplicate row for the same station_no with slightly different text, as observed live.
            ["225213A", "ABERFELDY BEARDMORE", "Aberfeldy River at Beardmore", "-37.85387", "146.43303", "GDA94 2D"],
            [
                "225213A",
                "ABERFELDY BEARDMORES",
                "Aberfeldy River at Beardmores",
                "-37.853949",
                "146.433164",
                "GDA94 2D",
            ],
        ]
    )
    stage = _station_doc([["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84 (3D)"]])
    temperature = _station_doc([])

    docs = {
        "station_list_discharge": discharge,
        "station_list_stage": stage,
        "station_list_temperature": temperature,
    }
    table, ambiguous = station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))
    assert table.data.height == 2
    assert ambiguous == ("225213A",)
    row = table.data.filter(pl.col("station_no") == "225213A").row(0, named=True)
    # Keeps the first-seen record (discharge list, first occurrence).
    assert row["station_name"] == "ABERFELDY BEARDMORE"


def test_station_native_table_raises_when_truly_empty() -> None:
    empty = _station_doc([])
    docs = {"station_list_discharge": empty, "station_list_stage": empty, "station_list_temperature": empty}
    with pytest.raises(FatalContractError):
        station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))


def test_river_gauge_native_table_scopes_to_witnessed_stations() -> None:
    discharge = _station_doc(
        [
            ["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84 (3D)"],
            ["999999", "Unwitnessed", "Unwitnessed Station", "-10.0", "130.0", "GDA94 2D"],
        ]
    )
    docs = {"station_list_discharge": discharge, "station_list_stage": discharge, "station_list_temperature": discharge}
    all_stations, _ = station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))
    scoped = river_gauge_native_table(all_stations, {"410730"})
    assert scoped.data["station_no"].to_list() == ["410730"]


def test_river_gauge_native_table_raises_if_witnessed_station_is_missing() -> None:
    discharge = _station_doc([["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84 (3D)"]])
    docs = {"station_list_discharge": discharge, "station_list_stage": discharge, "station_list_temperature": discharge}
    all_stations, _ = station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))
    with pytest.raises(FatalContractError):
        river_gauge_native_table(all_stations, {"410730", "does-not-exist"})


def test_timeseries_list_associations_rejects_unexpected_station() -> None:
    doc = [["ts_id", "station_no"], ["1573010", "410730"]]
    with pytest.raises(FatalContractError):
        timeseries_list_associations(doc, product_id="discharge_daily_mean_24hr", station_ids={"999999"})


def test_build_products_has_18_rows_matching_the_settled_scope() -> None:
    products = build_products()
    assert products.height == 18
    by_quantity = products.group_by("observed_property").len().sort("observed_property")
    assert by_quantity["len"].to_list() == [7, 6, 5]  # discharge, stage, water_temperature
    assert set(products["unit"].unique().to_list()) == {"m3/s", "m", "degC"}


def test_describe_catalogue_source_unit_is_boms_native_unit_not_the_canonical_one() -> None:
    """source_unit must be BoM's native unit (cumec/m/°C), not the already-converted canonical one (#965)."""
    from dataclasses import dataclass

    from rivretrieve._internal.providers.au_bom.catalogue_series import describe_catalogue

    @dataclass
    class _StubArtifact:
        products: pl.DataFrame

    descriptions = describe_catalogue(_StubArtifact(products=build_products()))
    source_units = {d.product_id: d.facts[0].source_unit.value for d in descriptions.descriptions}
    assert {source_units[p] for p in source_units if p.startswith("discharge")} == {"cumec"}
    assert {source_units[p] for p in source_units if p.startswith("stage")} == {"m"}
    assert {source_units[p] for p in source_units if p.startswith("water_temperature")} == {"°C"}


def test_georefsystem_to_epsg_conversion_maps_known_and_unknown_values() -> None:
    conversion = GEOREFSYSTEM_TO_EPSG_CONVERSION
    native_column = NativeColumn("station_georefsystem")
    cases = {
        "WGS84": "EPSG:4326",
        "WGS84 (3D)": "EPSG:4326",
        "GDA94 2D": "EPSG:4283",
        "MGA Zone 54": "EPSG:4283",
        "AGD66": "EPSG:4202",
        "AMG Zone 58": "EPSG:4202",
        "---": "unknown",
        "something new": "unknown",
    }
    for value, expected in cases.items():
        assert conversion.apply("crs", native_column, {"station_georefsystem": value}) == expected


def test_georefsystem_conversion_rejects_other_canonical_columns() -> None:
    conversion = GEOREFSYSTEM_TO_EPSG_CONVERSION
    with pytest.raises(ValueError, match="only defined for crs"):
        conversion.apply("latitude", NativeColumn("station_georefsystem"), {"station_georefsystem": "WGS84"})


def test_georefsystem_conversion_treats_a_missing_value_as_unknown_not_an_error() -> None:
    """Matches build_stations()'s own falsy guard (#965): a null station_georefsystem

    must not crash the origin certifier differently than build_stations() handles the
    exact same missing-field case; both now agree on "unknown".
    """
    conversion = GEOREFSYSTEM_TO_EPSG_CONVERSION
    native_column = NativeColumn("station_georefsystem")
    assert conversion.apply("crs", native_column, {"station_georefsystem": None}) == "unknown"
    assert conversion.apply("crs", native_column, {"station_georefsystem": ""}) == "unknown"


def test_station_native_table_preserves_curated_owner_and_regulation_metadata() -> None:
    from rivretrieve._internal.catalogue_origins import Field
    from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
    from rivretrieve._internal.providers.au_bom.origins import STATION_METADATA_FIELDS

    discharge = _station_doc(
        [
            [
                "410730",
                "Cotter R.",
                "Cotter River at Gingera",
                "-35.588",
                "148.822",
                "WGS84 (3D)",
                "S410730",
                "w00068",
                "Icon Water",
                "unreg",
                "Unregulated",
            ],
            [
                "410731",
                "Gudgenby R.",
                "Gudgenby River at Tennent",
                "-35.571",
                "149.069",
                "GDA94 2D",
                "S410731",
                "",
                "",
                "",
                "",
            ],
        ]
    )
    empty = _station_doc([])
    docs = {
        "station_list_discharge": discharge,
        "station_list_stage": empty,
        "station_list_temperature": empty,
    }
    native, ambiguous = station_native_table(docs, retrieved_at=RetrievedAt(datetime(2026, 11, 2, tzinfo=UTC)))
    assert ambiguous == ()
    stations = pl.DataFrame({"provider_id": ["au_bom", "au_bom"], "station_id": ["410730", "410731"]})
    projected, catalog = build_station_metadata_v4(
        "au_bom", native, stations, Field(NativeColumn("station_no")), STATION_METADATA_FIELDS
    )
    assert {entry["source_field"] for entry in catalog} == {
        "station_name",
        "station_longname",
        "station_georefsystem",
        "site_no",
        "DATA_OWNER",
        "DATA_OWNER_NAME",
        "WDTF_REGULATION",
        "REGULATION_NAME",
    }
    rows = {row["station_id"]: row for row in projected.iter_rows(named=True)}
    assert rows["410730"]["station_name"] == "Cotter R."
    assert rows["410730"]["station_longname"] == "Cotter River at Gingera"
    assert rows["410730"]["station_georefsystem"] == "WGS84 (3D)"
    assert rows["410730"]["site_no"] == "S410730"
    assert rows["410730"]["DATA_OWNER"] == "w00068"
    assert rows["410730"]["DATA_OWNER_NAME"] == "Icon Water"
    assert rows["410730"]["WDTF_REGULATION"] == "unreg"
    assert rows["410730"]["REGULATION_NAME"] == "Unregulated"
    assert rows["410731"]["DATA_OWNER"] is None
    assert rows["410731"]["DATA_OWNER_NAME"] is None
    assert rows["410731"]["WDTF_REGULATION"] is None
    assert rows["410731"]["REGULATION_NAME"] is None
