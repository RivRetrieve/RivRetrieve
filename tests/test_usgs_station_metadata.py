"""Synthetic controls for modern names and agency-qualified legacy enrichment."""

from datetime import UTC, datetime

import polars as pl
import pytest

from rivretrieve._internal.catalogues.native import RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.station_metadata import QuantityParseRule, StationMetadataField
from rivretrieve._internal.providers.usgs_nwis.station_metadata import (
    LEGACY_SITEFILE_SCOPE,
    LEGACY_SITEFILE_USGS_SCOPE,
    MODERN_SCOPE,
    project_modern_station_metadata,
)

FIELDS = (
    StationMetadataField(
        "monitoring_location_name",
        "String",
        core_column="station_name",
        source_scope=MODERN_SCOPE,
    ),
    StationMetadataField(
        "drain_area_va",
        "String",
        core_column="drainage_area_km2",
        source_unit="sq mi",
        source_scope=LEGACY_SITEFILE_SCOPE,
        parse_rule=QuantityParseRule(),
    ),
    StationMetadataField(
        "alt_va",
        "String",
        core_column="elevation_m",
        source_unit="feet",
        source_scope=LEGACY_SITEFILE_USGS_SCOPE,
        parse_rule=QuantityParseRule(),
    ),
)


def native(data):
    return stamp_native_table(pl.DataFrame(data), RetrievedAt(datetime(2026, 1, 1, tzinfo=UTC)))


def test_modern_name_is_authoritative_with_legacy_quantities():
    modern = native(
        {
            "agency_code": ["USGS"],
            "monitoring_location_number": ["001"],
            "station_id": ["001"],
            "monitoring_location_id": ["USGS-001"],
            "monitoring_location_name": ["Modern name"],
        }
    )
    legacy = native(
        {
            "agency_cd": ["USGS"],
            "site_no": ["001"],
            "station_nm": ["Old name"],
            "drain_area_va": ["12.5"],
            "alt_va": ["100"],
        }
    )
    result, catalog = project_modern_station_metadata(modern, legacy, pl.DataFrame({"station_id": ["001"]}), FIELDS)
    row = result.row(0, named=True)
    assert row["station_name"] == "Modern name"
    assert row["drain_area_va"] == "12.5"
    assert row["alt_va"] == "100"
    assert row["drainage_area_km2"] == pytest.approx(12.5 * 2.589988110336)
    assert row["elevation_m"] == pytest.approx(100.0 * 0.3048)
    assert row["water_body_name"] is None
    assert row["source_scopes"] == [LEGACY_SITEFILE_SCOPE, LEGACY_SITEFILE_USGS_SCOPE, MODERN_SCOPE]
    assert {entry["source_field"] for entry in catalog if entry["support_fact"] is not None} == {
        "monitoring_location_name",
        "drain_area_va",
        "alt_va",
    }


def test_enrichment_requires_matching_agency_and_elevation_requires_usgs():
    modern = native(
        {
            "agency_code": ["USGS", "OTHER", "USGS"],
            "monitoring_location_number": ["001", "002", "003"],
            "station_id": ["001", "002", "003"],
            "monitoring_location_id": ["USGS-001", "OTHER-002", "USGS-003"],
            "monitoring_location_name": [None, "Other gauge", "Modern only"],
        }
    )
    legacy = native(
        {
            "agency_cd": ["OTHER", "OTHER"],
            "site_no": ["001", "002"],
            "station_nm": ["Wrong agency name", "Old other name"],
            "drain_area_va": ["999", None],
            "alt_va": ["999", "200"],
        }
    )
    result, catalog = project_modern_station_metadata(
        modern, legacy, pl.DataFrame({"station_id": ["001", "002", "003"]}), FIELDS
    )
    rows = {row["station_id"]: row for row in result.iter_rows(named=True)}
    assert rows["001"]["station_name"] is None
    assert rows["001"]["drain_area_va"] is None
    assert rows["001"]["alt_va"] is None
    assert rows["001"]["source_scopes"] == [MODERN_SCOPE]
    assert rows["002"]["station_name"] == "Other gauge"
    assert rows["002"]["drain_area_va"] is None
    assert rows["002"]["alt_va"] is None
    assert rows["002"]["source_scopes"] == [LEGACY_SITEFILE_SCOPE, MODERN_SCOPE]
    assert rows["003"]["station_name"] == "Modern only"
    assert rows["003"]["drain_area_va"] is None
    assert rows["003"]["alt_va"] is None
    assert rows["003"]["source_scopes"] == [MODERN_SCOPE]
    area_entry = next(entry for entry in catalog if entry["source_field"] == "drain_area_va")
    assert area_entry["source_unit"] == "sq mi"


def test_colliding_agency_metadata_stays_with_canonical_identity():
    modern = native(
        {
            "agency_code": ["CA574", "USGS"],
            "monitoring_location_number": ["001", "001"],
            "station_id": ["001", "USGS-001"],
            "monitoring_location_id": ["CA574-001", "USGS-001"],
            "monitoring_location_name": ["Other", "USGS"],
        }
    )
    legacy = native(
        {
            "agency_cd": ["CA574", "USGS"],
            "site_no": ["001", "001"],
            "drain_area_va": ["12", "34"],
            "alt_va": ["99", "56"],
        }
    )
    result, _ = project_modern_station_metadata(
        modern, legacy, pl.DataFrame({"station_id": ["001", "USGS-001"]}), FIELDS
    )
    rows = {row["station_id"]: row for row in result.iter_rows(named=True)}
    assert rows["001"]["drain_area_va"] == "12"
    assert rows["001"]["alt_va"] is None
    assert rows["001"]["source_scopes"] == [LEGACY_SITEFILE_SCOPE, MODERN_SCOPE]
    assert rows["USGS-001"]["drain_area_va"] == "34"
    assert rows["USGS-001"]["alt_va"] == "56"
    assert rows["USGS-001"]["source_scopes"] == [LEGACY_SITEFILE_SCOPE, LEGACY_SITEFILE_USGS_SCOPE, MODERN_SCOPE]


@pytest.mark.parametrize("datum", ["NAVD88", "NGVD29"])
def test_conflicting_quantity_spelling_is_omitted_without_losing_exact_agreement(datum):
    modern = native(
        {
            "agency_code": ["USGS"],
            "monitoring_location_number": ["09372200"],
            "station_id": ["09372200"],
            "monitoring_location_name": ["Modern"],
        }
    )
    legacy = native(
        {
            "agency_cd": ["USGS", "USGS"],
            "site_no": ["09372200", "09372200"],
            "drain_area_va": ["720.00", "720.0"],
            "contrib_drain_area_va": ["700", "700"],
            "alt_va": ["100", "100"],
            "alt_datum_cd": ["NAVD88", datum],
            "dec_lat_va": ["1", "2"],
        }
    )
    fields = (
        *FIELDS[:2],
        StationMetadataField(
            "alt_va",
            "String",
            core_column="elevation_m",
            source_unit="feet",
            datum_field="alt_datum_cd",
            datum_dtype="String",
            datum_support=("source.datum",),
            source_scope=LEGACY_SITEFILE_USGS_SCOPE,
            parse_rule=QuantityParseRule(),
        ),
        StationMetadataField(
            "contrib_drain_area_va",
            "String",
            source_unit="sq mi",
            source_scope=LEGACY_SITEFILE_SCOPE,
        ),
    )
    result, _ = project_modern_station_metadata(modern, legacy, pl.DataFrame({"station_id": ["09372200"]}), fields)
    row = result.row(0, named=True)
    assert row["station_name"] == "Modern"
    assert row["drain_area_va"] is None
    assert row["drainage_area_km2"] is None
    assert row["contrib_drain_area_va"] == "700"
    if datum == "NAVD88":
        assert row["alt_va"] == "100"
        assert row["elevation_datum"] == "NAVD88"
        assert row["source_scopes"] == [LEGACY_SITEFILE_SCOPE, LEGACY_SITEFILE_USGS_SCOPE, MODERN_SCOPE]
    else:
        assert row["alt_va"] is None
        assert row["elevation_datum"] is None
        assert row["source_scopes"] == [LEGACY_SITEFILE_SCOPE, MODERN_SCOPE]
    assert legacy.data["drain_area_va"].to_list() == ["720.00", "720.0"]
