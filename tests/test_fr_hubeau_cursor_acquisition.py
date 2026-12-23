"""Authored cursor chains preserve receipts without accepting failed observation scopes."""

import json
from dataclasses import replace
from datetime import UTC, datetime

import polars.testing as pt
import pytest

from rivretrieve._internal import engine
from rivretrieve._internal.driver import drive
from rivretrieve._internal.observations import ObservationProvenance, ReceiptAuthorship, ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.fr_hubeau.config import config, window_declarations
from rivretrieve._internal.providers.fr_hubeau.fetch import FrHubeauRequestPlanner
from rivretrieve._internal.providers.fr_hubeau.parse import parse
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.store import StoreReader, StoreRoot
from rivretrieve._internal.transport import TransportFailure, TransportFailureReason, TransportResponse
from tests._planner_helpers import WrappingPlanner, execute_planner_fetch

PRODUCT = ProductId("discharge_daily_mean")
STATION = "1011000101"
NEXT = "https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab?page=2"


def page(next_url=None):
    return json.dumps(
        {
            "data": [
                {
                    "code_station": STATION,
                    "grandeur_hydro_elab": "QmnJ",
                    "date_obs_elab": "2000-01-01",
                    "resultat_obs_elab": 12,
                }
            ],
            "next": next_url,
        }
    ).encode()


class Transport:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        content = next(self.responses)
        if content == "fail":
            raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=503)
        return TransportResponse(
            content, 200, datetime(2026, 9, 28, tzinfo=UTC), "application/json", request.url, request.params or {}
        )


@pytest.mark.parametrize(
    "late",
    [
        "fail",
        b"{}",
        json.dumps({"data": [], "next": NEXT}).encode(),
        json.dumps({"data": [], "next": "https://outside.example/"}).encode(),
    ],
)
def test_incomplete_cursor_refuses_rows_retains_bytes_and_retries_uncovered_window(tmp_path, late):
    class Stages:
        config = config()
        window_declarations = window_declarations()
        request_planner = FrHubeauRequestPlanner()
        parse = staticmethod(parse)

    request = engine.ObservationRequest(
        ProviderId("fr_hubeau"),
        (STATION,),
        (PRODUCT,),
        engine.RequestedWindow(
            engine.WindowEndpoint.from_datetime(datetime(2000, 1, 1)),
            engine.WindowEndpoint.from_datetime(datetime(2000, 1, 2)),
        ),
    )
    transport = Transport(page(NEXT), late, page())
    store = StoreRoot(tmp_path / "store")

    def run():
        return drive(
            request,
            Stages(),
            transport=transport,
            cache="reuse",
            receipts=ReceiptMode.INCLUDE,
            store=store,
            provenance=ObservationProvenance(source="Hub Eau", provider_id=ProviderId("fr_hubeau")),
        )

    partial = run()
    # The acquisition declares this concrete series unresolved over its full
    # window. The result cannot accept page rows that persistence must refuse.
    assert partial.canonical_rows.is_empty()
    manifest = StoreReader().status(store, ProviderId("fr_hubeau")).manifest
    assert manifest.coverage == ()
    assert not list(store.rglob("*.parquet"))
    assert [entry.content for entry in partial.receipts.entries] == (
        [page(NEXT)] if late == "fail" else [page(NEXT), late]
    )
    if late == "fail":
        assert not any(outcome.status is OutcomeStatus.UNRESOLVED for outcome in partial.outcomes)
        failed = next(outcome for outcome in partial.outcomes if outcome.status is OutcomeStatus.FAILED)
        assert failed.window.start == datetime(2000, 1, 1)
        assert failed.window.end == datetime(2000, 1, 2, 23, 59, 59, 999999)
        assert len(partial.provenance.calls_made) == 2
        assert set(failed.calls).issubset({call["call_id"] for call in partial.provenance.calls_made})
    else:
        unresolved = next(outcome for outcome in partial.outcomes if outcome.status is OutcomeStatus.UNRESOLVED)
        definition = next(item for item in partial.source_series if item.series_id == unresolved.series_id)
        assert unresolved.facts_ids == tuple(item.facts_id for item in definition.facts)
        assert unresolved.window.start == datetime(2000, 1, 1)
        assert unresolved.window.end == datetime(2000, 1, 2, 23, 59, 59, 999999)
        assert len(unresolved.calls) == 2
        assert set(unresolved.calls).issubset({call["call_id"] for call in partial.provenance.calls_made})
    assert any(issue.severity == "error" for issue in partial.issues)
    complete = run()
    assert len(transport.requests) == 3
    assert complete.canonical_rows.height == 1
    if late != "fail":
        assert [outcome.status for outcome in complete.outcomes] == [OutcomeStatus.SUCCESS]
        assert complete.issues == ()
        recovered_manifest = StoreReader().status(store, ProviderId("fr_hubeau")).manifest
        assert [outcome.status for outcome in recovered_manifest.outcomes] == [OutcomeStatus.SUCCESS]
        assert recovered_manifest.issues == ()


def test_incomplete_hubeau_cursor_links_actual_http_retry_attempts():
    from tests.test_transport_attempt_evidence import client_for

    client, _ = client_for([(page(NEXT), 200, "application/json"), *[(b"unavailable", 503, "text/plain")] * 3])
    bounds = engine._make_fetch_window(
        engine.WindowEndpoint.from_datetime(datetime(2000, 1, 1)),
        engine.WindowEndpoint.from_datetime(datetime(2000, 1, 2)),
    )
    result = execute_planner_fetch(
        FrHubeauRequestPlanner(),
        "fr_hubeau",
        (STATION,),
        (PRODUCT,),
        {PRODUCT: (engine.RenderedWindow("2000-01-01", "2000-01-02"),)},
        bounds,
        config(),
        client,
    )
    expected = tuple(item.attempt_id for item in result.value[0].attempt_traces) + tuple(
        item.attempt_id for item in result.failed_requests[0].failure.attempt_traces
    )
    assert len(result.value[0].attempt_traces) == 1
    assert len(result.failed_requests) == 1
    assert len(result.failed_requests[0].failure.attempt_traces) == 3
    assert len(expected) == 4
    assert not any(item.status is OutcomeStatus.UNRESOLVED for item in result.outcomes)


@pytest.mark.parametrize(
    ("product", "station", "expected_url", "expected_params", "next_url", "page1_row", "page2_row"),
    [
        (
            ProductId("discharge_daily_mean"),
            STATION,
            "https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab",
            {
                "code_entite": STATION,
                "date_debut_obs_elab": "2000-01-01",
                "date_fin_obs_elab": "2000-01-02",
                "grandeur_hydro_elab": "QmnJ",
                "size": 2500,
            },
            "https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab?cursor=page2&size=2500",
            {
                "code_station": STATION,
                "grandeur_hydro_elab": "QmnJ",
                "date_obs_elab": "2000-01-01",
                "resultat_obs_elab": 12,
            },
            {
                "code_station": STATION,
                "grandeur_hydro_elab": "QmnJ",
                "date_obs_elab": "2000-01-02",
                "resultat_obs_elab": 14,
            },
        ),
        (
            ProductId("water_temperature_reported"),
            "01001336",
            "https://hubeau.eaufrance.fr/api/v1/temperature/chronique",
            {
                "code_station": "01001336",
                "date_debut_mesure": "2008-07-09",
                "date_fin_mesure": "2008-07-10",
                "size": 2500,
            },
            "https://hubeau.eaufrance.fr/api/v1/temperature/chronique?page=2&size=2500",
            {
                "code_station": "01001336",
                "code_parametre": "1301",
                "code_unite": "27",
                "symbole_unite": "°C",
                "date_mesure_temp": "2008-07-09",
                "heure_mesure_temp": "11:00:00",
                "resultat": 14.2,
            },
            {
                "code_station": "01001336",
                "code_parametre": "1301",
                "code_unite": "27",
                "symbole_unite": "°C",
                "date_mesure_temp": "2008-07-09",
                "heure_mesure_temp": "12:00:00",
                "resultat": 14.5,
            },
        ),
    ],
)
def test_hubeau_fetch_requests_page_size_2500_and_follows_next_without_original_params(
    product, station, expected_url, expected_params, next_url, page1_row, page2_row
):
    first_body = json.dumps({"data": [page1_row], "next": next_url}).encode()
    second_body = json.dumps({"data": [page2_row], "next": None}).encode()
    transport = Transport(first_body, second_body)
    start = expected_params.get("date_debut_obs_elab") or expected_params["date_debut_mesure"]
    stop = expected_params.get("date_fin_obs_elab") or expected_params["date_fin_mesure"]
    bounds = engine._make_fetch_window(
        engine.WindowEndpoint.from_datetime(datetime.fromisoformat(start)),
        engine.WindowEndpoint.from_datetime(datetime.fromisoformat(stop)),
    )
    result = execute_planner_fetch(
        FrHubeauRequestPlanner(),
        "fr_hubeau",
        (station,),
        (product,),
        {product: (engine.RenderedWindow(start, stop),)},
        bounds,
        config(),
        transport,
    )
    assert not result.failed_requests
    assert not result.issues
    assert len(result.value) == 2
    assert len(transport.requests) == 2
    assert transport.requests[0].url == expected_url
    assert dict(transport.requests[0].params or {}) == expected_params
    assert transport.requests[1].url == next_url
    assert transport.requests[1].params is None


@pytest.mark.parametrize(
    ("product", "station", "rows_per_page", "next_prefix"),
    [
        (
            ProductId("discharge_daily_mean"),
            STATION,
            [
                [
                    {
                        "code_station": STATION,
                        "grandeur_hydro_elab": "QmnJ",
                        "date_obs_elab": f"2000-01-0{day}",
                        "resultat_obs_elab": 10.0 + day,
                        "code_statut": 16,
                        "libelle_statut": "Validée",
                    }
                ]
                for day in (1, 2, 3)
            ],
            "https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab?cursor=p",
        ),
        (
            ProductId("water_temperature_reported"),
            "01001336",
            [
                [
                    {
                        "code_station": "01001336",
                        "code_parametre": "1301",
                        "code_unite": "27",
                        "symbole_unite": "°C",
                        "date_mesure_temp": f"2000-01-0{day}",
                        "heure_mesure_temp": "12:00:00",
                        "resultat": 8.0 + day,
                        "code_qualification": "1",
                        "libelle_qualification": "Bonne",
                    }
                ]
                for day in (1, 2, 3)
            ],
            "https://hubeau.eaufrance.fr/api/v1/temperature/chronique?page=",
        ),
    ],
)
def test_hubeau_paginated_retrieval_decodes_each_page_once_and_skips_driver_parse(
    monkeypatch, product, station, rows_per_page, next_prefix
):
    import rivretrieve._internal.providers.fr_hubeau.parse as hubeau_parse

    pages = [
        json.dumps(
            {
                "data": rows,
                "next": f"{next_prefix}{idx + 2}" if idx < len(rows_per_page) - 1 else None,
            }
        ).encode()
        for idx, rows in enumerate(rows_per_page)
    ]

    driver_parse_calls = 0
    json_loads_calls = 0
    real_loads = hubeau_parse.json.loads

    def counted_loads(*args, **kwargs):
        nonlocal json_loads_calls
        json_loads_calls += 1
        return real_loads(*args, **kwargs)

    monkeypatch.setattr(hubeau_parse.json, "loads", counted_loads)

    class ReusedStages:
        config = config()
        window_declarations = window_declarations()
        request_planner = FrHubeauRequestPlanner()

        @staticmethod
        def parse(payload, provider_config):
            nonlocal driver_parse_calls
            driver_parse_calls += 1
            return parse(payload, provider_config)

    class BaselineStages:
        config = config()
        window_declarations = window_declarations()
        request_planner = WrappingPlanner(
            FrHubeauRequestPlanner(),
            lambda acq: replace(acq, interpretations=()),
        )
        parse = staticmethod(parse)

    request = engine.ObservationRequest(
        ProviderId("fr_hubeau"),
        (station,),
        (product,),
        engine.RequestedWindow(
            engine.WindowEndpoint.from_datetime(datetime(2000, 1, 1)),
            engine.WindowEndpoint.from_datetime(datetime(2000, 1, 3, 23, 59, 59, 999999)),
        ),
    )
    provenance = ObservationProvenance(source="Hub Eau", provider_id=ProviderId("fr_hubeau"))

    reused = drive(
        request,
        ReusedStages(),
        transport=Transport(*pages),
        receipts=ReceiptMode.INCLUDE,
        provenance=provenance,
    )
    assert driver_parse_calls == 0
    assert json_loads_calls == 3

    baseline = drive(
        request,
        BaselineStages(),
        transport=Transport(*pages),
        receipts=ReceiptMode.INCLUDE,
        provenance=provenance,
    )
    pt.assert_frame_equal(reused.canonical_rows, baseline.canonical_rows)
    assert [
        (
            o.series_id,
            o.station_id,
            o.product_id,
            o.window,
            o.status,
            o.facts_ids,
            o.reason,
            o.retrieved_at,
            len(o.calls),
        )
        for o in reused.outcomes
    ] == [
        (
            o.series_id,
            o.station_id,
            o.product_id,
            o.window,
            o.status,
            o.facts_ids,
            o.reason,
            o.retrieved_at,
            len(o.calls),
        )
        for o in baseline.outcomes
    ]
    assert [
        (i.scope, i.members, i.member_facts, i.completeness, i.access, i.origin, i.window, i.reason)
        for i in reused.inventories
    ] == [
        (i.scope, i.members, i.member_facts, i.completeness, i.access, i.origin, i.window, i.reason)
        for i in baseline.inventories
    ]
    assert reused.source_series == baseline.source_series
    assert reused.issues == baseline.issues
    assert [e.content for e in reused.receipts.entries] == [e.content for e in baseline.receipts.entries]
    assert reused.annotations.observation_tables.keys() == baseline.annotations.observation_tables.keys()
    for schema_id, table in reused.annotations.observation_tables.items():
        pt.assert_frame_equal(table.rows, baseline.annotations.observation_tables[schema_id].rows)


@pytest.mark.parametrize("late_failure", ["http_503", "cursor_cycle"])
def test_hubeau_refresh_retains_held_data_and_original_retrieved_at_on_late_failure_or_cycle(tmp_path, late_failure):
    old_time = datetime(2026, 9, 20, tzinfo=UTC)
    new_time = datetime(2026, 9, 25, tzinfo=UTC)

    class DatedTransport(Transport):
        def __init__(self, instant, *responses):
            super().__init__(*responses)
            self.instant = instant

        def send(self, request):
            self.requests.append(request)
            content = next(self.responses)
            if content == "fail":
                raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=503)
            return TransportResponse(content, 200, self.instant, "application/json", request.url, request.params or {})

    class Stages:
        config = config()
        window_declarations = window_declarations()
        request_planner = FrHubeauRequestPlanner()
        parse = staticmethod(parse)

    request = engine.ObservationRequest(
        ProviderId("fr_hubeau"),
        (STATION,),
        (PRODUCT,),
        engine.RequestedWindow(
            engine.WindowEndpoint.from_datetime(datetime(2000, 1, 1)),
            engine.WindowEndpoint.from_datetime(datetime(2000, 1, 2)),
        ),
    )
    store = StoreRoot(tmp_path / "store")
    provenance = ObservationProvenance(source="Hub Eau", provider_id=ProviderId("fr_hubeau"))

    seed = drive(
        request,
        Stages(),
        transport=DatedTransport(old_time, page()),
        cache="reuse",
        store=store,
        provenance=provenance,
    )
    assert seed.canonical_rows.height == 1

    fresh_page1 = json.dumps(
        {
            "data": [
                {
                    "code_station": STATION,
                    "grandeur_hydro_elab": "QmnJ",
                    "date_obs_elab": "2000-01-01",
                    "resultat_obs_elab": 99.0,
                }
            ],
            "next": NEXT,
        }
    ).encode()
    fresh_page2 = "fail" if late_failure == "http_503" else json.dumps({"data": [], "next": NEXT}).encode()

    refreshed = drive(
        request,
        Stages(),
        transport=DatedTransport(new_time, fresh_page1, fresh_page2),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        store=store,
        provenance=provenance,
    )

    pt.assert_frame_equal(refreshed.canonical_rows, seed.canonical_rows)
    assert refreshed.provenance.served_intervals
    assert all(interval.retrieved_at == old_time for interval in refreshed.provenance.served_intervals)
    manifest = StoreReader().status(store, ProviderId("fr_hubeau")).manifest
    assert {item.retrieved_at for item in manifest.coverage} == {old_time}
    if late_failure == "cursor_cycle":
        unresolved = next(outcome for outcome in refreshed.outcomes if outcome.status is OutcomeStatus.UNRESOLVED)
        assert len(unresolved.calls) == 2
        assert set(unresolved.calls).issubset({call["call_id"] for call in refreshed.provenance.calls_made})
        assert "cycle" in (unresolved.reason or "")
        assert any(issue.code == "source.acquisition_incomplete" for issue in refreshed.issues)
    else:
        assert not any(outcome.status is OutcomeStatus.UNRESOLVED for outcome in refreshed.outcomes)
        failed = next(outcome for outcome in refreshed.outcomes if outcome.status is OutcomeStatus.FAILED)
        assert set(failed.calls).issubset({call["call_id"] for call in refreshed.provenance.calls_made})
        assert any(issue.code == "source.request_failed" for issue in refreshed.issues)
    assert len(refreshed.receipts.entries) == (1 if late_failure == "http_503" else 2) + 1
    assert refreshed.receipts.entries[0].authorship is ReceiptAuthorship.STORE_EXCERPT
    assert all(entry.authorship is ReceiptAuthorship.PUBLISHER_PAYLOAD for entry in refreshed.receipts.entries[1:])


class StatusTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def send(self, request):
        self.requests.append(request)
        status, content = self.responses.pop(0)
        return TransportResponse(
            content,
            status,
            datetime(2026, 9, 28, tzinfo=UTC),
            "application/json",
            request.url,
            request.params or {},
        )


def _daily_row(station: str, day: str, value: object = 12.0) -> dict[str, object]:
    return {
        "code_station": station,
        "grandeur_hydro_elab": "QmnJ",
        "date_obs_elab": day,
        "resultat_obs_elab": value,
    }


def _fetch_window(start_day: tuple[int, int, int], end_day: tuple[int, int, int]) -> engine.FetchWindow:
    return engine._make_fetch_window(
        engine.WindowEndpoint.from_datetime(datetime(*start_day)),
        engine.WindowEndpoint.from_datetime(datetime(*end_day, 23, 59, 59, 999999)),
    )


def test_hubeau_attributable_bad_row_isolates_per_station_and_sanitizes_earlier_page():
    st1, st2 = "1011000101", "1011000102"
    p1 = json.dumps(
        {"data": [_daily_row(st1, "2000-01-01", 10.0), _daily_row(st2, "2000-01-01", 20.0)], "next": NEXT}
    ).encode()
    p2 = json.dumps(
        {"data": [_daily_row(st1, "2000-01-02", "bad"), _daily_row(st2, "2000-01-02", 25.0)], "next": None}
    ).encode()
    bounds = _fetch_window((2000, 1, 1), (2000, 1, 2))
    result = execute_planner_fetch(
        FrHubeauRequestPlanner(),
        "fr_hubeau",
        (st1, st2),
        (PRODUCT,),
        {PRODUCT: (engine.RenderedWindow("2000-01-01", "2000-01-02"),)},
        bounds,
        config(),
        Transport(p1, p2),
    )

    rows_by_station = {
        st: sum(
            ip.parsed.rows.height for ip in result.interpretations if ip.context.station_products == ((st, PRODUCT),)
        )
        for st in (st1, st2)
    }
    assert rows_by_station[st2] == 2
    assert rows_by_station[st1] == 0
    all_outcomes = (*result.outcomes, *(o for ip in result.interpretations for o in ip.parsed.outcomes))
    st1_outcomes = [o for o in all_outcomes if o.station_id == st1]
    st2_outcomes = [o for o in all_outcomes if o.station_id == st2]
    assert any(o.status is OutcomeStatus.FAILED for o in st1_outcomes)
    assert not any(o.status is OutcomeStatus.SUCCESS for o in st1_outcomes)
    assert any(o.status is OutcomeStatus.SUCCESS for o in st2_outcomes)


@pytest.mark.parametrize("bad_row", ["not-a-dict", _daily_row("ROGUE99999", "2000-01-02", 5.0)])
def test_hubeau_unattributable_row_fails_entire_batch(bad_row):
    st1, st2 = "1011000101", "1011000102"
    p1 = json.dumps(
        {"data": [_daily_row(st1, "2000-01-01", 10.0), _daily_row(st2, "2000-01-01", 20.0)], "next": NEXT}
    ).encode()
    p2 = json.dumps({"data": [bad_row, _daily_row(st2, "2000-01-02", 25.0)], "next": None}).encode()
    bounds = _fetch_window((2000, 1, 1), (2000, 1, 2))
    result = execute_planner_fetch(
        FrHubeauRequestPlanner(),
        "fr_hubeau",
        (st1, st2),
        (PRODUCT,),
        {PRODUCT: (engine.RenderedWindow("2000-01-01", "2000-01-02"),)},
        bounds,
        config(),
        Transport(p1, p2),
    )

    assert all(ip.parsed.rows.is_empty() for ip in result.interpretations)
    all_outcomes = (*result.outcomes, *(o for ip in result.interpretations for o in ip.parsed.outcomes))
    assert not any(o.status is OutcomeStatus.SUCCESS for o in all_outcomes)
    assert {o.station_id for o in all_outcomes if o.status is OutcomeStatus.UNRESOLVED} == {st1, st2}


def test_hubeau_single_station_empty_trailing_page_emits_success_only():
    p1 = json.dumps({"data": [_daily_row(STATION, "2000-01-01", 12.0)], "next": NEXT}).encode()
    p2 = json.dumps({"data": [], "next": None}).encode()
    bounds = _fetch_window((2000, 1, 1), (2000, 1, 2))
    result = execute_planner_fetch(
        FrHubeauRequestPlanner(),
        "fr_hubeau",
        (STATION,),
        (PRODUCT,),
        {PRODUCT: (engine.RenderedWindow("2000-01-01", "2000-01-02"),)},
        bounds,
        config(),
        Transport(p1, p2),
    )

    all_outcomes = (*result.outcomes, *(o for ip in result.interpretations for o in ip.parsed.outcomes))
    statuses = {o.status for o in all_outcomes}
    assert statuses == {OutcomeStatus.SUCCESS}
    assert sum(ip.parsed.rows.height for ip in result.interpretations) == 1


@pytest.mark.parametrize(
    ("mode", "responses", "expected_requests"),
    [
        (
            "http_206_without_next",
            [(206, json.dumps({"count": 1, "data": [_daily_row(STATION, "2000-01-01", 12.0)], "next": None}).encode())],
            1,
        ),
        (
            "count_exceeds_20000",
            [
                (
                    206,
                    json.dumps(
                        {"count": 20001, "data": [_daily_row(STATION, "2000-01-01", 12.0)], "next": NEXT}
                    ).encode(),
                )
            ],
            1,
        ),
        (
            "short_count_at_chain_end",
            [
                (
                    206,
                    json.dumps({"count": 3, "data": [_daily_row(STATION, "2000-01-01", 12.0)], "next": NEXT}).encode(),
                ),
                (
                    200,
                    json.dumps({"count": 3, "data": [_daily_row(STATION, "2000-01-02", 14.0)], "next": None}).encode(),
                ),
            ],
            2,
        ),
    ],
)
def test_hubeau_20000_row_truncation_guards(mode, responses, expected_requests):
    del mode
    transport = StatusTransport(*responses)
    bounds = _fetch_window((2000, 1, 1), (2000, 1, 2))
    result = execute_planner_fetch(
        FrHubeauRequestPlanner(),
        "fr_hubeau",
        (STATION,),
        (PRODUCT,),
        {PRODUCT: (engine.RenderedWindow("2000-01-01", "2000-01-02"),)},
        bounds,
        config(),
        transport,
    )

    assert len(transport.requests) == expected_requests
    assert all(ip.parsed.rows.is_empty() for ip in result.interpretations)
    all_outcomes = (*result.outcomes, *(o for ip in result.interpretations for o in ip.parsed.outcomes))
    assert not any(o.status is OutcomeStatus.SUCCESS for o in all_outcomes)
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in all_outcomes)


def test_hubeau_intermediate_http_206_with_matching_count_succeeds():
    transport = StatusTransport(
        (206, json.dumps({"count": 2, "data": [_daily_row(STATION, "2000-01-01", 12.0)], "next": NEXT}).encode()),
        (200, json.dumps({"count": 2, "data": [_daily_row(STATION, "2000-01-02", 14.0)], "next": None}).encode()),
    )
    bounds = _fetch_window((2000, 1, 1), (2000, 1, 2))
    result = execute_planner_fetch(
        FrHubeauRequestPlanner(),
        "fr_hubeau",
        (STATION,),
        (PRODUCT,),
        {PRODUCT: (engine.RenderedWindow("2000-01-01", "2000-01-02"),)},
        bounds,
        config(),
        transport,
    )

    assert sum(ip.parsed.rows.height for ip in result.interpretations) == 2
    all_outcomes = (*result.outcomes, *(o for ip in result.interpretations for o in ip.parsed.outcomes))
    assert {o.status for o in all_outcomes} == {OutcomeStatus.SUCCESS}


def test_hubeau_daily_batch_size_budgeted_by_window_length():
    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.request_planning import ConsumerNeed
    from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, TimeAxis

    planner = FrHubeauRequestPlanner()
    stations = tuple(f"101100{i:04d}" for i in range(50))

    def _plan_for(start_day: tuple[int, int, int], end_day: tuple[int, int, int]):
        fw = _fetch_window(start_day, end_day)
        rw = engine.RenderedWindow(
            f"{start_day[0]:04d}-{start_day[1]:02d}-{start_day[2]:02d}",
            f"{end_day[0]:04d}-{end_day[1]:02d}-{end_day[2]:02d}",
        )
        start_dt = datetime(*start_day)
        end_dt = datetime(*end_day, 23, 59, 59, 999999)
        needs = tuple(
            ConsumerNeed(
                station=st,
                product=PRODUCT,
                scope=SeriesScope(provider_ids=("fr_hubeau",), station_ids=(st,), product_ids=(str(PRODUCT),)),
                known_series=(),
                interval=RequestedInterval(start_dt, end_dt, axis=TimeAxis.NATIVE),
                window=SeriesWindow(start=start_dt, end=end_dt, axis=TimeAxis.NATIVE),
                fetch_window=fw,
                rendered=(rw,),
            )
            for st in stations
        )
        return planner.plan_observations(needs, {}, config())

    short_plan = _plan_for((2020, 1, 1), (2020, 1, 10))
    assert len(short_plan.requests) == 1
    assert len(short_plan.requests[0].consumers) == 50

    year_plan = _plan_for((2020, 1, 1), (2020, 12, 31))
    assert len(year_plan.requests) >= 2
    assert all(len(req.consumers) * 366 <= 10_000 for req in year_plan.requests)
