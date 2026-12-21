"""Unit tests for Germany BfG/LAWA NIWIS (``de_niwis``) columnar observation parser."""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta
from typing import Any, cast

import pytest

from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    UnknownOriginReason,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.de_niwis.annotations import DE_NIWIS_OBSERVATION_SCHEMA
from rivretrieve._internal.providers.de_niwis.config import ROW_CAP, DeNiwisRoute, config
from rivretrieve._internal.providers.de_niwis.parse import parse, parse_records
from rivretrieve._internal.providers.de_niwis.series import source_series
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    OutcomeStatus,
    SeriesScope,
    SourceSeries,
)

_RETRIEVED = datetime(2026, 12, 20, 22, 30, tzinfo=UTC)


def _payload(
    *,
    station: str,
    product_id: str,
    start: datetime,
    end: datetime,
    body: object,
    known_series: tuple[SourceSeries, ...] = (),
    acquisition_id: str = "acq-1",
) -> Payload:
    product = ProductId(product_id)
    content = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
    bounds = _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))
    not_applicable = UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE)
    origin = SourceCallOrigin(
        url=f"https://niwis-online.de/api/daten/{product_id}",
        request_parameters={"messstelleNr": station},
        status_code=200,
        retrieved_at=_RETRIEVED,
        content_type="application/json",
        source_path=not_applicable,
        query=not_applicable,
    )
    return Payload(
        source_coordinates=SourceCoordinates(DeNiwisRoute(cast(Any, product_id))),
        station_products=((station, product),),
        fetch_window=bounds,
        content=content,
        origin=origin,
        prerequisite_calls=(),
        acquisition_id=acquisition_id,
        scope=SeriesScope(provider_ids=("de_niwis",), station_ids=(station,), product_ids=(product_id,)),
        known_series=known_series,
    )


def test_parse_abfluss_descending_normalizes_ascending_and_preserves_sentinel_flags() -> None:
    station = "DESM_DETH252401"
    known = (source_series(station, "abfluss"),)
    # NIWIS returns strictly descending dates.
    records = [
        {
            "messstelleNr": station,
            "datum": "2026-12-13",
            "messwert": -777.0,
            "einheit": "m³/s",
            "flag": "BfGUnplausibel",
        },
        {"messstelleNr": station, "datum": "2026-12-12", "messwert": 2.45, "einheit": "m³/s", "flag": None},
        {"messstelleNr": station, "datum": "2026-12-11", "messwert": -777.0, "einheit": "m³/s", "flag": "Fehlwert"},
        {"messstelleNr": station, "datum": "2026-12-10", "messwert": 1.85, "einheit": "m³/s", "flag": None},
    ]
    payload = _payload(
        station=station,
        product_id="abfluss",
        start=datetime(2026, 12, 10, 0, 0, 0),
        end=datetime(2026, 12, 13, 23, 59, 59, 999999),
        body=records,
        known_series=known,
    )

    parsed = parse(payload, config())
    assert parsed.issues == ()
    assert len(parsed.series) == 1
    assert parsed.series[0].series_id == known[0].series_id

    # Measured rows only, strictly ascending, native source_unit, time_zone="unknown".
    assert parsed.rows.height == 2
    assert parsed.rows["time"].to_list() == [datetime(2026, 12, 10), datetime(2026, 12, 12)]
    assert parsed.rows["value"].to_list() == [1.85, 2.45]
    assert parsed.rows["source_unit"].to_list() == ["m³/s", "m³/s"]
    assert parsed.rows["time_zone"].to_list() == ["unknown", "unknown"]

    # Slot annotations preserve all 4 days in ascending order with exact measurement_indices.
    ann = parsed.annotations.observation_tables[DE_NIWIS_OBSERVATION_SCHEMA.schema_id]
    assert ann.row_count == 4
    assert ann.rows["time"].to_list() == [
        datetime(2026, 12, 10),
        datetime(2026, 12, 11),
        datetime(2026, 12, 12),
        datetime(2026, 12, 13),
    ]
    assert ann.rows["measured"].to_list() == [True, False, True, False]
    assert ann.measurement_indices == (0, None, 1, None)
    assert ann.rows["flag"].to_list() == [None, "Fehlwert", None, "BfGUnplausibel"]

    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS
    assert parsed.outcomes[0].coverage == "interval"
    assert len(parsed.inventories) == 1
    assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE


def test_parse_wasserstand_preserves_negative_stage_and_catalogued_datum() -> None:
    station = "DESM_DERP2375010200"
    known = (source_series(station, "wasserstand", vertical_datum="DHHN2016"),)
    records = [
        {"messstelleNr": station, "datum": "2026-12-11", "messwert": None, "einheit": "cm", "flag": "BfGAdded"},
        {"messstelleNr": station, "datum": "2026-12-10", "messwert": -15.0, "einheit": "cm", "flag": None},
    ]
    payload = _payload(
        station=station,
        product_id="wasserstand",
        start=datetime(2026, 12, 10, 0, 0, 0),
        end=datetime(2026, 12, 11, 23, 59, 59, 999999),
        body=records,
        known_series=known,
    )

    parsed = parse(payload, config())
    assert parsed.rows.height == 1
    assert parsed.rows["value"].to_list() == [-15.0]
    assert parsed.rows["source_unit"].to_list() == ["cm"]
    assert parsed.series[0].facts[0].vertical_datum.value == "DHHN2016"
    ann = parsed.annotations.observation_tables[DE_NIWIS_OBSERVATION_SCHEMA.schema_id]
    assert ann.rows["measured"].to_list() == [True, False]
    assert ann.measurement_indices == (0, None)
    assert ann.rows["flag"].to_list() == [None, "BfGAdded"]


def test_parse_all_sentinel_response_emits_empty_outcome_and_keeps_flag_annotations() -> None:
    station = "DESM_DEBY24012203"
    known = (source_series(station, "abfluss"),)
    records = [
        {"messstelleNr": station, "datum": "2026-06-16", "messwert": -777.0, "einheit": "m³/s", "flag": "BfGAdded"},
        {"messstelleNr": station, "datum": "2026-06-15", "messwert": -777.0, "einheit": "m³/s", "flag": "Fehlwert"},
    ]
    payload = _payload(
        station=station,
        product_id="abfluss",
        start=datetime(2026, 6, 15, 0, 0, 0),
        end=datetime(2026, 6, 16, 23, 59, 59, 999999),
        body=records,
        known_series=known,
    )

    parsed = parse(payload, config())
    assert parsed.rows.is_empty()
    assert parsed.issues == ()
    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.EMPTY
    assert parsed.outcomes[0].coverage == "interval"
    assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE

    ann = parsed.annotations.observation_tables[DE_NIWIS_OBSERVATION_SCHEMA.schema_id]
    assert ann.row_count == 2
    assert ann.rows["measured"].to_list() == [False, False]
    assert ann.measurement_indices == (None, None)
    assert ann.rows["flag"].to_list() == ["Fehlwert", "BfGAdded"]


def test_parse_empty_array_returns_unresolved_incomplete() -> None:
    station = "DESM_DEXX596030"
    known = (source_series(station, "abfluss"),)
    payload = _payload(
        station=station,
        product_id="abfluss",
        start=datetime(2026, 12, 1, 0, 0, 0),
        end=datetime(2026, 12, 15, 23, 59, 59, 999999),
        body=[],
        known_series=known,
    )

    parsed = parse(payload, config())
    assert parsed.rows.is_empty()
    assert parsed.annotations.is_empty
    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert len(parsed.inventories) == 1
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE


def test_parse_partial_window_splits_uncovered_prefix_and_tail_as_unresolved() -> None:
    station = "DESM_DEBY24012203"
    known = (source_series(station, "abfluss"),)
    # Request spans 1990-12-30..1991-01-05; NIWIS only covers 1991-01-01..1991-01-02.
    records = [
        {"messstelleNr": station, "datum": "1991-01-02", "messwert": 341.0, "einheit": "m³/s", "flag": None},
        {"messstelleNr": station, "datum": "1991-01-01", "messwert": 320.0, "einheit": "m³/s", "flag": None},
    ]
    start = datetime(1990, 12, 30, 0, 0, 0)
    end = datetime(1991, 1, 5, 23, 59, 59, 999999)
    payload = _payload(
        station=station,
        product_id="abfluss",
        start=start,
        end=end,
        body=records,
        known_series=known,
    )

    parsed = parse(payload, config())
    assert len(parsed.outcomes) == 3
    by_status = {o.window.start: o for o in parsed.outcomes}

    covered = by_status[datetime(1991, 1, 1, 0, 0, 0)]
    assert covered.status is OutcomeStatus.SUCCESS
    assert covered.coverage == "interval"
    assert covered.window.end == datetime.combine(datetime(1991, 1, 2).date(), time.max)

    pre = by_status[start]
    assert pre.status is OutcomeStatus.UNRESOLVED
    assert pre.window.end == datetime(1991, 1, 1, 0, 0, 0) - timedelta(microseconds=1)

    post_start = datetime.combine(datetime(1991, 1, 2).date(), time.max) + timedelta(microseconds=1)
    post = by_status[post_start]
    assert post.status is OutcomeStatus.UNRESOLVED
    assert post.window.end == end

    assert len(parsed.inventories) == 1
    assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE
    assert parsed.inventories[0].window == covered.window


def test_parse_out_of_window_observations_return_unresolved_incomplete() -> None:
    station = "DESM_DETH252401"
    known = (source_series(station, "abfluss"),)
    records = [
        {"messstelleNr": station, "datum": "2026-11-01", "messwert": 2.0, "einheit": "m³/s", "flag": None},
    ]
    payload = _payload(
        station=station,
        product_id="abfluss",
        start=datetime(2026, 12, 10, 0, 0, 0),
        end=datetime(2026, 12, 15, 23, 59, 59, 999999),
        body=records,
        known_series=known,
    )

    parsed = parse(payload, config())
    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE


def test_parse_missing_known_series_behavior_for_wasserstand_vs_abfluss() -> None:
    station = "DESM_DETH252401"
    w_payload = _payload(
        station=station,
        product_id="wasserstand",
        start=datetime(2026, 12, 10),
        end=datetime(2026, 12, 10, 23, 59, 59, 999999),
        body=[{"messstelleNr": station, "datum": "2026-12-10", "messwert": 50.0, "einheit": "cm", "flag": None}],
        known_series=(),
    )
    w_parsed = parse(w_payload, config())
    assert w_parsed.rows.is_empty()
    assert w_parsed.series == ()
    assert w_parsed.inventories == ()
    assert len(w_parsed.outcomes) == 1
    assert w_parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED

    q_payload = _payload(
        station=station,
        product_id="abfluss",
        start=datetime(2026, 12, 10),
        end=datetime(2026, 12, 10, 23, 59, 59, 999999),
        body=[{"messstelleNr": station, "datum": "2026-12-10", "messwert": 1.2, "einheit": "m³/s", "flag": None}],
        known_series=(),
    )
    q_parsed = parse(q_payload, config())
    assert q_parsed.rows.height == 1
    assert q_parsed.outcomes[0].status is OutcomeStatus.SUCCESS


@pytest.mark.parametrize(
    "bad_body",
    [
        b"not json",
        b'{"code": "Error"}',
        ["not-an-object"],
        [{"messstelleNr": "DESM_OTHER", "datum": "2026-12-10", "messwert": 1.0, "einheit": "m³/s", "flag": None}],
        [
            {
                "messstelleNr": "DESM_DETH252401",
                "datum": "2026-12-10",
                "messwert": 1.0,
                "einheit": "m³/s",
                "flag": None,
            },
            {
                "messstelleNr": "DESM_DETH252401",
                "datum": "2026-12-10",
                "messwert": 2.0,
                "einheit": "m³/s",
                "flag": None,
            },
        ],
        [{"messstelleNr": "DESM_DETH252401", "datum": "2026-12-10", "messwert": 1.0, "einheit": "l/s", "flag": None}],
        [{"messstelleNr": "DESM_DETH252401", "datum": "2026-99-99", "messwert": 1.0, "einheit": "m³/s", "flag": None}],
        [
            {
                "messstelleNr": "DESM_DETH252401",
                "datum": "2026-12-10",
                "messwert": "bad",
                "einheit": "m³/s",
                "flag": None,
            }
        ],
        [{"messstelleNr": "DESM_DETH252401", "datum": "2026-12-10", "messwert": -777.0, "einheit": "m³/s", "flag": 42}],
    ],
)
def test_parse_structural_defects_fail_closed_with_unsupported_structure(bad_body: object) -> None:
    station = "DESM_DETH252401"
    payload = _payload(
        station=station,
        product_id="abfluss",
        start=datetime(2026, 12, 10),
        end=datetime(2026, 12, 10, 23, 59, 59, 999999),
        body=bad_body,
        known_series=(source_series(station, "abfluss"),),
    )

    parsed = parse(payload, config())
    assert parsed.rows.is_empty()
    assert parsed.series == ()
    assert parsed.inventories == ()
    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.FAILED
    assert parsed.outcomes[0].series_id is None
    assert len(parsed.issues) == 1
    assert parsed.issues[0].code == "source.unsupported_structure"
    assert parsed.issues[0].severity == "error"
    assert parsed.issues[0].provider_id == ProviderId("de_niwis")


def test_parse_truncation_guard_fails_closed_at_row_cap() -> None:
    station = "DESM_DETH252401"
    # Minimal 15,000-element JSON array triggers ROW_CAP guard before per-row parsing.
    body = ("[" + ",".join("{}" for _ in range(ROW_CAP)) + "]").encode("utf-8")
    payload = _payload(
        station=station,
        product_id="wasserstand",
        start=datetime(1980, 1, 1),
        end=datetime(2026, 12, 20, 23, 59, 59, 999999),
        body=body,
        known_series=(),
    )

    parsed = parse_records(payload, station, ProductId("wasserstand"))
    assert parsed.rows.is_empty()
    assert parsed.series == ()
    assert parsed.inventories == ()
    assert parsed.outcomes[0].status is OutcomeStatus.FAILED
    assert parsed.outcomes[0].series_id is None
    assert parsed.issues[0].code == "source.unsupported_structure"
    assert "15000" in parsed.issues[0].message


def test_parse_out_of_order_dates_normalizes_to_ascending() -> None:
    station = "DESM_DETH252401"
    known = (source_series(station, "abfluss"),)
    records = [
        {"messstelleNr": station, "datum": "2026-12-11", "messwert": -777.0, "einheit": "m³/s", "flag": "Fehlwert"},
        {"messstelleNr": station, "datum": "2026-12-12", "messwert": 3.0, "einheit": "m³/s", "flag": None},
        {"messstelleNr": station, "datum": "2026-12-10", "messwert": 1.0, "einheit": "m³/s", "flag": None},
    ]
    payload = _payload(
        station=station,
        product_id="abfluss",
        start=datetime(2026, 12, 10, 0, 0, 0),
        end=datetime(2026, 12, 12, 23, 59, 59, 999999),
        body=records,
        known_series=known,
    )

    parsed = parse(payload, config())
    assert parsed.rows["time"].to_list() == [datetime(2026, 12, 10), datetime(2026, 12, 12)]
    assert parsed.rows["value"].to_list() == [1.0, 3.0]
    ann = parsed.annotations.observation_tables[DE_NIWIS_OBSERVATION_SCHEMA.schema_id]
    assert ann.rows["time"].to_list() == [datetime(2026, 12, 10), datetime(2026, 12, 11), datetime(2026, 12, 12)]
    assert ann.measurement_indices == (0, None, 1)


def test_parse_contract_mismatch_raises_fatal_contract_error() -> None:
    station = "DESM_DETH252401"
    payload = _payload(
        station=station,
        product_id="abfluss",
        start=datetime(2026, 12, 10),
        end=datetime(2026, 12, 10, 23, 59, 59, 999999),
        body=[],
    )
    bad = Payload(
        source_coordinates=SourceCoordinates(DeNiwisRoute("wasserstand")),
        station_products=payload.station_products,
        fetch_window=payload.fetch_window,
        content=payload.content,
        origin=payload.origin,
        prerequisite_calls=(),
        acquisition_id=payload.acquisition_id,
    )
    with pytest.raises(FatalContractError):
        parse(bad, config())
