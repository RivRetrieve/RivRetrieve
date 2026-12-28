"""Finite requested selectors cannot disappear behind a successful sibling."""

import warnings
from dataclasses import replace
from datetime import datetime, timedelta

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
from rivretrieve._internal.engine import (
    Instant,
    SourceCallOrigin,
    StopConvention,
    UnknownOriginFact,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
)
from rivretrieve._internal.issues import Issue, IssuePolicyError
from rivretrieve._internal.request_planning import (
    LookupFailureOutcome,
    LookupFailureResult,
    ObservationPlan,
    PlannedLookup,
)
from rivretrieve._internal.source_series import (
    ClippingAxis,
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    stable_id,
)
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import HttpMethod, TransportRequest
from tests._synthetic import (
    DEFAULT_RETRIEVED_AT,
    ScriptedTransport,
    SyntheticCatalogueSpec,
    SyntheticObservationRow,
    SyntheticProductSpec,
    SyntheticProviderFixture,
    SyntheticRequestPlanner,
    SyntheticSeriesSpec,
    SyntheticStationSpec,
    build_live_stages,
    daily_discharge_product,
    forbidden_transport,
    http_failure,
    live_hydro_spec,
    synthetic_json_document,
    synthetic_series_payload,
)


def _versioned_spec(provider_id: str = "zz_versions") -> SyntheticCatalogueSpec:
    product = daily_discharge_product(
        source_unit="m3/s",
        time_zone="+00:00",
        namespace=f"{provider_id}.version",
        published_id="1",
    )
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        name="Synthetic Versioned Agency",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=(product,),
        series=tuple(
            SyntheticSeriesSpec(
                station_id="S1",
                product_id="discharge_daily_mean",
                published_id=version,
                variant=version,
                namespace=f"{provider_id}.version",
                origin="catalogue",
            )
            for version in ("1", "2", "3")
        ),
    )


def _ten_min_multi_product_spec(provider_id: str = "zz_tenmin") -> SyntheticCatalogueSpec:
    window = WindowDeclaration(
        granularity=WindowGranularity("capped-span"),
        size=365,
        rendering=WindowRenderingVocabulary.ISO_INSTANT,
        stop_convention=StopConvention.INCLUSIVE,
    )
    products = (
        SyntheticProductSpec(
            product_id="discharge_10min_mean",
            quantity="discharge",
            frequency="PT10M",
            statistic="mean",
            temporal_support="10_minutes",
            time_zone="+00:00",
            source_unit="m3/s",
            native_coordinate="Q",
            published_id="10MinMittel",
            variant="10MinMittel",
            clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
            semantics=Instant(),
            window=window,
            acquisition_axis=TimeAxis.UTC,
        ),
        SyntheticProductSpec(
            product_id="stage_10min_mean",
            quantity="stage",
            frequency="PT10M",
            statistic="mean",
            temporal_support="10_minutes",
            time_zone="+00:00",
            source_unit="m",
            native_coordinate="W",
            published_id="10MinMittel",
            variant="10MinMittel",
            clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
            semantics=Instant(),
            window=window,
            acquisition_axis=TimeAxis.UTC,
        ),
        SyntheticProductSpec(
            product_id="water_temperature_10min_mean",
            quantity="temperature",
            frequency="PT10M",
            statistic="mean",
            temporal_support="10_minutes",
            time_zone="+00:00",
            source_unit="degC",
            native_coordinate="WT",
            published_id="10MinMittel",
            variant="10MinMittel",
            clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
            semantics=Instant(),
            window=window,
            acquisition_axis=TimeAxis.UTC,
        ),
    )
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        name="Synthetic 10-Minute Agency",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=products,
    )


class _NumericVariantPlanner(SyntheticRequestPlanner):
    def __init__(
        self,
        spec: SyntheticCatalogueSpec,
        *,
        service_id: str,
        with_series_lookup: bool = False,
        base_url: str = "https://example.test/observations",
    ) -> None:
        super().__init__(spec, service_id=service_id, base_url=base_url)
        self._with_series_lookup = with_series_lookup

    def plan_lookups(self, needs, config):
        if not self._with_series_lookup:
            return ()
        lookups: list[PlannedLookup] = []
        for need in needs:
            if need.scope.restriction is RestrictionKind.ALL:
                scope = SeriesScope(
                    provider_ids=(self._spec.provider_id,),
                    station_ids=(need.station,),
                    product_ids=(str(need.product),),
                )

                def _on_failure(
                    failure,
                    request,
                    consumers,
                    call_id,
                    acquisition_id,
                    _need=need,
                    _scope=scope,
                ):
                    del consumers, call_id
                    unknown = UnknownOriginFact()
                    status = getattr(failure, "status_code", None)
                    origin = SourceCallOrigin(
                        request.url,
                        dict(request.params or {}),
                        status if status is not None else unknown,
                        unknown,
                        unknown,
                        unknown,
                        unknown,
                        acquisition_id=acquisition_id,
                    )
                    return LookupFailureOutcome(
                        inventories=(
                            InventorySnapshot(
                                snapshot_id=stable_id(
                                    self._spec.provider_id, _need.station, str(_need.product), "lookup", acquisition_id
                                ),
                                scope=_scope,
                                members=(),
                                completeness=InventoryCompleteness.INCOMPLETE,
                                access="Synthetic Series lookup",
                                origin="response",
                                window=_need.window,
                                evidence=(f"source-call:{acquisition_id}",),
                                reason="Series metadata lookup failed",
                            ),
                        ),
                        outcomes=(
                            RetrievalOutcome(
                                outcome_id=stable_id(
                                    self._spec.provider_id, _need.station, str(_need.product), "lookup", acquisition_id
                                ),
                                series_id=None,
                                station_id=_need.station,
                                product_id=str(_need.product),
                                window=_need.window,
                                status=OutcomeStatus.UNRESOLVED,
                                reason="Series metadata lookup failed",
                                calls=(acquisition_id,),
                            ),
                        ),
                        issues=(
                            Issue(
                                severity="warning",
                                code="source.inventory_unresolved",
                                message="Series metadata lookup failed",
                                details={
                                    "station_id": _need.station,
                                    "product_id": str(_need.product),
                                    "inventory_scope": _scope.model_dump(mode="json"),
                                },
                            ),
                        ),
                        calls=(origin,),
                    )

                lookups.append(
                    PlannedLookup(
                        key=("series", need.station, need.product),
                        consumers=(need,),
                        request=TransportRequest(
                            HttpMethod.GET,
                            "https://example.test/Series",
                            {"station_id": need.station, "product_id": str(need.product)},
                        ),
                        source_coordinates=config.products[need.product].coordinates,
                        fetch_window=need.fetch_window,
                        service_id=self._service_id,
                        on_failure=_on_failure,
                    )
                )
        return tuple(lookups)

    def plan_observations(self, needs, lookups, config):
        filtered_needs = []
        lookup_failed = False
        for need in needs:
            if need.scope.restriction is RestrictionKind.EXPLICIT:
                numeric_variants = tuple(v for v in need.scope.variants if v.isdigit())
                if not numeric_variants and not need.scope.series_ids:
                    continue
                filtered_needs.append(
                    replace(
                        need,
                        scope=need.scope.model_copy(update={"variants": numeric_variants}),
                    )
                )
            else:
                lookup = lookups.get((("series", need.station, need.product), need.station, need.product))
                if isinstance(lookup, LookupFailureResult):
                    lookup_failed = True
                known_variants = tuple(sorted({item.variant for item in need.known_series if item.variant is not None}))
                for variant in known_variants:
                    filtered_needs.append(
                        replace(
                            need,
                            scope=need.scope.model_copy(
                                update={
                                    "restriction": RestrictionKind.EXPLICIT,
                                    "variants": (variant,),
                                    "series_ids": (),
                                }
                            ),
                        )
                    )
        plan = super().plan_observations(tuple(filtered_needs), lookups, config)
        if not lookup_failed:
            return plan

        def _finalize(acquired):
            updated_inventories = tuple(
                item.model_copy(
                    update={
                        "completeness": InventoryCompleteness.INCOMPLETE,
                        "reason": "Series metadata lookup failed",
                    }
                )
                for item in acquired.inventories
            )
            return replace(acquired, inventories=updated_inventories)

        return ObservationPlan(requests=plan.requests, finalize=_finalize)


def _versioned_stages(spec: SyntheticCatalogueSpec, *, with_series_lookup: bool = False):
    base = build_live_stages(spec)
    planner = _NumericVariantPlanner(
        spec,
        service_id=f"{spec.provider_id}.api",
        with_series_lookup=with_series_lookup,
    )
    return replace(base, request_planner=planner)


def _versioned_transport(
    *,
    values_by_variant: dict[str, float | None],
    fail_variants: set[str] = frozenset(),
    fail_series_lookup: bool = False,
) -> ScriptedTransport:
    def _handle(request: TransportRequest):
        if request.url.endswith("/Series"):
            if fail_series_lookup:
                return http_failure(request, status_code=503)
            return synthetic_json_document([])
        variant = str((request.params or {}).get("variant", ""))
        if variant in fail_variants:
            return http_failure(request, status_code=404)
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id=variant,
                    variant=variant,
                    observations=[
                        SyntheticObservationRow(
                            time=datetime(2024, 1, 2),
                            value=values_by_variant[variant],
                            time_zone="+00:00",
                        )
                    ],
                )
            ]
        )

    return ScriptedTransport(_handle)


def _ten_min_transport() -> ScriptedTransport:
    def _handle(request: TransportRequest):
        params = dict(request.params or {})
        product_id = params["product_id"]
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id=product_id,
                    published_id="10MinMittel",
                    variant="10MinMittel",
                    observations=[
                        SyntheticObservationRow(
                            time=datetime(2025, 1, 1, 0, minute),
                            value=float(minute),
                            time_zone="+00:00",
                        )
                        for minute in (0, 10, 20, 30)
                    ],
                )
            ]
        )

    return ScriptedTransport(_handle)


def test_offline_mixed_explicit_members_preserve_each_unresolved_selector(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _versioned_spec()
    mounted = synthetic_provider.mount_live(spec, stages=_versioned_stages(spec))
    selected = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station="S1",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        variant=("2", "unresolved-selector", "another-unresolved-selector"),
        on_issue="ignore",
    )
    unresolved = [item for item in selected.issues if item.code == "selection.unresolved_inventory"]
    assert {item.details["requested_selector"]["value"] for item in unresolved} == {
        "unresolved-selector",
        "another-unresolved-selector",
    }
    assert all(item.details["requested_selector"]["kind"] == "variant" for item in unresolved)


@pytest.mark.parametrize("policy", ["raise", "warn", "ignore"])
def test_public_mixed_nve_member_is_not_silently_omitted(
    policy: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _versioned_spec()
    transport = _versioned_transport(values_by_variant={"2": 14.5})
    mounted = synthetic_provider.mount_live(spec, stages=_versioned_stages(spec), transport=transport)
    selected = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station="S1",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        variant=("2", "unresolved-selector"),
        on_issue="ignore",
    )
    if policy == "raise":
        with pytest.raises(IssuePolicyError):
            rr.fetch(selected, start="2024-01-02", end="2024-01-02", on_issue=policy)
        assert len(transport.calls) == 1
        assert dict(transport.calls[0].params or {})["variant"] == "2"
        return
    if policy == "warn":
        with pytest.warns(RuntimeWarning):
            result = rr.fetch(selected, start="2024-01-02", end="2024-01-02", on_issue=policy)
    else:
        result = rr.fetch(selected, start="2024-01-02", end="2024-01-02", on_issue=policy)
    assert len(transport.calls) == 1
    assert dict(transport.calls[0].params or {})["variant"] == "2"
    assert result.data.height == 1
    unresolved = [item for item in result.outcomes if item.status.value == "unresolved"]
    assert unresolved, "The unmatched literal selector needs its own unresolved outcome"
    assert len(unresolved) == 1
    assert unresolved[0].requested_selector is not None
    assert unresolved[0].requested_selector.value == "unresolved-selector"
    assert unresolved[0].series_id is None
    assert not unresolved[0].facts_ids
    assert not unresolved[0].calls
    assert unresolved[0].retrieved_at is None
    assert not any(item.variant == "unresolved-selector" for item in result.source_series)


@pytest.mark.parametrize("policy", ["raise", "warn", "ignore"])
def test_narrowed_result_policy_ignores_excluded_failure_but_preserves_history(
    policy: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _versioned_spec()
    transport = _versioned_transport(values_by_variant={"1": 12.0}, fail_variants={"99999"})
    mounted = synthetic_provider.mount_live(spec, stages=_versioned_stages(spec), transport=transport)
    selected = rr.pick(
        rr.find(provider=str(mounted.provider_id), station="S1", quantity="discharge", frequency="P1D"),
        variant=("1", "99999"),
        on_issue="ignore",
    )
    result = rr.fetch(selected, start="2024-01-02", end="2024-01-02", receipts=True, on_issue="ignore")
    assert result.data.height == 1
    assert any(item.status.value == "failed" for item in result.outcomes)

    synthetic_provider.bind_transport(forbidden_transport("Narrowing a returned result must not access the source"))
    with warnings.catch_warnings(record=True) as emitted:
        warnings.simplefilter("always")
        narrowed = rr.pick(result, variant="1", on_issue=policy)
    assert not emitted
    pl_testing.assert_frame_equal(narrowed.data, result.data)
    assert narrowed.outcomes == result.outcomes
    assert narrowed.provenance == result.provenance
    assert narrowed.receipts == result.receipts
    assert all(item in narrowed.issues for item in result.issues)
    if policy == "raise":
        with pytest.raises(IssuePolicyError):
            rr.pick(result, variant="99999", on_issue=policy)
    elif policy == "warn":
        with pytest.warns(RuntimeWarning):
            rr.pick(result, variant="99999", on_issue=policy)
    else:
        failed_view = rr.pick(result, variant="99999", on_issue=policy)
        assert failed_view.data.is_empty()
        assert failed_view.outcomes == result.outcomes
    with pytest.raises(IssuePolicyError) as empty_error:
        rr.pick(result, series_id=[], on_issue="raise")
    assert [item.code for item in empty_error.value.issues] == ["selection.no_match"]


def test_public_mixed_missing_member_survives_inspection_bundle_and_narrowing(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _versioned_spec()
    transport = _versioned_transport(values_by_variant={"2": 14.5})
    mounted = synthetic_provider.mount_live(spec, stages=_versioned_stages(spec), transport=transport)
    selected = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station="S1",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        variant=("2", "unresolved-selector"),
        on_issue="ignore",
    )
    result = rr.fetch(selected, start="2024-01-02", end="2024-01-02", on_issue="ignore", receipts=True)
    inspected = rr.series(result)
    missing = inspected.filter(pl.col("requested_selector_value") == "unresolved-selector")
    assert missing.height == 1
    assert missing["requested_selector_kind"].item() == "variant"
    assert missing.select("series_id", "facts_id", "published_id").null_count().row(0) == (1, 1, 1)
    assert missing["outcomes"].item().to_list() == ["unresolved"]
    restored = rr.from_bundle(rr.to_bundle(result))
    assert restored.outcomes == result.outcomes
    assert restored.issues == result.issues
    assert restored.receipts == result.receipts
    pl_testing.assert_frame_equal(rr.series(restored), inspected)
    narrowed = rr.pick(restored, variant="2", on_issue="raise")
    assert narrowed.data.height == 1
    assert rr.series(narrowed).filter(pl.col("requested_selector_value") == "unresolved-selector").is_empty()
    assert narrowed.outcomes == result.outcomes
    assert narrowed.issues[: len(result.issues)] == result.issues


def test_mixed_modern_inventory_retains_unknown_selector_without_fake_identity(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    current = "ts-s2-current"

    def _handle(request: TransportRequest):
        variant = (request.params or {}).get("variant")
        if variant == current:
            return synthetic_json_document(
                [
                    synthetic_series_payload(
                        station_id="S2",
                        product_id="discharge_daily_mean",
                        published_id=current,
                        variant=current,
                        observations=[
                            SyntheticObservationRow(
                                time=datetime(2000, 1, 1) + timedelta(days=offset),
                                value=50.0 + offset,
                                time_zone="unknown",
                            )
                            for offset in range(7)
                        ],
                    )
                ]
            )
        assert variant == "not-published"
        return synthetic_json_document([])

    transport = ScriptedTransport(_handle, retrieved_at=DEFAULT_RETRIEVED_AT)
    mounted = synthetic_provider.mount_live(live_hydro_spec(), transport=transport)
    selected = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station="S2",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        variant=(current, "not-published"),
        on_issue="ignore",
    )
    result = rr.fetch(selected, start="2000-01-01", end="2000-01-07", on_issue="ignore")
    assert result.data.height == 7
    missing = [
        item
        for item in result.outcomes
        if item.requested_selector is not None and item.requested_selector.value == "not-published"
    ]
    assert len(missing) == 1
    assert missing[0].status.value == "unresolved"
    assert missing[0].series_id is None
    assert not missing[0].facts_ids
    assert not any(
        item.variant == "not-published" or item.identity.published_id == "not-published"
        for item in result.source_series
    )
    assert result.inventories
    assert any(item.completeness.value in ("incomplete", "unresolved") for item in result.inventories)
    assert rr.from_bundle(rr.to_bundle(result)).outcomes == result.outcomes
    missing_view = rr.pick(result, variant="not-published", on_issue="ignore")
    assert missing_view.data.is_empty()
    assert any(item.code == "selection.unresolved_inventory" for item in missing_view.issues)


def test_global_series_ids_do_not_become_missing_in_other_access_coordinates(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    transport = _ten_min_transport()
    mounted = synthetic_provider.mount_live(_ten_min_multi_product_spec(), transport=transport)
    broad = rr.find(provider=str(mounted.provider_id), station="S1", frequency="PT10M")
    identities = tuple(item.series_id for item in broad.series)
    assert len(identities) == 3
    selected = rr.pick(broad, series_id=identities, on_issue="raise")
    result = rr.fetch(selected, start="2025-01-01T00:00:00", end="2025-01-01T00:30:00", on_issue="raise")
    assert len(transport.calls) == 3
    assert set(result.data["series_id"]) == set(identities)
    assert result.data.height == 12
    assert not any(item.status.value in ("no_match", "unresolved") for item in result.outcomes)


def test_response_discovered_global_ids_are_settled_across_station_results(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = live_hydro_spec()

    class _BroadFallbackPlanner(SyntheticRequestPlanner):
        def plan_observations(self, needs, lookups, config):
            adjusted = tuple(
                replace(
                    need,
                    scope=need.scope.model_copy(
                        update={"restriction": RestrictionKind.ALL, "series_ids": (), "variants": ()}
                    ),
                )
                if (
                    need.scope.restriction is RestrictionKind.EXPLICIT
                    and not need.scope.variants
                    and not any(need.scope.matches(item) for item in need.known_series)
                )
                else need
                for need in needs
            )
            return super().plan_observations(adjusted, lookups, config)

    def _handle(request: TransportRequest):
        params = dict(request.params or {})
        station = params["station_id"]
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id=station,
                    product_id="discharge_daily_mean",
                    published_id=f"authored-response-series-{station}",
                    variant=f"authored-response-series-{station}",
                    observations=[
                        SyntheticObservationRow(time=datetime(2023, 1, 1), value=80.0, time_zone="unknown"),
                    ],
                )
            ]
        )

    transport = ScriptedTransport(_handle)
    base_stages = build_live_stages(spec)
    stages = replace(
        base_stages,
        request_planner=_BroadFallbackPlanner(spec, service_id=f"{spec.provider_id}.api"),
    )
    mounted = synthetic_provider.mount_live(spec, stages=stages, transport=transport)
    broad = rr.find(
        provider=str(mounted.provider_id),
        station=("S1", "S2"),
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    discovered = rr.fetch(broad, start="2023-01-01", end="2023-01-01", on_issue="ignore")
    identifiers = tuple(discovered.data["series_id"].unique())
    assert len(identifiers) == 2
    assert set(identifiers).isdisjoint(item.series_id for item in broad.known_series)
    transport.calls.clear()
    selected = rr.pick(broad, series_id=identifiers, on_issue="ignore")
    result = rr.fetch(selected, start="2023-01-01", end="2023-01-01", on_issue="raise")
    assert len(transport.calls) == 2
    assert result.data.height == 2
    assert set(result.data["series_id"]) == set(identifiers)
    assert not any(item.requested_selector is not None for item in result.outcomes)


@pytest.mark.parametrize("policy", ["raise", "warn", "ignore"])
def test_finite_view_does_not_report_original_all_inventory_uncertainty(
    policy: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _versioned_spec()
    transport = _versioned_transport(
        values_by_variant={"1": None, "2": 14.5, "3": 19.0},
        fail_series_lookup=True,
    )
    mounted = synthetic_provider.mount_live(
        spec,
        stages=_versioned_stages(spec, with_series_lookup=True),
        transport=transport,
    )
    broad = rr.find(
        provider=str(mounted.provider_id),
        station="S1",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    result = rr.fetch(broad, start="2024-01-02", end="2024-01-02", receipts=True, on_issue="ignore")
    assert [call.url.rsplit("/", 1)[-1] for call in transport.calls] == [
        "Series",
        "observations",
        "observations",
        "observations",
    ]
    assert [(call.params or {})["variant"] for call in transport.calls[1:]] == ["1", "2", "3"]
    request_count = len(transport.calls)
    inventory_warning = next(item for item in result.issues if item.code == "source.inventory_unresolved")

    synthetic_provider.bind_transport(forbidden_transport("A result view must not make a source request"))
    with warnings.catch_warnings(record=True) as emitted:
        warnings.simplefilter("always")
        narrowed = rr.pick(result, variant="2", on_issue=policy)
    assert not emitted
    assert narrowed.data.height == 1
    assert narrowed.issues == result.issues
    assert narrowed.inventories == result.inventories
    assert narrowed.outcomes == result.outcomes
    assert narrowed.provenance == result.provenance
    assert narrowed.receipts == result.receipts
    restored = rr.from_bundle(rr.to_bundle(narrowed))
    assert restored.issues == result.issues
    assert restored.inventories == result.inventories
    assert restored.outcomes == result.outcomes
    with pytest.raises(IssuePolicyError):
        rr.pick(result, on_issue="raise")
    with pytest.warns(RuntimeWarning):
        rr.pick(result, on_issue="warn")
    with pytest.raises(IssuePolicyError) as unresolved:
        rr.pick(result, variant=("2", "not-established"), on_issue="raise")
    assert inventory_warning in unresolved.value.issues
    with pytest.warns(RuntimeWarning):
        rr.pick(result, variant=("2", "not-established"), on_issue="warn")
    assert len(transport.calls) == request_count

    with warnings.catch_warnings(record=True) as positive_warnings:
        warnings.simplefilter("always")
        rr.pick(result, variant=("2", "3"), on_issue=policy)
        null_view = rr.pick(result, variant="1", on_issue=policy)
        assert null_view.data["value"].null_count() == 1
        rr.pick(result, series_id=tuple(narrowed.data["series_id"].unique()), on_issue=policy)
    assert not positive_warnings


def test_global_id_view_excludes_other_inventory_search_coordinates(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _ten_min_multi_product_spec()

    def _add_diagnostic(acquired):
        stations = tuple(dict.fromkeys(p.station_products[0][0] for p in acquired.value))
        products = tuple(dict.fromkeys(str(p.station_products[0][1]) for p in acquired.value))
        diagnostics = tuple(
            Issue(
                severity="warning",
                code="source.inventory_unresolved",
                message="Controlled inventory-completeness diagnostic",
                details={
                    "station_id": station,
                    "product_id": product,
                    "inventory_scope": SeriesScope(
                        provider_ids=(spec.provider_id,), station_ids=(station,), product_ids=(product,)
                    ).model_dump(mode="json"),
                },
            )
            for station in stations
            for product in products
        )
        return replace(acquired, issues=(*acquired.issues, *diagnostics))

    transport = _ten_min_transport()
    mounted = synthetic_provider.mount_live(
        spec,
        transport=transport,
        acquisition_finalize_hook=_add_diagnostic,
    )
    result = rr.fetch(
        rr.find(provider=str(mounted.provider_id), station="S1", frequency="PT10M"),
        start="2025-01-01T00:00:00",
        end="2025-01-01T00:30:00",
        on_issue="ignore",
    )
    target = next(item.series_id for item in result.source_series if item.product_id == "stage_10min_mean")
    assert result.data["series_id"].n_unique() == 3
    count = len(transport.calls)
    with warnings.catch_warnings(record=True) as emitted:
        warnings.simplefilter("always")
        narrowed = rr.pick(result, series_id=target, on_issue="raise")
    assert not emitted
    assert narrowed.data.height == 4
    assert narrowed.outcomes == result.outcomes
    assert narrowed.issues == result.issues
    rr.pick(result, series_id=tuple(result.data["series_id"].unique()), on_issue="raise")
    with pytest.raises(IssuePolicyError) as unresolved:
        rr.pick(result, series_id="unresolved-global-id", on_issue="raise")
    assert any(item.code == "source.inventory_unresolved" for item in unresolved.value.issues)
    assert len(transport.calls) == count


@pytest.mark.parametrize("policy", ["raise", "warn", "ignore"])
@pytest.mark.parametrize("restriction", ["disjoint", "empty-list"])
def test_current_empty_result_view_diagnostics_follow_policy(
    policy: str,
    restriction: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _versioned_spec()
    transport = _versioned_transport(values_by_variant={"2": 14.5})
    mounted = synthetic_provider.mount_live(spec, stages=_versioned_stages(spec), transport=transport)
    selected = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station="S1",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        variant="2",
        on_issue="raise",
    )
    result = rr.fetch(selected, start="2024-01-02", end="2024-01-02", on_issue="raise", receipts=True)
    restriction_values = {"variant": "1"} if restriction == "disjoint" else {"series_id": []}

    def check(value):
        if policy == "raise":
            with pytest.raises(IssuePolicyError) as raised:
                rr.pick(value, **restriction_values, on_issue=policy)
            assert any(item.code == "selection.no_match" for item in raised.value.issues)
            return None
        if policy == "warn":
            with pytest.warns(RuntimeWarning, match="No source series matches"):
                return rr.pick(value, **restriction_values, on_issue=policy)
        return rr.pick(value, **restriction_values, on_issue=policy)

    check(selected)
    check(rr.pick(selected, **restriction_values, on_issue="ignore"))
    check(rr.pick(result, **restriction_values, on_issue="ignore"))
    narrowed = check(result)
    if narrowed is not None:
        assert narrowed.data.is_empty()
        assert narrowed.scope == result.scope
        assert narrowed.outcomes == result.outcomes
        assert narrowed.provenance == result.provenance
        assert narrowed.receipts == result.receipts
        assert narrowed.issues[: len(result.issues)] == result.issues
        assert any(item.code == "selection.no_match" for item in narrowed.issues)
        check(narrowed)
    assert len(transport.calls) == 1
