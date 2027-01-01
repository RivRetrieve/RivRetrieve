"""Offline unit tests for Germany (Baden-Württemberg) LUBW UDO 4.0 (``de_bw``) Step 3 series contract."""

from __future__ import annotations

import json
import math
from datetime import datetime

import pytest

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.de_bw.series import (
    EXPORTVIEWS_NAMESPACE,
    MISSING_SENTINEL,
    SERIES_MEANING_EVIDENCE,
    SERIES_SPECS,
    ParsedObservationRow,
    parse_messwert,
    parse_payload_rows,
    product_facts,
    product_identity,
    source_descriptions,
    source_series,
)
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission


@pytest.mark.parametrize(
    ("product_id", "native_id", "quantity", "source_unit", "norm_unit", "target_unit", "factor", "freq", "clip"),
    [
        (
            "daily_discharge",
            "landespegel-bw-tagesmittelwert:parameter-id=1",
            "discharge",
            "m³/s",
            "m3/s",
            "m3/s",
            1.0,
            "P1D",
            ClippingAxis.CALENDAR_DATE,
        ),
        (
            "daily_stage",
            "landespegel-bw-tagesmittelwert:parameter-id=2",
            "stage",
            "cm",
            "cm",
            "m",
            0.01,
            "P1D",
            ClippingAxis.CALENDAR_DATE,
        ),
        (
            "15min_discharge",
            "landespegel-bw-tagesaktuelle-werte:parameter-id=1",
            "discharge",
            "m³/s",
            "m3/s",
            "m3/s",
            1.0,
            "PT15M",
            ClippingAxis.SOURCE_TIMESTAMP,
        ),
        (
            "15min_stage",
            "landespegel-bw-tagesaktuelle-werte:parameter-id=2",
            "stage",
            "cm",
            "cm",
            "m",
            0.01,
            "PT15M",
            ClippingAxis.SOURCE_TIMESTAMP,
        ),
    ],
)
def test_product_facts_identity_and_admission(
    product_id: str,
    native_id: str,
    quantity: str,
    source_unit: str,
    norm_unit: str,
    target_unit: str,
    factor: float,
    freq: str,
    clip: ClippingAxis,
) -> None:
    ident = product_identity(product_id)
    assert ident.namespace == EXPORTVIEWS_NAMESPACE
    assert ident.published_id == native_id
    assert ident.origin == "mapping"
    if product_id.startswith("15min_"):
        assert "ungeprüfte Rohdaten" in (ident.description or "")

    facts = product_facts(product_id)
    assert facts.quantity.state is EvidenceState.KNOWN
    assert facts.quantity.value == quantity
    assert facts.source_unit.state is EvidenceState.KNOWN
    assert facts.source_unit.value == source_unit
    assert facts.normalized_unit == norm_unit
    assert facts.frequency.state is EvidenceState.KNOWN
    assert facts.frequency.value == freq
    assert SERIES_MEANING_EVIDENCE in facts.frequency.evidence
    assert facts.statistic.state is EvidenceState.KNOWN
    assert facts.statistic.value == "mean"
    assert SERIES_MEANING_EVIDENCE in facts.statistic.evidence
    assert facts.clipping_axis is clip
    assert facts.label_time is None

    for temporal in (
        facts.time_zone,
        facts.temporal_support,
        facts.day_definition,
        facts.timestamp_anchor,
    ):
        assert temporal.state is EvidenceState.SOURCE_SILENT
        assert temporal.value is None
        assert temporal.evidence == (SERIES_MEANING_EVIDENCE,)

    if quantity == "stage":
        assert facts.vertical_reference.state is EvidenceState.SOURCE_SILENT
        assert facts.vertical_reference.evidence == (SERIES_MEANING_EVIDENCE,)
        assert facts.vertical_datum.state is EvidenceState.SOURCE_SILENT
        assert facts.vertical_datum.evidence == (SERIES_MEANING_EVIDENCE,)
    else:
        assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
        assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED

    adm = admission(facts)
    assert adm.status == "supported"
    assert adm.target_unit == target_unit
    assert adm.factor == pytest.approx(factor)
    assert adm.offset == 0.0

    series = source_series("105", product_id)
    assert series.provider_id == "de_bw"
    assert series.station_id == "105"
    assert series.product_id == product_id
    assert series.identity == ident
    assert series.facts == (facts,)


def test_source_descriptions_and_unknown_product() -> None:
    assert MISSING_SENTINEL == -999.0
    descs = source_descriptions()
    assert descs.provider_id == "de_bw"
    assert len(descs.descriptions) == len(SERIES_SPECS) == 4
    with pytest.raises(FatalContractError, match="Unsupported de_bw product_id"):
        product_facts("hourly_discharge")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("7,30", 7.3),
        ("12,2", 12.2),
        ("109", 109.0),
        ("1080", 1080.0),
        ("1270", 1270.0),
        ("1240", 1240.0),
        (" 0,946", 0.946),
        (" 0,042", 0.042),
        (" 0,300", 0.3),
        ("- 0,823", -0.823),
        ("- 0,006", -0.006),
        ("- 0,700", -0.7),
        ("- 0,930", -0.93),
        ("-3,79", -3.79),
        ("-13,6", -13.6),
        ("-171", -171.0),
        ("-1,58", -1.58),
        ("-998,99", -998.99),
        ("-999,1", -999.1),
        ("0", 0.0),
        ("0,0", 0.0),
        ("-0", 0.0),
        ("-0,0", 0.0),
        ("- 0,000", 0.0),
        ("-999", None),
        ("-999,0", None),
        ("-999,000", None),
        (" - 999 ", None),
    ],
)
def test_parse_messwert_valid_and_sentinel_values(raw: str, expected: float | None) -> None:
    parsed = parse_messwert(raw)
    if expected is None:
        assert parsed is None
    else:
        assert parsed == pytest.approx(expected)
        if expected == 0.0:
            assert math.copysign(1.0, parsed) == 1.0


@pytest.mark.parametrize(
    "bad_raw",
    [
        "1.080",
        "7.30",
        "7,30\n",
        "\n7,30",
        "١٢,٣",
        "",
        "   ",
        None,
        True,
        False,
        7.3,
        10,
        "NaN",
        "inf",
        "-inf",
        "abc",
        "--1,2",
        ",5",
        "5,",
        "+7,3",
        "1e3",
    ],
)
def test_parse_messwert_rejects_malformed_inputs(bad_raw: object) -> None:
    with pytest.raises(UnsupportedSourceStructureError):
        parse_messwert(bad_raw)


def _encode(payload: object) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def test_parse_payload_rows_daily_and_15min_valid_including_sentinel_and_negatives() -> None:
    daily_bytes = _encode(
        {
            "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
            "values": [
                [1137, "28.12.2026 00:00", "- 0,823", "cm"],
                [1137, "29.12.2026 00:00", "-999", "cm"],
                [1137, "30.12.2026 00:00", "-3,79", "cm"],
            ],
        }
    )
    rows = parse_payload_rows(daily_bytes, product_id="daily_stage", station_id="1137")
    assert rows == (
        ParsedObservationRow("1137", datetime(2026, 12, 28, 0, 0), -0.823),
        ParsedObservationRow("1137", datetime(2026, 12, 29, 0, 0), None),
        ParsedObservationRow("1137", datetime(2026, 12, 30, 0, 0), -3.79),
    )

    subdaily_bytes = _encode(
        {
            "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter"],
            "values": [
                [76170, "30.12.2026 10:00", " 0,042", "m³/s", "Abfluss Q"],
                [76170, "30.12.2026 10:15", "- 0,006", "m³/s", "Abfluss Q"],
                [76170, "30.12.2026 10:30", "-999,0", "m³/s", "Abfluss Q"],
                [76170, "30.12.2026 10:45", "1080", "m³/s", "Abfluss Q"],
            ],
        }
    )
    sub_rows = parse_payload_rows(subdaily_bytes, product_id="15min_discharge", station_id="76170")
    assert sub_rows == (
        ParsedObservationRow("76170", datetime(2026, 12, 30, 10, 0), 0.042),
        ParsedObservationRow("76170", datetime(2026, 12, 30, 10, 15), -0.006),
        ParsedObservationRow("76170", datetime(2026, 12, 30, 10, 30), None),
        ParsedObservationRow("76170", datetime(2026, 12, 30, 10, 45), 1080.0),
    )

    empty_bytes = _encode(
        {
            "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
            "values": [],
        }
    )
    assert parse_payload_rows(empty_bytes, product_id="daily_discharge", station_id="105") == ()


@pytest.mark.parametrize(
    ("product_id", "station_id", "payload", "match"),
    [
        (
            "daily_discharge",
            "105",
            {"columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter"], "values": []},
            "columns",
        ),
        (
            "15min_discharge",
            "105",
            {"columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"], "values": []},
            "columns",
        ),
        (
            "daily_discharge",
            "105",
            {
                "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
                "values": [[105, "30.12.2026 00:00", "7,30", "cm"]],
            },
            "dimension",
        ),
        (
            "15min_discharge",
            "105",
            {
                "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter"],
                "values": [[105, "30.12.2026 10:00", "7,30", "m³/s", "Wasserstand W"]],
            },
            "parameter",
        ),
        (
            "daily_discharge",
            "105",
            {
                "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
                "values": [[True, "30.12.2026 00:00", "7,30", "m³/s"]],
            },
            "messstellen_id",
        ),
        (
            "daily_discharge",
            "105",
            {
                "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
                "values": [[3329, "30.12.2026 00:00", "7,30", "m³/s"]],
            },
            "station_id",
        ),
        (
            "daily_discharge",
            "105",
            {
                "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
                "values": [[105, "31.02.2026 00:00", "7,30", "m³/s"]],
            },
            "messzeitpunkt",
        ),
        (
            "daily_discharge",
            "105",
            {
                "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
                "values": [[105, "30.12.2026 00:15", "7,30", "m³/s"]],
            },
            "00:00",
        ),
        (
            "15min_stage",
            "1137",
            {
                "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter"],
                "values": [[1137, "30.12.2026 10:07", "42,0", "cm", "Wasserstand W"]],
            },
            "quarter-hour",
        ),
        (
            "daily_discharge",
            "105",
            {
                "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
                "values": [
                    [105, "30.12.2026 00:00", "7,30", "m³/s"],
                    [105, "30.12.2026 00:00", "7,27", "m³/s"],
                ],
            },
            "duplicate",
        ),
        (
            "daily_discharge",
            "105",
            {
                "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
                "values": [[105, "30.12.2026 00:00\n", "7,30", "m³/s"]],
            },
            "messzeitpunkt",
        ),
    ],
)
def test_parse_payload_rows_rejects_structural_violations(
    product_id: str,
    station_id: str,
    payload: dict[str, object],
    match: str,
) -> None:
    with pytest.raises(UnsupportedSourceStructureError, match=match):
        parse_payload_rows(_encode(payload), product_id=product_id, station_id=station_id)


def test_parse_payload_rows_rejects_invalid_json_and_row_length() -> None:
    with pytest.raises(UnsupportedSourceStructureError):
        parse_payload_rows(b"{not-json", product_id="daily_discharge")
    with pytest.raises(UnsupportedSourceStructureError):
        parse_payload_rows(
            _encode({"columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"], "values": [[105]]}),
            product_id="daily_discharge",
        )
