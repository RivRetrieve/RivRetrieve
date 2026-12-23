"""Unit and planner-contract tests for Germany BfG/LAWA NIWIS (``de_niwis``) Step 4 retrieval."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import polars as pl
import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    Payload,
    ProductConfig,
    ProviderConfig,
    RenderedWindow,
    RowsSchema,
    SourceCoordinates,
    StopConvention,
    Unit,
    WindowEndpoint,
    WindowRenderingVocabulary,
    ZoneValue,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_niwis.config import (
    MAX_WINDOW_DAYS,
    ROW_CAP,
    DeNiwisRoute,
    config,
    window_declarations,
)
from rivretrieve._internal.providers.de_niwis.declaration import declaration
from rivretrieve._internal.providers.de_niwis.fetch import (
    BASE_URL,
    SERVICE_ID,
    DeNiwisRequestPlanner,
)
from rivretrieve._internal.providers.de_niwis.series import validate_station_id
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_planning import ConsumerNeed
from rivretrieve._internal.request_policy import ConstraintBasis
from rivretrieve._internal.source_acquisition import SourceResponseMeaning
from rivretrieve._internal.source_series import ParsedSeries, SeriesScope, SeriesWindow
from rivretrieve._internal.transport import (
    HttpMethod,
    ReplaySafety,
    TransportFailure,
    TransportFailureReason,
    TransportResponse,
)
from rivretrieve._internal.window_planning import plan_windows
from tests._planner_helpers import execute_planner_fetch

_CATALOGUE_STATIONS = (
    Path(__file__).resolve().parents[1] / "src/rivretrieve/_internal/providers/de_niwis/catalogue/stations.parquet"
)


def test_validate_station_id_accepts_all_catalogued_ids_including_dotted_mv() -> None:
    station_ids = pl.read_parquet(_CATALOGUE_STATIONS)["station_id"].to_list()
    assert len(station_ids) == 395
    assert "DESM_DEMV04803.5" in station_ids
    for station_id in station_ids:
        assert validate_station_id(station_id) == station_id


@pytest.mark.parametrize(
    "bad_id",
    [
        None,
        12345,
        "",
        "   ",
        " DESM_DETH252401",
        "DESM_DETH252401 ",
        "DETH252401",
        "DESM_",
        "DESM_DETH252401/extra",
        "DESM_DETH252401?foo=bar",
        "DESM_DETH252401&bis=2026-01-01",
        "DESM_DETH 252401",
        "DESM_..",
        "DESM_DETH252401..",
    ],
)
def test_validate_station_id_rejects_invalid_inputs(bad_id: object) -> None:
    with pytest.raises(FatalContractError):
        validate_station_id(cast(Any, bad_id))


def _bounds(start: datetime, end: datetime):
    return _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))


def test_config_declares_daily_unknown_zone_and_target_units() -> None:
    assert ROW_CAP == 15_000
    assert MAX_WINDOW_DAYS == 14_000
    assert MAX_WINDOW_DAYS < ROW_CAP

    cfg = config()
    assert cfg.zone == ZoneValue("unknown")
    assert cfg.cache is None
    assert set(cfg.products) == {ProductId("abfluss"), ProductId("wasserstand")}

    abfluss = cfg.products[ProductId("abfluss")]
    assert abfluss.coordinates.value == DeNiwisRoute("abfluss")
    assert abfluss.unit is Unit.M3_S
    assert abfluss.semantics == Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))

    wasserstand = cfg.products[ProductId("wasserstand")]
    assert wasserstand.coordinates.value == DeNiwisRoute("wasserstand")
    assert wasserstand.unit is Unit.M
    assert wasserstand.semantics == Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))


def test_route_rejects_unsupported_slug() -> None:
    with pytest.raises(FatalContractError):
        DeNiwisRoute(cast(Any, "wassertemperatur"))


def test_window_declarations_and_capped_span_partitioning() -> None:
    decls = window_declarations()
    assert set(decls.products) == {ProductId("abfluss"), ProductId("wasserstand")}
    for decl in decls.products.values():
        assert decl.granularity == "capped-span"
        assert decl.rendering is WindowRenderingVocabulary.DATE
        assert decl.stop_convention is StopConvention.INCLUSIVE
        assert decl.size == 14_000
        assert decl.fetch_padding == timedelta(0)

    decl = decls.products[ProductId("abfluss")]

    single = plan_windows(_bounds(datetime(2026, 12, 10), datetime(2026, 12, 10, 23, 59, 59)), decl)
    assert len(single) == 1
    assert (single[0].start, single[0].stop) == ("2026-12-10", "2026-12-10")

    full_1991 = plan_windows(_bounds(datetime(1991, 1, 1), datetime(2026, 12, 20, 23, 59, 59)), decl)
    assert len(full_1991) == 1
    assert (full_1991[0].start, full_1991[0].stop) == ("1991-01-01", "2026-12-20")

    wide = plan_windows(_bounds(datetime(1980, 1, 1), datetime(2026, 12, 20, 23, 59, 59)), decl)
    assert len(wide) == 2
    first_stop = date(1980, 1, 1) + timedelta(days=14_000 - 1)
    second_start = first_stop + timedelta(days=1)
    assert (wide[0].start, wide[0].stop) == ("1980-01-01", first_stop.isoformat())
    assert (wide[1].start, wide[1].stop) == (second_start.isoformat(), "2026-12-20")
    # Every chunk strictly below the 15,000-row cap and disjoint with zero gap.
    for w in wide:
        assert w.stop is not None and w.bounds is not None
        days = (date.fromisoformat(w.stop) - date.fromisoformat(w.start)).days + 1
        assert 1 <= days <= 14_000


class _StubTransport:
    def __init__(self, body: object = b"[]") -> None:
        self.body = body
        self.requests: list = []

    def send(self, request):
        self.requests.append(request)
        content = self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()
        return TransportResponse(
            content,
            200,
            datetime(2026, 12, 20, 22, 30, tzinfo=UTC),
            "application/json",
            request.url,
            dict(request.params or {}),
        )


class _FailingTransport:
    def __init__(self, status_code: int, reason: TransportFailureReason = TransportFailureReason.HTTP_STATUS) -> None:
        self.status_code = status_code
        self.reason = reason
        self.requests: list = []

    def send(self, request):
        self.requests.append(request)
        raise TransportFailure(request, self.reason, 1, status_code=self.status_code)


def _need(
    station: str,
    product_id: str,
    start: datetime,
    end: datetime,
    *,
    rendered: tuple[RenderedWindow, ...] | None = None,
) -> ConsumerNeed:
    product = ProductId(product_id)
    bounds = _bounds(start, end)
    windows = rendered if rendered is not None else plan_windows(bounds, window_declarations().products[product])
    return ConsumerNeed(
        station=station,
        product=product,
        scope=SeriesScope(provider_ids=("de_niwis",), station_ids=(station,), product_ids=(product_id,)),
        known_series=(),
        interval=RequestedInterval(start=start, end=end),
        window=SeriesWindow(start=start, end=end),
        fetch_window=bounds,
        rendered=windows,
    )


def test_planner_emits_no_lookups_and_exact_per_product_window_requests() -> None:
    planner = DeNiwisRequestPlanner()
    assert BASE_URL == "https://niwis-online.de/api/daten"
    assert SERVICE_ID == "de_niwis.api"

    need_q = _need("DESM_DEMV04803.5", "abfluss", datetime(2026, 12, 10), datetime(2026, 12, 15, 23, 59, 59))
    need_w = _need("DESM_DERP2375010200", "wasserstand", datetime(2026, 12, 10), datetime(2026, 12, 10, 23, 59, 59))
    cfg = config()

    assert planner.plan_lookups((need_q, need_w), cfg) == ()

    plan = planner.plan_observations((need_q, need_w), {}, cfg)
    assert len(plan.requests) == 2

    req_q, req_w = plan.requests
    assert req_q.request.method is HttpMethod.GET
    assert req_q.request.url == "https://niwis-online.de/api/daten/abfluss"
    assert req_q.request.params == {
        "messstelleNr": "DESM_DEMV04803.5",
        "von": "2026-12-10",
        "bis": "2026-12-15",
    }
    assert req_q.request.headers == {"Accept": "application/json"}
    assert req_q.request.replay_safety is ReplaySafety.SAFE
    assert req_q.service_id == SERVICE_ID
    assert req_q.response_meanings is None
    assert req_q.interpret_payload is None
    assert req_q.consumers == (need_q,)
    assert req_q.fetch_window == need_q.rendered[0].bounds

    assert req_w.request.url == "https://niwis-online.de/api/daten/wasserstand"
    assert req_w.request.params == {
        "messstelleNr": "DESM_DERP2375010200",
        "von": "2026-12-10",
        "bis": "2026-12-10",
    }
    assert req_w.service_id == SERVICE_ID


def _dummy_interpret(payload: Payload, cfg: ProviderConfig) -> ParsedSeries:
    del payload, cfg
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), ())


def test_planner_injects_optional_interpret_payload_and_splits_over_14000_days() -> None:
    planner = DeNiwisRequestPlanner(interpret_payload=_dummy_interpret)
    need = _need("DESM_DETH252401", "abfluss", datetime(1980, 1, 1), datetime(2026, 12, 20, 23, 59, 59))

    plan = planner.plan_observations((need,), {}, config())
    assert len(plan.requests) == 2
    assert all(r.request.params is not None for r in plan.requests)
    assert [r.request.params["von"] for r in plan.requests if r.request.params is not None] == [
        "1980-01-01",
        "2018-05-01",
    ]
    assert [r.request.params["bis"] for r in plan.requests if r.request.params is not None] == [
        "2018-04-30",
        "2026-12-20",
    ]
    assert all(r.interpret_payload is _dummy_interpret for r in plan.requests)


def test_planner_defensive_guards_raise_fatal_contract_error() -> None:
    planner = DeNiwisRequestPlanner()
    cfg = config()

    # Unknown product
    bad_prod = _need(
        "DESM_DETH252401",
        "wassertemperatur",
        datetime(2026, 12, 10),
        datetime(2026, 12, 10),
        rendered=(RenderedWindow("2026-12-10", "2026-12-10", _bounds(datetime(2026, 12, 10), datetime(2026, 12, 10))),),
    )
    with pytest.raises(FatalContractError):
        planner.plan_observations((bad_prod,), {}, cfg)

    # Invalid coordinates in config
    bad_cfg = ProviderConfig(
        zone=ZoneValue("unknown"),
        products={
            ProductId("abfluss"): ProductConfig(
                coordinates=SourceCoordinates("not-a-route"),
                unit=Unit.M3_S,
                semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")),
            )
        },
        cache=None,
    )
    valid_need = _need("DESM_DETH252401", "abfluss", datetime(2026, 12, 10), datetime(2026, 12, 10))
    with pytest.raises(FatalContractError):
        planner.plan_observations((valid_need,), {}, bad_cfg)

    # Missing rendered stop or bounds
    missing_stop = _need(
        "DESM_DETH252401",
        "abfluss",
        datetime(2026, 12, 10),
        datetime(2026, 12, 10),
        rendered=(RenderedWindow("2026-12-10", None, _bounds(datetime(2026, 12, 10), datetime(2026, 12, 10))),),
    )
    with pytest.raises(FatalContractError):
        planner.plan_observations((missing_stop,), {}, cfg)

    missing_bounds = _need(
        "DESM_DETH252401",
        "abfluss",
        datetime(2026, 12, 10),
        datetime(2026, 12, 10),
        rendered=(RenderedWindow("2026-12-10", "2026-12-10", None),),
    )
    with pytest.raises(FatalContractError):
        planner.plan_observations((missing_bounds,), {}, cfg)


def test_execute_planner_fetch_end_to_end_with_stub_transport() -> None:
    product = ProductId("abfluss")
    bounds = _bounds(datetime(2026, 12, 10), datetime(2026, 12, 15, 23, 59, 59))
    windows = plan_windows(bounds, window_declarations().products[product])
    sample = [
        {
            "messstelleNr": "DESM_DEMV04803.5",
            "datum": "2026-12-15",
            "messwert": 3.975,
            "einheit": "m³/s",
            "flag": None,
        }
    ]
    transport = _StubTransport(sample)

    acquisition = execute_planner_fetch(
        DeNiwisRequestPlanner(),
        "de_niwis",
        ("DESM_DEMV04803.5",),
        (product,),
        {product: windows},
        bounds,
        config(),
        transport,
    )

    assert len(transport.requests) == 1
    assert len(acquisition.value) == 1
    assert acquisition.failed_requests == ()
    assert acquisition.value[0].station_products == (("DESM_DEMV04803.5", product),)
    assert json.loads(acquisition.value[0].content) == sample


@pytest.mark.parametrize("status_code", [400, 404, 500])
def test_execute_planner_fetch_propagates_http_failures_without_masking(status_code: int) -> None:
    product = ProductId("abfluss")
    bounds = _bounds(datetime(2026, 12, 10), datetime(2026, 12, 10, 23, 59, 59))
    windows = plan_windows(bounds, window_declarations().products[product])
    transport = _FailingTransport(status_code)

    acquisition = execute_planner_fetch(
        DeNiwisRequestPlanner(),
        "de_niwis",
        ("DESM_DETH252401",),
        (product,),
        {product: windows},
        bounds,
        config(),
        transport,
    )

    assert acquisition.value == ()
    assert len(acquisition.failed_requests) == 1
    failed = acquisition.failed_requests[0]
    assert isinstance(failed.failure, TransportFailure)
    assert failed.failure.status_code == status_code
    assert failed.meaning is SourceResponseMeaning.UNSPECIFIED


def test_declaration_wires_live_stages_and_verified_policy() -> None:
    assert isinstance(declaration.observations, LiveStages)
    assert [p.service_id for p in declaration.service_policies] == [SERVICE_ID]
    policy = declaration.service_policies[0]
    assert policy.operations == ("observations", "catalogue_capture")
    assert policy.recommendations.minimum_interval_seconds == 0.5
    assert policy.recommendations.max_in_flight == 2
    assert policy.recommendations.request_window_days == 14_000
    assert policy.max_window_days_restriction is not None
    assert policy.max_window_days_restriction[0] == 14_999
    assert policy.max_window_days_restriction[1] is ConstraintBasis.CORRECTNESS_BOUND
