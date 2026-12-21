"""Synthetic controls for modern USGS OGC monitoring-locations station metadata."""

from datetime import UTC, datetime

import polars as pl
import pytest

from rivretrieve._internal.catalogues.native import RetrievedAt, stamp_native_table
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.usgs_nwis.origins import STATION_METADATA_FIELDS
from rivretrieve._internal.providers.usgs_nwis.station_metadata import project_modern_station_metadata


def modern_row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "agency_code": "USGS",
        "monitoring_location_number": "001",
        "station_id": "001",
        "monitoring_location_id": "USGS-001",
        "id": "USGS-001",
        "monitoring_location_name": "Potomac River at Little Falls",
        "site_type_code": "ST",
        "site_type": "Stream",
        "hydrologic_unit_code": "020700081005",
        "basin_code": None,
        "drainage_area": 11560.0,
        "contributing_drainage_area": 11560.0,
        "altitude": 37.2,
        "vertical_datum": "NGVD29",
        "vertical_datum_name": "National Geodetic Vertical Datum of 1929",
        "altitude_accuracy": 0.1,
        "altitude_method_code": "L",
        "altitude_method_name": "Level or other surveyed method.",
        "horizontal_positional_accuracy_code": "S",
        "horizontal_position_method_code": "M",
        "original_horizontal_datum": "NAD83",
        "country_code": "US",
        "state_code": "24",
        "state_name": "Maryland",
        "county_code": "031",
        "county_name": "Montgomery County",
        "district_code": "24",
        "time_zone_abbreviation": "EST",
        "uses_daylight_savings": "Y",
    }
    base.update(overrides)
    return base


def _modern_frame(rows: list[dict[str, object]]) -> pl.DataFrame:
    from rivretrieve._internal.providers.usgs_nwis.generate_catalogue import MODERN_STATION_SCHEMA

    schema = {k: v for k, v in MODERN_STATION_SCHEMA.items() if k in rows[0]}
    return pl.DataFrame(rows, schema=schema)


def test_modern_ogc_metadata_projects_core_quantities_and_curated_extras() -> None:
    modern = stamp_native_table(
        _modern_frame([modern_row()]),
        RetrievedAt(datetime(2026, 11, 3, tzinfo=UTC)),
    )
    stations = pl.DataFrame({"station_id": ["001"]})
    result, catalog = project_modern_station_metadata(modern, stations, STATION_METADATA_FIELDS)
    row = result.row(0, named=True)
    assert "source_scopes" not in result.columns
    assert row["station_name"] == "Potomac River at Little Falls"
    assert row["water_body_name"] is None
    assert row["drainage_area_km2"] == pytest.approx(11560.0 * 2.589988110336)
    assert row["drainage_area"] == pytest.approx(11560.0)
    assert row["contributing_drainage_area"] == pytest.approx(11560.0)
    assert row["elevation_m"] == pytest.approx(37.2 * 0.3048)
    assert row["elevation_datum"] == "NGVD29"
    assert row["altitude"] == pytest.approx(37.2)
    assert row["id"] == "USGS-001"
    assert row["hydrologic_unit_code"] == "020700081005"
    assert row["state_name"] == "Maryland"
    assert row["uses_daylight_savings"] == "Y"
    by_field = {entry["source_field"]: entry for entry in catalog}
    assert len(STATION_METADATA_FIELDS) == 24
    assert by_field["monitoring_location_name"]["in_extra"] is False
    assert by_field["vertical_datum"]["in_extra"] is False
    assert by_field["drainage_area"]["in_extra"] is True
    assert by_field["altitude"]["in_extra"] is True
    for entry in catalog:
        if entry["source_field"] != "vertical_datum":
            assert entry["description"] is not None
            assert entry["reference_url"] == (
                "https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json"
            )


def test_modern_ogc_metadata_rejects_non_usgs_rows() -> None:
    modern = stamp_native_table(
        _modern_frame([modern_row(agency_code="CA574", id="CA574-001", monitoring_location_id="CA574-001")]),
        RetrievedAt(datetime(2026, 11, 3, tzinfo=UTC)),
    )
    with pytest.raises(FatalContractError, match="USGS"):
        project_modern_station_metadata(modern, pl.DataFrame({"station_id": ["001"]}), STATION_METADATA_FIELDS)
