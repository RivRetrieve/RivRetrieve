"""Standalone `parse()` entry point for de_pegelonline (split from `fetch.py`, #1020).

Exercises `parse.py`'s `parse(payload, config)` directly: the shared engine's
`ProviderStages.parse` contract, used when reusing a cached/replayed payload
rather than a fresh fetch-time interpretation. `test_de_pegelonline_fetch.py`
already covers `fetch()`'s own inline interpretation (now delegating to
`parse.parse_records`); this module instead builds `Payload` values by hand
to prove the standalone entry point derives `(station, product)` from
`payload.station_products[0]` and validates it against `config`, exactly as
`ch_foen/official_parse.py`'s `_validated_route_coordinates` does.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError, IssuePolicyError
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.de_pegelonline.config import PegelOnlineTimeseries, config
from rivretrieve._internal.providers.de_pegelonline.parse import parse, parse_records
from rivretrieve._internal.providers.de_pegelonline.series import source_series
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus, stable_id
from rivretrieve._internal.transport import TransportResponse

_STATION = "station"


def _payload(
    *,
    product: str = "W",
    station_products: tuple[tuple[str, ProductId], ...] | None = None,
    coordinates: PegelOnlineTimeseries | None = None,
    content: bytes | None = None,
    known_series: tuple = (),
) -> Payload:
    window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2026, 11, 1)), WindowEndpoint.from_datetime(datetime(2026, 11, 2))
    )
    return Payload(
        SourceCoordinates(coordinates if coordinates is not None else PegelOnlineTimeseries(product)),
        station_products if station_products is not None else ((_STATION, ProductId(product)),),
        window,
        content if content is not None else json.dumps([]).encode(),
        SourceCallOrigin(
            UnknownOriginFact(),
            UnknownOriginFact(),
            UnknownOriginFact(),
            datetime(2026, 11, 2, 12, tzinfo=UTC),
            UnknownOriginFact(),
            UnknownOriginFact(),
            UnknownOriginFact(),
        ),
        (),
        None,
        known_series,
    )


def test_parse_reproduces_parse_records_for_a_single_known_pair():
    series = source_series(_STATION, "W", unit="cm", equidistance=15)
    body = [{"timestamp": "2026-11-01T01:15:00+01:00", "value": 150.0}]
    payload = _payload(product="W", content=json.dumps(body).encode(), known_series=(series,))

    expected = parse_records(payload, _STATION, ProductId("W"))
    actual = parse(payload, config())

    pl_testing.assert_frame_equal(actual.rows, expected.rows)
    assert actual.series == expected.series
    assert actual.outcomes == expected.outcomes
    assert actual.outcomes[0].status is OutcomeStatus.SUCCESS


def test_parse_rejects_payload_without_exactly_one_station_product():
    payload = _payload(station_products=())

    with pytest.raises(FatalContractError, match="exactly one station and product"):
        parse(payload, config())


def test_parse_rejects_payload_with_more_than_one_station_product():
    payload = _payload(station_products=((_STATION, ProductId("W")), (_STATION, ProductId("Q"))))

    with pytest.raises(FatalContractError, match="exactly one station and product"):
        parse(payload, config())


def test_parse_rejects_product_contradicting_configured_coordinates():
    # The payload's own source_coordinates (W) disagree with the declared
    # product (Q), which must resolve to Q's own coordinates.
    payload = _payload(product="Q", coordinates=PegelOnlineTimeseries("W"))

    with pytest.raises(FatalContractError, match="contradicts configured product coordinates"):
        parse(payload, config())


def test_parse_surfaces_malformed_json_as_a_failed_outcome_with_error_issue():
    payload = _payload(product="W", content=b"not-json")

    parsed = parse(payload, config())

    assert len(parsed.outcomes) == 1
    outcome = parsed.outcomes[0]
    assert outcome.status is OutcomeStatus.FAILED
    assert outcome.outcome_id == stable_id(payload.acquisition_id, "failed")
    assert outcome.retrieved_at == datetime(2026, 11, 2, 12, tzinfo=UTC)
    assert len(parsed.issues) == 1
    issue = parsed.issues[0]
    assert issue.severity == "error"
    assert issue.code == "source.unsupported_structure"
    assert issue.provider_id == ProviderId("de_pegelonline")
    assert issue.details == {"station_id": _STATION, "product_id": "W", "outcome_id": outcome.outcome_id}


class _StubHttpClient:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.send_count = 0

    def send(self, request):
        self.send_count += 1
        status, body, retrieved_at = self._handler(request, self.send_count)
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        return TransportResponse(
            content,
            status,
            retrieved_at,
            "application/json",
            request.url,
            dict(request.params or {}),
        )

    def can_authenticate(self, url: str) -> bool:
        return False


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_rr_fetch_malformed_json_raises_on_issue_raise_and_records_issue_on_ignore(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    client = _StubHttpClient(lambda _req, _n: (200, b"not-json", datetime(2026, 11, 30, 12, 0, tzinfo=UTC)))
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    selection = rr.find(
        provider="de_pegelonline",
        station="616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        quantity="discharge",
    )

    with pytest.raises(IssuePolicyError) as exc_info:
        rr.fetch(selection, start="2026-11-28", end="2026-11-29", cache="bypass", on_issue="raise")
    assert any(
        issue.code == "source.unsupported_structure" and "not valid JSON" in issue.message
        for issue in exc_info.value.issues
    )

    ignored = rr.fetch(selection, start="2026-11-28", end="2026-11-29", cache="bypass", on_issue="ignore")
    assert ignored.data.is_empty()
    assert ignored.outcomes[0].status is OutcomeStatus.FAILED
    assert any(issue.severity == "error" and issue.code == "source.unsupported_structure" for issue in ignored.issues)


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_rr_fetch_refresh_then_reuse_serves_from_cache_without_extra_requests(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    rows = [
        {"timestamp": "2026-11-28T00:00:00+01:00", "value": 450.0},
        {"timestamp": "2026-11-29T23:45:00+01:00", "value": 440.0},
    ]
    client = _StubHttpClient(lambda _req, _n: (200, rows, datetime(2026, 11, 30, 12, 0, tzinfo=UTC)))
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    selection = rr.find(
        provider="de_pegelonline",
        station="616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        quantity="discharge",
    )
    first = rr.fetch(selection, start="2026-11-28", end="2026-11-29", cache="refresh")
    assert client.send_count == 1
    assert first.data.height == 2
    assert first.inventories[0].completeness is InventoryCompleteness.COMPLETE

    second = rr.fetch(selection, start="2026-11-28", end="2026-11-29", cache="reuse")
    assert client.send_count == 1
    pl_testing.assert_frame_equal(second.data, first.data)


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_rr_fetch_empty_rolling_response_does_not_poison_explicit_pick_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    def handler(_req, count: int):
        if count == 1:
            return 200, [], datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
        return (
            200,
            [{"timestamp": "2026-11-28T00:00:00+01:00", "value": 455.0}],
            datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
        )

    client = _StubHttpClient(handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    selection = rr.find(
        provider="de_pegelonline",
        station="616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        quantity="discharge",
    )
    sid = selection.series[0].series_id
    picked = rr.pick(selection, series_id=sid)

    first = rr.fetch(picked, start="2026-11-28", end="2026-11-29", cache="reuse")
    assert client.send_count == 1
    assert first.data.is_empty()
    assert first.outcomes[0].status is OutcomeStatus.UNRESOLVED

    second = rr.fetch(picked, start="2026-11-28", end="2026-11-29", cache="reuse")
    assert client.send_count == 2
    assert second.data.height == 1
    assert second.data["value"].to_list() == [455.0]


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_rr_fetch_partial_future_or_expired_window_does_not_poison_uncovered_tail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    def handler(_req, count: int):
        if count == 1:
            return (
                200,
                [{"timestamp": "2026-11-28T12:00:00+01:00", "value": 450.0}],
                datetime(2026, 11, 29, 12, 0, tzinfo=UTC),
            )
        return (
            200,
            [{"timestamp": "2026-12-01T12:00:00+01:00", "value": 470.0}],
            datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
        )

    client = _StubHttpClient(handler)
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    selection = rr.find(
        provider="de_pegelonline",
        station="616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        quantity="discharge",
    )
    first = rr.fetch(selection, start="2026-11-28", end="2026-12-05", cache="reuse")
    assert client.send_count == 1
    assert first.data["value"].to_list() == [450.0]
    assert first.inventories[0].completeness is InventoryCompleteness.COMPLETE

    # Covered sub-window (2026-11-28T00:00..12:00) hits cache with zero extra requests!
    cached_hit = rr.fetch(selection, start="2026-11-28T00:00:00", end="2026-11-28T12:00:00", cache="reuse")
    assert client.send_count == 1
    assert cached_hit.data["value"].to_list() == [450.0]

    # Future tail (2026-12-01..2026-12-05) was UNRESOLVED in call 1, so call 3 refetches!
    second = rr.fetch(selection, start="2026-12-01", end="2026-12-05", cache="reuse")
    assert client.send_count == 2
    assert second.data["value"].to_list() == [470.0]


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_rr_fetch_partial_expired_window_caches_retained_portion_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    client = _StubHttpClient(
        lambda _req, _n: (
            200,
            [{"timestamp": "2026-11-15T00:00:00+01:00", "value": 410.0}],
            datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
        )
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    selection = rr.find(
        provider="de_pegelonline",
        station="616dd98e-816d-4e17-b8cd-57b163dbc8a2",
        quantity="discharge",
    )
    first = rr.fetch(selection, start="2026-01-01", end="2026-11-29", cache="reuse")
    assert client.send_count == 1
    assert first.data["value"].to_list() == [410.0]
    assert first.inventories[0].window is not None
    assert first.inventories[0].window.start == datetime(2026, 11, 15, 0, 0)
    assert first.inventories[0].window.end == datetime(2026, 11, 29, 23, 59, 59, 999999)
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in first.outcomes)

    # Retained sub-window is served from cache, whereas expired prefix refetches if queried.
    cached = rr.fetch(selection, start="2026-11-15", end="2026-11-29", cache="reuse")
    assert client.send_count == 1
    assert cached.data["value"].to_list() == [410.0]

    expired = rr.fetch(selection, start="2026-01-01", end="2026-01-05", cache="reuse")
    assert client.send_count == 2
    assert expired.data.is_empty()
    assert expired.outcomes[0].status is OutcomeStatus.UNRESOLVED


def test_outside_window_observations_with_recent_retrieved_do_not_claim_coverage():
    """Observations wholly outside `window` must stay UNRESOLVED/INCOMPLETE even if `retrieved` is recent."""
    series = source_series(_STATION, "Q", unit="m³/s", equidistance=15)
    body = [{"timestamp": "2026-10-31T23:45:00+01:00", "value": 410.0}]
    payload = _payload(product="Q", content=json.dumps(body).encode(), known_series=(series,))

    parsed = parse_records(payload, _STATION, ProductId("Q"))
    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert parsed.rows.height == 1
