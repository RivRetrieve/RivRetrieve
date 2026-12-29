"""Tests for non-starving bounded concurrent scheduling, backpressure, subdivision, and planner execution."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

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
    Unit,
    WindowEndpoint,
    ZoneValue,
    _make_fetch_window,
)
from rivretrieve._internal.execution import RequestScheduler, ScheduledTask
from rivretrieve._internal.issues import Issue
from rivretrieve._internal.page_acquisition import PageAcquisition
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.quota import CumulativeWaitBudget, ProcessQuotaCoordinator
from rivretrieve._internal.request_planning import (
    BatchPageStep,
    BatchPaginationSpec,
    ChainFinalization,
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PaginationStopPolicy,
    PlannedLookup,
    PlannedObservationRequest,
    ResolvedLookup,
    SubdivisionStep,
    WindowSubdivisionSpec,
    effective_service_policy,
    execute_planned_acquisition,
)
from rivretrieve._internal.request_policy import (
    ConstraintBasis,
    EffectiveServicePolicy,
    OperatingRecommendation,
    PublisherServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRule,
    resolve_service_policy,
)
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    TimeAxis,
    stable_id,
)
from rivretrieve._internal.transport import (
    HttpMethod,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)


class _ThreadClock:
    def __init__(self, start: float = 0.0) -> None:
        self._lock = threading.Lock()
        self.now = start

    def monotonic(self) -> float:
        with self._lock:
            return self.now

    def utcnow(self) -> datetime:
        with self._lock:
            return datetime(2026, 11, 28, 12, 0, tzinfo=UTC) + timedelta(seconds=self.now)

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds


class _ThreadSleeper:
    def __init__(self, clock: _ThreadClock) -> None:
        self.clock = clock
        self.sleeps: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.clock.advance(seconds)


def _policy(
    service_id: str,
    *,
    quotas: tuple[QuotaRule, ...] = (),
    minimum_interval_seconds: float = 0.0,
    max_in_flight: int = 2,
    max_quota_wait_seconds: float = 30.0,
    max_pending_results: int = 8,
) -> EffectiveServicePolicy:
    decl = PublisherServicePolicy(
        service_id=service_id,
        host_origins=("https://service.example",),
        operations=("observations",),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=minimum_interval_seconds,
            max_in_flight=max_in_flight,
            max_quota_wait_seconds=max_quota_wait_seconds,
            max_pending_results=max_pending_results,
            reason=f"Test policy for {service_id}.",
        ),
        quotas=quotas,
    )
    return resolve_service_policy(decl, provider_ids=("test_provider",))


def _test_config() -> ProviderConfig:
    return ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={
            ProductId("discharge"): ProductConfig(
                SourceCoordinates("discharge"),
                Unit.M3_S,
                Daily(DayDefinition("00:00"), DailyLabelTime("00:00")),
            )
        },
    )


def _make_need(station: str, product: str = "discharge") -> ConsumerNeed:
    start = datetime(2026, 1, 1)
    end = datetime(2026, 1, 3, 23, 59, 59)
    scope = SeriesScope(provider_ids=("test_provider",), station_ids=(station,), product_ids=(product,))
    pid = ProductId(product)
    fw = _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))
    rw = RenderedWindow(start="2026-01-01", stop="2026-01-03", bounds=fw)
    return ConsumerNeed(
        station=station,
        product=pid,
        scope=scope,
        known_series=(),
        interval=RequestedInterval(start=start, end=end),
        window=SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE),
        fetch_window=fw,
        rendered=(rw,),
    )


def _make_parsed(station: str, product: ProductId, value: float, need: ConsumerNeed) -> ParsedSeries:
    rows = pl.DataFrame(
        {
            "station_id": [station],
            "product_id": [str(product)],
            "time": [datetime(2026, 1, 2)],
            "value": [value],
            "time_zone": ["UTC"],
            "series_id": [f"{station}-{product}"],
            "facts_id": [f"facts-{station}"],
            "source_unit": ["m3/s"],
        },
        schema=RowsSchema.polars_schema,
    )
    return ParsedSeries(
        rows=rows,
        series=(),
        inventories=(),
        outcomes=(
            RetrievalOutcome(
                outcome_id=stable_id("ok", station, str(product)),
                series_id=f"{station}-{product}",
                station_id=station,
                product_id=str(product),
                facts_ids=(f"facts-{station}",),
                window=need.window,
                status=OutcomeStatus.SUCCESS,
            ),
        ),
    )


def test_scheduler_does_not_starve_ready_service_when_other_service_is_quota_deferred() -> None:
    clock = _ThreadClock(0.0)
    sleeper = _ThreadSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)
    rule_a = QuotaRule(
        rule_id="a_slow",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=60.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 req / 60s.",
    )
    pol_a = _policy("svc.a", quotas=(rule_a,), max_in_flight=1, max_quota_wait_seconds=120.0)
    pol_b = _policy("svc.b", max_in_flight=2, max_quota_wait_seconds=120.0)
    budget = CumulativeWaitBudget(limit_seconds=120.0, clock=clock)
    scheduler = RequestScheduler(
        service_policies={"svc.a": pol_a, "svc.b": pol_b},
        default_policy=pol_b,
        coordinator=coord,
        wait_budget=budget,
        clock=clock,
        sleeper=sleeper,
    )
    completion_order: list[str] = []
    lock = threading.Lock()

    def make_task(task_id: str, service_id: str, idx: int) -> ScheduledTask[str]:
        def run() -> str:
            with lock:
                completion_order.append(task_id)
            return task_id

        return ScheduledTask(task_id=task_id, service_id=service_id, order_key=(idx,), run=run)

    tasks = [
        make_task("a-1", "svc.a", 0),
        make_task("a-2", "svc.a", 1),
        make_task("b-1", "svc.b", 2),
        make_task("b-2", "svc.b", 3),
        make_task("b-3", "svc.b", 4),
    ]
    outcomes = scheduler.run(tasks)
    assert [o.task_id for o in outcomes] == ["a-1", "a-2", "b-1", "b-2", "b-3"]
    assert all(o.error is None and o.quota_refused is None for o in outcomes)
    # B's ready tasks must finish BEFORE A's deferred 2nd task!
    assert completion_order.index("b-1") < completion_order.index("a-2")
    assert completion_order.index("b-2") < completion_order.index("a-2")
    assert completion_order.index("b-3") < completion_order.index("a-2")


def test_overlapping_quota_waits_count_once_and_exceeded_isolates_affected_service() -> None:
    clock = _ThreadClock(0.0)
    sleeper = _ThreadSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)
    rule_a = QuotaRule(
        rule_id="a_limit",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=20.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 req / 20s.",
    )
    pol_a = _policy("svc.a", quotas=(rule_a,), max_in_flight=2, max_quota_wait_seconds=10.0)
    pol_b = _policy("svc.b", max_in_flight=2, max_quota_wait_seconds=10.0)
    budget = CumulativeWaitBudget(limit_seconds=10.0, clock=clock)
    scheduler = RequestScheduler(
        service_policies={"svc.a": pol_a, "svc.b": pol_b},
        default_policy=pol_b,
        coordinator=coord,
        wait_budget=budget,
        clock=clock,
        sleeper=sleeper,
    )

    tasks = [
        ScheduledTask(task_id="a-1", service_id="svc.a", order_key=(0,), run=lambda: "a-1"),
        ScheduledTask(task_id="a-2", service_id="svc.a", order_key=(1,), run=lambda: "a-2"),
        ScheduledTask(task_id="a-3", service_id="svc.a", order_key=(2,), run=lambda: "a-3"),
        ScheduledTask(task_id="b-1", service_id="svc.b", order_key=(3,), run=lambda: "b-1"),
    ]
    outcomes = {o.task_id: o for o in scheduler.run(tasks)}
    assert outcomes["a-1"].value == "a-1"
    assert outcomes["b-1"].value == "b-1"
    assert outcomes["a-2"].quota_refused is not None
    assert outcomes["a-2"].quota_refused.wait_budget_exceeded is True
    assert outcomes["a-3"].quota_refused is not None

    # Overlapping concurrent quota waits on CumulativeWaitBudget count elapsed interval once.
    b2 = CumulativeWaitBudget(limit_seconds=15.0, clock=clock)
    b2.begin_wait(clock.monotonic())
    b2.begin_wait(clock.monotonic())
    clock.advance(4.0)
    b2.end_wait(clock.monotonic())
    clock.advance(2.0)
    b2.end_wait(clock.monotonic())
    assert b2.used_seconds(clock.monotonic()) == pytest.approx(6.0)


def test_out_of_order_completion_preserves_data_attribution_and_actual_timestamps() -> None:
    needs = tuple(_make_need(f"S{i}") for i in range(4))
    delays = {"S0": 0.06, "S1": 0.04, "S2": 0.02, "S3": 0.0}
    ts_by_station = {
        "S0": datetime(2026, 11, 28, 12, 0, 4, tzinfo=UTC),
        "S1": datetime(2026, 11, 28, 12, 0, 3, tzinfo=UTC),
        "S2": datetime(2026, 11, 28, 12, 0, 2, tzinfo=UTC),
        "S3": datetime(2026, 11, 28, 12, 0, 1, tzinfo=UTC),
    }

    class _OutOfOrderTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            station = request.url.rsplit("/", 1)[-1]
            time.sleep(delays[station])
            return TransportResponse(
                content=station.encode("utf-8"),
                status_code=200,
                retrieved_at=ts_by_station[station],
                content_type="text/plain",
                url=request.url,
                request_parameters={},
            )

    class _Planner:
        def plan_lookups(self, n: tuple[ConsumerNeed, ...], cfg: ProviderConfig) -> tuple[PlannedLookup, ...]:
            return ()

        def plan_observations(
            self,
            n: tuple[ConsumerNeed, ...],
            lookups: Mapping[tuple[Any, str, ProductId], LookupResolution],
            cfg: ProviderConfig,
        ) -> ObservationPlan:
            return ObservationPlan(
                requests=tuple(
                    PlannedObservationRequest(
                        consumers=(item,),
                        request=TransportRequest(HttpMethod.GET, f"https://service.example/obs/{item.station}"),
                        source_coordinates=SourceCoordinates(str(item.product)),
                        fetch_window=item.fetch_window,
                        interpret_payload=lambda payload, _cfg, it=item: _make_parsed(
                            it.station, it.product, float(int(it.station[1:]) + 1), it
                        ),
                    )
                    for item in n
                )
            )

    pol_concurrent = _policy("svc.obs", max_in_flight=4)
    pol_serial = _policy("svc.obs", max_in_flight=1)
    cfg = _test_config()
    acq_conc = execute_planned_acquisition(
        _Planner(),
        needs,
        cfg,
        _OutOfOrderTransport(),
        service_policies={"svc.obs": pol_concurrent},
        default_service_id="svc.obs",
    )
    acq_ser = execute_planned_acquisition(
        _Planner(),
        needs,
        cfg,
        _OutOfOrderTransport(),
        service_policies={"svc.obs": pol_serial},
        default_service_id="svc.obs",
    )
    assert [p.station_products for p in acq_conc.value] == [p.station_products for p in acq_ser.value]
    assert [p.origin.retrieved_at for p in acq_conc.value] == [ts_by_station[f"S{i}"] for i in range(4)]
    conc_rows = pl.concat([ip.parsed.rows for ip in acq_conc.interpretations])
    ser_rows = pl.concat([ip.parsed.rows for ip in acq_ser.interpretations])
    assert conc_rows.equals(ser_rows)


def test_window_subdivision_preserves_parent_lineage_and_child_isolation() -> None:
    need = _make_need("S_SUB")
    cfg = _test_config()

    class _SubdivTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            if request.url.endswith("/parent"):
                return TransportResponse(
                    b"OVERFLOW",
                    200,
                    datetime(2026, 11, 28, 12, 0, 1, tzinfo=UTC),
                    "text/plain",
                    request.url,
                    {},
                )
            if request.url.endswith("/child1"):
                return TransportResponse(
                    b"CHILD1",
                    200,
                    datetime(2026, 11, 28, 12, 0, 2, tzinfo=UTC),
                    "text/plain",
                    request.url,
                    {},
                )
            raise TransportFailureReason  # never used directly

    from rivretrieve._internal.transport import TransportFailure

    class _SubdivTransportWithFailure(_SubdivTransport):
        def send(self, request: TransportRequest) -> TransportResponse:
            if request.url.endswith("/child2"):
                raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=502)
            return super().send(request)

    def on_subdiv(
        response: TransportResponse,
        consumers: tuple[ConsumerNeed, ...],
        parent_acq_id: str,
        _cfg: ProviderConfig,
    ) -> SubdivisionStep | None:
        item = consumers[0]
        c1 = PlannedObservationRequest(
            consumers=consumers,
            request=TransportRequest(HttpMethod.GET, "https://service.example/child1"),
            source_coordinates=SourceCoordinates(str(item.product)),
            fetch_window=_make_fetch_window(
                WindowEndpoint.from_datetime(datetime(2026, 1, 1)),
                WindowEndpoint.from_datetime(datetime(2026, 1, 2)),
            ),
            interpret_payload=lambda payload, _c: _make_parsed(item.station, item.product, 42.0, item),
        )
        c2 = PlannedObservationRequest(
            consumers=consumers,
            request=TransportRequest(HttpMethod.GET, "https://service.example/child2"),
            source_coordinates=SourceCoordinates(str(item.product)),
            fetch_window=_make_fetch_window(
                WindowEndpoint.from_datetime(datetime(2026, 1, 2)),
                WindowEndpoint.from_datetime(datetime(2026, 1, 3)),
            ),
            interpret_payload=lambda payload, _c: _make_parsed(item.station, item.product, 99.0, item),
        )
        return SubdivisionStep(children=(c1, c2))

    class _Planner:
        def plan_lookups(self, n: tuple[ConsumerNeed, ...], c: ProviderConfig) -> tuple[PlannedLookup, ...]:
            return ()

        def plan_observations(
            self,
            n: tuple[ConsumerNeed, ...],
            lookups: Mapping[tuple[Any, str, ProductId], LookupResolution],
            c: ProviderConfig,
        ) -> ObservationPlan:
            return ObservationPlan(
                requests=(
                    PlannedObservationRequest(
                        consumers=n,
                        request=TransportRequest(HttpMethod.GET, "https://service.example/parent"),
                        source_coordinates=SourceCoordinates("discharge"),
                        fetch_window=n[0].fetch_window,
                        subdivision=WindowSubdivisionSpec(on_response=on_subdiv),
                    ),
                )
            )

    acq = execute_planned_acquisition(_Planner(), (need,), cfg, _SubdivTransportWithFailure())
    assert len(acq.calls) == 1
    parent_acq_id = acq.calls[0].acquisition_id
    assert parent_acq_id is not None
    assert len(acq.value) == 1
    assert acq.value[0].prerequisite_acquisition_ids == (parent_acq_id,)
    assert len(acq.interpretations) == 1
    assert acq.interpretations[0].parsed.rows["value"].to_list() == [42.0]
    assert len(acq.failed_requests) == 1
    assert acq.failed_requests[0].prerequisite_acquisition_ids == (parent_acq_id,)


def test_pagination_chain_eager_byte_release_optional_lookup_and_backpressure() -> None:
    needs = (_make_need("S_OPT"), _make_need("S_PAGE"))
    cfg = _test_config()
    seen_state: list[str] = []

    from rivretrieve._internal.transport import TransportFailure

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            if request.url.endswith("/opt-lookup"):
                raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=404)
            if request.url.endswith("/obs-opt"):
                return TransportResponse(
                    b"OPT_DATA", 200, datetime(2026, 11, 28, tzinfo=UTC), "text/plain", request.url, {}
                )
            if request.url.endswith("/page1"):
                return TransportResponse(
                    b"PAGE1_BYTES", 200, datetime(2026, 11, 28, tzinfo=UTC), "text/plain", request.url, {}
                )
            if request.url.endswith("/page2"):
                raise TransportFailure(request, TransportFailureReason.RETRY_EXHAUSTED, 2, status_code=503)
            raise AssertionError(f"unexpected {request.url}")

    def step_page(payload: Payload, consumers: tuple[ConsumerNeed, ...], _cfg: ProviderConfig) -> BatchPageStep:
        item = consumers[0]
        return BatchPageStep(
            interpretations={(item.station, item.product): _make_parsed(item.station, item.product, 7.5, item)},
            next_request=TransportRequest(HttpMethod.GET, "https://service.example/page2"),
            cursor_key="page2",
        )

    def init_chain(consumers: tuple[ConsumerNeed, ...], _cfg: ProviderConfig) -> dict[str, int]:
        seen_state.append("init")
        return {"count": 1}

    def finalize_chain(
        state: object, page_acq: PageAcquisition, consumers: tuple[ConsumerNeed, ...], _cfg: ProviderConfig
    ) -> tuple[tuple[RetrievalOutcome, ...], tuple[Issue, ...]]:
        seen_state.append(f"finalize:{state}:{len(page_acq.payloads)}")
        return (), ()

    class _Planner:
        def plan_lookups(self, n: tuple[ConsumerNeed, ...], c: ProviderConfig) -> tuple[PlannedLookup, ...]:
            return (
                PlannedLookup(
                    key="opt",
                    consumers=(n[0],),
                    request=TransportRequest(HttpMethod.GET, "https://service.example/opt-lookup"),
                    source_coordinates=SourceCoordinates("discharge"),
                    fetch_window=n[0].fetch_window,
                    optional=True,
                ),
            )

        def plan_observations(
            self,
            n: tuple[ConsumerNeed, ...],
            lookups: Mapping[tuple[Any, str, ProductId], LookupResolution],
            c: ProviderConfig,
        ) -> ObservationPlan:
            return ObservationPlan(
                requests=(
                    PlannedObservationRequest(
                        consumers=(n[0],),
                        request=TransportRequest(HttpMethod.GET, "https://service.example/obs-opt"),
                        source_coordinates=SourceCoordinates("discharge"),
                        fetch_window=n[0].fetch_window,
                        interpret_payload=lambda payload, _c: _make_parsed("S_OPT", n[0].product, 3.0, n[0]),
                    ),
                    PlannedObservationRequest(
                        consumers=(n[1],),
                        request=TransportRequest(HttpMethod.GET, "https://service.example/page1"),
                        source_coordinates=SourceCoordinates("discharge"),
                        fetch_window=n[1].fetch_window,
                        pagination=BatchPaginationSpec(
                            step_page=step_page,
                            init_chain=init_chain,
                            finalize_chain=finalize_chain,
                        ),
                    ),
                )
            )

    acq_released = execute_planned_acquisition(_Planner(), needs, cfg, _Transport(), retain_bytes=False)
    assert seen_state == ["init", "finalize:{'count': 1}:1"]
    assert all(p.content == b"" for p in acq_released.value)
    # Optional lookup failed, yet observation S_OPT still succeeded cleanly!
    opt_ip = next(
        ip for ip in acq_released.interpretations if ip.context.station_products == (("S_OPT", ProductId("discharge")),)
    )
    assert opt_ip.parsed.rows["value"].to_list() == [3.0]
    assert any(fr.series.station_id == "S_PAGE" for fr in acq_released.failed_requests)
    assert not any(o.status is OutcomeStatus.UNRESOLVED and o.station_id == "S_PAGE" for o in acq_released.outcomes)
    page_ips = [
        ip
        for ip in acq_released.interpretations
        if ip.context.station_products == (("S_PAGE", ProductId("discharge")),)
    ]
    assert page_ips and all(ip.parsed.rows.is_empty() for ip in page_ips)

    acq_retained = execute_planned_acquisition(_Planner(), needs, cfg, _Transport(), retain_bytes=True)
    assert [p.content for p in acq_retained.value] == [b"OPT_DATA", b"PAGE1_BYTES"]

    # Backpressure check: max_pending_results=1 limits in-flight / unconsumed buffer.
    pol_bp = _policy("svc.bp", max_in_flight=4, max_pending_results=1)
    active_count = 0
    max_active_seen = 0
    gate = threading.Lock()
    scheduler = RequestScheduler(
        service_policies={"svc.bp": pol_bp},
        default_policy=pol_bp,
        coordinator=None,
        wait_budget=None,
        max_pending_results=1,
    )

    def make_bp_task(idx: int) -> ScheduledTask[int]:
        def run() -> int:
            nonlocal active_count, max_active_seen
            with gate:
                active_count += 1
                max_active_seen = max(max_active_seen, active_count)
            time.sleep(0.01)
            with gate:
                active_count -= 1
            return idx

        return ScheduledTask(task_id=f"bp-{idx}", service_id="svc.bp", order_key=(idx,), run=run)

    drained: list[int] = []
    for outcome in scheduler.iter_completed([make_bp_task(i) for i in range(4)]):
        assert outcome.value is not None
        drained.append(outcome.value)
        time.sleep(0.02)
    assert sorted(drained) == [0, 1, 2, 3]
    assert max_active_seen <= 2  # at most 1 in-flight + 1 pending before drain


def test_scheduler_cancellation_releases_all_grants() -> None:
    clock = _ThreadClock(0.0)
    coord = ProcessQuotaCoordinator(clock=clock)
    pol = _policy("svc.cancel", max_in_flight=2, minimum_interval_seconds=0.0, max_quota_wait_seconds=10.0)
    budget = CumulativeWaitBudget(limit_seconds=10.0, clock=clock)
    cancel = threading.Event()
    scheduler = RequestScheduler(
        service_policies={"svc.cancel": pol},
        default_policy=pol,
        coordinator=coord,
        wait_budget=budget,
        clock=clock,
        cancel_event=cancel,
    )
    started = threading.Event()

    def slow_or_cancel() -> str:
        started.set()
        cancel.wait(timeout=2.0)
        raise KeyboardInterrupt

    def trigger_cancel() -> None:
        started.wait(timeout=2.0)
        cancel.set()

    t = threading.Thread(target=trigger_cancel, daemon=True)
    t.start()
    with pytest.raises(KeyboardInterrupt):
        scheduler.run([ScheduledTask(task_id="c1", service_id="svc.cancel", order_key=(0,), run=slow_or_cancel)])
    t.join(timeout=2.0)
    assert coord._active_grants == {}
    assert coord._service_state("svc.cancel").in_flight == 0


def test_scheduler_enforces_wait_budget_when_none_and_lookup_dedup_plus_quota_refusal() -> None:
    from rivretrieve._internal.request_policy import (
        ConstraintBasis,
        QuotaAccountingKind,
        QuotaDimension,
        QuotaRule,
    )

    clock = _ThreadClock(0.0)
    sleeper = _ThreadSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)
    rule = QuotaRule(
        rule_id="one_per_20s",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=20.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 per 20s",
    )
    pol = resolve_service_policy(
        PublisherServicePolicy(
            service_id="svc.default_budget",
            host_origins=("https://service.example",),
            operations=("observations",),
            recommendations=OperatingRecommendation(
                minimum_interval_seconds=0.0,
                max_in_flight=1,
                max_quota_wait_seconds=5.0,
            ),
            quotas=(rule,),
        ),
        provider_ids=("test_provider",),
    )
    # Wait budget intentionally omitted -> scheduler constructs shared operation budget from policy
    sched = RequestScheduler(
        service_policies={"svc.default_budget": pol},
        default_policy=pol,
        coordinator=coord,
        wait_budget=None,
        clock=clock,
        sleeper=sleeper,
    )
    outcomes = sched.run(
        [
            ScheduledTask(
                task_id="t1",
                service_id="svc.default_budget",
                order_key=(0,),
                run=lambda: (
                    coord.record_attempt_completed(
                        coord._active_grants[next(iter(coord._active_grants))],
                        status_code=200,
                        policy=pol,
                        now=clock.monotonic(),
                    )
                    or "ok"
                ),
            ),
            ScheduledTask(
                task_id="t2",
                service_id="svc.default_budget",
                order_key=(1,),
                run=lambda: "should-not-run",
            ),
        ]
    )
    by_id = {o.task_id: o for o in outcomes}
    assert by_id["t1"].value == "ok"
    assert by_id["t2"].quota_refused is not None
    assert by_id["t2"].quota_refused.wait_budget_exceeded is True

    # Lookup deduplication + PlannedLookup quota refusal under execute_planned_acquisition
    coord2 = ProcessQuotaCoordinator(clock=clock)
    # Exhaust 1/20s rule for a different service with max_quota_wait=0
    pol_lkp = resolve_service_policy(
        PublisherServicePolicy(
            service_id="svc.lookup",
            host_origins=("https://lookup.example",),
            operations=("observations",),
            recommendations=OperatingRecommendation(
                minimum_interval_seconds=0.0,
                max_in_flight=1,
                max_quota_wait_seconds=0.0,
            ),
            quotas=(rule,),
        ),
        provider_ids=("test_provider",),
    )
    needs = (_make_need("S1"), _make_need("S2"))
    cfg = _test_config()
    lookup_calls: list[str] = []

    class _LkpTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            lookup_calls.append(request.url)
            return TransportResponse(b"META", 200, datetime(2026, 11, 28, tzinfo=UTC), "text/plain", request.url, {})

    class _SharedLkpPlanner:
        def plan_lookups(self, n: tuple[ConsumerNeed, ...], c: ProviderConfig) -> tuple[PlannedLookup, ...]:
            return (
                PlannedLookup(
                    key="shared-meta",
                    consumers=(n[0],),
                    request=TransportRequest(HttpMethod.GET, "https://lookup.example/meta"),
                    source_coordinates=SourceCoordinates("discharge"),
                    fetch_window=n[0].fetch_window,
                    service_id="svc.lookup",
                ),
                PlannedLookup(
                    key="shared-meta",
                    consumers=(n[1],),
                    request=TransportRequest(HttpMethod.GET, "https://lookup.example/meta"),
                    source_coordinates=SourceCoordinates("discharge"),
                    fetch_window=n[1].fetch_window,
                    service_id="svc.lookup",
                ),
            )

        def plan_observations(
            self,
            n: tuple[ConsumerNeed, ...],
            lookups: Mapping[tuple[Any, str, ProductId], LookupResolution],
            c: ProviderConfig,
        ) -> ObservationPlan:
            assert len(lookups) == 2
            assert all(isinstance(v, ResolvedLookup) for v in lookups.values())
            return ObservationPlan(
                requests=(
                    PlannedObservationRequest(
                        consumers=n,
                        request=TransportRequest(HttpMethod.GET, "https://obs.example/data"),
                        source_coordinates=SourceCoordinates("discharge"),
                        fetch_window=n[0].fetch_window,
                        service_id="svc.lookup",
                    ),
                )
            )

    # First call succeeds for deduplicated lookup (1 request consumes 1/20s budget),
    # then dependent observation hits QUOTA_WAIT_EXCEEDED without silent crash.
    from rivretrieve._internal.quota import CumulativeWaitBudget

    acq = execute_planned_acquisition(
        _SharedLkpPlanner(),
        needs,
        cfg,
        _LkpTransport(),
        service_policies={"svc.lookup": pol_lkp},
        default_service_id="svc.lookup",
        coordinator=coord2,
        wait_budget=CumulativeWaitBudget(limit_seconds=0.0, clock=clock),
    )
    assert len(lookup_calls) == 1
    assert (
        any(o.status is OutcomeStatus.UNRESOLVED or o.status is OutcomeStatus.FAILED for o in acq.outcomes)
        or len(acq.failed_requests) == 2
    )


def test_effective_service_policy_context_chain_finalization_and_subdivision_parent_payload() -> None:
    from rivretrieve._internal.engine import InterpretedPayload, SourceCallOrigin, UnknownOriginFact
    from rivretrieve._internal.source_acquisition import SourceRequestTarget
    from rivretrieve._internal.transport import TransportFailure

    assert effective_service_policy("svc.ctx") is None

    pol_ctx = resolve_service_policy(
        PublisherServicePolicy(
            service_id="svc.ctx",
            host_origins=("https://ctx.example",),
            operations=("observations",),
            recommendations=OperatingRecommendation(
                minimum_interval_seconds=0.0,
                max_in_flight=2,
                batch_size=7,
                page_size=123,
            ),
        ),
        provider_ids=("test_provider",),
    )
    need_chain = _make_need("S_CHAIN")
    need_sub = _make_need("S_PAR")
    cfg = _test_config()
    observed_in_planner: dict[str, int | None] = {}

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            if request.url.endswith("/page1"):
                return TransportResponse(b"P1", 200, datetime(2026, 11, 28, tzinfo=UTC), "text/plain", request.url, {})
            if request.url.endswith("/page2"):
                raise TransportFailure(request, TransportFailureReason.HTTP_STATUS, 1, status_code=503)
            if request.url.endswith("/sub-parent"):
                return TransportResponse(b"PAR", 200, datetime(2026, 11, 28, tzinfo=UTC), "text/plain", request.url, {})
            raise AssertionError(request.url)

    def init_chain(consumers: tuple[ConsumerNeed, ...], _cfg: ProviderConfig) -> dict[str, object]:
        return {"targets": [SourceRequestTarget(consumers[0].station, "override-target")]}

    def step_chain(
        state: object, payload: Payload, consumers: tuple[ConsumerNeed, ...], _cfg: ProviderConfig
    ) -> BatchPageStep:
        assert isinstance(state, dict)
        return BatchPageStep(
            interpretations={
                (consumers[0].station, consumers[0].product): _make_parsed(
                    consumers[0].station, consumers[0].product, 11.0, consumers[0]
                )
            },
            cursor_key="p2",
            stop_reason="bad next link after page 1",
        )

    def finalize_chain(
        state: object, page_acq: PageAcquisition, consumers: tuple[ConsumerNeed, ...], _cfg: ProviderConfig
    ) -> ChainFinalization:
        assert isinstance(state, dict)
        return ChainFinalization(
            issues=(Issue(severity="warning", code="test.chain_kept", message="kept page 1"),),
            suppress_default_unresolved=True,
        )

    def on_subdiv(
        response: TransportResponse,
        consumers: tuple[ConsumerNeed, ...],
        parent_acq_id: str,
        _cfg: ProviderConfig,
    ) -> SubdivisionStep:
        item = consumers[0]
        payload = Payload(
            source_coordinates=SourceCoordinates(str(item.product)),
            station_products=((item.station, item.product),),
            fetch_window=item.fetch_window,
            content=response.content,
            origin=SourceCallOrigin(
                response.url,
                response.request_parameters,
                response.status_code,
                response.retrieved_at,
                response.content_type or UnknownOriginFact(),
                UnknownOriginFact(),
                UnknownOriginFact(),
                acquisition_id=parent_acq_id,
            ),
            prerequisite_calls=response.prerequisite_calls,
            scope=item.scope,
            known_series=item.known_series,
            acquisition_id=parent_acq_id,
        )
        parsed = _make_parsed(item.station, item.product, 22.0, item)
        return SubdivisionStep(
            children=(),
            payloads=(payload,),
            interpretations=(InterpretedPayload.from_payload(payload, parsed),),
            stop_parent=True,
            record_parent_call=False,
        )

    class _Planner:
        def plan_lookups(self, n: tuple[ConsumerNeed, ...], c: ProviderConfig) -> tuple[PlannedLookup, ...]:
            pol = effective_service_policy("svc.ctx")
            observed_in_planner["lookup_batch"] = pol.batch_size if pol is not None else None
            return ()

        def plan_observations(
            self,
            n: tuple[ConsumerNeed, ...],
            lookups: Mapping[tuple[Any, str, ProductId], LookupResolution],
            c: ProviderConfig,
        ) -> ObservationPlan:
            pol = effective_service_policy("svc.ctx")
            observed_in_planner["obs_page"] = pol.page_size if pol is not None else None
            return ObservationPlan(
                requests=(
                    PlannedObservationRequest(
                        consumers=(n[0],),
                        request=TransportRequest(HttpMethod.GET, "https://ctx.example/page1"),
                        source_coordinates=SourceCoordinates("discharge"),
                        fetch_window=n[0].fetch_window,
                        service_id="svc.ctx",
                        pagination=BatchPaginationSpec(
                            step_chain=step_chain,
                            init_chain=init_chain,
                            finalize_chain=finalize_chain,
                            stop_policy=PaginationStopPolicy.PRESERVE_PARTIAL,
                        ),
                    ),
                    PlannedObservationRequest(
                        consumers=(n[1],),
                        request=TransportRequest(HttpMethod.GET, "https://ctx.example/sub-parent"),
                        source_coordinates=SourceCoordinates("discharge"),
                        fetch_window=n[1].fetch_window,
                        service_id="svc.ctx",
                        subdivision=WindowSubdivisionSpec(on_response=on_subdiv),
                    ),
                )
            )

    acq = execute_planned_acquisition(
        _Planner(),
        (need_chain, need_sub),
        cfg,
        _Transport(),
        service_policies={"svc.ctx": pol_ctx},
        default_service_id="svc.ctx",
    )
    assert effective_service_policy("svc.ctx") is None
    assert observed_in_planner == {"lookup_batch": 7, "obs_page": 123}
    # sanitize_on_stop=False kept page 1 rows despite stop_reason, and suppress_default_unresolved avoided UNRESOLVED.
    chain_ips = [
        ip for ip in acq.interpretations if ip.context.station_products == (("S_CHAIN", ProductId("discharge")),)
    ]
    assert chain_ips and chain_ips[0].parsed.rows["value"].to_list() == [11.0]
    assert not any(o.status is OutcomeStatus.UNRESOLVED for o in acq.outcomes)
    assert any(i.code == "test.chain_kept" for i in acq.issues)
    # record_parent_call=False kept the parent payload without duplicating calls.
    assert acq.calls == ()
    assert len(acq.value) == 2


def test_scheduler_default_unbounded_budget_and_multiservice_unbounded_union() -> None:
    clock = _ThreadClock(0.0)
    sleeper = _ThreadSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)
    rule = QuotaRule(
        rule_id="burst",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=20.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 per 20s.",
    )
    pol_unbounded = resolve_service_policy(
        PublisherServicePolicy(
            service_id="svc.unbounded",
            host_origins=("https://u.example",),
            operations=("observations",),
            recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=1),
            quotas=(rule,),
        ),
        provider_ids=("test_provider",),
    )
    pol_finite = _policy("svc.finite", max_in_flight=1, max_quota_wait_seconds=5.0)
    assert pol_unbounded.max_quota_wait_seconds is None

    sched = RequestScheduler(
        service_policies={"svc.unbounded": pol_unbounded, "svc.finite": pol_finite},
        default_policy=pol_finite,
        coordinator=coord,
        wait_budget=None,
        clock=clock,
        sleeper=sleeper,
    )
    assert sched._wait_budget is not None
    assert sched._wait_budget.limit_seconds is None

    def _complete(idx: int) -> str:
        with coord._cond:
            grant = next(iter(coord._active_grants.values()))
        coord.record_attempt_completed(grant, status_code=200, policy=pol_unbounded, now=clock.monotonic())
        return f"ok-{idx}"

    # 3 tasks on 1/20s -> 40s total waits (>30s), completes cleanly under unbounded budget
    outcomes = sched.run(
        [
            ScheduledTask(
                task_id=f"u-{i}",
                service_id="svc.unbounded",
                order_key=(i,),
                run=lambda i=i: _complete(i),
            )
            for i in range(3)
        ]
    )
    assert [o.value for o in outcomes] == ["ok-0", "ok-1", "ok-2"]
    assert all(o.quota_refused is None and o.error is None for o in outcomes)


def test_scheduler_debounces_burst_quota_wait_notices_and_cancels_cleanly(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _ThreadClock(0.0)
    sleeper = _ThreadSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)
    rule_a = QuotaRule(
        rule_id="ip_a",
        dimension=QuotaDimension.IP,
        max_attempts=2,
        period_seconds=12.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="2 per 12s.",
    )
    rule_b = QuotaRule(
        rule_id="ip_b",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=10.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 per 10s.",
    )
    pol_a = resolve_service_policy(
        PublisherServicePolicy(
            service_id="svc.burst_a",
            host_origins=("https://a.example",),
            operations=("observations",),
            recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=4),
            quotas=(rule_a,),
        ),
        provider_ids=("pa",),
    )
    pol_b = resolve_service_policy(
        PublisherServicePolicy(
            service_id="svc.burst_b",
            host_origins=("https://b.example",),
            operations=("observations",),
            recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=2),
            quotas=(rule_b,),
        ),
        provider_ids=("pb",),
    )
    sched = RequestScheduler(
        service_policies={"svc.burst_a": pol_a, "svc.burst_b": pol_b},
        default_policy=pol_a,
        coordinator=coord,
        wait_budget=None,
        clock=clock,
        sleeper=sleeper,
    )

    def _run_for(sid: str, pol: EffectiveServicePolicy, val: str) -> str:
        with coord._cond:
            grant = next(g for g in coord._active_grants.values() if g.service_id == sid)
        coord.record_attempt_completed(grant, status_code=200, policy=pol, now=clock.monotonic())
        return val

    # 6 tasks on svc.burst_a (2/12s) -> 3 cycles -> 2 pause episodes (not 1 per deferred task!)
    # plus 2 tasks on svc.burst_b (1/10s) -> 1 pause episode on svc.burst_b.
    tasks = [
        ScheduledTask(
            task_id=f"a-{i}",
            service_id="svc.burst_a",
            order_key=(0, i),
            run=lambda i=i: _run_for("svc.burst_a", pol_a, f"a-{i}"),
        )
        for i in range(6)
    ] + [
        ScheduledTask(
            task_id=f"b-{i}",
            service_id="svc.burst_b",
            order_key=(1, i),
            run=lambda i=i: _run_for("svc.burst_b", pol_b, f"b-{i}"),
        )
        for i in range(2)
    ]

    with caplog.at_level(logging.WARNING, logger="rivretrieve"):
        outcomes = sched.run(tasks)
    assert len(outcomes) == 8
    notices_a = [r for r in caplog.records if r.name == "rivretrieve.quota" and "svc.burst_a" in r.getMessage()]
    notices_b = [r for r in caplog.records if r.name == "rivretrieve.quota" and "svc.burst_b" in r.getMessage()]
    # 6 tasks at 2/12s = 2 pause episodes (tasks 2..5 hit first 12s pause; tasks 4..5 hit second 12s pause)
    assert len(notices_a) == 2
    assert len(notices_b) == 1

    # Cancellation during an unbounded deferred wait raises KeyboardInterrupt cleanly.
    cancel = threading.Event()
    sched2 = RequestScheduler(
        service_policies={"svc.burst_b": pol_b},
        default_policy=pol_b,
        coordinator=coord,
        wait_budget=None,
        clock=clock,
        sleeper=lambda secs: cancel.set(),
        cancel_event=cancel,
    )
    with pytest.raises(KeyboardInterrupt):
        sched2.run(
            [
                ScheduledTask(
                    task_id="c-0",
                    service_id="svc.burst_b",
                    order_key=(0,),
                    run=lambda: _run_for("svc.burst_b", pol_b, "ok"),
                ),
                ScheduledTask(
                    task_id="c-1",
                    service_id="svc.burst_b",
                    order_key=(1,),
                    run=lambda: _run_for("svc.burst_b", pol_b, "never"),
                ),
            ]
        )


def test_scheduler_falls_back_to_calling_thread_when_worker_threads_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts: list[str] = []

    def refuse_start(thread: threading.Thread) -> None:
        attempts.append(thread.name)
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refuse_start)

    calling_thread = threading.current_thread()
    clock = _ThreadClock(0.0)
    sleeper = _ThreadSleeper(clock)
    coord = ProcessQuotaCoordinator(clock=clock)
    rule_a = QuotaRule(
        rule_id="a_slow",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=20.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 req / 20s.",
    )
    pol_a = _policy("svc.a", quotas=(rule_a,), max_in_flight=1, max_quota_wait_seconds=120.0)
    pol_b = _policy("svc.b", max_in_flight=2, max_quota_wait_seconds=120.0)
    budget = CumulativeWaitBudget(limit_seconds=120.0, clock=clock)
    scheduler = RequestScheduler(
        service_policies={"svc.a": pol_a, "svc.b": pol_b},
        default_policy=pol_b,
        coordinator=coord,
        wait_budget=budget,
        clock=clock,
        sleeper=sleeper,
    )

    completion_order: list[str] = []
    seen_threads: list[threading.Thread] = []

    def make_task(task_id: str, service_id: str, idx: int) -> ScheduledTask[str]:
        def run() -> str:
            seen_threads.append(threading.current_thread())
            completion_order.append(task_id)
            return task_id

        return ScheduledTask(task_id=task_id, service_id=service_id, order_key=(idx,), run=run)

    outcomes = scheduler.run(
        [
            make_task("a-1", "svc.a", 0),
            make_task("a-2", "svc.a", 1),
            make_task("b-1", "svc.b", 2),
            make_task("b-2", "svc.b", 3),
        ]
    )
    assert [o.task_id for o in outcomes] == ["a-1", "a-2", "b-1", "b-2"]
    assert all(o.error is None and o.quota_refused is None for o in outcomes)
    assert completion_order.index("b-1") < completion_order.index("a-2")
    assert completion_order.index("b-2") < completion_order.index("a-2")
    assert seen_threads == [calling_thread] * 4
    assert len(attempts) == 1 and attempts[0].startswith("rivretrieve-sched")
    assert coord._active_grants == {}
    assert coord._service_state("svc.a").in_flight == 0
    assert coord._service_state("svc.b").in_flight == 0

    # Consumer-driven child submission and normal task exceptions still behave cleanly inline.
    attempts.clear()
    sched_child = RequestScheduler(
        service_policies={"svc.b": pol_b},
        default_policy=pol_b,
        coordinator=coord,
        wait_budget=CumulativeWaitBudget(limit_seconds=120.0, clock=clock),
        clock=clock,
        sleeper=sleeper,
    )
    child_threads: list[threading.Thread] = []

    def run_parent() -> str:
        child_threads.append(threading.current_thread())
        return "parent-ok"

    def run_child() -> str:
        child_threads.append(threading.current_thread())
        return "child-ok"

    def run_boom() -> str:
        raise RuntimeError("task boom")

    collected: dict[str, tuple[str | None, BaseException | None]] = {}
    for outcome in sched_child.iter_completed(
        [
            ScheduledTask(task_id="parent", service_id="svc.b", order_key=(0,), run=run_parent),
            ScheduledTask(task_id="boom", service_id="svc.b", order_key=(1,), run=run_boom),
        ]
    ):
        collected[outcome.task_id] = (outcome.value, outcome.error)
        if outcome.task_id == "parent":
            sched_child.submit(ScheduledTask(task_id="child", service_id="svc.b", order_key=(0, 0), run=run_child))
    assert collected["parent"] == ("parent-ok", None)
    assert collected["child"] == ("child-ok", None)
    assert isinstance(collected["boom"][1], RuntimeError)
    assert str(collected["boom"][1]) == "task boom"
    assert child_threads == [calling_thread, calling_thread]
    assert len(attempts) == 1
    assert coord._active_grants == {}
    assert coord._service_state("svc.b").in_flight == 0

    # KeyboardInterrupt raised inline propagates and releases all quota grants.
    sched_interrupt = RequestScheduler(
        service_policies={"svc.b": pol_b},
        default_policy=pol_b,
        coordinator=coord,
        wait_budget=CumulativeWaitBudget(limit_seconds=120.0, clock=clock),
        clock=clock,
        sleeper=sleeper,
    )

    def raise_interrupt() -> str:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        sched_interrupt.run([ScheduledTask(task_id="int-1", service_id="svc.b", order_key=(0,), run=raise_interrupt)])
    assert coord._active_grants == {}
    assert coord._service_state("svc.b").in_flight == 0


def test_scheduler_degrades_without_duplicate_execution_on_partial_thread_exhaustion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_start = threading.Thread.start
    attempts: list[str] = []

    def start_first_only(thread: threading.Thread) -> None:
        attempts.append(thread.name)
        if len(attempts) == 1:
            real_start(thread)
            return
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", start_first_only)

    calling_thread = threading.current_thread()
    coord = ProcessQuotaCoordinator()
    pol = _policy("svc.partial", max_in_flight=3)
    sched = RequestScheduler(
        service_policies={"svc.partial": pol},
        default_policy=pol,
        coordinator=coord,
        wait_budget=None,
    )

    proceed_0 = threading.Event()
    lock = threading.Lock()
    call_counts = {"t0": 0, "t1": 0, "t2": 0, "t3": 0}
    threads_seen: dict[str, threading.Thread] = {}

    def run_t0() -> str:
        with lock:
            call_counts["t0"] += 1
            threads_seen["t0"] = threading.current_thread()
        assert proceed_0.wait(timeout=2.0)
        return "t0"

    def run_t1() -> str:
        with lock:
            call_counts["t1"] += 1
            threads_seen["t1"] = threading.current_thread()
        proceed_0.set()
        return "t1"

    def make_tail(task_id: str) -> ScheduledTask[str]:
        def run() -> str:
            with lock:
                call_counts[task_id] += 1
                threads_seen[task_id] = threading.current_thread()
            return task_id

        idx = int(task_id[1:])
        return ScheduledTask(task_id=task_id, service_id="svc.partial", order_key=(idx,), run=run)

    try:
        outcomes = sched.run(
            [
                ScheduledTask(task_id="t0", service_id="svc.partial", order_key=(0,), run=run_t0),
                ScheduledTask(task_id="t1", service_id="svc.partial", order_key=(1,), run=run_t1),
                make_tail("t2"),
                make_tail("t3"),
            ]
        )
    finally:
        proceed_0.set()

    assert [o.value for o in outcomes] == ["t0", "t1", "t2", "t3"]
    assert all(o.error is None and o.quota_refused is None for o in outcomes)
    assert call_counts == {"t0": 1, "t1": 1, "t2": 1, "t3": 1}
    assert threads_seen["t0"] is not calling_thread
    assert threads_seen["t1"] is calling_thread
    assert len(attempts) == 2
    assert coord._active_grants == {}
    assert coord._service_state("svc.partial").in_flight == 0


def _make_auth_policy(
    *,
    service_id: str = "br_ana.hidroweb",
    max_in_flight: int = 2,
) -> EffectiveServicePolicy:
    decl = PublisherServicePolicy(
        service_id=service_id,
        host_origins=("https://www.ana.gov.br",),
        operations=("observations", "auth_exchange"),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=0.0,
            max_in_flight=max_in_flight,
            max_quota_wait_seconds=None,
            reason="Test credential exchange policy.",
        ),
    )
    return resolve_service_policy(decl, provider_ids=("br_ana",))


def test_scheduler_and_credential_exchange_401_refresh_does_not_deadlock() -> None:
    from rivretrieve._internal.authentication import (
        CredentialExchangeTransport,
        ExchangeSpec,
        ExchangeTokenCache,
    )
    from rivretrieve._internal.transport import CredentialHeader, HttpClient, SenderResponse

    policy = _make_auth_policy(max_in_flight=2)
    t2_ready = threading.Event()
    t3_ready = threading.Event()
    release_t2_t3 = threading.Event()
    wait_for_peers_on_acquire = False

    class _BarrierCoordinator(ProcessQuotaCoordinator):
        def acquire(self, *args: Any, **kwargs: Any) -> Any:
            if wait_for_peers_on_acquire:
                assert t2_ready.wait(timeout=2.0)
                assert t3_ready.wait(timeout=2.0)
                release_t2_t3.set()
            return super().acquire(*args, **kwargs)

    coord = _BarrierCoordinator()
    budget = CumulativeWaitBudget(limit_seconds=None)
    cache = ExchangeTokenCache()
    clock = _ThreadClock(10.0)
    cancel_event = threading.Event()
    origin = "https://www.ana.gov.br"
    spec = ExchangeSpec(
        exchange_url="https://www.ana.gov.br/oauth/v1",
        token_json_path=("items", "tokenautenticacao"),
        output_scheme="Bearer",
        lifetime_seconds=3600,
        refresh_after_seconds=3300,
        allowed_data_origin=origin,
    )

    state_lock = threading.Lock()
    current_in_flight = 0
    max_observed_in_flight = 0
    auth_calls = 0
    data_calls = 0
    old_token = "OLD-BEARER-TOKEN"
    new_token = "NEW-BEARER-TOKEN"

    def sender(request: TransportRequest, timeout: float) -> SenderResponse:
        nonlocal current_in_flight, max_observed_in_flight, auth_calls, data_calls
        with state_lock:
            current_in_flight += 1
            if current_in_flight > max_observed_in_flight:
                max_observed_in_flight = current_in_flight
        try:
            if request.url == spec.exchange_url:
                with state_lock:
                    auth_calls += 1
                    token = old_token if auth_calls == 1 else new_token
                body = f'{{"items":{{"tokenautenticacao":"{token}"}}}}'.encode()
                return SenderResponse(body, 200, "application/json")
            with state_lock:
                data_calls += 1
            auth_header = request.headers.get("Authorization", "")
            if auth_header == f"Bearer {old_token}":
                if data_calls == 1:
                    return SenderResponse(b'{"seed":true}', 200, "application/json")
                return SenderResponse(b"Unauthorized", 401, "text/plain")
            if auth_header == f"Bearer {new_token}":
                return SenderResponse(b'{"ok":true}', 200, "application/json")
            return SenderResponse(b"Forbidden", 403, "text/plain")
        finally:
            with state_lock:
                current_in_flight -= 1

    http_client = HttpClient(
        sender=sender,
        clock=clock,
        sleeper=lambda _: None,
        service_policy=policy,
        coordinator=coord,
        wait_budget=budget,
        cancel_event=cancel_event,
    )
    transport = CredentialExchangeTransport(
        http_client,
        (
            CredentialHeader("Identificador", "id-1", (origin,)),
            CredentialHeader("Senha", "pw-1", (origin,)),
        ),
        spec,
        clock,
        token_cache=cache,
    )
    data_req = TransportRequest(
        HttpMethod.GET,
        f"{origin}/hidrowebservice/data",
        headers={"Accept": "application/json"},
    )

    seed_resp = transport.send(data_req)
    assert seed_resp.status_code == 200
    assert auth_calls == 1
    wait_for_peers_on_acquire = True

    def run_t1() -> int:
        assert t2_ready.wait(timeout=2.0)
        return transport.send(data_req).status_code

    def run_peer(ready_event: threading.Event) -> int:
        ready_event.set()
        assert release_t2_t3.wait(timeout=2.0)
        return transport.send(data_req).status_code

    scheduler = RequestScheduler(
        service_policies={policy.service_id: policy},
        default_policy=policy,
        coordinator=coord,
        wait_budget=budget,
        cancel_event=cancel_event,
    )
    tasks = [
        ScheduledTask(task_id="t1", service_id=policy.service_id, order_key=(0,), run=run_t1),
        ScheduledTask(task_id="t2", service_id=policy.service_id, order_key=(1,), run=lambda: run_peer(t2_ready)),
        ScheduledTask(task_id="t3", service_id=policy.service_id, order_key=(2,), run=lambda: run_peer(t3_ready)),
    ]

    outcomes_box: list[tuple[Any, ...]] = []
    errors_box: list[BaseException] = []

    def runner() -> None:
        try:
            outcomes_box.append(scheduler.run(tasks))
        except BaseException as exc:
            errors_box.append(exc)

    run_thread = threading.Thread(target=runner, daemon=True)
    run_thread.start()
    try:
        run_thread.join(timeout=3.0)
        if run_thread.is_alive():
            cancel_event.set()
            release_t2_t3.set()
            run_thread.join(timeout=2.0)
            pytest.fail("Deadlock detected during 401 token refresh under RequestScheduler")
    finally:
        cancel_event.set()
        release_t2_t3.set()

    assert errors_box == []
    assert len(outcomes_box) == 1
    outcomes = outcomes_box[0]
    assert [o.value for o in outcomes] == [200, 200, 200]
    assert all(o.error is None and o.quota_refused is None for o in outcomes)
    assert auth_calls == 2
    assert max_observed_in_flight <= 2
    assert coord._active_grants == {}
    assert coord._service_state(policy.service_id).in_flight == 0


@pytest.mark.parametrize("max_in_flight", [1, 2])
def test_scheduler_and_credential_exchange_auth_retry_503_does_not_deadlock(max_in_flight: int) -> None:
    from rivretrieve._internal.authentication import (
        CredentialExchangeTransport,
        ExchangeSpec,
        ExchangeTokenCache,
    )
    from rivretrieve._internal.transport import CredentialHeader, HttpClient, SenderResponse

    policy = _make_auth_policy(max_in_flight=max_in_flight)
    coord = ProcessQuotaCoordinator()
    budget = CumulativeWaitBudget(limit_seconds=None)
    cache = ExchangeTokenCache()
    clock = _ThreadClock(10.0)
    cancel_event = threading.Event()
    origin = "https://www.ana.gov.br"
    spec = ExchangeSpec(
        exchange_url="https://www.ana.gov.br/oauth/v1",
        token_json_path=("items", "tokenautenticacao"),
        output_scheme="Bearer",
        lifetime_seconds=3600,
        refresh_after_seconds=3300,
        allowed_data_origin=origin,
    )

    state_lock = threading.Lock()
    current_in_flight = 0
    max_observed_in_flight = 0
    auth_attempts = 0
    token = "FRESH-BEARER-TOKEN"

    peer_ready_events = [threading.Event() for _ in range(max_in_flight)]
    release_peers = threading.Event()

    def retry_sleeper(seconds: float) -> None:
        for ev in peer_ready_events:
            ev.wait(timeout=2.0)
        release_peers.set()
        time.sleep(0.01)

    def sender(request: TransportRequest, timeout: float) -> SenderResponse:
        nonlocal current_in_flight, max_observed_in_flight, auth_attempts
        with state_lock:
            current_in_flight += 1
            if current_in_flight > max_observed_in_flight:
                max_observed_in_flight = current_in_flight
        try:
            if request.url == spec.exchange_url:
                with state_lock:
                    auth_attempts += 1
                    attempt_num = auth_attempts
                if attempt_num == 1:
                    return SenderResponse(b"Service Unavailable", 503, "text/plain")
                body = f'{{"items":{{"tokenautenticacao":"{token}"}}}}'.encode()
                return SenderResponse(body, 200, "application/json")
            if request.headers.get("Authorization") == f"Bearer {token}":
                return SenderResponse(b'{"ok":true}', 200, "application/json")
            return SenderResponse(b"Unauthorized", 401, "text/plain")
        finally:
            with state_lock:
                current_in_flight -= 1

    http_client = HttpClient(
        sender=sender,
        clock=clock,
        sleeper=retry_sleeper,
        service_policy=policy,
        coordinator=coord,
        wait_budget=budget,
        cancel_event=cancel_event,
    )
    transport = CredentialExchangeTransport(
        http_client,
        (
            CredentialHeader("Identificador", "id-1", (origin,)),
            CredentialHeader("Senha", "pw-1", (origin,)),
        ),
        spec,
        clock,
        token_cache=cache,
    )
    data_req = TransportRequest(
        HttpMethod.GET,
        f"{origin}/hidrowebservice/data",
        headers={"Accept": "application/json"},
    )

    def run_first() -> int:
        return transport.send(data_req).status_code

    def make_peer(idx: int, ready_event: threading.Event) -> ScheduledTask[int]:
        def run() -> int:
            ready_event.set()
            assert release_peers.wait(timeout=2.0)
            return transport.send(data_req).status_code

        return ScheduledTask(task_id=f"peer-{idx}", service_id=policy.service_id, order_key=(idx + 1,), run=run)

    scheduler = RequestScheduler(
        service_policies={policy.service_id: policy},
        default_policy=policy,
        coordinator=coord,
        wait_budget=budget,
        cancel_event=cancel_event,
    )
    tasks = [
        ScheduledTask(task_id="t0", service_id=policy.service_id, order_key=(0,), run=run_first),
        *(make_peer(idx, ev) for idx, ev in enumerate(peer_ready_events)),
    ]

    outcomes_box: list[tuple[Any, ...]] = []
    errors_box: list[BaseException] = []

    def runner() -> None:
        try:
            outcomes_box.append(scheduler.run(tasks))
        except BaseException as exc:
            errors_box.append(exc)

    run_thread = threading.Thread(target=runner, daemon=True)
    run_thread.start()
    try:
        run_thread.join(timeout=3.0)
        if run_thread.is_alive():
            cancel_event.set()
            release_peers.set()
            run_thread.join(timeout=2.0)
            pytest.fail(f"Deadlock detected during 503 auth retry with max_in_flight={max_in_flight}")
    finally:
        cancel_event.set()
        release_peers.set()

    assert errors_box == []
    assert len(outcomes_box) == 1
    outcomes = outcomes_box[0]
    assert [o.value for o in outcomes] == [200] * (max_in_flight + 1)
    assert all(o.error is None and o.quota_refused is None for o in outcomes)
    assert auth_attempts == 2
    assert max_observed_in_flight <= max_in_flight
    assert coord._active_grants == {}
    assert coord._service_state(policy.service_id).in_flight == 0


def test_credential_exchange_valid_cache_hit_keeps_pregranted_lease() -> None:
    from rivretrieve._internal.authentication import (
        CredentialExchangeTransport,
        ExchangeSpec,
        ExchangeTokenCache,
    )
    from rivretrieve._internal.quota import LeaseGrant, use_pregranted_lease
    from rivretrieve._internal.transport import CredentialHeader, HttpClient, SenderResponse

    class _CountingCoordinator(ProcessQuotaCoordinator):
        def __init__(self) -> None:
            super().__init__()
            self.acquire_calls = 0
            self.release_unused_calls = 0

        def acquire(self, *args: Any, **kwargs: Any) -> LeaseGrant:
            self.acquire_calls += 1
            return super().acquire(*args, **kwargs)

        def release_unused(self, grant: LeaseGrant) -> None:
            self.release_unused_calls += 1
            super().release_unused(grant)

    policy = _make_auth_policy(max_in_flight=1)
    coord = _CountingCoordinator()
    budget = CumulativeWaitBudget(limit_seconds=None)
    cache = ExchangeTokenCache()
    clock = _ThreadClock(10.0)
    origin = "https://www.ana.gov.br"
    spec = ExchangeSpec(
        exchange_url="https://www.ana.gov.br/oauth/v1",
        token_json_path=("items", "tokenautenticacao"),
        output_scheme="Bearer",
        lifetime_seconds=3600,
        refresh_after_seconds=3300,
        allowed_data_origin=origin,
    )

    def sender(request: TransportRequest, timeout: float) -> SenderResponse:
        if request.url == spec.exchange_url:
            return SenderResponse(b'{"items":{"tokenautenticacao":"CACHED-TOKEN"}}', 200, "application/json")
        return SenderResponse(b'{"ok":true}', 200, "application/json")

    http_client = HttpClient(
        sender=sender,
        clock=clock,
        sleeper=lambda _: None,
        service_policy=policy,
        coordinator=coord,
        wait_budget=budget,
    )
    transport = CredentialExchangeTransport(
        http_client,
        (
            CredentialHeader("Identificador", "id-1", (origin,)),
            CredentialHeader("Senha", "pw-1", (origin,)),
        ),
        spec,
        clock,
        token_cache=cache,
    )
    data_req = TransportRequest(
        HttpMethod.GET,
        f"{origin}/hidrowebservice/data",
        headers={"Accept": "application/json"},
    )

    assert transport.send(data_req).status_code == 200
    acquire_before = coord.acquire_calls

    grant = coord.try_acquire(policy, budget=budget)
    assert isinstance(grant, LeaseGrant)
    with use_pregranted_lease(grant, coordinator=coord) as holder:
        resp = transport.send(data_req)
        assert resp.status_code == 200
        assert holder.consumed is True

    assert coord.acquire_calls == acquire_before
    assert coord.release_unused_calls == 0
    assert coord._active_grants == {}
    assert coord._service_state(policy.service_id).in_flight == 0
