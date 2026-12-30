"""Public replay of retained Belgium (Flanders) Waterinfo HIC (``be_hic``) captures via find/pick/fetch."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.be_hic.annotations import (
    BE_HIC_QUALITY_SCHEMA,
    BE_HIC_TIDE_SCHEMA,
)
from rivretrieve._internal.providers.be_hic.series import PRODUCT_SPECS
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.recordings import ReplayTransport
from rivretrieve._internal.selection import _Selection
from rivretrieve._internal.source_series import OutcomeStatus
from tests._boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    LiveBoundaryProbe,
    WallClockExpectation,
    run_manifest_boundary_probes,
)
from tests.test_be_hic_retrieval_recorded import _RECORDING_SLUGS, _envelope_from_capture

_SCOPE = "maintenance/observations/be_hic/retrieval"
_PROVIDER = ProviderId("be_hic")
_DECLARED = load_all_provider_plugins((_PROVIDER,))

_PROBE_EXPECTATIONS: tuple[tuple[str, str, str, str, str, int, str, str], ...] = (
    (
        "discharge_daily_mean",
        "dem02a-1066",
        "prod-dem02a-discharge-daily-mean",
        "2024-07-01T00:00:00",
        "2024-07-03T23:59:59",
        3,
        "2024-07-01T00:00:00",
        "2024-07-03T00:00:00",
    ),
    (
        "discharge_hourly_mean",
        "dem02a-1066",
        "prod-dem02a-discharge-hourly-mean",
        "2024-07-01T00:00:00",
        "2024-07-01T23:59:59",
        24,
        "2024-07-01T00:00:00",
        "2024-07-01T23:00:00",
    ),
    (
        "discharge_high_resolution",
        "dem02a-1066",
        "prod-dem02a-discharge-high-resolution",
        "2024-07-01T00:00:00",
        "2024-07-01T05:59:59",
        72,
        "2024-07-01T00:00:00",
        "2024-07-01T05:55:00",
    ),
    (
        "stage_daily_mean",
        "dem02a-1066",
        "prod-dem02a-stage-daily-mean",
        "2024-07-01T00:00:00",
        "2024-07-03T23:59:59",
        3,
        "2024-07-01T00:00:00",
        "2024-07-03T00:00:00",
    ),
    (
        "stage_hourly_mean",
        "dem02a-1066",
        "prod-dem02a-stage-hourly-mean",
        "2024-07-01T00:00:00",
        "2024-07-01T23:59:59",
        24,
        "2024-07-01T00:00:00",
        "2024-07-01T23:00:00",
    ),
    (
        "stage_high_resolution",
        "dem02a-1066",
        "prod-dem02a-stage-high-resolution",
        "2024-07-01T00:00:00",
        "2024-07-01T05:59:59",
        72,
        "2024-07-01T00:00:00",
        "2024-07-01T05:55:00",
    ),
    (
        "stage_tidal_10min",
        "zes21a-1066",
        "prod-zes21a-stage-tidal-10min",
        "2024-07-01T00:00:00",
        "2024-07-01T23:59:59",
        144,
        "2024-07-01T00:00:00",
        "2024-07-01T23:50:00",
    ),
    (
        "stage_tidal_high_low",
        "zes21a-1066",
        "prod-zes21a-stage-tidal-high-low",
        "2024-07-01T00:00:00",
        "2024-07-03T23:59:59",
        11,
        "2024-07-01T05:39:00",
        "2024-07-03T20:09:00",
    ),
    (
        "stage_tidal_high",
        "zes21a-1066",
        "prod-zes21a-stage-tidal-high",
        "2024-07-01T00:00:00",
        "2024-07-03T23:59:59",
        5,
        "2024-07-01T11:33:00",
        "2024-07-03T13:45:00",
    ),
    (
        "stage_tidal_low",
        "zes21a-1066",
        "prod-zes21a-stage-tidal-low",
        "2024-07-01T00:00:00",
        "2024-07-03T23:59:59",
        6,
        "2024-07-01T05:39:00",
        "2024-07-03T20:09:00",
    ),
    (
        "water_temperature_high_resolution",
        "den02a-SF-1066",
        "prod-den02a-water-temperature-high-resolution",
        "2024-07-01T00:00:00",
        "2024-07-01T05:59:59",
        72,
        "2024-07-01T00:00:00",
        "2024-07-01T05:55:00",
    ),
)

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def _select_products(station: str, *products: str) -> _Selection:
    selected = rr.find(provider="be_hic", station=station)
    series_ids = rr.as_frame(selected).filter(pl.col("product_id").is_in(products))["series_id"].to_list()
    assert len(series_ids) == len(products)
    picked = rr.pick(selected, series_id=series_ids)
    assert isinstance(picked, _Selection)
    return picked


@pytest.mark.recorded(_SCOPE)
def test_each_be_hic_product_has_an_exact_live_replay_boundary_probe(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    def _make_probe(
        product_id: str,
        station: str,
        slug: str,
        start: str,
        end: str,
        count: int,
        first_ts: str,
        last_ts: str,
    ) -> LiveBoundaryProbe:
        def _run(replay: ReplayTransport) -> pl.DataFrame:
            monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
            return rr.fetch(_select_products(station, product_id), start=start, end=end, cache="bypass").data

        return LiveBoundaryProbe(
            provider_id=_PROVIDER,
            product_id=ProductId(product_id),
            recordings=(_envelope_from_capture(retained_evidence_root, slug),),
            assertions={
                READING_COUNT: count,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation(first_ts, "+01:00"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation(last_ts, "+01:00"),
            },
            run=_run,
        )

    probes = tuple(_make_probe(*row) for row in _PROBE_EXPECTATIONS)
    results = run_manifest_boundary_probes(_DECLARED, probes)
    assert len(results) == len(PRODUCT_SPECS) == 11


@pytest.mark.recorded(_SCOPE)
def test_recorded_public_all_11_products_and_edge_cases_replay_via_find_pick_fetch(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    replay = ReplayTransport(tuple(_envelope_from_capture(retained_evidence_root, slug) for slug in _RECORDING_SLUGS))
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    for product_id, station, _, start, end, expected_rows, _, _ in _PROBE_EXPECTATIONS:
        sel = _select_products(station, product_id)
        cat_df = rr.series(sel)
        res = rr.fetch(sel, start=start, end=end, cache="bypass", receipts=True)
        assert [issue.code for issue in res.issues] == ["provenance.license_not_established"]
        assert res.data.height == expected_rows
        assert res.data["series_id"].unique().to_list() == cat_df["series_id"].to_list()
        assert res.data["facts_id"].unique().to_list() == cat_df["facts_id"].to_list()
        assert res.data["time_zone"].unique().to_list() == ["+01:00"]
        assert res.data["unit"].unique().to_list() == cat_df["unit"].to_list()
        assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]

    # DST Spring & Autumn continuity, 1888 null/-1 + tide_number, 1911/1968 reach, NLD cross-border, 90d/1825d chunks.
    dst_s = rr.fetch(
        _select_products("dem02a-1066", "discharge_hourly_mean"),
        start="2024-03-30",
        end="2024-04-01T23:00:00",
        cache="bypass",
    )
    assert dst_s.data.height == 72 and rr.to_utc(dst_s).data["time"].n_unique() == 72

    dst_a = rr.fetch(
        _select_products("dem02a-1066", "stage_hourly_mean"),
        start="2024-10-26",
        end="2024-10-28T23:00:00",
        cache="bypass",
    )
    assert dst_a.data.height == 72 and rr.to_utc(dst_a).data["time"].n_unique() == 72

    null_1888 = rr.fetch(
        _select_products("zes21a-1066", "stage_tidal_high_low"),
        start="1888-01-01",
        end="1888-01-05T23:59:59",
        cache="bypass",
    )
    assert null_1888.data.height == 19 and null_1888.data["value"].null_count() == 9
    q_ann = rr.annotations(null_1888, schema=BE_HIC_QUALITY_SCHEMA.schema_id)
    assert q_ann.filter(pl.col("quality_code") == -1).height == 9
    t_ann = rr.annotations(null_1888, schema=BE_HIC_TIDE_SCHEMA.schema_id)
    assert t_ann.height == 19

    hist_1911 = rr.fetch(
        _select_products("maa-9999", "discharge_daily_mean"),
        start="1911-10-01",
        end="1911-10-10T23:59:59",
        cache="bypass",
    )
    assert hist_1911.data.height == 10 and hist_1911.data["time"][0] == datetime(1911, 10, 1)

    nld = rr.fetch(
        _select_products("SINT-WL1-1060", "stage_daily_mean"),
        start="2024-07-01",
        end="2024-07-03T23:59:59",
        cache="bypass",
    )
    assert nld.data.height == 3 and nld.data["value"].min() > 40.0

    c90 = rr.fetch(
        _select_products("zes21a-1066", "stage_tidal_10min"),
        start="2024-01-01",
        end="2024-04-02T23:59:59",
        cache="bypass",
    )
    assert c90.data.height == 13392

    c1825 = rr.fetch(
        _select_products("dem02a-1066", "discharge_hourly_mean"),
        start="2020-01-01",
        end="2025-01-02T23:00:00",
        cache="bypass",
    )
    assert c1825.data.height == 43896
