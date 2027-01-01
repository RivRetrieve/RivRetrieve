"""Step 3 unit and recorded tests for ``de_sh`` series identity, physical meaning, CSV parsing, and annotations."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_annotations import AnnotationScope
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceState,
    PhysicalPredicate,
    SeriesScope,
    admission,
)


def _csv_bytes(header: str, rows: list[str]) -> bytes:
    return ("\n".join([header, *rows]) + "\n").encode("iso-8859-1")


def test_placeholder_and_concrete_physical_facts_match_step3_contracts() -> None:
    from rivretrieve._internal.providers.de_sh.series import (
        describe_catalogue_placeholders,
        physical_facts,
        placeholder_physical_facts,
        source_series,
    )

    placeholders = describe_catalogue_placeholders()
    assert placeholders.provider_id == "de_sh"
    by_prod = {item.product_id: item for item in placeholders.descriptions}
    assert set(by_prod) == {"abfluss", "wasserstand"}
    for pid, desc in by_prod.items():
        assert desc.identity.origin == "response"
        assert desc.identity.published_id is None
        assert desc.variant is None
        pf = placeholder_physical_facts(pid)
        assert desc.facts == (pf,)
        assert admission(pf).status == "supported"
        assert pf.frequency.state is EvidenceState.NOT_ESTABLISHED
        assert pf.statistic.state is EvidenceState.NOT_ESTABLISHED
        assert pf.temporal_support.state is EvidenceState.NOT_ESTABLISHED
        assert pf.day_definition.state is EvidenceState.SOURCE_SILENT
        assert pf.timestamp_anchor.state is EvidenceState.SOURCE_SILENT
        assert pf.label_time is None

    assert placeholder_physical_facts("wasserstand").time_zone.value == "+01:00"
    assert placeholder_physical_facts("wasserstand").time_zone.state is EvidenceState.KNOWN
    assert placeholder_physical_facts("wasserstand").vertical_reference.state is EvidenceState.SOURCE_SILENT
    assert placeholder_physical_facts("wasserstand").vertical_datum.state is EvidenceState.SOURCE_SILENT

    assert placeholder_physical_facts("abfluss").time_zone.state is EvidenceState.SOURCE_SILENT
    assert placeholder_physical_facts("abfluss").vertical_reference.state is EvidenceState.NOT_ESTABLISHED
    assert placeholder_physical_facts("abfluss").vertical_datum.state is EvidenceState.NOT_ESTABLISHED

    # Concrete per-valueType facts
    q_mw = physical_facts("abfluss", "mw")
    assert admission(q_mw).target_unit == "m3/s"
    assert q_mw.frequency.value == "P1D"
    assert q_mw.statistic.value == "mean"
    assert q_mw.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert q_mw.time_zone.state is EvidenceState.SOURCE_SILENT

    w_mw = physical_facts("wasserstand", "mw")
    assert admission(w_mw).target_unit == "m"
    assert admission(w_mw).factor == pytest.approx(0.01)
    assert w_mw.frequency.value == "P1D"
    assert w_mw.statistic.value == "mean"
    assert w_mw.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert w_mw.time_zone.value == "+01:00"

    w_ew = physical_facts("wasserstand", "ew")
    assert w_ew.frequency.state is EvidenceState.SOURCE_SILENT
    assert w_ew.statistic.state is EvidenceState.SOURCE_SILENT
    assert w_ew.temporal_support.state is EvidenceState.SOURCE_SILENT
    assert w_ew.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP

    w_thw = physical_facts("wasserstand", "thw")
    assert w_thw.frequency.state is EvidenceState.SOURCE_SILENT
    assert w_thw.statistic.value == "max"
    assert w_thw.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP

    w_tlw = physical_facts("wasserstand", "tlw")
    assert w_tlw.frequency.state is EvidenceState.SOURCE_SILENT
    assert w_tlw.statistic.value == "min"
    assert w_tlw.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP

    # Runtime daily-mean predicates match mw exclusively
    daily_mean_scope = SeriesScope(
        predicates=(
            PhysicalPredicate(field="frequency", value="P1D"),
            PhysicalPredicate(field="statistic", value="mean"),
        )
    )
    assert daily_mean_scope.matches(source_series("114488", "wasserstand", "mw"))
    assert not daily_mean_scope.matches(source_series("114488", "wasserstand", "ew"))
    assert not daily_mean_scope.matches(source_series("110022", "wasserstand", "thw"))
    assert not daily_mean_scope.matches(source_series("110022", "wasserstand", "tlw"))


def test_parse_mixed_ew_and_mw_stage_csv_separates_streams_and_preserves_null_slots() -> None:
    from rivretrieve._internal.providers.de_sh.annotations import DE_SH_WASSERSTAND_OBSERVATION_SCHEMA
    from rivretrieve._internal.providers.de_sh.series import parse_observation_csv

    payload = _csv_bytes(
        "Zeit[MEZ];wasserstand;wasserstand_status;valueType",
        [
            "1984-11-02 00:00:00;null;0;mw",
            "1994-12-11 01:00:00;172;0;ew",
            "1994-12-11 02:00:00;null;0;ew",
            "2016-01-14 00:00:00;192;1;mw",
            "2016-01-13 00:00:00;195;1;mw",  # unsorted order should sort chronologically
            "2026-12-04 00:00:00;null;1;mw",
        ],
    )
    parsed = parse_observation_csv(payload, station_id="114488", product_id="wasserstand")
    assert [s.series.variant for s in parsed.streams] == ["mw", "ew"]

    by_variant = {s.series.variant: s for s in parsed.streams}
    mw = by_variant["mw"]
    assert mw.series.identity.origin == "response"
    assert mw.series.identity.published_id == "mw"
    assert mw.native_frame["time"].to_list() == [datetime(2016, 1, 13, 0, 0), datetime(2016, 1, 14, 0, 0)]
    assert mw.native_frame["value"].to_list() == [195.0, 192.0]
    assert mw.native_frame["time_zone"].to_list() == ["+01:00", "+01:00"]
    assert mw.annotations.schema == DE_SH_WASSERSTAND_OBSERVATION_SCHEMA
    assert mw.annotations.schema.scope is AnnotationScope.OBSERVATION
    assert mw.annotations.rows.height == 4  # 2 measured + 2 null slots
    assert mw.annotations.rows["measured"].to_list() == [False, True, True, False]
    assert mw.annotations.rows["wasserstand_status"].to_list() == [0, 1, 1, 1]
    assert mw.annotations.rows.schema["wasserstand_status"] == pl.Int8
    assert mw.annotations.measurement_indices == (None, 0, 1, None)

    ew = by_variant["ew"]
    assert ew.series.identity.published_id == "ew"
    assert ew.native_frame["time"].to_list() == [datetime(1994, 12, 11, 1, 0)]
    assert ew.native_frame["value"].to_list() == [172.0]
    assert ew.annotations.rows["measured"].to_list() == [True, False]
    assert ew.annotations.measurement_indices == (0, None)

    # Combined AnnotationBundle merges both streams under one schema_id with exact row alignment
    from rivretrieve._internal.source_annotations import validate_bundle_for_result

    bundle = parsed.annotations
    assert list(bundle.observation_tables) == ["de_sh.wasserstand_observations"]
    merged = bundle.observation_tables["de_sh.wasserstand_observations"]
    assert merged.rows.height == 6
    assert sorted(idx for idx in merged.measurement_indices if idx is not None) == [0, 1, 2]
    combined_frame = pl.concat(
        [
            stream.native_frame.with_columns(
                pl.lit(stream.series.provider_id).alias("provider_id"),
                pl.lit(stream.series.series_id).alias("series_id"),
                pl.lit(stream.series.facts[0].facts_id).alias("facts_id"),
            )
            for stream in parsed.streams
        ]
    )
    validate_bundle_for_result(
        bundle,
        combined_frame,
        source_series=tuple(stream.series for stream in parsed.streams),
    )


def test_parse_discharge_preserves_zero_and_all_null_and_header_only_and_skips_placeholders() -> None:
    from rivretrieve._internal.providers.de_sh.annotations import DE_SH_ABFLUSS_OBSERVATION_SCHEMA
    from rivretrieve._internal.providers.de_sh.series import (
        concrete_known_series,
        parse_observation_csv,
        placeholder_identity,
        placeholder_physical_facts,
        source_series,
    )
    from rivretrieve._internal.source_series import SourceSeries, stable_id

    # 1. Genuine 0.0 preserved alongside "null" slots
    payload = _csv_bytes(
        "Zeit;abfluss;abfluss_status;valueType",
        [
            "2004-04-27 00:00:00;0.0;0;mw",
            "2004-04-28 00:00:00;0.023;1;mw",
            "2004-04-29 00:00:00;null;0;mw",
        ],
    )
    placeholder = SourceSeries(
        series_id=stable_id("de_sh", "114535", "de_sh.abfluss", None),
        provider_id="de_sh",
        station_id="114535",
        product_id="abfluss",
        identity=placeholder_identity("abfluss"),
        variant=None,
        facts=(placeholder_physical_facts("abfluss"),),
    )
    assert concrete_known_series((placeholder,)) == ()
    concrete = source_series("114535", "abfluss", "mw")
    assert concrete_known_series((placeholder, concrete)) == (concrete,)

    parsed = parse_observation_csv(payload, station_id="114535", product_id="abfluss", known_series=(placeholder,))
    assert len(parsed.streams) == 1
    stream = parsed.streams[0]
    assert stream.series.identity.published_id == "mw"
    assert stream.native_frame["value"].to_list() == [0.0, 0.023]
    assert stream.native_frame["time_zone"].to_list() == ["unknown", "unknown"]
    assert stream.annotations.schema == DE_SH_ABFLUSS_OBSERVATION_SCHEMA
    assert stream.annotations.rows["abfluss_status"].to_list() == [0, 1, 0]
    assert stream.annotations.rows["time_zone"].unique().to_list() == ["unknown"]

    # 2. Header-only CSV returns zero streams cleanly
    empty_parsed = parse_observation_csv(
        _csv_bytes("Zeit;abfluss;abfluss_status;valueType", []),
        station_id="114535",
        product_id="abfluss",
    )
    assert empty_parsed.streams == ()
    assert empty_parsed.annotations.is_empty

    # 3. All-"null" stream still emits concrete SourceSeries + unmeasured annotation slots
    from rivretrieve._internal.source_annotations import validate_bundle_for_result

    all_null = parse_observation_csv(
        _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["1984-11-02 00:00:00;null;0;mw"]),
        station_id="114535",
        product_id="abfluss",
    )
    assert len(all_null.streams) == 1
    assert all_null.streams[0].series.identity.published_id == "mw"
    assert all_null.streams[0].native_frame.height == 0
    assert all_null.streams[0].annotations.rows.height == 1
    assert all_null.streams[0].annotations.rows["measured"].to_list() == [False]
    assert all_null.streams[0].annotations.measurement_indices == (None,)
    validate_bundle_for_result(
        all_null.annotations,
        all_null.streams[0].native_frame.with_columns(
            pl.lit(all_null.streams[0].series.provider_id).alias("provider_id"),
            pl.lit(all_null.streams[0].series.series_id).alias("series_id"),
            pl.lit(all_null.streams[0].series.facts[0].facts_id).alias("facts_id"),
        ),
        source_series=(all_null.streams[0].series,),
    )


@pytest.mark.parametrize(
    ("product_id", "raw", "match"),
    [
        ("abfluss", b"", "empty"),
        ("abfluss", b"\xef\xbb\xbfZeit;abfluss;abfluss_status;valueType\n", "header"),
        ("abfluss", b"Zeit[MEZ];abfluss;abfluss_status;valueType\n", "header"),
        ("wasserstand", b"Zeit;wasserstand;wasserstand_status;valueType\n", "header"),
        ("abfluss", _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00;1.0;0"]), "columns"),
        (
            "abfluss",
            _csv_bytes(
                "Zeit;abfluss;abfluss_status;valueType",
                ["2020-01-01 00:00:00;1.0;0;mw", "", "2020-01-02 00:00:00;1.2;0;mw"],
            ),
            "columns",
        ),
        ("abfluss", _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01;1.0;0;mw"]), "timestamp"),
        (
            "abfluss",
            _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-02-30 00:00:00;1.0;0;mw"]),
            "calendar timestamp",
        ),
        (
            "abfluss",
            _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 01:00:00;1.0;0;mw"]),
            "00:00:00",
        ),
        ("abfluss", _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00;NaN;0;mw"]), "numeric"),
        ("abfluss", _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00;inf;0;mw"]), "numeric"),
        ("abfluss", _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00;1,5;0;mw"]), "numeric"),
        (
            "abfluss",
            _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00;1_000.5;0;mw"]),
            "numeric",
        ),
        ("abfluss", _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00; 1.5 ;0;mw"]), "numeric"),
        ("abfluss", _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00;;0;mw"]), "numeric"),
        ("abfluss", _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00;abc;0;mw"]), "numeric"),
        (
            "abfluss",
            b"Zeit;abfluss;abfluss_status;valueType\n2020-01-01 00:00:00;1.0;0;mw\x852020-01-02 00:00:00;1.2;0;mw\n",
            "columns",
        ),
        (
            "abfluss",
            b"Zeit;abfluss;abfluss_status;valueType\n2020-01-01 00:00:00;1.0;0;mw\r2020-01-02 00:00:00;1.2;0;mw\n",
            "carriage return",
        ),
        ("abfluss", _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00;1.0;2;mw"]), "status"),
        (
            "abfluss",
            _csv_bytes("Zeit;abfluss;abfluss_status;valueType", ["2020-01-01 00:00:00;1.0;0;max"]),
            "valueType",
        ),
        (
            "abfluss",
            _csv_bytes(
                "Zeit;abfluss;abfluss_status;valueType",
                ["2020-01-01 00:00:00;1.0;0;mw", "2020-01-01 00:00:00;2.0;1;mw"],
            ),
            "duplicate",
        ),
    ],
)
def test_parse_observation_csv_fails_closed_on_malformed_structure(
    product_id: str,
    raw: bytes,
    match: str,
) -> None:
    from rivretrieve._internal.providers.de_sh.series import parse_observation_csv

    with pytest.raises(UnsupportedSourceStructureError, match=match):
        parse_observation_csv(raw, station_id="114069", product_id=product_id)


def test_unsupported_product_id_raises_fatal_contract_error() -> None:
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.de_sh.series import parse_observation_csv

    with pytest.raises(FatalContractError, match="Unsupported de_sh product_id"):
        parse_observation_csv(b"Zeit;abfluss;abfluss_status;valueType\n", station_id="114069", product_id="unknown")


@pytest.mark.recorded("maintenance/observations/de_sh/series")
def test_recorded_multi_office_de_sh_csvs_parse_across_all_four_value_types(
    retained_evidence_root: Path,
) -> None:
    from rivretrieve._internal.providers.de_sh.series import parse_observation_csv

    access_web = retained_evidence_root / "maintenance/observations/de_sh/series/access_web"
    series_web = retained_evidence_root / "maintenance/observations/de_sh/series/series_web"

    # 1. Mixed ew + mw stage CSVs (LKN, Flintbek)
    poggensee = parse_observation_csv(
        (series_web / "de-sh-114488-w-csv.body").read_bytes(),
        station_id="114488",
        product_id="wasserstand",
    )
    assert [s.series.variant for s in poggensee.streams] == ["mw", "ew"]
    pog_by_vt = {s.series.variant: s for s in poggensee.streams}
    assert pog_by_vt["mw"].native_frame.height == 3978
    assert pog_by_vt["mw"].annotations.rows.height == 3980
    assert pog_by_vt["ew"].native_frame.height == 8824
    assert pog_by_vt["ew"].annotations.rows.height == 10371
    assert poggensee.annotations.observation_tables["de_sh.wasserstand_observations"].rows.height == 14351

    lankauer = parse_observation_csv(
        (series_web / "de-sh-114479-w-csv.body").read_bytes(),
        station_id="114479",
        product_id="wasserstand",
    )
    assert [s.series.variant for s in lankauer.streams] == ["mw", "ew"]

    # 2. Active Kiel overlap (114105 Witzeeze Q + W), Husum retired lake-outlet (114535 Q + W), Itzehoe Binnenpegel (114551 W)
    for path, sid, pid, expected_min_rows in (
        (series_web / "de-sh-114105-q-csv.body", "114105", "abfluss", 14000),
        (series_web / "de-sh-114105-w-csv.body", "114105", "wasserstand", 15000),
        (series_web / "de-sh-114551-w-csv.body", "114551", "wasserstand", 9000),
        (series_web / "de-sh-114535-q-csv.body", "114535", "abfluss", 140),
        (series_web / "de-sh-114535-w-csv.body", "114535", "wasserstand", 290),
        (access_web / "de-sh-114069-q-csv.body", "114069", "abfluss", 15000),
        (access_web / "de-sh-114200-q-csv.body", "114200", "abfluss", 14000),
        (access_web / "de-sh-114396-w-csv.body", "114396", "wasserstand", 500),
    ):
        res = parse_observation_csv(path.read_bytes(), station_id=sid, product_id=pid)
        assert [s.series.variant for s in res.streams] == ["mw"]
        assert res.streams[0].native_frame.height >= expected_min_rows

    # 3. Estuarine tidal thw + tlw stage CSVs (Elbe 110046 + Stoer 114546 + Kasenort 110022)
    # Also verify fixed MEZ (+01:00) March spring-forward 02:xx timestamps parse cleanly
    stoer = parse_observation_csv(
        (series_web / "de-sh-114546-w-csv.body").read_bytes(),
        station_id="114546",
        product_id="wasserstand",
    )
    assert [s.series.variant for s in stoer.streams] == ["thw", "tlw"]
    stoer_by_vt = {s.series.variant: s for s in stoer.streams}
    assert stoer_by_vt["thw"].series.facts[0].statistic.value == "max"
    assert stoer_by_vt["tlw"].series.facts[0].statistic.value == "min"
    assert stoer_by_vt["thw"].series.facts[0].time_zone.value == "+01:00"
    assert datetime(2024, 3, 31, 2, 5, 0) in stoer_by_vt["tlw"].native_frame["time"].to_list()

    neufeld = parse_observation_csv(
        (series_web / "de-sh-110046-w-csv.body").read_bytes(),
        station_id="110046",
        product_id="wasserstand",
    )
    assert [s.series.variant for s in neufeld.streams] == ["thw", "tlw"]

    kasenort = parse_observation_csv(
        (access_web / "de-sh-110022-w-csv.body").read_bytes(),
        station_id="110022",
        product_id="wasserstand",
    )
    assert [s.series.variant for s in kasenort.streams] == ["thw", "tlw"]
