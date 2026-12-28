"""End-to-end public API integration tests for Iceland IMO (``is_imo``) via ``rr.fetch``."""

from __future__ import annotations

import io
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.is_imo.config import (
    IMO_FILTERS_BASE_URL,
    IsImoZarrCoordinates,
    config,
    zarr_store_url,
)
from rivretrieve._internal.providers.is_imo.series import source_series, spec_for_product
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.selection import _Selection
from rivretrieve._internal.source_series import OutcomeStatus, RestrictionKind, SeriesScope
from rivretrieve._internal.transport import TransportRequest, TransportResponse
from tests.test_is_imo_retrieval import _make_zarr_routes


class _StubHttpClient:
    """In-memory Transport stub injected via ``discovery.HttpClient`` for offline ``rr.fetch`` tests."""

    def __init__(self, routes: dict[str, tuple[bytes, str]]) -> None:
        self._routes = routes
        self.requested_urls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requested_urls.append(request.url)
        entry = self._routes.get(request.url)
        if entry is None:
            return TransportResponse(
                content=b"<!doctype html><html><body>WISKI Web SPA</body></html>",
                status_code=200,
                retrieved_at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
                content_type="text/html",
                url=request.url,
                request_parameters={},
            )
        body, ctype = entry
        return TransportResponse(
            content=body,
            status_code=200,
            retrieved_at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
            content_type=ctype,
            url=request.url,
            request_parameters={},
        )

    def close(self) -> None:
        return None


def test_is_imo_discovery_providers_products_lazy_import_and_parse_contract() -> None:
    from rivretrieve._internal.providers.is_imo.declaration import declaration
    from rivretrieve._internal.providers.is_imo.parse import parse

    assert isinstance(declaration.observations, LiveStages)

    providers = rr.providers()
    row = providers.filter(pl.col("provider_id") == "is_imo").row(0, named=True)
    assert row["required_credentials"] == []
    assert row["optional_credentials"] == []
    assert row["access"] == "open"

    products = rr.products("is_imo")
    assert len(products) == 11
    assert set(products) == {
        "Q_U_FULL_SITE",
        "Q_U_FULL_STATION",
        "TWATER_L",
        "W_L_BR_S",
        "W_L_LB_S",
        "W_L_LB_S1",
        "W_L_LB_S2",
        "W_L_RD",
        "W_L_SK",
        "W_L_SK2",
        "W_U_FULL_STATION",
    }

    # Fresh subprocess confirms declaration import stays lazy (no eager config/fetch/parse imports).
    src_dir = str(Path(__file__).parents[1] / "src")
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            (
                "import sys, rivretrieve._internal.providers.is_imo.declaration; "
                "eager = [m for m in ('config', 'fetch', 'parse') "
                "if f'rivretrieve._internal.providers.is_imo.{m}' in sys.modules]; "
                "assert not eager, eager"
            ),
        ],
        env={**os.environ, "PYTHONPATH": src_dir, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    # Single-payload parse() raises FatalContractError because Zarr chunks require paired time/data.
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2026, 1, 1, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2026, 1, 2, 0, 0)),
    )
    dummy = Payload(
        source_coordinates=SourceCoordinates(IsImoZarrCoordinates("Q_U_FULL_STATION", "vhm198")),
        station_products=(("V198", ProductId("Q_U_FULL_STATION")),),
        fetch_window=fw,
        content=b"",
        origin=SourceCallOrigin.from_response(
            TransportResponse(
                content=b"",
                status_code=200,
                retrieved_at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC),
                content_type="binary/octet-stream",
                url="https://vedurstofa.wiskiweb.kisters.cloud/internet/timeseries/vhm198/V198/Q_U/Cmd_U_FULL_STATION/data/0.0",
                request_parameters={},
            )
        ),
        prerequisite_calls=(),
    )
    with pytest.raises(FatalContractError, match="paired"):
        parse(dummy, config())


def test_rr_fetch_all_families_cm_conversion_multi_chunk_nan_and_cache_reuse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    t0 = int(datetime(2026, 12, 1, 8, 0, tzinfo=UTC).timestamp())

    # 1. Multi-chunk V414 W_L_LB_S1 (cm -> m x0.01): chunk 0 all finite, chunk 1 has IEEE NaN + quality=255
    v414_url = zarr_store_url("vhm414", "V414", spec_for_product("W_L_LB_S1"))
    v198_url = zarr_store_url("vhm198", "V198", spec_for_product("Q_U_FULL_STATION"))
    vhm60_url = zarr_store_url("vhm60", "vhm60", spec_for_product("Q_U_FULL_SITE"))
    v543_url = zarr_store_url("vhm107", "V543", spec_for_product("W_U_FULL_STATION"))
    v665_url = zarr_store_url("vhm665", "V665", spec_for_product("TWATER_L"))

    routes: dict[str, tuple[bytes, str]] = {
        **_make_zarr_routes(
            v414_url,
            chunk_rows=4,
            chunks_data=[
                ([t0, t0 + 600, t0 + 1200, t0 + 1800], [(120.0, 200.0), (130.0, 200.0), (140.0, 40.0), (150.0, 40.0)]),
                ([t0 + 2400, t0 + 3000, t0 + 3600], [(160.0, 200.0), (float("nan"), 255.0), (170.0, 254.0)]),
            ],
        ),
        **_make_zarr_routes(
            v198_url,
            chunk_rows=4,
            chunks_data=[([t0, t0 + 3600], [(12.5, 40.0), (13.0, 100.0)])],
        ),
        **_make_zarr_routes(
            vhm60_url,
            chunk_rows=4,
            chunks_data=[([t0, t0 + 3600], [(44.0, 40.0), (45.5, 41.0)])],
        ),
        **_make_zarr_routes(
            v543_url,
            chunk_rows=4,
            chunks_data=[([t0, t0 + 3600], [(48.5, 40.0), (48.6, 200.0)])],
        ),
        **_make_zarr_routes(
            v665_url,
            chunk_rows=4,
            chunks_data=[([t0, t0 + 3600], [(1.5, 200.0), (1.75, 200.0)])],
        ),
    }

    stub = _StubHttpClient(routes)
    monkeypatch.setattr(discovery, "HttpClient", lambda: stub)

    # Raw cm sensor stage V414 W_L_LB_S1: verify x0.01 conversion, annotations, COMPLETE inventory, and cache reuse
    sel_wl = rr.find(provider="is_imo", station="V414", quantity="stage", variant="sensor_lb_s1")
    res_wl = rr.fetch(
        sel_wl,
        start=datetime(2026, 12, 1, 8, 20),
        end=datetime(2026, 12, 1, 9, 0),
        cache="reuse",
        on_issue="ignore",
    )
    df_wl = res_wl.to_polars()
    assert df_wl["unit"].unique().to_list() == ["m"]
    assert df_wl["source_unit"].unique().to_list() == ["cm"]
    assert df_wl["value"].to_list() == pytest.approx([1.4, 1.5, 1.6, 1.7])
    assert df_wl["value"].is_nan().sum() == 0

    df_wl_ann = res_wl.to_polars(annotations=True)
    assert df_wl_ann["quality_key"].to_list() == [40, 40, 200, 254]
    assert df_wl_ann["quality_code"].to_list() == ["Good", "Good", "Unchecked", "errorValue"]

    ann_catalog = rr.annotations(res_wl)
    assert ann_catalog.filter(pl.col("schema") == "is_imo.quality")["unmeasured_count"].unique().to_list() == [1]
    ann_table = rr.annotations(res_wl, schema="is_imo.quality")
    unmeasured = ann_table.filter(~pl.col("measured"))
    assert unmeasured.height == 1
    assert unmeasured["quality_key"].to_list() == [255]
    assert unmeasured["quality_code"].to_list() == [None]

    series_df = rr.series(res_wl)
    assert series_df["variant"].to_list() == ["sensor_lb_s1"]
    assert series_df["inventory_status"].to_list() == [["complete"]]

    # Second fetch with cache="reuse" executes ZERO HTTP calls and returns identical rows + unmeasured slot!
    calls_before = len(stub.requested_urls)
    res_wl_cached = rr.fetch(
        sel_wl,
        start=datetime(2026, 12, 1, 8, 20),
        end=datetime(2026, 12, 1, 9, 0),
        cache="reuse",
        on_issue="ignore",
    )
    assert len(stub.requested_urls) == calls_before
    assert res_wl_cached.to_polars()["value"].to_list() == pytest.approx([1.4, 1.5, 1.6, 1.7])
    assert rr.annotations(res_wl_cached).filter(pl.col("schema") == "is_imo.quality")[
        "unmeasured_count"
    ].unique().to_list() == [1]

    # Discharge station & site, compiled stage, and water temperature
    res_q_st = rr.fetch(
        rr.find(provider="is_imo", station="V198", quantity="discharge", variant="station"),
        start="2026-12-01",
        end="2026-12-01",
        cache="bypass",
        on_issue="ignore",
    )
    assert res_q_st.to_polars()["value"].to_list() == pytest.approx([12.5, 13.0])
    assert res_q_st.to_polars()["unit"].unique().to_list() == ["m3/s"]

    res_q_site = rr.fetch(
        rr.find(provider="is_imo", station="vhm60", quantity="discharge", variant="site"),
        start="2026-12-01",
        end="2026-12-01",
        cache="bypass",
        on_issue="ignore",
    )
    assert res_q_site.to_polars()["value"].to_list() == pytest.approx([44.0, 45.5])

    res_wu = rr.fetch(
        rr.find(provider="is_imo", station="V543", quantity="stage", variant="compiled"),
        start="2026-12-01",
        end="2026-12-01",
        cache="bypass",
        on_issue="ignore",
    )
    assert res_wu.to_polars()["value"].to_list() == pytest.approx([48.5, 48.6])
    assert res_wu.to_polars()["unit"].unique().to_list() == ["m"]

    res_tw = rr.fetch(
        rr.find(provider="is_imo", station="V665", quantity="temperature"),
        start="2026-12-01",
        end="2026-12-01",
        cache="bypass",
        on_issue="ignore",
    )
    assert res_tw.to_polars()["value"].to_list() == pytest.approx([1.5, 1.75])
    assert res_tw.to_polars()["unit"].unique().to_list() == ["degC"]


def test_rr_fetch_empty_all_nan_cache_spa_html_uncatalogued_and_excluded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    t0 = int(datetime(2026, 12, 1, 8, 0, tzinfo=UTC).timestamp())

    v543_url = zarr_store_url("vhm107", "V543", spec_for_product("W_U_FULL_STATION"))
    v669_empty_url = zarr_store_url("VHM669", "V669", spec_for_product("Q_U_FULL_STATION"))
    v901_url = zarr_store_url("vhm901", "V901", spec_for_product("W_L_SK"))

    filter_df = pl.DataFrame(
        [
            {
                "station_no": "V901",
                "site_no": "vhm901",
                "external_web_visible": True,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "cm",
            }
        ]
    )
    fbuf = io.BytesIO()
    filter_df.write_parquet(fbuf)
    filter_url = f"{IMO_FILTERS_BASE_URL}/surface_water_level.parquet"

    routes: dict[str, tuple[bytes, str]] = {
        **_make_zarr_routes(
            v543_url,
            chunk_rows=4,
            chunks_data=[([t0, t0 + 3600, t0 + 7200], [(48.0, 40.0), (float("nan"), 255.0), (48.2, 40.0)])],
        ),
        **_make_zarr_routes(v669_empty_url, chunk_rows=250000, chunks_data=[]),
        filter_url: (fbuf.getvalue(), "binary/octet-stream"),
        **_make_zarr_routes(v901_url, chunk_rows=4, chunks_data=[([t0], [(75.0, 200.0)])]),
    }

    stub = _StubHttpClient(routes)
    monkeypatch.setattr(discovery, "HttpClient", lambda: stub)

    # 1. Pre-record out-of-range window via rr.find -> EMPTY with zero data chunk fetches
    sel_v543 = rr.find(provider="is_imo", station="V543", quantity="stage", variant="compiled")
    res_oor = rr.fetch(sel_v543, start="2020-01-01", end="2020-01-02", cache="bypass", on_issue="ignore")
    assert res_oor.data.is_empty()
    assert [o.status for o in res_oor.outcomes] == [OutcomeStatus.EMPTY]
    assert [u for u in stub.requested_urls if "/data/" in u and not u.endswith(".zarray")] == []

    # 2. All-NaN unmeasured-slot window round-trips through cache="reuse" preserving unmeasured slot!
    res_nan = rr.fetch(
        sel_v543,
        start=datetime(2026, 12, 1, 8, 55),
        end=datetime(2026, 12, 1, 9, 5),
        cache="reuse",
        on_issue="ignore",
    )
    assert res_nan.data.is_empty()
    assert rr.annotations(res_nan, schema="is_imo.quality")["quality_key"].to_list() == [255]

    calls_before_nan_cache = len(stub.requested_urls)
    res_nan_cached = rr.fetch(
        sel_v543,
        start=datetime(2026, 12, 1, 8, 55),
        end=datetime(2026, 12, 1, 9, 5),
        cache="reuse",
        on_issue="ignore",
    )
    assert len(stub.requested_urls) == calls_before_nan_cache
    assert res_nan_cached.data.is_empty()
    assert rr.annotations(res_nan_cached, schema="is_imo.quality")["quality_key"].to_list() == [255]

    # 3. CloudFront HTTP 200 text/html SPA fallback -> FAILED + source.unsupported_structure + INCOMPLETE
    sel_spa = rr.find(provider="is_imo", station="V669", quantity="stage", variant="sensor_sk")
    # V669 W_L_SK is absent from stub routes -> CloudFront HTML fallback
    res_spa = rr.fetch(sel_spa, start="2026-12-01", end="2026-12-01", cache="bypass", on_issue="ignore")
    assert res_spa.data.is_empty()
    assert any(iss.code == "source.unsupported_structure" for iss in res_spa.issues)
    assert [o.status for o in res_spa.outcomes] == [OutcomeStatus.FAILED]
    assert rr.series(res_spa)["inventory_status"].to_list() == [["incomplete"]]

    def _direct_selection(station_id: str, product_id: str) -> _Selection:
        definition = source_series(station_id, product_id)
        return _Selection(
            scope=SeriesScope(
                provider_ids=("is_imo",),
                station_ids=(station_id,),
                product_ids=(product_id,),
                restriction=RestrictionKind.ALL,
            ),
            known_series=(definition,),
            inventories=(),
            issues=(),
            locations=(),
        )

    # 4. Direct _Selection for unavailable shape=[0] V669 Q_U_FULL_STATION -> EMPTY in 3 metadata calls
    calls_before_empty = len(stub.requested_urls)
    sel_empty = _direct_selection("V669", "Q_U_FULL_STATION")
    res_empty = rr.fetch(sel_empty, start="2026-12-01", end="2026-12-01", cache="bypass", on_issue="ignore")
    assert res_empty.data.is_empty()
    assert len(stub.requested_urls) - calls_before_empty == 3
    assert [o.status for o in res_empty.outcomes] == [OutcomeStatus.EMPTY]

    # 5. Direct _Selection for excluded non-river station V459 -> NO_MATCH with zero HTTP calls
    calls_before_excl = len(stub.requested_urls)
    sel_excl = _direct_selection("V459", "W_L_SK")
    res_excl = rr.fetch(sel_excl, start="2026-12-01", end="2026-12-01", cache="bypass", on_issue="ignore")
    assert len(stub.requested_urls) == calls_before_excl
    assert [o.status for o in res_excl.outcomes] == [OutcomeStatus.NO_MATCH]

    # 6. Direct _Selection for uncatalogued station V901 -> filter Parquet fallback + cm->m conversion
    sel_uncat = _direct_selection("V901", "W_L_SK")
    res_uncat = rr.fetch(sel_uncat, start="2026-12-01", end="2026-12-01", cache="bypass", on_issue="ignore")
    assert res_uncat.to_polars()["value"].to_list() == pytest.approx([0.75])
    assert res_uncat.to_polars()["unit"].unique().to_list() == ["m"]
