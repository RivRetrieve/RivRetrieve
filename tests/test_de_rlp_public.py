"""Public API integration tests for Germany (Rhineland-Palatinate) LfU RLP (``de_rlp``)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_rlp.declaration import declaration
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)


class _StubHttpClient:
    """In-memory ``HttpClient`` replacement serving deterministic LfU RLP REST v01 responses."""

    def __init__(self, responses: dict[str, tuple[int, bytes, datetime]]) -> None:
        self._responses = responses
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        status, body, retrieved_at = self._responses[request.url]
        if status != 200:
            raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=status)
        return TransportResponse(
            status_code=status,
            content=body,
            content_type="application/json",
            url=request.url,
            request_parameters=request.params or {},
            retrieved_at=retrieved_at,
        )

    def close(self) -> None:
        return None


def _json_bytes(records: list[dict[str, object]]) -> bytes:
    return json.dumps(records).encode("utf-8")


def _pick(selection: discovery._Selection, series_ids: list[str]) -> discovery._Selection:
    picked = rr.pick(selection, series_id=series_ids)
    assert isinstance(picked, discovery._Selection)
    return picked


def test_public_providers_and_live_declaration() -> None:
    providers = rr.providers().filter(pl.col("provider_id") == "de_rlp")
    assert providers.height == 1
    assert providers.row(0, named=True) == {
        "provider_id": "de_rlp",
        "required_credentials": [],
        "optional_credentials": [],
        "access": "open",
    }
    assert isinstance(declaration.observations, LiveStages)


def test_public_fetch_all_four_products_conversion_nulls_negatives_datums_and_cache_reuse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    retrieved_at = datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC)
    base = "https://restdienste.rlp-umwelt.de/webservices/lfu/v01"

    # Cover all three per-station stage vertical_datum states:
    # 2541057900 -> DHHN2016 (negative stage + P15 explicit null),
    # 2540080400 -> DHHN92 (actually verify a DHHN92 station; 2377050700 -> source_silent).
    # First look up one station of each datum directly from the certified catalogue.
    stage_series = rr.series(rr.find(provider="de_rlp")).filter(pl.col("product_id") == "PTM_W")
    dhhn92_station = stage_series.filter(pl.col("vertical_datum") == "DHHN92")["station_id"][0]
    silent_station = stage_series.filter(pl.col("vertical_datum_state") == "source_silent")["station_id"][0]

    transport = _StubHttpClient(
        {
            f"{base}/PTM/Q/2718040300": (
                200,
                _json_bytes(
                    [
                        {
                            "id": 1,
                            "Station": "2718040300",
                            "Timestamp": "2026-12-10 00:00:00",
                            "Parameter": "Q",
                            "Value": 4.25,
                        },
                        {
                            "id": 2,
                            "Station": "2718040300",
                            "Timestamp": "2026-12-11 00:00:00",
                            "Parameter": "Q",
                            "Value": 4.5,
                        },
                    ]
                ),
                retrieved_at,
            ),
            f"{base}/PTM/W/2541057900": (
                200,
                _json_bytes(
                    [
                        {
                            "id": 3,
                            "Station": "2541057900",
                            "Timestamp": "2026-12-10 00:00:00",
                            "Parameter": "W",
                            "Value": -189.0,
                        },
                        {
                            "id": 4,
                            "Station": "2541057900",
                            "Timestamp": "2026-12-11 00:00:00",
                            "Parameter": "W",
                            "Value": 42.0,
                        },
                    ]
                ),
                retrieved_at,
            ),
            f"{base}/PTM/W/{dhhn92_station}": (
                200,
                _json_bytes(
                    [
                        {
                            "id": 5,
                            "Station": dhhn92_station,
                            "Timestamp": "2026-12-10 00:00:00",
                            "Parameter": "W",
                            "Value": 120.0,
                        },
                    ]
                ),
                retrieved_at,
            ),
            f"{base}/PTM/W/{silent_station}": (
                200,
                _json_bytes(
                    [
                        {
                            "id": 6,
                            "Station": silent_station,
                            "Timestamp": "2026-12-10 00:00:00",
                            "Parameter": "W",
                            "Value": 85.0,
                        },
                    ]
                ),
                retrieved_at,
            ),
            f"{base}/P15/Q/2541057900": (
                200,
                _json_bytes(
                    [
                        {
                            "id": 7,
                            "Station": "2541057900",
                            "Timestamp": "2026-12-10 10:00:00",
                            "Parameter": "Q",
                            "Value": 1.25,
                        },
                        {
                            "id": 8,
                            "Station": "2541057900",
                            "Timestamp": "2026-12-10 10:15:00",
                            "Parameter": "Q",
                            "Value": None,
                        },
                        {
                            "id": 9,
                            "Station": "2541057900",
                            "Timestamp": "2026-12-10 10:30:00",
                            "Parameter": "Q",
                            "Value": 1.5,
                        },
                    ]
                ),
                retrieved_at,
            ),
            f"{base}/P15/W/2718040300": (
                200,
                _json_bytes(
                    [
                        {
                            "id": 10,
                            "Station": "2718040300",
                            "Timestamp": "2026-12-10 10:00:00",
                            "Parameter": "W",
                            "Value": 75.0,
                        },
                    ]
                ),
                retrieved_at,
            ),
        }
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    # 1. PTM_Q + P15_W on 2718040300
    sel_2718 = rr.find(provider="de_rlp", station="2718040300")
    sids_2718 = rr.series(sel_2718).filter(pl.col("product_id").is_in(["PTM_Q", "P15_W"]))["series_id"].to_list()
    res_2718 = rr.fetch(
        _pick(sel_2718, sids_2718),
        start="2026-12-10",
        end="2026-12-11",
        cache="reuse",
    )
    assert [issue.code for issue in res_2718.issues] == ["provenance.citation_not_established"]
    assert all(issue.severity == "info" for issue in res_2718.issues)
    assert len(transport.requests) == 2
    assert all(req.params is None for req in transport.requests)
    ptm_q_rows = res_2718.data.filter(pl.col("product_id") == "PTM_Q").sort("time")
    assert ptm_q_rows["value"].to_list() == pytest.approx([4.25, 4.5])
    assert ptm_q_rows["unit"].unique().to_list() == ["m3/s"]
    assert ptm_q_rows["time_zone"].unique().to_list() == ["unknown"]

    p15_w_rows = res_2718.data.filter(pl.col("product_id") == "P15_W")
    assert p15_w_rows["value"].to_list() == pytest.approx([0.75])
    assert p15_w_rows["unit"].unique().to_list() == ["m"]

    # rr.to_utc() must refuse SOURCE_SILENT / "unknown" time zone
    with pytest.raises(FatalContractError):
        rr.to_utc(res_2718)

    # Second call reuses local cache with zero outbound HTTP requests
    transport.requests.clear()
    res_2718_cached = rr.fetch(
        _pick(sel_2718, sids_2718),
        start="2026-12-10",
        end="2026-12-11",
        cache="reuse",
    )
    assert transport.requests == []
    assert res_2718_cached.data.equals(res_2718.data)

    # 2. Negative stage (cm -> m) + explicit P15 null on 2541057900 (DHHN2016)
    sel_2541 = rr.find(provider="de_rlp", station="2541057900")
    sids_2541 = rr.series(sel_2541).filter(pl.col("product_id").is_in(["PTM_W", "P15_Q"]))["series_id"].to_list()
    res_2541 = rr.fetch(
        _pick(sel_2541, sids_2541),
        start="2026-12-10",
        end="2026-12-11",
        cache="reuse",
    )
    assert [issue.code for issue in res_2541.issues] == ["provenance.citation_not_established"]
    assert all(issue.severity == "info" for issue in res_2541.issues)
    ptm_w_rows = res_2541.data.filter(pl.col("product_id") == "PTM_W").sort("time")
    assert ptm_w_rows["value"].to_list() == pytest.approx([-1.89, 0.42])
    assert ptm_w_rows["unit"].unique().to_list() == ["m"]

    p15_q_rows = res_2541.data.filter(pl.col("product_id") == "P15_Q").sort("time")
    assert p15_q_rows["value"].to_list() == [1.25, None, 1.5]
    assert p15_q_rows["unit"].unique().to_list() == ["m3/s"]

    # 3. Verify all three per-station vertical_datum values appear cleanly on rr.series(result)
    sel_all = rr.find(provider="de_rlp")
    datum_sids = (
        rr.series(sel_all)
        .filter(
            (pl.col("product_id") == "PTM_W")
            & pl.col("station_id").is_in(["2541057900", dhhn92_station, silent_station])
        )["series_id"]
        .to_list()
    )
    res_datums = rr.fetch(
        _pick(sel_all, datum_sids),
        start="2026-12-10",
        end="2026-12-10",
        cache="reuse",
    )
    series_df = rr.series(res_datums)
    datum_by_station = {
        row["station_id"]: (row["vertical_datum"], row["vertical_datum_state"])
        for row in series_df.iter_rows(named=True)
    }
    assert datum_by_station["2541057900"] == ("DHHN2016", "known")
    assert datum_by_station[dhhn92_station] == ("DHHN92", "known")
    assert datum_by_station[silent_station] == (None, "source_silent")


def test_public_fetch_rolling_pre_post_unresolved_and_404_not_cached(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    retrieved_at = datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC)
    base = "https://restdienste.rlp-umwelt.de/webservices/lfu/v01"

    transport = _StubHttpClient(
        {
            f"{base}/PTM/Q/2718040300": (
                200,
                _json_bytes(
                    [
                        {
                            "id": 1,
                            "Station": "2718040300",
                            "Timestamp": "2024-12-20 00:00:00",
                            "Parameter": "Q",
                            "Value": 5.0,
                        },
                        {
                            "id": 2,
                            "Station": "2718040300",
                            "Timestamp": "2026-12-18 00:00:00",
                            "Parameter": "Q",
                            "Value": 6.0,
                        },
                    ]
                ),
                retrieved_at,
            ),
            f"{base}/PTM/Q/2372060000": (
                404,
                b'{"error":"Keine Daten gefunden","code":-2}',
                retrieved_at,
            ),
        }
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    # 1. Rolling window extending before retention and into future -> SUCCESS + pre-gap & post-gap UNRESOLVED
    sel_2718 = rr.find(provider="de_rlp", station="2718040300")
    sids_2718 = rr.series(sel_2718).filter(pl.col("product_id") == "PTM_Q")["series_id"].to_list()
    picked_2718 = _pick(sel_2718, sids_2718)
    res_rolling = rr.fetch(
        picked_2718,
        start="2024-01-01",
        end="2026-12-25",
        cache="reuse",
        on_issue="ignore",
    )
    assert res_rolling.data.height == 2
    statuses = [outcome.status for outcome in res_rolling.outcomes]
    assert statuses.count(OutcomeStatus.SUCCESS) == 1
    assert statuses.count(OutcomeStatus.UNRESOLVED) == 2

    # Repeat query strictly inside the covered PTM span hits cache with 0 HTTP calls (full-day aligned on 2026-12-18)
    transport.requests.clear()
    res_inner = rr.fetch(
        picked_2718,
        start="2026-12-18",
        end="2026-12-18",
        cache="reuse",
    )
    assert transport.requests == []
    assert res_inner.data.height == 1
    assert res_inner.data["value"].to_list() == pytest.approx([6.0])

    # 2. HTTP 404 (NO_OBSERVATIONS) returns FAILED and is NEVER cached as EMPTY
    sel_404 = rr.find(provider="de_rlp", station="2372060000")
    sids_404 = rr.series(sel_404).filter(pl.col("product_id") == "PTM_Q")["series_id"].to_list()
    picked_404 = _pick(sel_404, sids_404)
    transport.requests.clear()
    res_404_first = rr.fetch(
        picked_404,
        start="2026-12-10",
        end="2026-12-18",
        cache="reuse",
        on_issue="ignore",
    )
    assert len(transport.requests) == 1
    assert res_404_first.data.is_empty()
    assert any(o.status is OutcomeStatus.FAILED for o in res_404_first.outcomes)

    # Second fetch must re-request the source rather than serving a cached EMPTY response
    res_404_second = rr.fetch(
        picked_404,
        start="2026-12-10",
        end="2026-12-18",
        cache="reuse",
        on_issue="ignore",
    )
    assert len(transport.requests) == 2
    assert res_404_second.data.is_empty()
