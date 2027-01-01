"""Source-independent station, series and packaged-catalogue tests for the Panama Canal Authority (``pa_acp``)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.catalogue_origins import enforce_catalogue_origins
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.source_series import EvidenceState, admission

CATALOGUE = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/pa_acp/catalogue"
GAUGES = ["ALA", "BURA", "CAN", "CDL", "CHI", "CHR", "CNT", "CQA", "GRM", "GTC", "LMA", "PEL", "THE", "TIN"]
RETRIEVED = RetrievedAt(datetime(2026, 12, 31, 12, 48, 52, tzinfo=UTC))
STAGE = "Height of Gauge (River Stage)"


def _location(identifier: str, **changes: object) -> dict[str, object]:
    index = GAUGES.index(identifier) if identifier in GAUGES else 50
    row: dict[str, object] = {
        "LocationId": index + 1,
        "LocationIdentifier": identifier,
        "Location": f"Gauge {identifier}",
        "LocType": "Hydrology Station",
        "LocationFolder": "All Locations",
        "LocX": -79.5 - index / 100,
        "LocY": 9.0 + index / 100,
    }
    return row | changes


def _locations() -> dict[str, object]:
    rows = [_location(identifier) for identifier in GAUGES]
    rows.append(_location("GAM"))
    virtual = _location("CHCP-A")
    del virtual["LocX"], virtual["LocY"]
    rows.append(virtual)
    return {"Data": rows, "Total": len(rows)}


def _series(station: str, parameter: str, label: str, identifier: str) -> dict[str, object]:
    return {
        "LocationIdentifier": station,
        "ParameterName": parameter,
        "Id": identifier,
        "DisplayText": f"{label}.{identifier}@{station}",
        "StartTime": "2005-04-07T14:45:00",
        "EndTime": "2026-10-20T12:18:00",
        "Timezone": -5.0,
    }


def _series_lists() -> dict[str, list[dict[str, object]]]:
    lists = {gauge: [_series(gauge, STAGE, "Stage", "Telemetria")] for gauge in GAUGES}
    lists["CQA"] = [_series("CQA", STAGE, "Stage", "Telemetría_Bubbler 711")]
    lists["PEL"] = [
        _series("PEL", STAGE, "Stage", "Telemetria_Bubbler 4510"),
        _series("PEL", STAGE, "Stage", "Telemetria_ Radar 4511"),
        _series("PEL", STAGE, "Stage", "Field Visits"),
    ]
    lists["CDL"] += [
        _series("CDL", "Discharge", "Discharge", identifier)
        for identifier in ("CDL_Q", "Qdiario", "Qmensual", "Qmax_mensual", "Qmin_anual", "Field Visits")
    ]
    lists["CDL"].append(_series("CDL", "Discharge Total", "Discharge Total", "Vertidos"))
    lists["LMA"].append(_series("LMA", "Temperature of Water", "Water Temp", "LMA_2336"))
    lists["LMA"].append(_series("LMA", "Precipitation", "Precipitation", "Telemetria"))
    return lists


def _yearbook() -> list[dict[str, str]]:
    return [
        {"LocationIdentifier": "ALA", "ID": "ALA", "Río o Lago o Mar": "Chagres", "Área de drenaje": "1030"},
        {"LocationIdentifier": "CQA", "ID": "CQA", "Río o Lago o Mar": "Caño Quebrado", "Área de drenaje": "68.2"},
        {"LocationIdentifier": "GRM", "ID": "INE", "Río o Lago o Mar": "Indio Este", "Área de drenaje": "80.4"},
    ]


def _native():
    from rivretrieve._internal.providers.pa_acp.generate_catalogue import station_native_table

    return station_native_table(_locations(), _yearbook(), retrieved_at=RETRIEVED)


def test_native_table_holds_only_the_admitted_gauges_with_source_values_unchanged() -> None:
    from rivretrieve._internal.providers.pa_acp.generate_catalogue import build_stations
    from rivretrieve._internal.providers.pa_acp.origins import STATION_CATALOGUE_ORIGINS

    native = _native()
    assert native.data["LocationIdentifier"].to_list() == GAUGES
    stations = build_stations(native)
    enforce_catalogue_origins(ProviderId("pa_acp"), STATION_CATALOGUE_ORIGINS, native, stations)
    gauge = stations.row(by_predicate=pl.col("station_id") == "BURA", named=True)
    assert (gauge["longitude"], gauge["latitude"], gauge["crs"]) == (-79.51, 9.01, "EPSG:4326")


def test_station_metadata_keeps_the_yearbook_separate_and_leaves_uncovered_gauges_empty() -> None:
    from rivretrieve._internal.providers.pa_acp.generate_catalogue import build_stations
    from rivretrieve._internal.providers.pa_acp.station_metadata import project_station_metadata

    native = _native()
    metadata, _ = project_station_metadata(native, build_stations(native))
    rows = {row["station_id"]: row for row in metadata.iter_rows(named=True)}
    assert rows["CQA"]["water_body_name"] == "Caño Quebrado"
    assert rows["GRM"]["drainage_area_km2"] == 80.4
    assert rows["ALA"]["drainage_area_km2"] == 1030.0
    assert rows["GRM"]["source_scopes"] == ["anuario_2024", "aquarius_webportal"]
    assert (rows["TIN"]["water_body_name"], rows["TIN"]["drainage_area_km2"]) == (None, None)
    assert rows["TIN"]["source_scopes"] == ["aquarius_webportal"]
    assert metadata["elevation_m"].null_count() == len(GAUGES)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda rows: [row for row in rows if row["LocationIdentifier"] != "TIN"], "TIN"),
        (lambda rows: [*rows, _location("CHI")], "duplicate"),
        (lambda rows: [{k: v for k, v in row.items() if k != "LocX"} for row in rows], "LocX"),
    ],
)
def test_native_table_rejects_a_location_list_that_cannot_supply_every_gauge(change, message) -> None:
    from rivretrieve._internal.providers.pa_acp.generate_catalogue import station_native_table

    payload = _locations()
    payload["Data"] = change(payload["Data"])
    payload["Total"] = len(payload["Data"])
    with pytest.raises(FatalContractError, match=message):
        station_native_table(payload, _yearbook(), retrieved_at=RETRIEVED)


def test_native_table_rejects_a_yearbook_row_for_a_gauge_outside_the_catalogue() -> None:
    from rivretrieve._internal.providers.pa_acp.generate_catalogue import station_native_table

    rows = [*_yearbook(), {"LocationIdentifier": "SRO", "Río o Lago o Mar": "Chagres", "Área de drenaje": "1"}]
    with pytest.raises(FatalContractError, match="SRO"):
        station_native_table(_locations(), rows, retrieved_at=RETRIEVED)


def test_listed_series_keep_exact_names_and_drop_out_of_scope_series() -> None:
    from rivretrieve._internal.providers.pa_acp.series import listed_series

    series = listed_series(_series_lists())
    names = series["DisplayText"].to_list()
    assert "Stage.Telemetría_Bubbler 711@CQA" in names
    assert {"Stage.Telemetria_Bubbler 4510@PEL", "Stage.Telemetria_ Radar 4511@PEL"} <= set(names)
    cdl = series.filter((pl.col("station_id") == "CDL") & (pl.col("product_id") != "stage"))
    assert dict(cdl.select("DisplayText", "product_id").iter_rows()) == {
        "Discharge.CDL_Q@CDL": "discharge_subdaily",
        "Discharge.Qdiario@CDL": "discharge_daily_mean",
        "Discharge.Qmensual@CDL": "discharge_monthly_mean",
    }
    assert not any("Field Visits" in name or "Precipitation" in name for name in names)
    assert series.filter(pl.col("product_id") == "water_temperature")["station_id"].to_list() == ["LMA"]


def test_listed_series_drop_the_twice_daily_stage_and_the_unit_copies() -> None:
    from rivretrieve._internal.providers.pa_acp.series import listed_series

    lists = _series_lists()
    lists["THE"].append(_series("THE", STAGE, "Stage", "OP"))
    lists["CHR"].append(_series("CHR", "Discharge", "Discharge", "QAVGMCHR_CAL"))
    lists["CHR"].append(_series("CHR", "Discharge", "Discharge", "QAVGMCHR_CAL(m3/s)"))
    lists["PEL"].append(_series("PEL", "Discharge", "Discharge", "QVGM_PEL_CALC"))
    names = set(listed_series(lists)["DisplayText"])
    assert "Discharge.QAVGMCHR_CAL(m3/s)@CHR" in names
    assert not names & {"Stage.OP@THE", "Discharge.QAVGMCHR_CAL@CHR", "Discharge.QVGM_PEL_CALC@PEL"}


def test_listed_series_rejects_a_discharge_name_that_has_not_been_reviewed() -> None:
    from rivretrieve._internal.providers.pa_acp.series import listed_series

    lists = _series_lists()
    lists["ALA"].append(_series("ALA", "Discharge", "Discharge", "Qnuevo"))
    with pytest.raises(FatalContractError, match="Qnuevo"):
        listed_series(lists)


def test_listed_series_reject_a_list_belonging_to_another_station() -> None:
    from rivretrieve._internal.providers.pa_acp.series import listed_series

    lists = _series_lists()
    lists["ALA"] = lists["TIN"]
    with pytest.raises(FatalContractError, match="ALA"):
        listed_series(lists)


def _facts(name: str):
    from rivretrieve._internal.providers.pa_acp.series import describe_series, listed_series

    lists = _series_lists()
    lists["CHR"].append(_series("CHR", "Discharge", "Discharge", "QPD"))
    lists["CDL"] += [_series("CDL", "Discharge", "Discharge", name) for name in ("Q15min", "QAVGMCDL_CALC_m3/s")]
    lists["CHR"] += [_series("CHR", "Discharge", "Discharge", name) for name in ("QAVGMCHR", "QAVGMCHR_CAL(m3/s)")]
    lists["CAN"].append(_series("CAN", "Discharge", "Discharge", "QAVGMCAN_CONTINUO"))
    lists["CQA"].append(_series("CQA", "Discharge", "Discharge", "QAVGMCQB_CALC_m3/s"))
    lists["GRM"].append(_series("GRM", "Discharge", "Discharge", "QAVGCALC_m3/s"))
    lists["PEL"].append(_series("PEL", "Discharge", "Discharge", "QAVGMPEL_CALC"))
    lists["GTC"] = [_series("GTC", STAGE, "Stage", "Telemetria_BUBBLER AMAZON 4110")]
    described = {item.identity.published_id: item for item in describe_series(listed_series(lists)).descriptions}
    (facts,) = described[name].facts
    return described[name].variant, facts


@pytest.mark.parametrize(
    ("name", "variant", "anchor"),
    [("Discharge.Qdiario@CDL", "Qdiario", "end"), ("Discharge.QPD@CHR", "QPD", "start")],
)
def test_daily_means_keep_their_opposite_label_positions(name: str, variant: str, anchor: str) -> None:
    selector, facts = _facts(name)
    assert selector == variant
    assert (facts.frequency.value, facts.statistic.value, facts.temporal_support.value) == ("P1D", "mean", "interval")
    assert (facts.timestamp_anchor.value, facts.time_zone.value, facts.day_definition.value) == (
        anchor,
        "-05:00",
        "-05:00",
    )
    # Gap rows one second either side of midnight are published too, so no single label time holds.
    assert facts.label_time is None
    assert admission(facts).factor == pytest.approx(0.028316846592)


@pytest.mark.parametrize(
    ("name", "variant"),
    [
        ("Discharge.QAVGMCHR@CHR", "QAVGM"),
        ("Discharge.QAVGMCAN_CONTINUO@CAN", "QAVGM_CONTINUO"),
        ("Discharge.QAVGMCDL_CALC_m3/s@CDL", "QAVGM_CALC"),
        ("Discharge.QAVGMCHR_CAL(m3/s)@CHR", "QAVGM_CALC"),
        ("Discharge.QAVGMPEL_CALC@PEL", "QAVGM_CALC"),
        ("Discharge.QAVGMCQB_CALC_m3/s@CQA", "QAVGM_CALC"),
        ("Discharge.QAVGCALC_m3/s@GRM", "QAVGM_CALC"),
        ("Discharge.Qmensual@CDL", "Qmensual"),
    ],
)
def test_monthly_means_share_selectors_and_are_labelled_at_the_end_of_the_month(name: str, variant: str) -> None:
    selector, facts = _facts(name)
    assert selector == variant
    assert (facts.frequency.value, facts.statistic.value, facts.temporal_support.value) == ("P1M", "mean", "interval")
    assert (facts.timestamp_anchor.value, facts.time_zone.value) == ("end", "-05:00")
    # Only Qmensual is published in cubic feet; treating it as metres would inflate it 35 times.
    expected = ("ft^3/s", 0.028316846592) if variant == "Qmensual" else ("m^3/s", 1.0)
    assert (facts.source_unit.value, admission(facts).factor) == (expected[0], pytest.approx(expected[1]))


def test_listed_series_reject_a_monthly_name_that_has_not_been_reviewed() -> None:
    from rivretrieve._internal.providers.pa_acp.series import listed_series

    lists = _series_lists()
    lists["CAN"].append(_series("CAN", "Discharge", "Discharge", "QAVGMCAN_NUEVO"))
    with pytest.raises(FatalContractError, match="QAVGMCAN_NUEVO"):
        listed_series(lists)


def test_subdaily_series_share_a_selector_and_leave_interval_and_statistic_unknown() -> None:
    variant, facts = _facts("Discharge.CDL_Q@CDL")
    assert variant == "Q"
    assert (facts.source_unit.value, facts.timestamp_anchor.value) == ("ft^3/s", "measurement_time")
    for name in ("frequency", "statistic", "temporal_support"):
        assert getattr(facts, name).state is EvidenceState.NOT_ESTABLISHED


def test_older_15_minute_series_do_not_claim_that_labels_mark_the_reading() -> None:
    # ACP's 2021 exports show Q15min@CDL repeating an earlier reading on a regular grid.
    variant, facts = _facts("Discharge.Q15min@CDL")
    assert variant == "Q15min"
    assert facts.source_unit.value == "ft^3/s"
    assert facts.timestamp_anchor.state is EvidenceState.NOT_ESTABLISHED


def test_stage_keeps_its_sensor_name_and_an_unknown_datum() -> None:
    variant, facts = _facts("Stage.Telemetria_ Radar 4511@PEL")
    assert variant == "Telemetria_ Radar 4511"
    assert (facts.source_unit.value, admission(facts).factor) == ("ft", 0.3048)
    for name in ("vertical_reference", "vertical_datum", "frequency", "statistic", "timestamp_anchor"):
        assert getattr(facts, name).state is EvidenceState.NOT_ESTABLISHED


def test_gtc_stage_is_listed_but_unsupported_while_its_unit_is_in_doubt() -> None:
    _, facts = _facts("Stage.Telemetria_BUBBLER AMAZON 4110@GTC")
    assert facts.quantity.state is EvidenceState.KNOWN
    assert facts.source_unit.state is EvidenceState.NOT_ESTABLISHED
    assert admission(facts).status == "unsupported"


def test_export_units_must_match_the_declared_units() -> None:
    from rivretrieve._internal.providers.pa_acp.series import listed_series, verify_export_header

    series = listed_series(_series_lists())
    verify_export_header(series, "Stage.Telemetria@ALA", "Timestamp (UTC-05:00),Value (ft)")
    with pytest.raises(FatalContractError, match="Stage.Telemetria@ALA"):
        verify_export_header(series, "Stage.Telemetria@ALA", "Timestamp (UTC-05:00),Value (m)")
    with pytest.raises(FatalContractError, match="Stage.Telemetria@ALA"):
        verify_export_header(series, "Stage.Telemetria@ALA", "Timestamp (UTC+00:00),Value (ft)")
    verify_export_header(series, "Discharge.Qmensual@CDL", "Timestamp (UTC-05:00),Value (ft^3/s)")
    with pytest.raises(FatalContractError, match="Discharge.Qmensual@CDL"):
        verify_export_header(series, "Discharge.Qmensual@CDL", "Timestamp (UTC-05:00),Value (m^3/s)")


def test_products_state_shared_facts_and_station_products_claim_no_coverage() -> None:
    from rivretrieve._internal.providers.pa_acp.generate_catalogue import build_station_products, catalogue_products
    from rivretrieve._internal.providers.pa_acp.series import listed_series

    columns = ("unit", "frequency", "statistic", "period_type", "period_anchor")
    products = {row["product_id"]: tuple(row[name] for name in columns) for row in catalogue_products().to_dicts()}
    assert products == {
        # Qdiario and QPD label opposite ends of the day, so the product states no anchor.
        "discharge_daily_mean": ("m3/s", "P1D", "mean", "interval", "unknown"),
        "discharge_monthly_mean": ("m3/s", "P1M", "mean", "interval", "end"),
        "discharge_subdaily": ("m3/s", "unknown", "unknown", "unknown", "unknown"),
        "stage": ("m", "unknown", "unknown", "unknown", "unknown"),
        "water_temperature": ("degC", "unknown", "unknown", "unknown", "unknown"),
    }
    pairs = build_station_products(listed_series(_series_lists()), date(2026, 12, 31))
    assert pairs["availability"].cast(pl.String).unique().to_list() == ["unknown"]
    assert pairs["published_record_start_date"].null_count() == pairs.height
    assert pairs["published_record_end_date"].null_count() == pairs.height


def test_packaged_catalogue_matches_the_reviewed_stations_and_yearbook_details() -> None:
    import rivretrieve as rr

    selection = rr.find(provider="pa_acp")
    assert sorted(location.station_id for location in selection.locations) == GAUGES
    assert {location.crs for location in selection.locations} == {"EPSG:4326"}
    # Read from the retained portal location list and from yearbook Table 16, not from the builder.
    positions = {location.station_id: (location.longitude, location.latitude) for location in selection.locations}
    assert positions["PEL"] == (-79.5611, 9.38)
    assert positions["CAN"] == (-80.0625, 8.948889)
    assert positions["THE"] == (-80.181155591, 9.001337037)

    metadata = rr.metadata(selection)
    assert dict(metadata.select("station_id", "station_name").iter_rows())["CAN"] == "Los Canones"
    details = metadata.select("station_id", "water_body_name", "drainage_area_km2").sort("station_id").rows()
    assert details == [
        ("ALA", "Chagres", 1030.0),
        ("BURA", None, None),
        ("CAN", "Cirí Grande", 192.0),
        ("CDL", "Pequení", 145.0),
        ("CHI", "Chagres", 407.0),
        ("CHR", "Trinidad", 171.0),
        ("CNT", "Gatún", 119.0),
        ("CQA", "Caño Quebrado", 68.2),
        ("GRM", "Indio Este", 80.4),
        ("GTC", None, None),
        ("LMA", None, None),
        ("PEL", "Boquerón", 90.6),
        ("THE", None, None),
        ("TIN", None, None),
    ]
    assert metadata["elevation_m"].null_count() == 14


def test_packaged_series_and_terms_match_the_retained_source() -> None:
    import rivretrieve as rr

    series = pl.read_parquet(CATALOGUE / "source_series.parquet")
    assert dict(series.group_by("product_id").len().iter_rows()) == {
        "stage": 24,
        "discharge_monthly_mean": 19,
        "discharge_subdaily": 12,
        "discharge_daily_mean": 3,
        "water_temperature": 1,
    }
    variants = series.filter(pl.col("product_id").str.starts_with("discharge"))
    gauges = dict(variants.group_by("variant").agg(pl.col("station_id").sort()).iter_rows())
    assert gauges == {
        "Q": ["CAN", "CDL", "CHI", "CHR", "CNT", "CQA", "GRM", "PEL"],
        "Q15min": ["CDL", "CHI"],
        "Q15min.Calc": ["CDL", "PEL"],
        "Qdiario": ["CDL", "CHI"],
        "QPD": ["CHR"],
        "QAVGM": ["CAN", "CDL", "CHI", "CHR", "CNT", "PEL"],
        "QAVGM_CONTINUO": ["CAN", "CDL", "CHI", "CHR", "CNT", "PEL"],
        "QAVGM_CALC": ["CDL", "CHR", "CQA", "GRM", "PEL"],
        "Qmensual": ["CDL", "CHI"],
    }
    monthly = rr.find(provider="pa_acp", quantity="discharge", frequency="P1M", statistic="mean")
    assert len(monthly.series) == 19
    record = rr.find(provider="pa_acp", variant="QAVGM")
    assert sorted(item.station_id for item in record.series) == ["CAN", "CDL", "CHI", "CHR", "CNT", "PEL"]
    names = set(series["identity_published_id"])
    assert {"Stage.Telemetría_Bubbler 711@CQA", "Stage.Telemetria_ Radar 4511@PEL"} <= names
    assert "Discharge.Qmax_mensual@CDL" not in names
    assert "station_metadata.parquet" in {path.name for path in CATALOGUE.iterdir()}

    descriptor = rr.describe("pa_acp")
    assert "license" not in descriptor
    assert "citation" not in descriptor
    statements = [item for record in rr.provenance("pa_acp").header.source_records for item in record.statements]
    assert [item.kind for item in statements] == ["terms"]
    assert statements[0].exact_text.startswith("Copyright @ ACP 1998-2025 – La información, documentos,")
    assert statements[0].exact_text.endswith("requiere autorización previa y expresa de la ACP.")
