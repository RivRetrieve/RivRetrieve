"""Public source-series retrieval and scoped cache reuse."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl
import polars.testing as pt
import pytest

import rivretrieve as rr
from rivretrieve._internal.engine import SourceCallOrigin, UnknownOriginFact
from rivretrieve._internal.issues import Issue, IssuePolicyError
from rivretrieve._internal.providers.registration import CredentialHeaderBinding
from rivretrieve._internal.request_planning import (
    LookupFailureOutcome,
    LookupFailureResult,
    ObservationPlan,
    PlannedLookup,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    RestrictionKind,
    RetrievalOutcome,
    SeriesScope,
    stable_id,
)
from rivretrieve._internal.transport import HttpMethod, TransportRequest
from tests._synthetic import (
    ScriptedTransport,
    SyntheticCatalogueSpec,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    SyntheticRequestPlanner,
    SyntheticSeriesSpec,
    SyntheticStationSpec,
    build_live_stages,
    daily_discharge_product,
    daily_stage_product,
    forbidden_transport,
    http_failure,
    live_hydro_spec,
    refused_transport,
    synthetic_json_document,
    synthetic_series_payload,
)

CURRENT = "ts-s2-current"
ENDED = "ts-s2-ended"


def _daily_rows(start: datetime, values: list[float]) -> list[SyntheticObservationRow]:
    return [
        SyntheticObservationRow(
            time=start + timedelta(days=offset),
            value=value,
            time_zone="unknown",
        )
        for offset, value in enumerate(values)
    ]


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


class _VersionedPlanner(SyntheticRequestPlanner):
    def __init__(
        self,
        spec: SyntheticCatalogueSpec,
        *,
        service_id: str,
        with_series_lookup: bool = False,
    ) -> None:
        super().__init__(spec, service_id=service_id)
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
        expanded_needs = []
        lookup_failed = False
        for need in needs:
            if need.scope.restriction is RestrictionKind.EXPLICIT:
                numeric_variants = tuple(v for v in need.scope.variants if v.isdigit())
                if not numeric_variants and not need.scope.series_ids:
                    continue
                expanded_needs.append(replace(need, scope=need.scope.model_copy(update={"variants": numeric_variants})))
            else:
                lookup = lookups.get((("series", need.station, need.product), need.station, need.product))
                if isinstance(lookup, LookupFailureResult):
                    lookup_failed = True
                for variant in sorted({item.variant for item in need.known_series if item.variant is not None}):
                    expanded_needs.append(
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
        plan = super().plan_observations(tuple(expanded_needs), lookups, config)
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
    planner = _VersionedPlanner(
        spec,
        service_id=f"{spec.provider_id}.api",
        with_series_lookup=with_series_lookup,
    )
    if not with_series_lookup:
        return replace(base, request_planner=planner)

    def _mark_incomplete(payload, config):
        parsed = base.parse(payload, config)
        return replace(
            parsed,
            inventories=tuple(
                item.model_copy(
                    update={
                        "completeness": InventoryCompleteness.INCOMPLETE,
                        "reason": "Independent version response does not establish all versions",
                    }
                )
                for item in parsed.inventories
            ),
        )

    return replace(base, request_planner=planner, parse=_mark_incomplete)


def test_recorded_singleton_identity_units_export_and_native_cache(
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    expected_native = [100.0 + offset * 15.0 for offset in range(7)]
    doc = synthetic_json_document(
        [
            synthetic_series_payload(
                station_id="S1",
                product_id="discharge_daily_mean",
                published_id="ts-s1-daily",
                variant="ts-s1-daily",
                observations=_daily_rows(datetime(2024, 1, 1), expected_native),
            )
        ]
    )
    content = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    transport = ScriptedTransport(lambda _req: content)
    mounted = synthetic_provider.mount_live(live_hydro_spec(source_unit="ft3/s"), transport=transport)

    selection = rr.find(
        provider=str(mounted.provider_id),
        station="S1",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    restored_selection = rr.from_bundle(rr.to_bundle(selection))
    assert restored_selection.scope == selection.scope
    assert restored_selection.known_series == selection.known_series
    assert restored_selection.inventories == selection.inventories
    pt.assert_frame_equal(rr.series(restored_selection), rr.series(selection))
    result = rr.fetch(
        restored_selection, start="2024-01-01", end="2024-01-07", receipts=True, cache="reuse", on_issue="raise"
    )
    assert len(transport.calls) == 1
    assert set(result.data["unit"]) == {"m3/s"}
    assert set(result.data["source_unit"]) == {"ft3/s"}
    pt.assert_frame_equal(
        result.data.select("value").sort("value"),
        pl.DataFrame({"value": [v * 0.028316846592 for v in expected_native]}),
    )
    assert result.receipts.entries[0].content == content
    assert all(
        item.identity.published_id is not None and item.identity.namespace == f"{mounted.provider_id}.time_series_id"
        for item in result.source_series
    )
    reused = rr.fetch(selection, start="2024-01-01", end="2024-01-07", receipts=True, cache="reuse", on_issue="raise")
    assert len(transport.calls) == 1
    pt.assert_frame_equal(result.data, reused.data)
    assert reused.provenance.served_intervals
    assert reused.outcomes
    native = pl.read_parquet(
        next(rr.cache_status(str(mounted.provider_id)).store.rglob("product=*/year=*/rows.parquet"))
    )
    pt.assert_frame_equal(native.select("value").sort("value"), pl.DataFrame({"value": expected_native}))
    assert set(native["source_unit"]) == {"ft3/s"}
    bundle = tmp_path / "result.rrbundle"
    bundle.write_bytes(rr.to_bundle(result))
    restored = rr.from_bundle(bundle.read_bytes())
    pt.assert_frame_equal(restored.data, result.data)
    assert restored.source_series == result.source_series
    assert restored.inventories == result.inventories
    assert restored.outcomes == result.outcomes
    assert restored.receipts.entries[0].content == content
    standalone = tmp_path / "observations.parquet"
    result.data.write_parquet(standalone)
    pt.assert_frame_equal(pl.read_parquet(standalone), result.data)


def test_authored_unknown_explicit_series_remains_unresolved_not_successful_empty(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    def _empty_unknown(request: TransportRequest):
        assert (request.params or {})["variant"] == "authored-unknown-series"
        return synthetic_json_document([])

    transport = ScriptedTransport(_empty_unknown)
    mounted = synthetic_provider.mount_live(live_hydro_spec(), transport=transport)
    selection = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station="S1",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        variant="authored-unknown-series",
        on_issue="ignore",
    )
    result = rr.fetch(selection, start="2024-01-01", end="2024-01-07", on_issue="ignore")
    assert len(transport.calls) == 1
    assert result.data.is_empty()
    assert any(item.status.value == "unresolved" for item in result.outcomes)
    assert not any(item.status.value in ("success", "empty") for item in result.outcomes)
    assert any(item.code == "source.inventory_unresolved" for item in result.issues)


def test_narrowed_public_request_does_not_persist_unrelated_catalogue_claims(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    import rivretrieve._internal.driver.store_cache as driver_store_cache

    transport = ScriptedTransport(
        lambda _req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id="ts-s1-daily",
                    variant="ts-s1-daily",
                    observations=_daily_rows(datetime(2024, 1, 1), [10.0 + i for i in range(7)]),
                )
            ]
        )
    )
    mounted = synthetic_provider.mount_live(live_hydro_spec(), transport=transport)
    selection = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station=["S1", "S2"],
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        station="S1",
    )
    actual = driver_store_cache.accumulate
    inspected = []

    def scoped(store, provider, update):
        inspected.append(update)
        assert all(
            not inventory.scope.station_ids or inventory.scope.station_ids == ("S1",)
            for inventory in update.inventories
        )
        return actual(store, provider, update)

    monkeypatch.setattr(driver_store_cache, "accumulate", scoped)
    result = rr.fetch(selection, start="2024-01-01", end="2024-01-07", cache="reuse", on_issue="raise")
    assert result.data.height == 7
    assert inspected


def test_known_explicit_series_across_access_routes_reuse_independently(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = SyntheticCatalogueSpec(
        provider_id="zz_routes",
        name="Synthetic Multi-Route Agency",
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha"),),
        products=(
            daily_discharge_product(source_unit="m3/s", time_zone="+00:00", published_id="Q-daily"),
            daily_stage_product(source_unit="m", time_zone="+00:00", published_id="H-daily"),
        ),
    )

    def _handle(request: TransportRequest):
        product_id = str((request.params or {})["product_id"])
        published = "Q-daily" if product_id == "discharge_daily_mean" else "H-daily"
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id=product_id,
                    published_id=published,
                    variant=published,
                    observations=[
                        SyntheticObservationRow(
                            time=datetime(2024, 1, 1) + timedelta(days=offset),
                            value=20.0 + offset,
                            time_zone="+00:00",
                        )
                        for offset in range(7)
                    ],
                )
            ]
        )

    mounted = synthetic_provider.mount_live(spec, transport=ScriptedTransport(_handle))
    selection = rr.find(provider=str(mounted.provider_id), station="S1", frequency="P1D", statistic="mean")
    broad = rr.fetch(selection, start="2024-01-01", end="2024-01-07", cache="refresh", on_issue="raise")
    assert broad.data["series_id"].n_unique() == 2
    explicit = rr.pick(selection, series_id=tuple(broad.data["series_id"].unique()), on_issue="ignore")
    synthetic_provider.bind_transport(forbidden_transport())
    reused = rr.fetch(explicit, start="2024-01-01", end="2024-01-07", cache="reuse", on_issue="raise")
    pt.assert_frame_equal(reused.data, broad.data)


def test_subset_cache_cannot_satisfy_all_and_refresh_preserves_peer(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    def _handle(request: TransportRequest):
        variant = (request.params or {}).get("variant")
        blocks = []
        if variant in (None, CURRENT):
            blocks.append(
                synthetic_series_payload(
                    station_id="S2",
                    product_id="discharge_daily_mean",
                    published_id=CURRENT,
                    variant=CURRENT,
                    observations=_daily_rows(datetime(2000, 1, 1), [50.0 + i for i in range(7)]),
                )
            )
        if variant in (None, ENDED):
            blocks.append(
                synthetic_series_payload(
                    station_id="S2",
                    product_id="discharge_daily_mean",
                    published_id=ENDED,
                    variant=ENDED,
                    observations=_daily_rows(datetime(2000, 1, 1), [80.0 + i for i in range(7)]),
                )
            )
        return synthetic_json_document(blocks)

    transport = ScriptedTransport(_handle)
    mounted = synthetic_provider.mount_live(live_hydro_spec(), transport=transport)
    selection = rr.find(
        provider=str(mounted.provider_id),
        station="S2",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    assert {s.variant for s in selection.series} == {CURRENT, ENDED}
    explicit = rr.pick(selection, variant=CURRENT)
    narrow = rr.fetch(explicit, start="2000-01-01", end="2000-01-07", cache="reuse", on_issue="raise")
    assert narrow.data.height == 7
    broad = rr.fetch(selection, start="2000-01-01", end="2000-01-07", cache="reuse", on_issue="raise")
    assert len(transport.calls) == 2
    assert "variant" not in (transport.calls[-1].params or {})
    assert broad.data.height == 14
    assert broad.data["series_id"].n_unique() == 2
    refreshed = rr.fetch(explicit, start="2000-01-01", end="2000-01-07", cache="refresh", on_issue="raise")
    assert len(transport.calls) == 3
    pt.assert_frame_equal(refreshed.data, narrow.data)

    synthetic_provider.bind_transport(refused_transport(status_code=503))
    failed = rr.fetch(explicit, start="2000-01-01", end="2000-01-07", cache="refresh", on_issue="ignore")
    assert failed.issues
    synthetic_provider.bind_transport(forbidden_transport())
    ended = rr.fetch(
        rr.pick(selection, variant=ENDED), start="2000-01-01", end="2000-01-07", cache="reuse", on_issue="raise"
    )
    pt.assert_frame_equal(ended.data, rr.pick(broad, variant=ENDED).data)
    restored = rr.fetch(explicit, start="2000-01-01", end="2000-01-07", cache="reuse", on_issue="ignore")
    pt.assert_frame_equal(restored.data, narrow.data)


def test_recorded_ended_series_successful_empty_is_reusable(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    doc = synthetic_json_document(
        [
            synthetic_series_payload(
                station_id="S2",
                product_id="discharge_daily_mean",
                published_id=ENDED,
                variant=ENDED,
                observations=(),
            )
        ]
    )
    content = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    mounted = synthetic_provider.mount_live(live_hydro_spec(), transport=ScriptedTransport(lambda _req: content))
    selection = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station="S2",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        variant=ENDED,
    )
    result = rr.fetch(selection, start="2024-01-01", end="2024-01-07", cache="refresh", receipts=True, on_issue="raise")
    assert result.data.is_empty()
    assert {outcome.status.value for outcome in result.outcomes} == {"empty"}
    assert result.receipts.entries[0].content == content
    synthetic_provider.bind_transport(forbidden_transport())
    reused = rr.fetch(selection, start="2024-01-01", end="2024-01-07", cache="reuse", on_issue="raise")
    assert reused.data.is_empty()
    assert {outcome.status.value for outcome in reused.outcomes} == {"empty"}
    assert reused.provenance.served_intervals


def test_cached_explicit_subset_does_not_freeze_later_all_known_versions(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _versioned_spec()

    def _handle(request: TransportRequest):
        variant = str((request.params or {})["variant"])
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id=variant,
                    variant=variant,
                    observations=[
                        SyntheticObservationRow(
                            time=datetime(2024, 1, 2), value=float(variant) * 5.0, time_zone="+00:00"
                        )
                    ],
                )
            ]
        )

    mounted = synthetic_provider.mount_live(
        spec,
        stages=_versioned_stages(spec),
        transport=ScriptedTransport(_handle),
    )
    selection = rr.find(
        provider=str(mounted.provider_id),
        station="S1",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    explicit = rr.pick(selection, variant="2")
    narrow = rr.fetch(explicit, start="2024-01-02", end="2024-01-02", cache="reuse", on_issue="ignore")
    assert narrow.data["series_id"].n_unique() == 1
    broad = rr.fetch(selection, start="2024-01-02", end="2024-01-02", cache="reuse", on_issue="ignore")
    assert broad.data["series_id"].n_unique() == 3
    assert {item.variant for item in broad.source_series if item.series_id in broad.data["series_id"]} == {
        "1",
        "2",
        "3",
    }


@pytest.mark.parametrize("variants", [("2",), ("1", "2", "3")])
def test_explicit_versions_reuse_independent_acquired_inventories(
    variants: tuple[str, ...],
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _versioned_spec()

    def _handle(request: TransportRequest):
        if request.url.endswith("/Series"):
            return http_failure(request, status_code=503)
        variant = str((request.params or {})["variant"])
        return synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id=variant,
                    variant=variant,
                    observations=[
                        SyntheticObservationRow(
                            time=datetime(2024, 1, 2), value=float(variant) * 5.0, time_zone="+00:00"
                        )
                    ],
                )
            ]
        )

    transport = ScriptedTransport(_handle)
    mounted = synthetic_provider.mount_live(
        spec,
        stages=_versioned_stages(spec, with_series_lookup=True),
        transport=transport,
    )
    selection = rr.find(
        provider=str(mounted.provider_id),
        station="S1",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    initial = rr.fetch(selection, start="2024-01-02", end="2024-01-02", cache="refresh", on_issue="ignore")
    explicit = rr.pick(selection, variant=variants)
    attempted: list[TransportRequest] = []

    class NoNetwork:
        def send(self, request):
            attempted.append(request)
            raise AssertionError("Explicit covered versions must not make new source calls")

    synthetic_provider.bind_transport(NoNetwork())
    reused = rr.fetch(explicit, start="2024-01-02", end="2024-01-02", cache="reuse", on_issue="raise")
    assert attempted == []
    pt.assert_frame_equal(reused.data, rr.pick(initial, variant=variants, on_issue="ignore").data)
    assert {
        str(call["request_parameters"]["variant"])
        for call in reused.provenance.calls_made
        if call["url"].endswith("/observations")
    } == set(variants)

    assert not any(issue.code == "source.inventory_unresolved" for issue in reused.issues)
    assert all(item.completeness.value == "incomplete" for item in reused.inventories if item.origin != "catalogue")
    persisted = [json.loads(path.read_text()) for path in mounted.cache_root.rglob("*.json")]
    assert any("source.inventory_unresolved" in json.dumps(value) for value in persisted)

    synthetic_provider.bind_transport(transport)
    with pytest.raises(IssuePolicyError) as caught:
        rr.fetch(selection, start="2024-01-02", end="2024-01-02", cache="reuse", on_issue="raise")
    assert any(issue.code == "source.inventory_unresolved" for issue in caught.value.issues)
    unresolved = rr.pick(selection, series_id="unresolved-source-identity", on_issue="ignore")
    synthetic_provider.bind_transport(NoNetwork())
    with pytest.raises(IssuePolicyError) as unresolved_error:
        rr.fetch(unresolved, start="2024-01-02", end="2024-01-02", cache="reuse", on_issue="raise")
    assert any(issue.code == "source.inventory_unresolved" for issue in unresolved_error.value.issues)
    assert attempted == []


def test_cached_success_does_not_inherit_failure_for_an_unrequested_window(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    transport = ScriptedTransport(
        lambda _req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id="ts-s1-daily",
                    variant="ts-s1-daily",
                    observations=[SyntheticObservationRow(time=datetime(2024, 1, 2), value=42.0, time_zone="unknown")],
                )
            ]
        )
    )
    mounted = synthetic_provider.mount_live(live_hydro_spec(), transport=transport)
    selection = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station="S1",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        variant="ts-s1-daily",
    )
    healthy = rr.fetch(selection, start="2024-01-02", end="2024-01-02", cache="reuse", on_issue="raise")
    synthetic_provider.bind_transport(refused_transport(status_code=503))
    failed = rr.fetch(selection, start="2024-01-05", end="2024-01-05", cache="refresh", on_issue="ignore")
    assert failed.issues
    restored = rr.fetch(selection, start="2024-01-02", end="2024-01-02", cache="reuse", on_issue="raise")
    pt.assert_frame_equal(restored.data, healthy.data)
    assert restored.issues == healthy.issues
    assert restored.provenance.calls_made == healthy.provenance.calls_made


def test_public_authenticated_source_provenance_excludes_request_headers(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.setenv("SYNTH_SECRET_TOKEN", "sentinel-header-value")
    transport = ScriptedTransport(
        lambda _req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id="ts-s1-daily",
                    variant="ts-s1-daily",
                    observations=[SyntheticObservationRow(time=datetime(2020, 1, 15), value=33.0, time_zone="unknown")],
                )
            ]
        )
    )
    mounted = synthetic_provider.mount_live(
        live_hydro_spec(),
        transport=transport,
        required_credentials=("SYNTH_SECRET_TOKEN",),
        credential_headers=(CredentialHeaderBinding("SYNTH_SECRET_TOKEN", "X-Api-Key", ("https://example.test",)),),
    )
    selection = rr.pick(
        rr.find(
            provider=str(mounted.provider_id),
            station="S1",
            quantity="discharge",
            frequency="P1D",
            statistic="mean",
        ),
        variant="ts-s1-daily",
    )
    result = rr.fetch(selection, start="2020-01-10", end="2020-01-20", receipts=True, on_issue="ignore")
    assert result.provenance.calls_made
    assert all(
        not {"headers", "request_headers", "ordinary_headers"}.intersection(call)
        for call in result.provenance.calls_made
    )


def test_mixed_finite_variant_cannot_silently_drop_unknown_selector(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = _versioned_spec()
    transport = ScriptedTransport(
        lambda req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="S1",
                    product_id="discharge_daily_mean",
                    published_id=str((req.params or {})["variant"]),
                    variant=str((req.params or {})["variant"]),
                    observations=[SyntheticObservationRow(time=datetime(2024, 1, 2), value=14.5, time_zone="+00:00")],
                )
            ]
        )
    )
    mounted = synthetic_provider.mount_live(spec, stages=_versioned_stages(spec), transport=transport)
    selection = rr.pick(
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
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")
    assert result.data.height == 1
    assert any(
        outcome.requested_selector is not None and outcome.requested_selector.value == "unresolved-selector"
        for outcome in result.outcomes
    )
