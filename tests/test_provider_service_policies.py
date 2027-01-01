"""Source-independent tests for per-provider service policies, restrictions, routing, and concurrent execution."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.driver as driver_module
from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    Instant,
    ObservationRequest,
    Payload,
    ProductConfig,
    ProductWindowDeclarations,
    ProviderConfig,
    RenderedWindow,
    RequestedWindow,
    RowsSchema,
    SourceCoordinates,
    StopConvention,
    Unit,
    WindowDeclaration,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
    _make_fetch_window,
)
from rivretrieve._internal.observations import ObservationProvenance, ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.providers.ar_ina.plugin import PLUGIN as AR_INA_PLUGIN
from rivretrieve._internal.providers.ar_ina.series import source_series as ar_ina_series
from rivretrieve._internal.providers.ee_est.config import EstModelCoordinates, FHydroseireCoordinates
from rivretrieve._internal.providers.ee_est.plugin import PLUGIN as EE_EST_PLUGIN
from rivretrieve._internal.providers.no_nve.plugin import PLUGIN as NO_NVE_PLUGIN
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.providers.si_arso.config import SiArsoAmpCoordinates, SiArsoArchiveCoordinates
from rivretrieve._internal.providers.si_arso.plugin import PLUGIN as SI_ARSO_PLUGIN
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    ResolvedLookup,
    execute_planned_acquisition,
)
from rivretrieve._internal.request_policy import (
    AccountQuotaAllowance,
    AuthTier,
    EffectiveServicePolicy,
    OperatingRecommendation,
    PolicyViolationError,
    PublisherServicePolicy,
    RequestPolicy,
    ServicePolicyOverride,
    resolve_service_policy,
)
from rivretrieve._internal.source_series import (
    ClippingAxis,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    known,
)
from rivretrieve._internal.transport import HttpClient, HttpMethod, TransportRequest, TransportResponse


def _utc(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)


def test_builtin_providers_all_registered_in_rr_policy() -> None:
    effective = rr.policy()
    assert effective.services
    assert all(isinstance(service, EffectiveServicePolicy) for service in effective.services)
    for service in effective.services:
        assert service.service_id
        assert service.host_origins
        assert service.operations
        assert service.provider_ids

    covered_providers = {pid for service in effective.services for pid in service.provider_ids}
    assert covered_providers == set(BUILTIN_PROVIDER_IDS)
    assert len(covered_providers) == 50

    df = effective.to_polars()
    assert not df.is_empty()
    df_providers = {pid for row_pids in df["providers"].to_list() for pid in row_pids.split(",")}
    assert df_providers == set(BUILTIN_PROVIDER_IDS)

    ca_services = {svc.service_id for svc in rr.policy("ca_eccc").services}
    assert ca_services == {"ca_eccc.hydat", "ca_eccc.msc_geomet"}


@pytest.mark.parametrize(
    ("provider_id", "service_id", "override"),
    [
        ("ch_foen", "ch_foen.bafu_graphql", ServicePolicyOverride(page_size=10_001)),
        ("br_ana", "br_ana.hidroweb", ServicePolicyOverride(request_window_days=367)),
        ("de_sh", "de_sh.opendata", ServicePolicyOverride(minimum_interval_seconds=5.0)),
        ("ee_est", "ee_est.keskkonnaandmed", ServicePolicyOverride(page_size=20_001)),
        ("es_aca", "es_aca.socrata", ServicePolicyOverride(minimum_interval_seconds=0.5)),
        ("fi_syke", "fi_syke.odata", ServicePolicyOverride(page_size=501)),
        ("fr_hubeau", "fr_hubeau.api", ServicePolicyOverride(page_size=20_001)),
        ("it_lombardia", "it_lombardia.socrata", ServicePolicyOverride(minimum_interval_seconds=0.5)),
        ("pe_senamhi", "pe_senamhi.api", ServicePolicyOverride(minimum_interval_seconds=0.5)),
        ("pe_senamhi", "pe_senamhi.api", ServicePolicyOverride(max_in_flight=2)),
        ("us_usgs", "us_usgs.waterdata", ServicePolicyOverride(page_size=50_001)),
    ],
)
def test_hard_service_restrictions_reject_weakening_overrides(
    provider_id: str,
    service_id: str,
    override: ServicePolicyOverride,
) -> None:
    with pytest.raises(PolicyViolationError):
        rr.policy(provider_id, policy=RequestPolicy(services={service_id: override}))


def test_account_quota_allowance_permitted_only_where_declared() -> None:
    usgs_policy = rr.policy(
        "us_usgs",
        auth_tier=AuthTier.KEYED,
        policy=RequestPolicy(
            account_allowances=(
                AccountQuotaAllowance(
                    service_id="us_usgs.waterdata",
                    rule_id="keyed_hourly",
                    max_attempts=5_000,
                    period_seconds=3600.0,
                    reason="Agency-issued higher API key limit.",
                ),
            )
        ),
    )
    keyed_rule = next(q for q in usgs_policy.services[0].quotas if q.rule_id == "keyed_hourly")
    assert keyed_rule.max_attempts == 5_000
    assert keyed_rule.account_allowance_applied is True

    with pytest.raises(PolicyViolationError):
        rr.policy(
            "ch_foen",
            policy=RequestPolicy(
                account_allowances=(
                    AccountQuotaAllowance(
                        service_id="ch_foen.bafu_graphql",
                        rule_id="ip_5min",
                        max_attempts=2_000,
                        period_seconds=300.0,
                        reason="Unsupported IP allowance override.",
                    ),
                )
            ),
        )

    with pytest.raises(PolicyViolationError):
        rr.policy(
            "lt_lhmt",
            policy=RequestPolicy(
                account_allowances=(
                    AccountQuotaAllowance(
                        service_id="lt_lhmt.meteo_lt",
                        rule_id="ip_minute",
                        max_attempts=600,
                        period_seconds=60.0,
                        reason="Unsupported IP allowance override.",
                    ),
                )
            ),
        )


def test_multi_service_providers_route_plans_by_service_id() -> None:
    assert isinstance(EE_EST_PLUGIN.observations, LiveStages)
    ee_stages = EE_EST_PLUGIN.observations.stages
    estmodel_product = next(
        pid for pid, cfg in ee_stages.config.products.items() if isinstance(cfg.coordinates.value, EstModelCoordinates)
    )
    kesk_product = next(
        pid
        for pid, cfg in ee_stages.config.products.items()
        if isinstance(cfg.coordinates.value, FHydroseireCoordinates)
    )
    ee_bounds = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2024, 1, 2, 23, 59, 59)),
    )
    ee_interval = RequestedInterval(datetime(2024, 1, 1), datetime(2024, 1, 2, 23, 59, 59))
    ee_needs = (
        ConsumerNeed(
            station="SJ0001",
            product=estmodel_product,
            scope=SeriesScope(provider_ids=("ee_est",), station_ids=("SJ0001",), product_ids=(str(estmodel_product),)),
            known_series=(),
            interval=ee_interval,
            window=SeriesWindow(start=ee_interval.start, end=ee_interval.end),
            fetch_window=ee_bounds,
            rendered=(RenderedWindow("2024", "2024", ee_bounds),),
        ),
        ConsumerNeed(
            station="SJ0001",
            product=kesk_product,
            scope=SeriesScope(provider_ids=("ee_est",), station_ids=("SJ0001",), product_ids=(str(kesk_product),)),
            known_series=(),
            interval=ee_interval,
            window=SeriesWindow(start=ee_interval.start, end=ee_interval.end),
            fetch_window=ee_bounds,
            rendered=(RenderedWindow("2024-01-01", "2024-01-02", ee_bounds),),
        ),
    )
    ee_lookups = ee_stages.request_planner.plan_lookups(ee_needs, ee_stages.config)
    assert ee_lookups
    assert all(lk.service_id == "ee_est.keskkonnaandmed" for lk in ee_lookups)
    ee_plan = ee_stages.request_planner.plan_observations(
        ee_needs,
        {(ee_lookups[0].key, "SJ0001", kesk_product): ResolvedLookup(value=(1001,), acquisition_id="lk-1")},
        ee_stages.config,
    )
    assert {req.service_id for req in ee_plan.requests} == {"ee_est.estmodel", "ee_est.keskkonnaandmed"}

    assert isinstance(SI_ARSO_PLUGIN.observations, LiveStages)
    si_stages = SI_ARSO_PLUGIN.observations.stages
    hidarhiv_product = next(
        pid
        for pid, cfg in si_stages.config.products.items()
        if isinstance(cfg.coordinates.value, SiArsoArchiveCoordinates)
    )
    amp_product = next(
        pid for pid, cfg in si_stages.config.products.items() if isinstance(cfg.coordinates.value, SiArsoAmpCoordinates)
    )
    si_needs = (
        ConsumerNeed(
            station="1060",
            product=hidarhiv_product,
            scope=SeriesScope(provider_ids=("si_arso",), station_ids=("1060",), product_ids=(str(hidarhiv_product),)),
            known_series=(),
            interval=ee_interval,
            window=SeriesWindow(start=ee_interval.start, end=ee_interval.end),
            fetch_window=ee_bounds,
            rendered=(RenderedWindow("2024", "2024", ee_bounds),),
        ),
        ConsumerNeed(
            station="1060",
            product=amp_product,
            scope=SeriesScope(provider_ids=("si_arso",), station_ids=("1060",), product_ids=(str(amp_product),)),
            known_series=(),
            interval=ee_interval,
            window=SeriesWindow(start=ee_interval.start, end=ee_interval.end),
            fetch_window=ee_bounds,
            rendered=(RenderedWindow("2024-01-01", "2024-01-02", ee_bounds),),
        ),
    )
    si_plan = si_stages.request_planner.plan_observations(si_needs, {}, si_stages.config)
    assert {req.service_id for req in si_plan.requests} == {"si_arso.hidarhiv", "si_arso.amp"}


def test_no_nve_retries_post_http_503_because_observations_are_replay_safe() -> None:
    assert isinstance(NO_NVE_PLUGIN.observations, LiveStages)
    stages = NO_NVE_PLUGIN.observations.stages
    post_attempts = 0

    def sender(request: TransportRequest, timeout_seconds: float) -> tuple[bytes, int, str]:
        nonlocal post_attempts
        del timeout_seconds
        if request.method is HttpMethod.GET:
            station = str((request.params or {})["StationId"])
            doc = {
                "itemCount": 1,
                "data": [
                    {
                        "stationId": station,
                        "parameter": 1001,
                        "versionNo": 0,
                        "unit": "m³/s",
                        "resolutionList": [{"resTime": 1440, "method": "Mean"}],
                    }
                ],
            }
            return json.dumps(doc).encode("utf-8"), 200, "application/json"
        post_attempts += 1
        if post_attempts == 1:
            return b"unavailable", 503, "text/plain"
        obs_doc = {
            "data": [
                {
                    "stationId": station,
                    "stationName": f"Station {station}",
                    "parameter": 1001,
                    "parameterName": "Vannføring",
                    "parameterNameEng": "Discharge",
                    "method": "Mean",
                    "unit": "m³/s",
                    "serieVersionNo": 0,
                    "observationCount": 1,
                    "observations": [
                        {
                            "time": "2026-01-01T11:00:00Z",
                            "value": value,
                            "correction": 0,
                            "quality": 2,
                        }
                    ],
                }
                for station, value in (("2.11.0", 12.5), ("2.12.0", 24.0))
            ]
        }
        return json.dumps(obs_doc).encode("utf-8"), 200, "application/json"

    req = ObservationRequest(
        ProviderId("no_nve"),
        ("2.11.0", "2.12.0"),
        (ProductId("discharge_daily_mean"),),
        RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2026, 1, 1, 23, 59, 59)),
        ),
    )
    client = HttpClient(sender=sender, sleeper=lambda _: None)
    result = driver_module.drive(
        req,
        stages,
        provenance=ObservationProvenance(source="NVE", provider_id=ProviderId("no_nve")),
        transport=client,
        receipts=ReceiptMode.OMIT,
    )
    assert post_attempts == 2
    assert sorted(result.canonical_rows["value"].to_list()) == [12.5, 24.0]
    assert [o.status for o in result.outcomes] == [OutcomeStatus.SUCCESS, OutcomeStatus.SUCCESS]


def test_ar_ina_optional_lookup_failure_emits_warning_while_observations_succeed() -> None:
    assert isinstance(AR_INA_PLUGIN.observations, LiveStages)
    stages = AR_INA_PLUGIN.observations.stages
    known_series = ar_ina_series(
        "8",
        "discharge_daily_mean",
        published_series_id=26605,
        origin="catalogue",
        identity_evidence="synthetic:catalogue",
    )

    def handler(request: TransportRequest) -> TransportResponse:
        if request.url.endswith("/series"):
            return TransportResponse(
                content=b"service unavailable",
                status_code=503,
                retrieved_at=_utc(2026, 1, 3),
                content_type="text/plain",
                url=request.url,
                request_parameters=request.params,
            )
        obs = [
            {
                "id": 501,
                "series_id": 26605,
                "timestart": "2024-01-01T03:00:00.000Z",
                "timeend": "2024-01-02T03:00:00.000Z",
                "valor": 839.95,
            }
        ]
        return TransportResponse(
            content=json.dumps(obs).encode("utf-8"),
            status_code=200,
            retrieved_at=_utc(2026, 1, 3),
            content_type="application/json",
            url=request.url,
            request_parameters=request.params,
        )

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            return handler(request)

    req = ObservationRequest(
        ProviderId("ar_ina"),
        ("8",),
        (ProductId("discharge_daily_mean"),),
        RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2024, 1, 2)),
        ),
        known_series=(known_series,),
    )
    result = driver_module.drive(
        req,
        stages,
        provenance=ObservationProvenance(source="INA", provider_id=ProviderId("ar_ina")),
        transport=_Transport(),
    )
    assert [o.status for o in result.outcomes] == [OutcomeStatus.SUCCESS]
    assert result.canonical_rows["value"].to_list() == [839.95]
    warnings = [issue for issue in result.issues if issue.code == "source.annotation_unavailable"]
    assert len(warnings) == 1
    assert warnings[0].severity == "warning"


def test_out_of_order_concurrent_completion_preserves_deterministic_merge_order() -> None:
    product = ProductId("level")
    provider_id = ProviderId("concurrent_merge")
    coords = SourceCoordinates("level")
    provider_config = ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={product: ProductConfig(coords, Unit.M, Instant())},
    )
    decls = ProductWindowDeclarations(
        {
            product: WindowDeclaration(
                WindowGranularity("date"), WindowRenderingVocabulary.DATE, StopConvention.INCLUSIVE
            )
        }
    )
    bounds = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2026, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2026, 1, 2)),
    )
    interval = RequestedInterval(datetime(2026, 1, 1), datetime(2026, 1, 2))
    stations = ("s1", "s2", "s3")
    needs = tuple(
        ConsumerNeed(
            station=station,
            product=product,
            scope=SeriesScope(provider_ids=(str(provider_id),), station_ids=(station,), product_ids=("level",)),
            known_series=(),
            interval=interval,
            window=SeriesWindow(start=interval.start, end=interval.end),
            fetch_window=bounds,
            rendered=(RenderedWindow("2026-01-01", "2026-01-02", bounds),),
        )
        for station in stations
    )

    class _Planner:
        def plan_lookups(self, needs: tuple[ConsumerNeed, ...], config: ProviderConfig) -> tuple[PlannedLookup, ...]:
            del needs, config
            return ()

        def plan_observations(
            self,
            needs: tuple[ConsumerNeed, ...],
            lookups: Mapping[object, object],
            config: ProviderConfig,
        ) -> ObservationPlan:
            del lookups, config
            return ObservationPlan(
                requests=tuple(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=TransportRequest(HttpMethod.GET, f"https://example.invalid/{need.station}"),
                        source_coordinates=coords,
                        fetch_window=need.fetch_window,
                        service_id="concurrent_merge.api",
                    )
                    for need in needs
                )
            )

    s2_s3_done = threading.Event()
    finished_lock = threading.Lock()
    fast_finished = 0
    completion_order: list[str] = []

    class _OutOfOrderTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            nonlocal fast_finished
            station = request.url.rsplit("/", 1)[-1]
            if station == "s1":
                assert s2_s3_done.wait(timeout=5.0)
            else:
                with finished_lock:
                    fast_finished += 1
                    if fast_finished == 2:
                        s2_s3_done.set()
            with finished_lock:
                completion_order.append(station)
            value = {"s1": 1.0, "s2": 2.0, "s3": 3.0}[station]
            return TransportResponse(
                content=json.dumps({"station": station, "value": value}).encode("utf-8"),
                status_code=200,
                retrieved_at=_utc(2026, 1, 2),
                content_type="application/json",
                url=request.url,
                request_parameters={},
            )

    policy_decl = PublisherServicePolicy(
        service_id="concurrent_merge.api",
        host_origins=("https://example.invalid",),
        operations=("observations",),
        recommendations=OperatingRecommendation(minimum_interval_seconds=0.0, max_in_flight=3),
    )
    serial_policy = resolve_service_policy(
        policy_decl,
        provider_ids=(str(provider_id),),
        auth_tier=AuthTier.PUBLIC,
        caller_policy=RequestPolicy(max_in_flight=1),
    )
    concurrent_policy = resolve_service_policy(
        policy_decl,
        provider_ids=(str(provider_id),),
        auth_tier=AuthTier.PUBLIC,
    )

    class _SerialTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            station = request.url.rsplit("/", 1)[-1]
            value = {"s1": 1.0, "s2": 2.0, "s3": 3.0}[station]
            return TransportResponse(
                content=json.dumps({"station": station, "value": value}).encode("utf-8"),
                status_code=200,
                retrieved_at=_utc(2026, 1, 2),
                content_type="application/json",
                url=request.url,
                request_parameters={},
            )

    planner = _Planner()
    serial_acq = execute_planned_acquisition(
        planner,
        needs,
        provider_config,
        _SerialTransport(),
        service_policies={"concurrent_merge.api": serial_policy},
        default_service_id="concurrent_merge.api",
    )
    concurrent_acq = execute_planned_acquisition(
        planner,
        needs,
        provider_config,
        _OutOfOrderTransport(),
        service_policies={"concurrent_merge.api": concurrent_policy},
        default_service_id="concurrent_merge.api",
    )

    assert completion_order[-1] == "s1"
    assert [payload.station_products for payload in concurrent_acq.value] == [
        payload.station_products for payload in serial_acq.value
    ]
    assert [call.url for call in concurrent_acq.calls] == [call.url for call in serial_acq.calls]

    class _Stages:
        observation_source = "live"
        config = provider_config
        window_declarations = decls
        request_planner = planner

        @staticmethod
        def parse(payload: Payload, cfg: ProviderConfig) -> ParsedSeries:
            del cfg
            doc = json.loads(payload.content.decode("utf-8"))
            station = doc["station"]
            val = float(doc["value"])
            s_id = f"{station}:level"
            fact = PhysicalFacts(
                facts_id=f"{s_id}:facts",
                quantity=known("stage", "test"),
                source_unit=known("m", "test"),
                normalized_unit="m",
                frequency=known("PT15M", "test"),
                clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
            )
            series_def = SourceSeries(
                series_id=s_id,
                provider_id=str(provider_id),
                station_id=station,
                product_id="level",
                identity=SourceIdentity(namespace="test", published_id=s_id, origin="response", evidence=("test",)),
                facts=(fact,),
            )
            win = SeriesWindow(
                start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
                end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
            )
            return ParsedSeries(
                rows=pl.DataFrame(
                    {
                        "station_id": [station],
                        "product_id": ["level"],
                        "time": [datetime(2026, 1, 1, 12)],
                        "value": [val],
                        "time_zone": ["+00:00"],
                        "series_id": [s_id],
                        "facts_id": [fact.facts_id],
                        "source_unit": ["m"],
                    },
                    schema=RowsSchema.polars_schema,
                ),
                series=(series_def,),
                inventories=(
                    InventorySnapshot(
                        snapshot_id=f"inv:{station}",
                        scope=SeriesScope(
                            provider_ids=(str(provider_id),), station_ids=(station,), product_ids=("level",)
                        ),
                        members=(s_id,),
                        completeness=InventoryCompleteness.COMPLETE,
                        access="test",
                        origin="response",
                        window=win,
                        evidence=("test",),
                    ),
                ),
                outcomes=(
                    RetrievalOutcome(
                        outcome_id=f"out:{station}",
                        series_id=s_id,
                        station_id=station,
                        product_id="level",
                        window=win,
                        status=OutcomeStatus.SUCCESS,
                        facts_ids=(fact.facts_id,),
                    ),
                ),
            )

    drive_req = ObservationRequest(
        provider_id,
        stations,
        (product,),
        RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2026, 1, 2)),
        ),
    )
    serial_res = driver_module.drive(
        drive_req,
        _Stages(),
        provenance=ObservationProvenance(source="test", provider_id=provider_id),
        transport=_SerialTransport(),
        service_policies={"concurrent_merge.api": serial_policy},
    )
    # Reset completion barrier and counter before running the concurrent drive test.
    fast_finished = 0
    s2_s3_done.clear()
    concurrent_res = driver_module.drive(
        drive_req,
        _Stages(),
        provenance=ObservationProvenance(source="test", provider_id=provider_id),
        transport=_OutOfOrderTransport(),
        service_policies={"concurrent_merge.api": concurrent_policy},
    )
    pl_testing.assert_frame_equal(concurrent_res.canonical_rows, serial_res.canonical_rows)
    assert [
        (o.series_id, o.station_id, o.product_id, o.window, o.status, o.facts_ids) for o in concurrent_res.outcomes
    ] == [(o.series_id, o.station_id, o.product_id, o.window, o.status, o.facts_ids) for o in serial_res.outcomes]
    assert all(len(o.calls) == 1 for o in concurrent_res.outcomes)


def test_us_usgs_anonymous_policy_uses_conservative_recommendations(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("USGS_API_KEY", raising=False)
    anon = rr.policy("us_usgs").services[0]
    assert anon.auth_tier is AuthTier.ANONYMOUS
    assert anon.max_in_flight == 1
    assert anon.minimum_interval_seconds == 0.5
    assert "anonymous" in (anon.settings["max_in_flight"].reason or "").lower()

    monkeypatch.setenv("USGS_API_KEY", "test-key")
    keyed = rr.policy("us_usgs").services[0]
    assert keyed.auth_tier is AuthTier.KEYED
    assert keyed.max_in_flight == 4
    assert keyed.minimum_interval_seconds == 0.1


def test_caller_tightened_request_window_days_chunks_capped_span_windows() -> None:
    product = ProductId("level")
    provider_id = ProviderId("tight_win")
    coords = SourceCoordinates("level")
    provider_config = ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={product: ProductConfig(coords, Unit.M, Instant())},
    )
    decls = ProductWindowDeclarations(
        {
            product: WindowDeclaration(
                WindowGranularity("capped-span"),
                WindowRenderingVocabulary.DATE,
                StopConvention.INCLUSIVE,
                365,
                fetch_padding=timedelta(0),
            )
        }
    )
    service_decl = PublisherServicePolicy(
        service_id="tight_win.api",
        host_origins=("https://example.invalid",),
        operations=("observations",),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=0.0,
            max_in_flight=1,
            request_window_days=365,
        ),
    )
    tight_policy = resolve_service_policy(
        service_decl,
        provider_ids=(str(provider_id),),
        caller_policy=RequestPolicy(request_window_days=3),
    )
    rendered_spans: list[tuple[str, str | None]] = []

    class _Planner:
        def plan_lookups(self, needs: tuple[ConsumerNeed, ...], cfg: ProviderConfig) -> tuple[PlannedLookup, ...]:
            del needs, cfg
            return ()

        def plan_observations(
            self,
            needs: tuple[ConsumerNeed, ...],
            lookups: Mapping[object, ResolvedLookup],
            cfg: ProviderConfig,
        ) -> ObservationPlan:
            del lookups, cfg
            requests = []
            for need in needs:
                for rw in need.rendered:
                    rendered_spans.append((rw.start, rw.stop))
                    assert rw.bounds is not None
                    requests.append(
                        PlannedObservationRequest(
                            consumers=(need,),
                            request=TransportRequest(
                                HttpMethod.GET,
                                "https://example.invalid/obs",
                                params={"start": rw.start, "stop": rw.stop or ""},
                            ),
                            source_coordinates=coords,
                            fetch_window=rw.bounds,
                            service_id="tight_win.api",
                        )
                    )
            return ObservationPlan(requests=tuple(requests))

    class _Stages:
        config = provider_config
        window_declarations = decls
        request_planner = _Planner()

        @staticmethod
        def parse(payload: Payload, cfg: ProviderConfig) -> ParsedSeries:
            del cfg
            station = payload.station_products[0][0]
            fact = PhysicalFacts(
                facts_id=f"{station}:level:facts",
                quantity=known("stage", "test"),
                source_unit=known("m", "test"),
                normalized_unit="m",
                frequency=known("PT15M", "test"),
                clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
            )
            series_def = SourceSeries(
                series_id=f"{station}:level",
                provider_id=str(provider_id),
                station_id=station,
                product_id="level",
                identity=SourceIdentity(
                    namespace="test",
                    published_id=f"{station}:level",
                    origin="response",
                    evidence=("test",),
                ),
                facts=(fact,),
            )
            return ParsedSeries(
                rows=pl.DataFrame(schema=RowsSchema.polars_schema),
                series=(series_def,),
                inventories=(),
                outcomes=(),
            )

    class _EmptyTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content=b"{}",
                status_code=200,
                retrieved_at=_utc(2026, 1, 8),
                content_type="application/json",
                url=request.url,
                request_parameters=request.params,
            )

    req = ObservationRequest(
        provider_id,
        ("s1",),
        (product,),
        RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2026, 1, 7, 23, 59, 59)),
        ),
    )
    driver_module.drive(
        req,
        _Stages(),
        provenance=ObservationProvenance(source="test", provider_id=provider_id),
        transport=_EmptyTransport(),
        service_policies={"tight_win.api": tight_policy},
    )
    assert rendered_spans == [
        ("2026-01-01", "2026-01-03"),
        ("2026-01-04", "2026-01-06"),
        ("2026-01-07", "2026-01-07"),
    ]


def test_execute_planned_acquisition_strips_interpreted_lookup_payload_when_retain_bytes_false() -> None:
    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.source_series import TimeAxis

    product = ProductId("level")
    provider_id = ProviderId("lookup_omit")
    coords = SourceCoordinates("meta")
    cfg = ProviderConfig(zone=ZoneValue("+00:00"), products={product: ProductConfig(coords, Unit.M, Instant())})
    start = datetime(2026, 1, 1)
    end = datetime(2026, 1, 1, 23, 59, 59)
    fw = _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))
    need = ConsumerNeed(
        station="s1",
        product=product,
        scope=SeriesScope(provider_ids=(str(provider_id),), station_ids=("s1",), product_ids=("level",)),
        known_series=(),
        interval=RequestedInterval(start, end, axis=TimeAxis.NATIVE),
        window=SeriesWindow(start=start, end=end),
        fetch_window=fw,
        rendered=(RenderedWindow("2026-01-01", "2026-01-01", fw),),
    )

    def _interpret(payload: Payload, _cfg: ProviderConfig) -> ParsedSeries:
        fact = PhysicalFacts(
            facts_id="s1:level:facts",
            quantity=known("stage", "test"),
            source_unit=known("m", "test"),
            normalized_unit="m",
            frequency=known("PT15M", "test"),
            clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        )
        s_def = SourceSeries(
            series_id="s1:level",
            provider_id=str(provider_id),
            station_id="s1",
            product_id="level",
            identity=SourceIdentity(namespace="test", published_id="s1:level", origin="response", evidence=("test",)),
            facts=(fact,),
        )
        return ParsedSeries(
            rows=pl.DataFrame(schema=RowsSchema.polars_schema),
            series=(s_def,),
            inventories=(),
            outcomes=(),
        )

    class _LookupPlanner:
        def plan_lookups(self, needs: tuple[ConsumerNeed, ...], _cfg: ProviderConfig) -> tuple[PlannedLookup, ...]:
            return (
                PlannedLookup(
                    key=("meta", "s1"),
                    consumers=needs,
                    request=TransportRequest(HttpMethod.GET, "https://example.invalid/meta"),
                    source_coordinates=coords,
                    fetch_window=fw,
                    service_id="lookup_omit.api",
                    emit_payload=True,
                    interpret_payload=_interpret,
                ),
            )

        def plan_observations(
            self,
            needs: tuple[ConsumerNeed, ...],
            lookups: Mapping[object, ResolvedLookup],
            _cfg: ProviderConfig,
        ) -> ObservationPlan:
            del needs, lookups
            return ObservationPlan()

    class _Transport:
        def send(self, request: TransportRequest) -> TransportResponse:
            return TransportResponse(
                content=b'{"station": "s1"}',
                status_code=200,
                retrieved_at=_utc(2026, 1, 2),
                content_type="application/json",
                url=request.url,
                request_parameters={},
            )

    acq = execute_planned_acquisition(_LookupPlanner(), (need,), cfg, _Transport(), retain_bytes=False)
    assert len(acq.value) == 1
    assert acq.value[0].content == b""
    assert len(acq.interpretations) == 1


def test_default_service_policy_recommendations_do_not_undercut_declared_product_windows() -> None:
    from rivretrieve._internal.engine import WindowGranularity
    from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
    from rivretrieve._internal.providers.plugin import load_all_provider_plugins
    from rivretrieve._internal.providers.registration import LiveStages

    for plugin in load_all_provider_plugins(BUILTIN_PROVIDER_IDS, eager_stages=True):
        obs = plugin.observations
        if not isinstance(obs, LiveStages):
            continue
        decls = obs.stages.window_declarations.products
        for sp in plugin.service_policies:
            for tier_rec in (sp.recommendations, sp.anonymous_recommendations):
                if tier_rec is None:
                    continue
                for prod, wd in decls.items():
                    if wd.granularity == WindowGranularity("capped-span") and wd.size is not None:
                        assert tier_rec.request_window_days is None or tier_rec.request_window_days >= wd.size, (
                            plugin.provider_id,
                            sp.service_id,
                            prod,
                            tier_rec.request_window_days,
                            wd.size,
                        )
                    if wd.granularity == WindowGranularity("n-year-chunk") and wd.size is not None:
                        assert tier_rec.request_window_years is None or tier_rec.request_window_years >= wd.size, (
                            plugin.provider_id,
                            sp.service_id,
                            prod,
                            tier_rec.request_window_years,
                            wd.size,
                        )


def test_ie_opw_service_policy_uses_overridable_sequential_recommendation() -> None:
    effective = rr.policy("ie_opw")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "ie_opw.hydro_data"
    assert svc.host_origins == ("https://waterlevel.ie",)
    assert svc.operations == ("observations",)
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1
    assert "waterlevel@opw.ie" in (svc.notes or "")

    relaxed = rr.policy(
        "ie_opw",
        policy=RequestPolicy(
            services={"ie_opw.hydro_data": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=2)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.5
    assert relaxed.services[0].max_in_flight == 2


def test_de_pegelonline_service_policy_uses_overridable_recommendation() -> None:
    effective = rr.policy("de_pegelonline")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "de_pegelonline.rest_v2"
    assert svc.host_origins == ("https://www.pegelonline.wsv.de",)
    assert svc.operations == ("observations",)
    assert svc.minimum_interval_seconds == 0.25
    assert svc.max_in_flight == 2
    assert "31-day" in (svc.notes or "")

    relaxed = rr.policy(
        "de_pegelonline",
        policy=RequestPolicy(
            services={"de_pegelonline.rest_v2": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=1)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.5
    assert relaxed.services[0].max_in_flight == 1


def test_lv_lvgmc_service_policy_uses_overridable_recommendation() -> None:
    effective = rr.policy("lv_lvgmc")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "lv_lvgmc.datagovlv_ckan"
    assert svc.host_origins == ("https://data.gov.lv",)
    assert svc.operations == ("observations",)
    assert svc.minimum_interval_seconds == 0.25
    assert svc.max_in_flight == 2
    assert "32,000" in (svc.notes or "")
    assert "365-day" in (svc.notes or "")

    relaxed = rr.policy(
        "lv_lvgmc",
        policy=RequestPolicy(
            services={"lv_lvgmc.datagovlv_ckan": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=1)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.5
    assert relaxed.services[0].max_in_flight == 1


def test_nl_rws_service_policy_uses_overridable_sequential_recommendation() -> None:
    effective = rr.policy("nl_rws")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "nl_rws.ddapi20"
    assert svc.host_origins == ("https://ddapi20-waterwebservices.rijkswaterstaat.nl",)
    assert svc.operations == ("observations",)
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1
    assert svc.request_window_days is None
    assert "no numeric rate limit" in (svc.notes or "")

    relaxed = rr.policy(
        "nl_rws",
        policy=RequestPolicy(
            services={"nl_rws.ddapi20": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=2)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.5
    assert relaxed.services[0].max_in_flight == 2


def test_it_arpae_service_policy_declares_three_overridable_services() -> None:
    effective = rr.policy("it_arpae")
    by_id = {svc.service_id: svc for svc in effective.services}
    assert set(by_id) == {"it_arpae.eve_rest", "it_arpae.dati_simc", "it_arpae.rt_data"}
    assert by_id["it_arpae.eve_rest"].host_origins == ("https://apps.arpae.it",)
    assert by_id["it_arpae.dati_simc"].host_origins == ("https://dati-simc.arpae.it",)
    assert by_id["it_arpae.rt_data"].host_origins == ("https://simc.arpae.it",)
    assert by_id["it_arpae.eve_rest"].minimum_interval_seconds == 0.25
    assert by_id["it_arpae.eve_rest"].max_in_flight == 2

    relaxed = rr.policy(
        "it_arpae",
        policy=RequestPolicy(
            services={"it_arpae.eve_rest": ServicePolicyOverride(minimum_interval_seconds=0.1, max_in_flight=4)}
        ),
    )
    relaxed_by_id = {svc.service_id: svc for svc in relaxed.services}
    assert relaxed_by_id["it_arpae.eve_rest"].minimum_interval_seconds == 0.1
    assert relaxed_by_id["it_arpae.eve_rest"].max_in_flight == 4


def test_ar_snih_service_policy_uses_overridable_recommendation() -> None:
    effective = rr.policy("ar_snih")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "ar_snih.portal"
    assert svc.host_origins == ("https://snih.hidricosargentina.gob.ar",)
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 0.5
    assert svc.max_in_flight == 2
    assert svc.request_window_days is None
    assert "no numeric rate limit" in (svc.notes or "")

    relaxed = rr.policy(
        "ar_snih",
        policy=RequestPolicy(
            services={"ar_snih.portal": ServicePolicyOverride(minimum_interval_seconds=0.25, max_in_flight=4)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.25
    assert relaxed.services[0].max_in_flight == 4


def test_it_piemonte_service_policy_declares_three_overridable_services() -> None:
    effective = rr.policy("it_piemonte")
    by_id = {svc.service_id: svc for svc in effective.services}
    assert set(by_id) == {
        "it_piemonte.meteoidro",
        "it_piemonte.rischi_naturali",
        "it_piemonte.webgis_flora",
    }
    assert by_id["it_piemonte.meteoidro"].host_origins == ("https://utility.arpa.piemonte.it",)
    assert by_id["it_piemonte.rischi_naturali"].host_origins == ("https://www.arpa.piemonte.it",)
    assert by_id["it_piemonte.webgis_flora"].host_origins == ("https://webgis.arpa.piemonte.it",)
    assert by_id["it_piemonte.meteoidro"].minimum_interval_seconds == 0.25
    assert by_id["it_piemonte.meteoidro"].max_in_flight == 2

    relaxed = rr.policy(
        "it_piemonte",
        policy=RequestPolicy(
            services={"it_piemonte.meteoidro": ServicePolicyOverride(minimum_interval_seconds=0.1, max_in_flight=4)}
        ),
    )
    relaxed_by_id = {svc.service_id: svc for svc in relaxed.services}
    assert relaxed_by_id["it_piemonte.meteoidro"].minimum_interval_seconds == 0.1
    assert relaxed_by_id["it_piemonte.meteoidro"].max_in_flight == 4


def test_bg_nimh_service_policy_uses_overridable_recommendation() -> None:
    effective = rr.policy("bg_nimh")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "bg_nimh.opendata"
    assert svc.host_origins == ("https://info.meteo.bg",)
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 0.25
    assert svc.max_in_flight == 2
    assert svc.request_window_days is None
    assert "no numeric rate limit" in (svc.notes or "")

    relaxed = rr.policy(
        "bg_nimh",
        policy=RequestPolicy(
            services={"bg_nimh.opendata": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=4)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.5
    assert relaxed.services[0].max_in_flight == 4


def test_de_bw_service_policy_uses_overridable_recommendation() -> None:
    effective = rr.policy("de_bw")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "de_bw.udo"
    assert svc.host_origins == ("https://umweltdaten.lubw.baden-wuerttemberg.de",)
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1
    assert svc.timeout_seconds == 60.0
    assert svc.request_window_days is None
    assert "no numeric rate limit" in (svc.notes or "")

    relaxed = rr.policy(
        "de_bw",
        policy=RequestPolicy(
            services={"de_bw.udo": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=2)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.5
    assert relaxed.services[0].max_in_flight == 2


def test_de_rlp_service_policy_uses_overridable_recommendation() -> None:
    effective = rr.policy("de_rlp")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "de_rlp.restdienste"
    assert svc.host_origins == ("https://restdienste.rlp-umwelt.de",)
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1
    assert svc.timeout_seconds == 60.0
    assert svc.request_window_days is None
    assert "no numeric rate limit" in (svc.notes or "")

    relaxed = rr.policy(
        "de_rlp",
        policy=RequestPolicy(
            services={"de_rlp.restdienste": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=2)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.5
    assert relaxed.services[0].max_in_flight == 2


def test_de_sh_service_policies_split_hsi_recommendation_and_opendata_crawl_delay() -> None:
    effective = rr.policy("de_sh")
    assert [svc.service_id for svc in effective.services] == ["de_sh.hsi", "de_sh.opendata"]
    by_id = {svc.service_id: svc for svc in effective.services}

    hsi = by_id["de_sh.hsi"]
    assert hsi.host_origins == ("https://hsi-sh.de",)
    assert hsi.operations == ("observations",)
    assert hsi.minimum_interval_seconds == 1.0
    assert hsi.max_in_flight == 1
    assert hsi.timeout_seconds == 60.0
    assert "no numeric rate limit" in (hsi.notes or "")

    opendata = by_id["de_sh.opendata"]
    assert opendata.host_origins == ("https://opendata.schleswig-holstein.de",)
    assert opendata.operations == ("catalogue_capture",)
    assert opendata.minimum_interval_seconds == 10.5
    assert opendata.max_in_flight == 1

    relaxed = rr.policy(
        "de_sh",
        policy=RequestPolicy(
            services={"de_sh.hsi": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=2)}
        ),
    )
    relaxed_hsi = next(svc for svc in relaxed.services if svc.service_id == "de_sh.hsi")
    assert relaxed_hsi.minimum_interval_seconds == 0.5
    assert relaxed_hsi.max_in_flight == 2


def test_il_iwa_service_policy_uses_overridable_recommendation() -> None:
    effective = rr.policy("il_iwa")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "il_iwa.data_gov_il"
    assert svc.host_origins == ("https://data.gov.il",)
    assert svc.operations == ("observations", "lookup", "catalogue_capture")
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1
    assert svc.timeout_seconds == 60.0
    assert svc.page_size == 10_000
    assert svc.batch_size == 25
    assert "no numeric rate limit" in (svc.notes or "")

    relaxed = rr.policy(
        "il_iwa",
        policy=RequestPolicy(
            services={
                "il_iwa.data_gov_il": ServicePolicyOverride(
                    minimum_interval_seconds=0.5,
                    max_in_flight=2,
                    timeout_seconds=90.0,
                    page_size=5_000,
                    batch_size=50,
                )
            }
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.5
    assert relaxed.services[0].max_in_flight == 2
    assert relaxed.services[0].timeout_seconds == 90.0
    assert relaxed.services[0].page_size == 5_000
    assert relaxed.services[0].batch_size == 50


def test_it_bolzano_service_policy_uses_overridable_recommendation() -> None:
    effective = rr.policy("it_bolzano")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "it_bolzano.meteo_v1"
    assert svc.host_origins == ("https://geoservices.buergernetz.bz.it",)
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 0.25
    assert svc.max_in_flight == 2
    assert svc.request_window_days is None
    assert "no numeric rate limit" in (svc.notes or "")

    relaxed = rr.policy(
        "it_bolzano",
        policy=RequestPolicy(
            services={"it_bolzano.meteo_v1": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=4)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.5
    assert relaxed.services[0].max_in_flight == 4


def test_it_sir_service_policy_uses_overridable_recommendation() -> None:
    effective = rr.policy("it_sir")
    by_id = {svc.service_id: svc for svc in effective.services}
    assert set(by_id) == {"it_sir.portal", "it_sir.geoserver"}

    portal = by_id["it_sir.portal"]
    assert portal.host_origins == ("https://www.sir.toscana.it",)
    assert portal.operations == ("observations", "catalogue_capture")
    assert portal.minimum_interval_seconds == 1.25
    assert portal.max_in_flight == 1
    assert portal.request_window_days is None
    assert "no numeric rate limit" in (portal.notes or "")

    geoserver = by_id["it_sir.geoserver"]
    assert geoserver.host_origins == ("https://geo.sir.toscana.it",)
    assert geoserver.operations == ("catalogue_capture",)
    assert geoserver.minimum_interval_seconds == 1.25
    assert geoserver.max_in_flight == 1

    relaxed = rr.policy(
        "it_sir",
        policy=RequestPolicy(
            services={"it_sir.portal": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=2)}
        ),
    )
    relaxed_portal = next(svc for svc in relaxed.services if svc.service_id == "it_sir.portal")
    assert relaxed_portal.minimum_interval_seconds == 0.5
    assert relaxed_portal.max_in_flight == 2


def test_se_smhi_service_policy_uses_overridable_sequential_recommendation() -> None:
    effective = rr.policy("se_smhi")
    assert len(effective.services) == 1
    svc = effective.services[0]
    assert svc.service_id == "se_smhi.hydroobs"
    assert svc.host_origins == ("https://opendata-download-hydroobs.smhi.se",)
    assert svc.operations == ("observations", "catalogue_capture")
    assert svc.minimum_interval_seconds == 1.0
    assert svc.max_in_flight == 1
    assert svc.timeout_seconds == 60.0
    assert svc.request_window_days is None
    assert "no numeric rate limit" in (svc.notes or "")

    relaxed = rr.policy(
        "se_smhi",
        policy=RequestPolicy(
            services={"se_smhi.hydroobs": ServicePolicyOverride(minimum_interval_seconds=0.25, max_in_flight=2)}
        ),
    )
    assert relaxed.services[0].minimum_interval_seconds == 0.25
    assert relaxed.services[0].max_in_flight == 2
