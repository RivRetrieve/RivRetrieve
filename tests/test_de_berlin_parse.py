"""Unit tests for Germany (Berlin) Wasserportal Berlin (``de_berlin``) Step 5 columnar Polars parser."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_berlin.annotations import DE_BERLIN_OBSERVATION_SCHEMA
from rivretrieve._internal.providers.de_berlin.config import config
from rivretrieve._internal.providers.de_berlin.parse import parse, parse_group
from rivretrieve._internal.providers.de_berlin.series import resolve_source_series
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    OutcomeStatus,
    SeriesScope,
)
from rivretrieve._internal.time_axis import TimeAxis

_RETRIEVED = datetime(2026, 12, 31, 18, 0, 0, tzinfo=UTC)


def _payload(
    station: str,
    product: str,
    content: bytes,
    start: tuple[int, int, int] = (2025, 1, 1),
    end: tuple[int, int, int] = (2026, 12, 31),
    *,
    content_type: str = "text/csv; charset=utf-8",
) -> Payload:
    cfg = config()
    pid = ProductId(product)
    s = datetime(*start)
    e = datetime(*end)
    fw = _make_fetch_window(
        WindowEndpoint(s.year, s.month, s.day, 0, 0, 0, 0),
        WindowEndpoint(e.year, e.month, e.day, 23, 59, 59, 0),
    )
    known = resolve_source_series(station, product)
    origin = SourceCallOrigin(
        url="https://wasserportal.berlin.de/station.php",
        request_parameters={},
        status_code=200,
        retrieved_at=_RETRIEVED,
        content_type=content_type,
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
    )
    return Payload(
        source_coordinates=cfg.products[pid].coordinates,
        station_products=((station, pid),),
        fetch_window=fw,
        content=content,
        origin=origin,
        prerequisite_calls=(),
        scope=SeriesScope(station_ids=(station,), product_ids=(product,)),
        known_series=(known,),
        acquisition_id=f"acq-{station}-{product}",
        acquisition_axis=TimeAxis.NATIVE,
    )


def _xml_stage(points: list[tuple[str, str]], *, uom: str = "m+NHN") -> bytes:
    pts = "\n".join(
        f"<wml2:point><wml2:MeasurementTVP><wml2:time>{t}</wml2:time><wml2:value>{v}</wml2:value></wml2:MeasurementTVP></wml2:point>"
        for t, v in points
    )
    xml = (
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        "<wml2:MeasurementTimeseries xmlns:wml2='http://www.opengis.net/waterml/2.0' "
        "xmlns:xlink='http://www.w3.org/1999/xlink'>\n"
        f"<wml2:defaultPointMetadata><wml2:DefaultTVPMeasurementMetadata>"
        f"<wml2:uom uom='{uom}'/>"
        "<wml2:interpolationType xlink:href='http://www.opengis.net/def/waterml/2.0/interpolationType/ConstPrec' "
        "xlink:title='Average in preceding interval'/>"
        "</wml2:DefaultTVPMeasurementMetadata></wml2:defaultPointMetadata>\n"
        f"{pts}\n"
        "</wml2:MeasurementTimeseries>\n"
    )
    return xml.encode("iso-8859-15")


def test_parse_stage_xml_tw_and_mw_with_pnp_sentinel_and_summer_dst_dedup() -> None:
    """WaterML XML stage parses 0.01 m, preserves PNP-7.77 as None null, and deduplicates summer-DST rows."""
    # Station 5870400 PNP = 28.85 -> sentinel = 21.08
    xml = _xml_stage(
        [
            ("2025-03-30T00:00:00+00:00", "29.34"),
            ("2025-03-31T00:00:00+00:00", "29.35"),
            ("2025-03-31T01:00:00+00:00", "29.35"),  # duplicate summer-DST row
            ("2025-04-01T00:00:00+00:00", "21.08"),  # PNP - 7.77 published missing sentinel -> None
            ("2025-04-02T00:00:00+00:00", "29.36"),
        ]
    )
    parsed = parse(
        _payload(
            "5870400", "stage_daily_mean", xml, (2025, 3, 30), (2025, 4, 2), content_type="text/xml; charset=utf-8"
        ),
        config(),
    )
    assert len(parsed.issues) == 0
    assert parsed.outcomes[0].status == OutcomeStatus.SUCCESS
    assert parsed.inventories[0].completeness == InventoryCompleteness.COMPLETE
    assert parsed.rows["time"].to_list() == [
        datetime(2025, 3, 30),
        datetime(2025, 3, 31),
        datetime(2025, 4, 1),
        datetime(2025, 4, 2),
    ]
    vals = parsed.rows["value"].to_list()
    assert vals[2] is None
    assert [vals[0], vals[1], vals[3]] == pytest.approx([29.34, 29.35, 29.36])

    # Monthly stage XML with duplicate summer month
    mw_xml = _xml_stage(
        [
            ("2025-04-01T00:00:00+00:00", "29.33"),
            ("2025-04-01T01:00:00+00:00", "29.33"),
            ("2025-05-01T00:00:00+00:00", "29.31"),
        ]
    )
    mw_parsed = parse(
        _payload(
            "5870400",
            "stage_monthly_mean",
            mw_xml,
            (2025, 4, 1),
            (2025, 5, 31),
            content_type="text/xml; charset=utf-8",
        ),
        config(),
    )
    assert mw_parsed.outcomes[0].status == OutcomeStatus.SUCCESS
    assert mw_parsed.rows["time"].to_list() == [datetime(2025, 4, 1), datetime(2025, 5, 1)]
    assert mw_parsed.rows["value"].to_list() == pytest.approx([29.33, 29.31])


def test_parse_conflicting_duplicate_calendar_row_emits_failed_issue() -> None:
    """Conflicting duplicate values for the same date emit OutcomeStatus.FAILED with source.unsupported_structure."""
    bad_xml = _xml_stage(
        [
            ("2025-03-31T00:00:00+00:00", "29.35"),
            ("2025-03-31T01:00:00+00:00", "29.40"),
        ]
    )
    parsed = parse(_payload("5870400", "stage_daily_mean", bad_xml, content_type="text/xml"), config())
    assert parsed.rows.is_empty()
    assert parsed.outcomes[0].status == OutcomeStatus.FAILED
    assert parsed.issues[0].code == "source.unsupported_structure"


def test_parse_group_daily_owt_separates_min_mean_max_and_annotations() -> None:
    """parse_group decodes owt tw CSV once, keeps Tagesmittelwert distinct from Tagesminimum, and attaches occurrence_timestamp."""
    csv_bytes = (
        'Datum;Tagesminimum;"Zeitpunkt Minimum";Tagesmittelwert;Tagesmaximum;"Zeitpunkt Maximum";'
        '"Stationsnummer: 141";"Stationsname: MS Mühlendammschleuse";"Gewässer: Spree";'
        '"Wasssertemperatur in °C";"Fehlwerte: -777"\n'
        '01.01.2025;3,71;"01.01.2025 09:15";3,76;3,82;"01.01.2025 01:00"\n'
        "02.01.2025;-777,00;;-777,00;-777,00;\n"
        '03.01.2025;3,80;"03.01.2025 06:00";3,90;4,10;"03.01.2025 14:30"\n'
    ).encode("iso-8859-15")
    cfg = config()
    p_min = _payload("141", "water_temperature_daily_min", csv_bytes)
    p_mean = _payload("141", "water_temperature_daily_mean", csv_bytes)
    p_max = _payload("141", "water_temperature_daily_max", csv_bytes)
    group_payload = Payload(
        source_coordinates=SourceCoordinates(cfg.products[ProductId("water_temperature_daily_min")].coordinates.value),
        station_products=(
            ("141", ProductId("water_temperature_daily_min")),
            ("141", ProductId("water_temperature_daily_mean")),
            ("141", ProductId("water_temperature_daily_max")),
        ),
        fetch_window=p_min.fetch_window,
        content=csv_bytes,
        origin=p_min.origin,
        prerequisite_calls=(),
        scope=SeriesScope(
            station_ids=("141",),
            product_ids=(
                "water_temperature_daily_min",
                "water_temperature_daily_mean",
                "water_temperature_daily_max",
            ),
            series_ids=(),
        ),
        known_series=p_min.known_series + p_mean.known_series + p_max.known_series,
        acquisition_id="acq-141-owt-tw",
        acquisition_axis=TimeAxis.NATIVE,
    )
    pair_payloads = {
        ("141", ProductId("water_temperature_daily_min")): p_min,
        ("141", ProductId("water_temperature_daily_mean")): p_mean,
        ("141", ProductId("water_temperature_daily_max")): p_max,
    }
    grouped = parse_group(group_payload, pair_payloads, cfg)
    assert set(grouped) == set(pair_payloads)

    r_min = grouped[("141", ProductId("water_temperature_daily_min"))]
    r_mean = grouped[("141", ProductId("water_temperature_daily_mean"))]
    r_max = grouped[("141", ProductId("water_temperature_daily_max"))]

    assert r_min.rows["time"].to_list() == [datetime(2025, 1, 1), datetime(2025, 1, 2), datetime(2025, 1, 3)]
    assert r_min.rows["value"].to_list()[1] is None
    assert [r_min.rows["value"][0], r_min.rows["value"][2]] == pytest.approx([3.71, 3.80])
    assert r_mean.rows["value"].to_list()[1] is None
    assert [r_mean.rows["value"][0], r_mean.rows["value"][2]] == pytest.approx([3.76, 3.90])
    assert r_max.rows["value"].to_list()[1] is None
    assert [r_max.rows["value"][0], r_max.rows["value"][2]] == pytest.approx([3.82, 4.10])

    # Min and Max carry DE_BERLIN_OBSERVATION_SCHEMA occurrence_timestamp (null on -777 rows); Mean has empty annotations
    min_ann = r_min.annotations.observation_tables[DE_BERLIN_OBSERVATION_SCHEMA.schema_id]
    max_ann = r_max.annotations.observation_tables[DE_BERLIN_OBSERVATION_SCHEMA.schema_id]
    assert min_ann.rows["occurrence_timestamp"].to_list() == ["01.01.2025 09:15", None, "03.01.2025 06:00"]
    assert max_ann.rows["occurrence_timestamp"].to_list() == ["01.01.2025 01:00", None, "03.01.2025 14:30"]
    assert r_mean.annotations.observation_tables == {}


def test_parse_monthly_odf_preserves_negative_discharge_and_german_months() -> None:
    """Monthly discharge parses German month names (including März), negative canal flow, and Zeitpunkt annotations."""
    csv_bytes = (
        'Jahr;Monat;Monatsminimum;"Zeitpunkt Minimum";Monatsmittelwert;Monatsmaximum;"Zeitpunkt Maximum";'
        '"Stationsnummer: 5870400";"Stationsname: Alsenbrücke";"Gewässer: Griebnitzkanal";'
        '"Durchfluss in m³/s";"Fehlwerte: -777"\n'
        '2024;März;-4,090;"23.03.2024 00:00";-3,150;-1,720;"29.03.2024 00:00"\n'
        "2024;April;-777,000;;-777,000;-777,000;\n"
    ).encode("iso-8859-15")
    parsed = parse(
        _payload("5870400", "discharge_monthly_min", csv_bytes, (2024, 1, 1), (2024, 12, 31)),
        config(),
    )
    assert parsed.outcomes[0].status == OutcomeStatus.SUCCESS
    assert parsed.rows["time"].to_list() == [datetime(2024, 3, 1), datetime(2024, 4, 1)]
    assert parsed.rows["value"].to_list()[0] == pytest.approx(-4.09)
    assert parsed.rows["value"].to_list()[1] is None
    ann = parsed.annotations.observation_tables[DE_BERLIN_OBSERVATION_SCHEMA.schema_id]
    assert ann.rows["occurrence_timestamp"].to_list() == ["23.03.2024 00:00", None]


def test_parse_ew_15min_stage_sentinel_and_daily_wdf_unsupported() -> None:
    """15-min stage CSV masks PNP-7.77; daily-only WSV wdf ew emits OutcomeStatus.UNSUPPORTED."""
    ew_stage_csv = (
        'Datum;Einzelwert;"Stationsnummer: 5870400";"Stationsname: Alsenbrücke";'
        '"Gewässer: Griebnitzkanal";"Wasserstand in m+NHN";"Fehlwerte: -777"\n'
        '"26.12.2026 21:00";29,34\n'
        '"26.12.2026 21:15";21,08\n'
        '"26.12.2026 21:30";29,35\n'
    ).encode("iso-8859-15")
    p_stage = parse(
        _payload("5870400", "stage_15min", ew_stage_csv, (2026, 12, 26), (2026, 12, 27)),
        config(),
    )
    assert any(o.status == OutcomeStatus.SUCCESS for o in p_stage.outcomes)
    assert p_stage.rows["time"].to_list() == [
        datetime(2026, 12, 26, 21, 0),
        datetime(2026, 12, 26, 21, 15),
        datetime(2026, 12, 26, 21, 30),
    ]
    assert p_stage.rows["value"].to_list()[1] is None
    assert [p_stage.rows["value"][0], p_stage.rows["value"][2]] == pytest.approx([29.34, 29.35])

    # WSV 582720 wdf ew daily-only (86400s) -> OutcomeStatus.UNSUPPORTED
    wsv_daily_ew = (
        'Datum;Einzelwert;"Stationsnummer: 582720";"Stationsname: Berlin-Mühlendamm OP";'
        '"Gewässer: Spree-Oder-Wasserstrasse";"Durchfluss in m³/s";"Fehlwerte: -777"\n'
        '"25.10.2025 00:00";7,43\n'
        '"26.10.2025 00:00";7,40\n'
    ).encode("iso-8859-15")
    p_wsv = parse(
        _payload("582720", "discharge_15min", wsv_daily_ew, (2025, 10, 25), (2025, 10, 27)),
        config(),
    )
    assert p_wsv.rows.is_empty()
    assert p_wsv.outcomes[0].status == OutcomeStatus.UNSUPPORTED
    assert p_wsv.inventories[0].completeness == InventoryCompleteness.INCOMPLETE


def test_parse_empty_and_malformed_responses() -> None:
    """Historical empty CSV/XML emit EMPTY; all-missing sentinel rows emit SUCCESS nulls; future/corrupt fail safely."""
    hdr_only = (
        'Datum;Tagesmittelwert;"Stationsnummer: 5870400";"Stationsname: Alsenbrücke";'
        '"Gewässer: Griebnitzkanal";"Durchfluss in m³/s";"Fehlwerte: -777"\n'
    ).encode("iso-8859-15")
    # Historical strictly past window -> EMPTY + COMPLETE
    p_empty_csv = parse(
        _payload("5870400", "discharge_daily_mean", hdr_only, (2025, 1, 1), (2025, 12, 31)),
        config(),
    )
    assert p_empty_csv.rows.is_empty()
    assert p_empty_csv.outcomes[0].status == OutcomeStatus.EMPTY
    assert p_empty_csv.inventories[0].completeness == InventoryCompleteness.COMPLETE

    empty_xml = _xml_stage([])
    p_empty_xml = parse(
        _payload("582740", "stage_monthly_mean", empty_xml, (2025, 1, 1), (2025, 12, 31), content_type="text/xml"),
        config(),
    )
    assert p_empty_xml.rows.is_empty()
    assert p_empty_xml.outcomes[0].status == OutcomeStatus.EMPTY
    assert p_empty_xml.inventories[0].completeness == InventoryCompleteness.COMPLETE

    # Purely future window -> UNRESOLVED + INCOMPLETE (never poisons cache as EMPTY)
    p_future_csv = parse(
        _payload("5870400", "discharge_daily_mean", hdr_only, (2027, 2, 1), (2027, 2, 28)),
        config(),
    )
    assert p_future_csv.rows.is_empty()
    assert p_future_csv.outcomes[0].status == OutcomeStatus.UNRESOLVED
    assert p_future_csv.inventories[0].completeness == InventoryCompleteness.INCOMPLETE

    # All-missing (-777) published rows preserve timestamps with value=None and emit SUCCESS
    all_missing_csv = hdr_only + b"01.01.2025;-777,000\n02.01.2025;-777,000\n"
    p_all_miss = parse(
        _payload("5870400", "discharge_daily_mean", all_missing_csv, (2025, 1, 1), (2025, 1, 2)),
        config(),
    )
    assert p_all_miss.rows["time"].to_list() == [datetime(2025, 1, 1), datetime(2025, 1, 2)]
    assert p_all_miss.rows["value"].to_list() == [None, None]
    assert p_all_miss.outcomes[0].status == OutcomeStatus.SUCCESS

    # 0-byte HTTP 200 CSV -> FAILED source.unsupported_structure with INCOMPLETE inventory
    p_zero = parse(_payload("5870400", "discharge_daily_mean", b""), config())
    assert p_zero.outcomes[0].status == OutcomeStatus.FAILED
    assert p_zero.inventories[0].completeness == InventoryCompleteness.INCOMPLETE
    assert p_zero.issues[0].code == "source.unsupported_structure"

    # Malformed HTML error page -> FAILED source.unsupported_structure
    p_html = parse(
        _payload("5870400", "stage_daily_mean", b"<html><body>Error</body></html>", content_type="text/xml"),
        config(),
    )
    assert p_html.outcomes[0].status == OutcomeStatus.FAILED
    assert p_html.inventories[0].completeness == InventoryCompleteness.INCOMPLETE
    assert p_html.issues[0].code == "source.unsupported_structure"

    # Invalid calendar date inside WaterML XML (both tw and mw) and trailing garbage -> FAILED
    bad_date_xml = _xml_stage([("2025-02-30T00:00:00+00:00", "29.34")])
    p_bad_date = parse(_payload("5870400", "stage_daily_mean", bad_date_xml, content_type="text/xml"), config())
    assert p_bad_date.outcomes[0].status == OutcomeStatus.FAILED
    assert p_bad_date.issues[0].code == "source.unsupported_structure"

    p_bad_mw_date = parse(_payload("5870400", "stage_monthly_mean", bad_date_xml, content_type="text/xml"), config())
    assert p_bad_mw_date.outcomes[0].status == OutcomeStatus.FAILED
    assert p_bad_mw_date.issues[0].code == "source.unsupported_structure"

    bad_suffix_xml = _xml_stage([("2025-01-01garbage", "29.34")])
    p_bad_suffix = parse(_payload("5870400", "stage_daily_mean", bad_suffix_xml, content_type="text/xml"), config())
    assert p_bad_suffix.outcomes[0].status == OutcomeStatus.FAILED
    assert p_bad_suffix.issues[0].code == "source.unsupported_structure"

    # Underscore floats, non-ASCII digits, and NUL-byte csv.Error -> FAILED
    underscore_csv = hdr_only + b"01.01.2025;1_000,0\n"
    p_underscore = parse(_payload("5870400", "discharge_daily_mean", underscore_csv), config())
    assert p_underscore.outcomes[0].status == OutcomeStatus.FAILED
    assert p_underscore.issues[0].code == "source.unsupported_structure"

    unicode_date_csv = hdr_only + "٠١.٠١.٢٠٢٥;1,5\n".encode()
    p_unicode_date = parse(_payload("5870400", "discharge_daily_mean", unicode_date_csv), config())
    assert p_unicode_date.outcomes[0].status == OutcomeStatus.FAILED
    assert p_unicode_date.issues[0].code == "source.unsupported_structure"

    nul_csv = hdr_only + b"01.01.2025;\x001,5\n"
    p_nul = parse(_payload("5870400", "discharge_daily_mean", nul_csv), config())
    assert p_nul.outcomes[0].status == OutcomeStatus.FAILED
    assert p_nul.issues[0].code == "source.unsupported_structure"


def test_parse_rolling_ew_and_recent_tail_do_not_overclaim_coverage() -> None:
    """Rolling ew marks pre-retention/out-of-window bounds UNRESOLVED; tw/mw split safe history from mutating tail."""
    cfg = config()
    ew_csv = (
        'Datum;Einzelwert;"Stationsnummer: 5870400";"Stationsname: Alsenbrücke";'
        '"Gewässer: Griebnitzkanal";"Wasserstand in m+NHN";"Fehlwerte: -777"\n'
        '"26.12.2026 21:00";29,34\n'
        '"26.12.2026 21:15";29,35\n'
    ).encode("iso-8859-15")

    # Pre-retention ew request (2015..2018) with only 2026 rolling rows -> UNRESOLVED + INCOMPLETE
    p_pre = parse(_payload("5870400", "stage_15min", ew_csv, (2015, 1, 1), (2018, 12, 31)), cfg)
    assert p_pre.outcomes[0].status == OutcomeStatus.UNRESOLVED
    assert p_pre.inventories[0].completeness == InventoryCompleteness.INCOMPLETE

    # Long-span ew request (2020..2026-12-31) -> pre-retention & post-tail UNRESOLVED, observed overlap SUCCESS
    p_long = parse(_payload("5870400", "stage_15min", ew_csv, (2020, 1, 1), (2026, 12, 31)), cfg)
    statuses = [o.status for o in p_long.outcomes]
    assert OutcomeStatus.SUCCESS in statuses
    assert OutcomeStatus.UNRESOLVED in statuses
    assert OutcomeStatus.EMPTY not in statuses

    # tw window extending to retrieved_at day (2026-12-31) splits historical interval from recent/future tail
    tw_csv = (
        'Datum;Tagesmittelwert;"Stationsnummer: 5870400";"Stationsname: Alsenbrücke";'
        '"Gewässer: Griebnitzkanal";"Durchfluss in m³/s";"Fehlwerte: -777"\n'
        "28.12.2026;1,20\n"
        "30.12.2026;1,30\n"
    ).encode("iso-8859-15")
    p_tail = parse(_payload("5870400", "discharge_daily_mean", tw_csv, (2026, 12, 25), (2026, 12, 31)), cfg)
    hist_outcomes = [o for o in p_tail.outcomes if o.status == OutcomeStatus.SUCCESS and o.coverage == "interval"]
    obs_outcomes = [o for o in p_tail.outcomes if o.status == OutcomeStatus.SUCCESS and o.coverage == "observations"]
    unres_outcomes = [o for o in p_tail.outcomes if o.status == OutcomeStatus.UNRESOLVED]
    assert len(hist_outcomes) == 1
    assert hist_outcomes[0].window.end.date() == datetime(2026, 12, 29).date()
    assert len(obs_outcomes) == 1
    assert len(unres_outcomes) == 1
    assert unres_outcomes[0].window.start.date() == datetime(2026, 12, 31).date()


def test_parse_ew_discharge_and_temperature_and_monthly_temperature_and_group_failure() -> None:
    """Genuine 15-min WSV discharge, 15-min owt temperature, monthly owt, and parse_group failure isolation all work."""
    cfg = config()
    # Genuine 15-min WSV discharge (580430)
    wsv_q15 = (
        'Datum;Einzelwert;"Stationsnummer: 580430";"Stationsname: Sophienwerder";'
        '"Gewässer: Spree";"Durchfluss in m³/s";"Fehlwerte: -777"\n'
        '"26.12.2026 00:15";14,200\n'
        '"26.12.2026 00:00";14,100\n'
    ).encode("iso-8859-15")
    p_q15 = parse(_payload("580430", "discharge_15min", wsv_q15, (2026, 12, 26), (2026, 12, 27)), cfg)
    assert p_q15.outcomes[0].status == OutcomeStatus.SUCCESS
    assert p_q15.rows["time"].to_list() == [datetime(2026, 12, 26, 0, 0), datetime(2026, 12, 26, 0, 15)]
    assert p_q15.rows["value"].to_list() == pytest.approx([14.1, 14.2])

    # 15-min water temperature (141) with triple-s header
    owt_ew = (
        'Datum;Einzelwert;"Stationsnummer: 141";"Stationsname: MS Mühlendammschleuse";'
        '"Gewässer: Spree";"Wasssertemperatur in °C";"Fehlwerte: -777"\n'
        '"26.12.2026 00:00";4,12\n'
        '"26.12.2026 00:15";4,15\n'
    ).encode("iso-8859-15")
    p_t15 = parse(_payload("141", "water_temperature_15min", owt_ew, (2026, 12, 26), (2026, 12, 27)), cfg)
    assert p_t15.outcomes[0].status == OutcomeStatus.SUCCESS
    assert p_t15.rows["value"].to_list() == pytest.approx([4.12, 4.15])

    # Monthly water temperature (141) via parse_group
    owt_mw = (
        'Jahr;Monat;Monatsminimum;"Zeitpunkt Minimum";Monatsmittelwert;Monatsmaximum;"Zeitpunkt Maximum";'
        '"Stationsnummer: 141";"Stationsname: MS Mühlendammschleuse";"Gewässer: Spree";'
        '"Wasssertemperatur in °C";"Fehlwerte: -777"\n'
        '2025;Januar;1,80;"12.01.2025 06:00";3,40;5,10;"01.01.2025 14:00"\n'
    ).encode("iso-8859-15")
    p_min = _payload("141", "water_temperature_monthly_min", owt_mw)
    p_mean = _payload("141", "water_temperature_monthly_mean", owt_mw)
    p_max = _payload("141", "water_temperature_monthly_max", owt_mw)
    pair_payloads = {
        ("141", ProductId("water_temperature_monthly_min")): p_min,
        ("141", ProductId("water_temperature_monthly_mean")): p_mean,
        ("141", ProductId("water_temperature_monthly_max")): p_max,
    }
    grp = Payload(
        source_coordinates=SourceCoordinates(
            cfg.products[ProductId("water_temperature_monthly_min")].coordinates.value
        ),
        station_products=tuple(pair_payloads),
        fetch_window=p_min.fetch_window,
        content=owt_mw,
        origin=p_min.origin,
        prerequisite_calls=(),
        scope=SeriesScope(station_ids=("141",), product_ids=tuple(str(p) for _, p in pair_payloads), series_ids=()),
        known_series=p_min.known_series + p_mean.known_series + p_max.known_series,
        acquisition_id="acq-141-owt-mw",
        acquisition_axis=TimeAxis.NATIVE,
    )
    res_mw = parse_group(grp, pair_payloads, cfg)
    assert res_mw[("141", ProductId("water_temperature_monthly_min"))].rows["value"].to_list() == pytest.approx([1.8])
    assert res_mw[("141", ProductId("water_temperature_monthly_mean"))].rows["value"].to_list() == pytest.approx([3.4])
    assert res_mw[("141", ProductId("water_temperature_monthly_max"))].rows["value"].to_list() == pytest.approx([5.1])

    # Malformed payload in parse_group fails all 3 consumers cleanly with source.unsupported_structure
    bad_grp = Payload(
        source_coordinates=grp.source_coordinates,
        station_products=grp.station_products,
        fetch_window=grp.fetch_window,
        content=b"<html><body>Upstream error</body></html>",
        origin=grp.origin,
        prerequisite_calls=(),
        scope=grp.scope,
        known_series=grp.known_series,
        acquisition_id="acq-141-owt-mw-bad",
        acquisition_axis=TimeAxis.NATIVE,
    )
    failed_grp = parse_group(bad_grp, pair_payloads, cfg)
    assert len(failed_grp) == 3
    for parsed in failed_grp.values():
        assert parsed.rows.is_empty()
        assert parsed.outcomes[0].status == OutcomeStatus.FAILED
        assert parsed.inventories[0].completeness == InventoryCompleteness.INCOMPLETE
        assert parsed.issues[0].code == "source.unsupported_structure"
