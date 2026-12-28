"""Public composition-boundary wiring for policy resolution, shared budgets, driver issues, and CLI recording."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery, record_observations
from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.driver.provenance import _source_failure_issue
from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    Payload,
    ProductConfig,
    ProductWindowDeclarations,
    ProviderConfig,
    RowsSchema,
    SourceCoordinates,
    StopConvention,
    Unit,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
)
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.quota import QuotaDiagnostics
from rivretrieve._internal.registry import ProviderRegistry
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
)
from rivretrieve._internal.request_policy import (
    AuthTier,
    ConstraintBasis,
    OperatingRecommendation,
    PolicyViolationError,
    PublisherServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRule,
    RequestPolicy,
)
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesWindow,
    SourceIdentity,
    SourceSeries,
    known,
    stable_id,
)
from rivretrieve._internal.transport import (
    HttpMethod,
    SenderResponse,
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
)


def _driver_config() -> ProviderConfig:
    return ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={
            ProductId("level"): ProductConfig(
                SourceCoordinates("WATER_LEVEL"),
                Unit.M,
                Daily(DayDefinition("00:00"), DailyLabelTime("00:00")),
            )
        },
    )


def _window_declarations() -> ProductWindowDeclarations:
    return ProductWindowDeclarations(
        {
            ProductId("level"): WindowDeclaration(
                WindowGranularity("date"),
                WindowRenderingVocabulary.DATE,
                StopConvention.INCLUSIVE,
            )
        }
    )


def test_source_failure_issue_formats_quota_wait_exceeded_and_quota_exhausted_without_secrets() -> None:
    req = TransportRequest(HttpMethod.GET, "https://api.example/data?station=01")
    diag_wait = QuotaDiagnostics(
        service_id="sample.svc",
        scope_label="sample.svc:account",
        reason="Quota rule 'burst' reached on sample.svc:account. Required wait 45.00s; remaining quota wait allowance 5.00s.",
        required_wait_seconds=45.0,
        remaining_wait_seconds=5.0,
        quota_wait_limit_seconds=5.0,
        reset_timing_known=True,
    )
    failure_wait = TransportFailure(
        req,
        TransportFailureReason.QUOTA_WAIT_EXCEEDED,
        0,
        category=TransportFailureCategory.HTTP_STATUS,
        quota_diagnostics=diag_wait,
    )
    issue_wait = _source_failure_issue(
        ProviderId("sample"),
        "01",
        ProductId("discharge"),
        failure_wait,
        (),
    )
    assert issue_wait.code == "source.request_failed"
    assert "45.00s" in issue_wait.message
    assert issue_wait.details["service_id"] == "sample.svc"
    assert issue_wait.details["required_wait_seconds"] == pytest.approx(45.0)
    assert issue_wait.details["reset_timing_known"] is True

    diag_exh = QuotaDiagnostics(
        service_id="sample.svc",
        scope_label="sample.svc:account",
        reason="Publisher returned HTTP 429 without Retry-After and reset timing is unknown.",
        required_wait_seconds=None,
        remaining_wait_seconds=10.0,
        quota_wait_limit_seconds=10.0,
        reset_timing_known=False,
    )
    failure_exh = TransportFailure(
        req,
        TransportFailureReason.QUOTA_EXHAUSTED,
        1,
        status_code=429,
        category=TransportFailureCategory.HTTP_STATUS,
        quota_diagnostics=diag_exh,
    )
    issue_exh = _source_failure_issue(
        ProviderId("sample"),
        "01",
        ProductId("discharge"),
        failure_exh,
        (),
    )
    assert "unknown" in issue_exh.message.lower()
    assert issue_exh.details["reset_timing_known"] is False


def test_public_fetch_and_fetch_by_provider_enforce_policy_before_network_and_share_wait_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    cfg = _driver_config()
    wd = _window_declarations()
    rule_shared = QuotaRule(
        rule_id="shared_burst",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=20.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 request per 20s on shared endpoint.",
    )
    pol_a = PublisherServicePolicy(
        service_id="shared.svc",
        host_origins=("https://shared.example",),
        operations=("observations",),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=0.0,
            max_in_flight=1,
            max_quota_wait_seconds=10.0,
            reason="Test policy A.",
        ),
        quotas=(rule_shared,),
        max_in_flight_restriction=(1, ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION, "Serial only.", ()),
    )

    class _StageModuleA:
        config = cfg
        window_declarations = wd
        observation_source = "live"

        class _Planner:
            def plan_lookups(self, needs: tuple[ConsumerNeed, ...], c: ProviderConfig) -> tuple[PlannedLookup, ...]:
                return ()

            def plan_observations(
                self,
                needs: tuple[ConsumerNeed, ...],
                lookups: Mapping[tuple[object, str, ProductId], LookupResolution],
                c: ProviderConfig,
            ) -> ObservationPlan:
                return ObservationPlan(
                    requests=tuple(
                        PlannedObservationRequest(
                            consumers=(need,),
                            request=TransportRequest(HttpMethod.GET, f"https://shared.example/pa/{need.station}"),
                            source_coordinates=SourceCoordinates("WATER_LEVEL"),
                            fetch_window=need.fetch_window,
                        )
                        for need in needs
                    )
                )

        request_planner = _Planner()

        @staticmethod
        def parse(payload: Payload, c: ProviderConfig) -> ParsedSeries:
            st, prod = payload.station_products[0]
            rows = pl.DataFrame(schema=RowsSchema.polars_schema)
            series_id = stable_id("xx_pa", str(st), "test-route", str(prod))
            definition = SourceSeries(
                series_id=series_id,
                provider_id="xx_pa",
                station_id=str(st),
                product_id=str(prod),
                identity=SourceIdentity(
                    namespace="test-route",
                    published_id=str(prod),
                    origin="mapping",
                    evidence=("authored-routing-contract",),
                ),
                facts=(
                    PhysicalFacts(
                        facts_id="test-facts-level",
                        quantity=known("stage", "authored-routing-contract"),
                        source_unit=known("m", "authored-routing-contract"),
                        normalized_unit="m",
                    ),
                ),
            )
            window = SeriesWindow(
                start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
                end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
            )
            outcome = RetrievalOutcome(
                outcome_id=series_id,
                series_id=series_id,
                station_id=str(st),
                product_id=str(prod),
                window=window,
                status=OutcomeStatus.EMPTY,
                facts_ids=("test-facts-level",),
                reason="empty response",
                retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
            return ParsedSeries(rows=rows, series=(definition,), inventories=(), outcomes=(outcome,))

    class _StageModuleB:
        config = cfg
        window_declarations = wd
        observation_source = "live"

        class _Planner:
            def plan_lookups(self, needs: tuple[ConsumerNeed, ...], c: ProviderConfig) -> tuple[PlannedLookup, ...]:
                return ()

            def plan_observations(
                self,
                needs: tuple[ConsumerNeed, ...],
                lookups: Mapping[tuple[object, str, ProductId], LookupResolution],
                c: ProviderConfig,
            ) -> ObservationPlan:
                return ObservationPlan(
                    requests=tuple(
                        PlannedObservationRequest(
                            consumers=(need,),
                            request=TransportRequest(HttpMethod.GET, f"https://shared.example/pb/{need.station}"),
                            source_coordinates=SourceCoordinates("WATER_LEVEL"),
                            fetch_window=need.fetch_window,
                        )
                        for need in needs
                    )
                )

        request_planner = _Planner()

        @staticmethod
        def parse(payload: Payload, c: ProviderConfig) -> ParsedSeries:
            rows = pl.DataFrame(schema=RowsSchema.polars_schema)
            return ParsedSeries(rows=rows, series=(), inventories=(), outcomes=())

    def _stub_artifact(pid: str) -> PackagedCatalogArtifact:
        return replace(
            stub_packaged_catalogue_artifact(pid),
            source_descriptions=SourceDescriptions(
                provider_id=pid,
                descriptions=(
                    SourceDescription(
                        product_id="level",
                        identity=SourceIdentity(
                            namespace="test-route",
                            published_id="level",
                            origin="mapping",
                            evidence=("authored-routing-contract",),
                        ),
                        facts=(
                            PhysicalFacts(
                                facts_id="test-facts-level",
                                quantity=known("stage", "authored-routing-contract"),
                                source_unit=known("m", "authored-routing-contract"),
                                normalized_unit="m",
                            ),
                        ),
                    ),
                ),
            ),
        )

    reg = ProviderRegistry()
    reg.register(
        "xx_pa",
        _stub_artifact("xx_pa"),
        engine_provider_module=_StageModuleA,  # type: ignore[arg-type]
        service_policies=(pol_a,),
    )
    reg.register(
        "xx_pb",
        _stub_artifact("xx_pb"),
        engine_provider_module=_StageModuleB,  # type: ignore[arg-type]
        service_policies=(pol_a,),
    )

    monkeypatch.setattr(discovery, "_ensure_default_providers_registered", lambda: None)
    monkeypatch.setattr(discovery, "_registry", reg)
    monkeypatch.setattr(discovery, "_provider_lookup", reg.get)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path))

    sel_a = discovery.find(provider="xx_pa", station="station-1", quantity="stage")
    sel_both = discovery.find(station="station-1", quantity="stage")

    # Policy violation must raise BEFORE creating transports or contacting network
    with pytest.raises(PolicyViolationError, match="max_in_flight"):
        rr.fetch(sel_a, start="2026-01-01", end="2026-01-02", policy=RequestPolicy(max_in_flight=4))

    # Track HttpClient construction inside discovery using a wrapped _RealHttpClient sender
    sent_urls: list[str] = []

    def fake_sender(req: object, timeout: float) -> SenderResponse:
        sent_urls.append(req.url)
        return SenderResponse(b"ok", 200, "text/plain")

    RealClient = discovery._RealHttpClient
    monkeypatch.setattr(
        discovery,
        "_RealHttpClient",
        lambda **kw: RealClient(sender=fake_sender, **kw),
    )
    monkeypatch.setattr(discovery, "HttpClient", discovery._RealHttpClient)

    # Multi-provider fetch_by_provider shares ONE CumulativeWaitBudget across xx_pa and xx_pb
    # Shared service "shared.svc" allows 1 request per 20s; with max_quota_wait=0,
    # xx_pa succeeds (1 request) and xx_pb immediately hits QUOTA_WAIT_EXCEEDED without sending!
    res = rr.fetch_by_provider(
        sel_both,
        start="2026-01-01",
        end="2026-01-02",
        max_quota_wait=0.0,
        on_issue="ignore",
    )
    assert len(sent_urls) == 1
    assert any(o.status is OutcomeStatus.EMPTY for o in res["xx_pa"].outcomes)
    assert any(o.status is OutcomeStatus.FAILED for o in res["xx_pb"].outcomes)
    assert any(
        issue.code == "source.request_failed" and issue.details.get("failure_reason") == "quota_wait_exceeded"
        for issue in res["xx_pb"].issues
    )


def test_record_observations_threads_max_quota_wait_cli_and_api(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_args: list[tuple[float | None, RequestPolicy | None, object]] = []

    monkeypatch.setattr(
        record_observations,
        "record_observations",
        lambda provider_id, stations, products, start, end, out_dir, name, credentials=(), transport=None, *, variants=(), max_quota_wait=None, policy=None, wait_budget=None, credential_names=None: (
            captured_args.append((max_quota_wait, policy, wait_budget)) or ()
        ),
    )

    # Check argument parser accepts --max-quota-wait cleanly and passes float value
    class _FakeStage:
        pass

    from rivretrieve._internal.providers.registration import DeclaredProvider, ProviderDeclaration

    manifested = DeclaredProvider(
        provider_id=ProviderId("xx_cli"),
        declaration=ProviderDeclaration(
            catalogue=Path(tmp_path / "cat"),
            observations=LiveStages(stages=_FakeStage),  # type: ignore[arg-type]
            service_policies=(),
        ),
    )
    monkeypatch.setattr(record_observations, "load_manifest", lambda ids: (manifested,))
    rc = record_observations.main(
        [
            "--provider",
            "xx_cli",
            "--station",
            "S1",
            "--product",
            "discharge",
            "--start",
            "2026-01-01",
            "--end",
            "2026-01-02",
            "--out-dir",
            str(tmp_path),
            "--name",
            "rec",
            "--max-quota-wait",
            "120",
        ]
    )
    assert rc == 0
    assert len(captured_args) == 1
    assert captured_args[0][:2] == (120.0, None)
    assert getattr(captured_args[0][2], "limit_seconds", None) == 120.0

    # CLI accepts --max-quota-wait inf / unbounded and defaults to unbounded (None)
    for cli_extra, expected_arg, expected_limit in (
        ([], None, None),
        (["--max-quota-wait", "inf"], math.inf, None),
        (["--max-quota-wait", "unbounded"], math.inf, None),
    ):
        captured_args.clear()
        rc2 = record_observations.main(
            [
                "--provider",
                "xx_cli",
                "--station",
                "S1",
                "--product",
                "discharge",
                "--start",
                "2026-01-01",
                "--end",
                "2026-01-02",
                "--out-dir",
                str(tmp_path),
                "--name",
                "rec",
                *cli_extra,
            ]
        )
        assert rc2 == 0
        assert len(captured_args) == 1
        if expected_arg is None:
            assert captured_args[0][0] is None
        else:
            assert math.isinf(captured_args[0][0])  # type: ignore[arg-type]
        assert getattr(captured_args[0][2], "limit_seconds", "missing") is expected_limit

    with pytest.raises(SystemExit):
        record_observations.main(
            [
                "--provider",
                "xx_cli",
                "--station",
                "S1",
                "--product",
                "discharge",
                "--start",
                "2026-01-01",
                "--end",
                "2026-01-02",
                "--out-dir",
                str(tmp_path),
                "--name",
                "rec",
                "--max-quota-wait",
                "-5",
            ]
        )


def test_public_entry_points_default_unbounded_and_math_inf_overrides_and_bundle_manifest_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stub_packaged_catalogue_artifact: Callable[..., PackagedCatalogArtifact],
) -> None:
    from rivretrieve._internal import bulk
    from rivretrieve._internal.request_policy import RateLimitFeedbackSpec, ServicePolicyOverride

    cfg = _driver_config()
    wd = _window_declarations()
    rule_a = QuotaRule(
        rule_id="ip_a",
        dimension=QuotaDimension.IP,
        max_attempts=1,
        period_seconds=20.0,
        accounting=QuotaAccountingKind.ROLLING_WINDOW,
        basis=ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        reason="1 per 20s.",
    )
    pol_a = PublisherServicePolicy(
        service_id="svc.pub_a",
        host_origins=("https://puba.example",),
        operations=("observations",),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=0.0,
            max_in_flight=1,
            max_quota_wait_seconds=5.0,
            reason="Finite recommendation.",
        ),
        quotas=(rule_a,),
    )
    pol_b = PublisherServicePolicy(
        service_id="svc.pub_b",
        host_origins=("https://pubb.example",),
        operations=("observations",),
        recommendations=OperatingRecommendation(
            minimum_interval_seconds=0.0,
            max_in_flight=1,
            reason="Default unbounded recommendation.",
        ),
        rate_limit_feedback=RateLimitFeedbackSpec(
            auth_tiers=(AuthTier.ALL,),
            reset_timing_known=False,
        ),
    )

    def _make_stage(host_prefix: str, pid: str, *, return_429: bool = False) -> type:
        class _Stage:
            config = cfg
            window_declarations = wd
            observation_source = "live"

            class _Planner:
                def plan_lookups(self, needs: tuple[ConsumerNeed, ...], c: ProviderConfig) -> tuple[PlannedLookup, ...]:
                    return ()

                def plan_observations(
                    self,
                    needs: tuple[ConsumerNeed, ...],
                    lookups: Mapping[tuple[object, str, ProductId], LookupResolution],
                    c: ProviderConfig,
                ) -> ObservationPlan:
                    reqs = []
                    for need in needs:
                        reqs.append(
                            PlannedObservationRequest(
                                consumers=(need,),
                                request=TransportRequest(
                                    HttpMethod.GET, f"https://{host_prefix}.example/{need.station}/1"
                                ),
                                source_coordinates=SourceCoordinates("WATER_LEVEL"),
                                fetch_window=need.fetch_window,
                            )
                        )
                        if host_prefix == "puba":
                            reqs.append(
                                PlannedObservationRequest(
                                    consumers=(need,),
                                    request=TransportRequest(
                                        HttpMethod.GET, f"https://{host_prefix}.example/{need.station}/2"
                                    ),
                                    source_coordinates=SourceCoordinates("WATER_LEVEL"),
                                    fetch_window=need.fetch_window,
                                )
                            )
                    return ObservationPlan(requests=tuple(reqs))

            request_planner = _Planner()

            @staticmethod
            def parse(payload: Payload, c: ProviderConfig) -> ParsedSeries:
                st, prod = payload.station_products[0]
                rows = pl.DataFrame(schema=RowsSchema.polars_schema)
                series_id = stable_id(pid, str(st), "test-route", str(prod))
                definition = SourceSeries(
                    series_id=series_id,
                    provider_id=pid,
                    station_id=str(st),
                    product_id=str(prod),
                    identity=SourceIdentity(
                        namespace="test-route",
                        published_id=str(prod),
                        origin="mapping",
                        evidence=("authored-routing-contract",),
                    ),
                    facts=(
                        PhysicalFacts(
                            facts_id="test-facts-level",
                            quantity=known("stage", "authored-routing-contract"),
                            source_unit=known("m", "authored-routing-contract"),
                            normalized_unit="m",
                        ),
                    ),
                )
                window = SeriesWindow(
                    start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
                    end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
                )
                outcome = RetrievalOutcome(
                    outcome_id=series_id,
                    series_id=series_id,
                    station_id=str(st),
                    product_id=str(prod),
                    window=window,
                    status=OutcomeStatus.EMPTY,
                    facts_ids=("test-facts-level",),
                    reason="empty response",
                    retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
                )
                return ParsedSeries(rows=rows, series=(definition,), inventories=(), outcomes=(outcome,))

        return _Stage

    def _stub_artifact(pid: str) -> PackagedCatalogArtifact:
        return replace(
            stub_packaged_catalogue_artifact(pid),
            source_descriptions=SourceDescriptions(
                provider_id=pid,
                descriptions=(
                    SourceDescription(
                        product_id="level",
                        identity=SourceIdentity(
                            namespace="test-route",
                            published_id="level",
                            origin="mapping",
                            evidence=("authored-routing-contract",),
                        ),
                        facts=(
                            PhysicalFacts(
                                facts_id="test-facts-level",
                                quantity=known("stage", "authored-routing-contract"),
                                source_unit=known("m", "authored-routing-contract"),
                                normalized_unit="m",
                            ),
                        ),
                    ),
                ),
            ),
        )

    reg = ProviderRegistry()
    reg.register(
        "xx_ua", _stub_artifact("xx_ua"), engine_provider_module=_make_stage("puba", "xx_ua"), service_policies=(pol_a,)
    )  # type: ignore[arg-type]
    reg.register(
        "xx_ub", _stub_artifact("xx_ub"), engine_provider_module=_make_stage("pubb", "xx_ub"), service_policies=(pol_b,)
    )  # type: ignore[arg-type]

    monkeypatch.setattr(discovery, "_ensure_default_providers_registered", lambda: None)
    monkeypatch.setattr(discovery, "_registry", reg)
    monkeypatch.setattr(discovery, "_provider_lookup", reg.get)
    monkeypatch.setattr(bulk, "_ensure_default_providers_registered", lambda: None)
    monkeypatch.setattr(bulk, "_registry", reg)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    seen_budgets: list[float | None] = []
    RealClient = discovery._RealHttpClient

    def _capture_client(**kw: object) -> object:
        wb = kw.get("wait_budget")
        if wb is not None:
            seen_budgets.append(getattr(wb, "limit_seconds", "missing"))  # type: ignore[arg-type]
        return RealClient(
            sender=lambda req, timeout: (
                SenderResponse(b"exhausted", 429, "text/plain")
                if "pubb.example" in req.url
                else SenderResponse(b"ok", 200, "text/plain")
            ),
            **kw,  # type: ignore[arg-type]
        )

    monkeypatch.setattr(discovery, "_RealHttpClient", _capture_client)
    monkeypatch.setattr(discovery, "HttpClient", discovery._RealHttpClient)

    sel_b = discovery.find(provider="xx_ub", station="station-1", quantity="stage")
    sel_both = discovery.find(station="station-1", quantity="stage")

    # 1) Default unbounded fetch -> wait_budget.limit_seconds is None; 429 without Retry-After fails fast
    #    with QUOTA_EXHAUSTED, None limit/remaining, and strict JSON bundle + cache manifest succeed!
    res_b = rr.fetch(sel_b, start="2026-01-01", end="2026-01-02", cache="reuse", on_issue="ignore")
    assert seen_budgets == [None]
    exh_issues = [i for i in res_b.issues if (i.details or {}).get("failure_reason") == "quota_exhausted"]
    assert len(exh_issues) == 1
    assert exh_issues[0].details["quota_wait_limit_seconds"] is None
    assert exh_issues[0].details["remaining_wait_seconds"] is None

    bundle_bytes = rr.to_bundle(res_b)
    assert isinstance(bundle_bytes, bytes) and len(bundle_bytes) > 0
    restored = rr.from_bundle(bundle_bytes)
    assert restored.issues[0].details["quota_wait_limit_seconds"] is None
    assert restored.issues[0].details["remaining_wait_seconds"] is None

    manifest_files = list((tmp_path / "cache" / "xx_ub").rglob("manifest.json"))
    assert manifest_files
    parsed_manifest = json.loads(
        manifest_files[0].read_text(encoding="utf-8"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c))
    )
    assert parsed_manifest["issues"]

    # 2) Raw max_quota_wait=math.inf overrides finite env, RequestPolicy, and ServicePolicyOverride back to None
    seen_budgets.clear()
    monkeypatch.setenv("RIVRETRIEVE_MAX_QUOTA_WAIT", "5")
    rr.fetch(
        sel_b,
        start="2026-01-01",
        end="2026-01-02",
        policy=RequestPolicy(
            max_quota_wait=3.0,
            services={"svc.pub_b": ServicePolicyOverride(max_quota_wait=2.0)},
        ),
        max_quota_wait=math.inf,
        on_issue="ignore",
    )
    assert seen_budgets == [None]

    # 3) Multi-provider fetch_by_provider where one service overrides to math.inf and another is finite -> shared budget is None
    seen_budgets.clear()
    rr.fetch_by_provider(
        sel_both,
        start="2026-01-01",
        end="2026-01-02",
        policy=RequestPolicy(
            services={"svc.pub_b": ServicePolicyOverride(max_quota_wait=math.inf)},
        ),
        on_issue="ignore",
    )
    assert seen_budgets == [None, None]

    # 4) Finite cap via RequestPolicy triggers QUOTA_WAIT_EXCEEDED naming max_quota_wait while preserving sibling result
    from rivretrieve._internal.quota import process_quota_coordinator

    process_quota_coordinator().clear()
    sel_a = discovery.find(provider="xx_ua", quantity="stage")
    res_a = rr.fetch(
        sel_a,
        start="2026-01-01",
        end="2026-01-02",
        policy=RequestPolicy(max_quota_wait=0.0),
        on_issue="ignore",
    )
    assert any(o.status is OutcomeStatus.EMPTY for o in res_a.outcomes)
    assert any(o.status is OutcomeStatus.FAILED for o in res_a.outcomes)
    qwe = [i for i in res_a.issues if (i.details or {}).get("failure_reason") == "quota_wait_exceeded"]
    assert qwe
    assert "max_quota_wait" in qwe[0].message
