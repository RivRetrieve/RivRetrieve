"""Public composition-boundary wiring for policy resolution, shared budgets, driver issues, and CLI recording."""

from __future__ import annotations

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
from rivretrieve._internal.driver import _source_failure_issue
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
        lambda provider_id, stations, products, start, end, out_dir, name, credentials=(), transport=None, *, variants=(), max_quota_wait=None, policy=None, wait_budget=None: (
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
