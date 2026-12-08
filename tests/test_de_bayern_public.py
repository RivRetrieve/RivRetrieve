"""Public API discovery, retrieval, parity, caching, and policy tests for ``de_bayern``."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.catalogues.source_series import catalogue_series
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_bayern.declaration import declaration
from rivretrieve._internal.providers.de_bayern.parse import _resolve_series
from rivretrieve._internal.providers.de_bayern.series import source_series
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from tests._catalogue import catalogue_reader

_RETRIEVED_AT = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _daily_html(theme: str, rows: list[tuple[str, str, str, str]]) -> bytes:
    if theme == "abfluss":
        headers = ("Datum", "Mittelwert [m³/s]", "Maximum [m³/s]", "Minimum [m³/s]")
    elif theme == "wasserstand":
        headers = ("Datum", "Mittelwert [cm]", "Maximum [cm]", "Minimum [cm]")
    else:
        headers = ("Datum", "Wassertemperatur [°C]", "Maximum [°C]", "Minimum [°C]")
    head = "".join(f"<th>{label}</th>" for label in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return (
        f'<html><body><table class="tblsort"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></body></html>'
    ).encode()


def _subdaily_q_html(rows: list[tuple[str, str]]) -> bytes:
    body = "".join(f"<tr><td>{ts}</td><td>{val}</td></tr>" for ts, val in rows)
    return (
        '<html><body><table class="tblsort">'
        "<thead><tr><th>Datum</th><th>Abfluss [m³/s]</th></tr></thead>"
        f"<tbody>{body}</tbody></table></body></html>"
    ).encode()


def _ok(request: TransportRequest, body: bytes) -> TransportResponse:
    return TransportResponse(
        content=body,
        status_code=200,
        retrieved_at=_RETRIEVED_AT,
        content_type="text/html; charset=UTF-8",
        url=request.url,
        request_parameters=dict(request.params or {}),
    )


def test_exhaustive_catalogue_vs_runtime_series_id_and_facts_id_parity() -> None:
    all_series_df = rr.series(rr.find(provider="de_bayern"))
    assert all_series_df.height == 4_940

    artifact = catalogue_reader("de_bayern").artifact
    materialized, _ = catalogue_series(artifact)
    assert len(materialized) == 4_940
    by_pair = {(item.station_id, item.product_id): item for item in materialized}

    for row in all_series_df.iter_rows(named=True):
        station_id = row["station_id"]
        product_id = row["product_id"]
        cat_series = by_pair[(station_id, product_id)]

        runtime = source_series(station_id, product_id, origin="response")
        assert runtime.series_id == row["series_id"]
        assert runtime.series_id == cat_series.series_id
        assert runtime.identity.published_id == row["published_id"]

        resolved = _resolve_series(station_id, ProductId(product_id), (cat_series,))
        assert resolved.series_id == row["series_id"]
        assert resolved.facts[0].facts_id == row["facts_id"]
        assert resolved.facts[0].facts_id == cat_series.facts[0].facts_id


@pytest.mark.parametrize(
    ("station_id", "quantity", "theme", "raw_cell", "expected_unit", "expected_value", "expected_datum", "datum_state"),
    [
        ("10026293", "discharge", "abfluss", "125,40", "m3/s", 125.4, None, "not_established"),
        ("10026293", "stage", "wasserstand", "245,0", "m", 2.45, "m NHN (DHHN2016)", "known"),
        ("10039802", "stage", "wasserstand", "183,5", "m", 1.835, "m NN (DHHN12)", "known"),
        ("18002001", "stage", "wasserstand", "92,0", "m", 0.92, "m NN (Alt_System)", "known"),
        ("24118355", "stage", "wasserstand", "41,0", "m", 0.41, None, "source_silent"),
        ("10026293", "temperature", "wassertemperatur", "14,2", "degC", 14.2, None, "not_established"),
    ],
)
def test_pick_by_catalogue_series_id_round_trip_and_cache_reuse(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    station_id: str,
    quantity: str,
    theme: str,
    raw_cell: str,
    expected_unit: str,
    expected_value: float,
    expected_datum: str | None,
    datum_state: str,
) -> None:
    body = _daily_html(theme, [("01.06.2024", raw_cell, raw_cell, raw_cell)])
    calls = 0

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            nonlocal calls
            calls += 1
            return _ok(request, body)

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", _Transport)

    selection = rr.find(provider="de_bayern", station=station_id, quantity=quantity, frequency="P1D", statistic="mean")
    sel_series = rr.series(selection)
    assert sel_series.height == 1
    cat_series_id = sel_series["series_id"][0]
    cat_facts_id = sel_series["facts_id"][0]

    picked = rr.pick(selection, series_id=[cat_series_id])
    bypassed = rr.fetch(picked, start="2024-06-01", end="2024-06-01", cache="bypass")
    assert calls == 1
    assert bypassed.issues == ()
    assert bypassed.data.height == 1
    assert bypassed.data["series_id"].to_list() == [cat_series_id]
    assert bypassed.data["facts_id"].to_list() == [cat_facts_id]
    assert bypassed.data["unit"].to_list() == [expected_unit]
    assert bypassed.data["value"].to_list() == [pytest.approx(expected_value)]
    assert [out.status for out in bypassed.outcomes] == [OutcomeStatus.SUCCESS]

    res_series = rr.series(bypassed)
    assert res_series["series_id"].to_list() == [cat_series_id]
    assert res_series["facts_id"].to_list() == [cat_facts_id]
    assert res_series["vertical_datum"].to_list() == [expected_datum]
    assert res_series["vertical_datum_state"].to_list() == [datum_state]

    # Populate persistent cache, then verify reuse issues 0 extra HTTP requests with exact parity
    cached = rr.fetch(picked, start="2024-06-01", end="2024-06-01", cache="reuse")
    assert calls == 2
    reused = rr.fetch(picked, start="2024-06-01", end="2024-06-01", cache="reuse")
    assert calls == 2
    assert cached.issues == ()
    assert reused.issues == ()
    assert reused.data["series_id"].to_list() == [cat_series_id]
    assert reused.data["facts_id"].to_list() == [cat_facts_id]
    assert reused.data["value"].to_list() == [pytest.approx(expected_value)]


def test_grouped_daily_cofetch_shares_one_request_and_annotations_work_for_single_and_grouped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    q_body = _daily_html(
        "abfluss",
        [
            ("02.01.2024", "12,50", "15,00", "--"),
            ("01.01.2024", "10,25", "11,50", "9,75"),
        ],
    )
    requests_seen: list[TransportRequest] = []

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            requests_seen.append(request)
            return _ok(request, q_body)

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", _Transport)

    # 1. Grouped daily mean/max/min for physical gauge 10026293 -> 1 HTTP call serving all 3 products
    sel_grouped = rr.find(provider="de_bayern", station="10026293", quantity="discharge", frequency="P1D")
    sel_df = rr.series(sel_grouped).sort("product_id")
    assert sel_df["product_id"].to_list() == [
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
    ]
    picked_grouped = rr.pick(sel_grouped, series_id=sel_df["series_id"].to_list())
    res_grouped = rr.fetch(picked_grouped, start="2024-01-01", end="2024-01-02", cache="reuse")

    assert len(requests_seen) == 1
    assert res_grouped.issues == ()
    assert res_grouped.data.height == 6
    assert set(res_grouped.data["series_id"].unique().to_list()) == set(sel_df["series_id"].to_list())
    assert set(res_grouped.data["facts_id"].unique().to_list()) == set(sel_df["facts_id"].to_list())
    min_vals = (
        res_grouped.data.filter(pl.col("product_id") == "discharge_daily_min").sort("time")["value"].to_list()
    )
    assert min_vals == [pytest.approx(9.75), None]

    # Grouped annotations carry de_bayern.series for all 3 series
    grouped_ann = rr.annotations(res_grouped, schema="de_bayern.series").sort("series_id")
    assert grouped_ann.height == 3
    assert grouped_ann["is_virtual_gauge"].to_list() == [False, False, False]
    assert grouped_ann["operator"].unique().to_list() == ["Wasserwirtschaftsamt Donauwörth"]

    # Reuse serves all 3 products with 0 additional HTTP calls
    res_grouped_cached = rr.fetch(picked_grouped, start="2024-01-01", end="2024-01-02", cache="reuse")
    assert len(requests_seen) == 1
    assert res_grouped_cached.data.height == 6

    # 2. Single-product fetch on virtual gauge 11405001 (interpret_group=None -> _Stages.parse path)
    sel_virtual = rr.find(
        provider="de_bayern", station="11405001", quantity="discharge", frequency="P1D", statistic="mean"
    )
    res_virtual = rr.fetch(sel_virtual, start="2024-01-01", end="2024-01-02", cache="bypass")
    assert len(requests_seen) == 2
    assert res_virtual.issues == ()
    virtual_ann = rr.annotations(res_virtual, schema="de_bayern.series")
    assert virtual_ann.to_dicts() == [
        {
            "series_id": rr.series(sel_virtual)["series_id"][0],
            "is_virtual_gauge": True,
            "operator": "Wasserwirtschaftsamt Donauwörth",
        }
    ]


def test_subdaily_summer_start_extension_preserves_chunk_seam_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chunk1 = _subdaily_q_html(
        [
            ("31.05.2024 23:45", "18,0"),
            ("01.05.2024 00:45", "15,5"),
            ("01.05.2024 00:00", "15,0"),
            ("30.04.2024 23:45", "14,0"),
        ]
    )
    chunk2 = _subdaily_q_html(
        [
            ("01.07.2024 23:45", "22,0"),
            ("01.06.2024 01:00", "20,0"),
            ("01.06.2024 00:45", "19,5"),
            ("01.06.2024 00:00", "19,0"),
            ("31.05.2024 23:45", "18,0"),
        ]
    )
    params_seen: list[dict[str, str]] = []

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            params = dict(request.params or {})
            params_seen.append(params)
            if params == {"beginn": "30.04.2024", "ende": "31.05.2024"}:
                return _ok(request, chunk1)
            if params == {"beginn": "31.05.2024", "ende": "01.07.2024"}:
                return _ok(request, chunk2)
            raise AssertionError(f"Unexpected request params: {params!r}")

    monkeypatch.setattr(discovery, "HttpClient", _Transport)

    sel = rr.find(provider="de_bayern", station="10026293", quantity="discharge")
    subdaily_id = rr.series(sel).filter(pl.col("product_id") == "discharge_subdaily")["series_id"][0]
    result = rr.fetch(rr.pick(sel, series_id=[subdaily_id]), start="2024-05-01", end="2024-07-01", cache="bypass")

    assert params_seen == [
        {"beginn": "30.04.2024", "ende": "31.05.2024"},
        {"beginn": "31.05.2024", "ende": "01.07.2024"},
    ]
    assert result.issues == ()
    assert result.data.sort("time")["time"].to_list() == [
        datetime(2024, 5, 1, 0, 0),
        datetime(2024, 5, 1, 0, 45),
        datetime(2024, 5, 31, 23, 45),
        datetime(2024, 6, 1, 0, 0),
        datetime(2024, 6, 1, 0, 45),
        datetime(2024, 6, 1, 1, 0),
        datetime(2024, 7, 1, 23, 45),
    ]


def test_persistent_cache_reuses_subwindow_and_accumulates_multi_chunk_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    params_seen: list[dict[str, str]] = []

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            params = dict(request.params or {})
            params_seen.append(params)
            if params == {"beginn": "01.01.2020", "ende": "31.12.2024"}:
                return _ok(
                    request,
                    _daily_html(
                        "abfluss",
                        [
                            ("01.01.2024", "20,0", "21,0", "19,0"),
                            ("01.06.2022", "15,0", "16,0", "14,0"),
                        ],
                    ),
                )
            if params == {"beginn": "01.01.2019", "ende": "31.12.2023"}:
                return _ok(
                    request,
                    _daily_html(
                        "abfluss",
                        [
                            ("01.06.2022", "15,0", "16,0", "14,0"),
                            ("31.12.2019", "18,0", "19,0", "17,0"),
                        ],
                    ),
                )
            if params == {"beginn": "01.01.2024", "ende": "31.12.2024"}:
                return _ok(request, _daily_html("abfluss", [("01.01.2024", "20,0", "21,0", "19,0")]))
            raise AssertionError(f"Unexpected params: {params!r}")

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", _Transport)

    sel = rr.find(provider="de_bayern", station="10026293", quantity="discharge", frequency="P1D", statistic="mean")
    first = rr.fetch(sel, start="2020-01-01", end="2024-12-31", cache="reuse")
    assert first.issues == ()
    assert first.data.height == 2
    assert len(params_seen) == 1

    # Narrower sub-window inside cached 5-year chunk hits persistent cache with 0 extra HTTP requests
    subwindow = rr.fetch(sel, start="2024-01-01", end="2024-01-01", cache="reuse")
    assert subwindow.issues == ()
    assert len(params_seen) == 1
    assert subwindow.data["time"].to_list() == [datetime(2024, 1, 1)]
    assert subwindow.data["value"].to_list() == [pytest.approx(20.0)]

    # Multi-chunk 6-year window (2019-2023 + 2024) accumulates cleanly with no duplicate rows
    extended = rr.fetch(sel, start="2019-01-01", end="2024-12-31", cache="reuse")
    assert extended.issues == ()
    assert extended.data.sort("time")["time"].to_list() == [
        datetime(2019, 12, 31),
        datetime(2022, 6, 1),
        datetime(2024, 1, 1),
    ]
    assert extended.data.sort("time")["value"].to_list() == [
        pytest.approx(18.0),
        pytest.approx(15.0),
        pytest.approx(20.0),
    ]

    # Sub-window inside the newly cached 2019-2023 chunk is served from cache with 0 extra HTTP calls
    calls_before = len(params_seen)
    cached_2019 = rr.fetch(sel, start="2019-12-31", end="2022-06-01", cache="reuse")
    assert cached_2019.issues == ()
    assert len(params_seen) == calls_before
    assert cached_2019.data.sort("time")["value"].to_list() == [pytest.approx(18.0), pytest.approx(15.0)]


def test_partial_failures_waf_empty_and_nulls_isolate_cleanly_in_multi_station_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waf_body = b"<html><head><title>Request Rejected</title></head><body>Request Rejected</body></html>"
    empty_body = _daily_html("abfluss", [])
    ok_body = _daily_html("abfluss", [("02.01.2024", "--", "--", "--"), ("01.01.2024", "11,5", "12,0", "11,0")])

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            if "10026293" in request.url:
                return _ok(request, ok_body)
            if "10039802" in request.url:
                return _ok(request, empty_body)
            if "11405001" in request.url:
                return _ok(request, waf_body)
            raise TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                1,
                status_code=503,
                category=TransportFailureCategory.HTTP_STATUS,
            )

    monkeypatch.setattr(discovery, "HttpClient", _Transport)

    sel = rr.find(
        provider="de_bayern",
        station=["10026293", "10039802", "11405001", "11944004"],
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    result = rr.fetch(sel, start="2024-01-01", end="2024-01-02", cache="bypass", on_issue="ignore")

    # Healthy station 10026293 succeeds and retains '--' published null
    assert result.data.sort("time")["station_id"].to_list() == ["10026293", "10026293"]
    assert result.data.sort("time")["value"].to_list() == [pytest.approx(11.5), None]

    status_by_station = {out.station_id: out.status for out in result.outcomes}
    assert status_by_station["10026293"] is OutcomeStatus.SUCCESS
    assert status_by_station["10039802"] is OutcomeStatus.EMPTY
    assert status_by_station["11405001"] is OutcomeStatus.FAILED
    assert status_by_station["11944004"] is OutcomeStatus.FAILED

    issue_codes = {issue.code for issue in result.issues}
    assert "source.unsupported_structure" in issue_codes
    assert any(issue.severity == "error" for issue in result.issues)


def test_unified_service_policy_resolved_by_public_policy_api() -> None:
    effective = rr.policy(provider="de_bayern")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "de_bayern.gkd"
    assert svc.host_origins == ("https://www.gkd.bayern.de",)
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1
    assert svc.timeout_seconds == 120.0
    assert svc.quotas == ()
    assert len(declaration.service_policies) == 1
    assert declaration.service_policies[0].service_id == "de_bayern.gkd"
