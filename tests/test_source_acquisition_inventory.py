"""SourceAcquisition metadata and real parse output form one bounded retrieval proof."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

import polars.testing as pl_testing
import pytest

from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import ObservationRequest, RequestedWindow, SourceAcquisition, WindowEndpoint
from rivretrieve._internal.observations import ObservationProvenance
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.request_planning import ObservationPlan, PlannedLookup, ResolvedLookup
from rivretrieve._internal.source_series import (
    EvidenceFact,
    InventoryCompleteness,
    InventorySnapshot,
    RestrictionKind,
    SeriesScope,
    stable_id,
)
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import HttpMethod, TransportFailure, TransportFailureReason, TransportRequest
from tests._synthetic import (
    DEFAULT_RETRIEVED_AT,
    ScriptedTransport,
    SyntheticCatalogueSpec,
    SyntheticObservationRow,
    SyntheticRequestPlanner,
    SyntheticSeriesSpec,
    SyntheticStationSpec,
    build_live_stages,
    daily_discharge_product,
    synthetic_json_document,
    synthetic_series_payload,
)


def _reconciliation_spec(provider_id: str = "zz_reconcile") -> SyntheticCatalogueSpec:
    product = daily_discharge_product(
        source_unit="m3/s",
        time_zone="+00:00",
        namespace=f"{provider_id}.version",
        published_id="1",
    )
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        name="Synthetic Reconciliation Agency",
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


class _ReconcilingPlanner(SyntheticRequestPlanner):
    def __init__(self, spec: SyntheticCatalogueSpec, *, control: str) -> None:
        super().__init__(spec, service_id=f"{spec.provider_id}.api")
        self._control = control

    def plan_lookups(self, needs, config):
        product_spec = self._spec.product_by_id("discharge_daily_mean")
        lookups: list[PlannedLookup] = []
        for need in needs:

            def _on_response(response, consumers, acquisition_id, cfg, _need=need):
                del consumers, cfg
                definitions = tuple(
                    entry.source_series(self._spec.provider_id, product_spec).model_copy(
                        update={
                            "identity": entry.identity(self._spec.provider_id, product_spec).model_copy(
                                update={"origin": "response"}
                            )
                        }
                    )
                    for entry in self._spec.resolved_series()
                )
                scope = SeriesScope(
                    provider_ids=(self._spec.provider_id,),
                    station_ids=(_need.station,),
                    product_ids=(str(_need.product),),
                )
                snapshot = InventorySnapshot(
                    snapshot_id=stable_id(self._spec.provider_id, _need.station, str(_need.product), acquisition_id),
                    scope=scope,
                    members=tuple(item.series_id for item in definitions),
                    member_facts=tuple((item.series_id, tuple(f.facts_id for f in item.facts)) for item in definitions),
                    completeness=InventoryCompleteness.COMPLETE,
                    access="Synthetic Series currently published versions",
                    origin="response",
                    acquired_at=response.retrieved_at,
                    window=None,
                    evidence=(f"source-call:{acquisition_id}",),
                )
                return ResolvedLookup(
                    value=("1", "2", "3"),
                    acquisition_id=acquisition_id,
                    series=definitions,
                    inventories=(snapshot,),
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
                    on_response=_on_response,
                )
            )
        return tuple(lookups)

    def plan_observations(self, needs, lookups, config):
        expanded = []
        for need in needs:
            lookup = lookups[(("series", need.station, need.product), need.station, need.product)]
            assert isinstance(lookup, ResolvedLookup)
            for version in lookup.value:
                expanded.append(
                    replace(
                        need,
                        scope=need.scope.model_copy(
                            update={
                                "restriction": RestrictionKind.EXPLICIT,
                                "variants": (version,),
                                "series_ids": (),
                            }
                        ),
                        known_series=lookup.series,
                    )
                )
        plan = super().plan_observations(tuple(expanded), lookups, config)

        def _apply_control(acquired: SourceAcquisition) -> SourceAcquisition:
            assert isinstance(acquired, SourceAcquisition)
            snapshot = acquired.inventories[0]
            series = acquired.series
            if self._control == "unknown-member":
                missing = series[-1].series_id
                snapshot = snapshot.model_copy(
                    update={
                        "members": tuple(k for k in snapshot.members if k != missing),
                        "member_facts": tuple((k, v) for k, v in snapshot.member_facts if k != missing),
                    }
                )
            if self._control in ("different-facts", "unestablished-metadata-facts"):
                definition = series[0]
                fact = definition.facts[0]
                if self._control == "different-facts":
                    fact = fact.model_copy(
                        update={
                            "facts_id": fact.facts_id + "/metadata-control",
                            "statistic": fact.statistic.model_copy(update={"value": "instantaneous"}),
                        }
                    )
                else:
                    fact = fact.model_copy(
                        update={
                            "facts_id": fact.facts_id + "/metadata-control",
                            "source_unit": EvidenceFact(),
                            "normalized_unit": None,
                        }
                    )
                definition = definition.model_copy(update={"facts": (fact,)})
                series = (definition, *series[1:])
                snapshot = snapshot.model_copy(
                    update={
                        "member_facts": tuple(
                            (item.series_id, tuple(f.facts_id for f in item.facts)) for item in series
                        )
                    }
                )
            return replace(acquired, series=series, inventories=(snapshot, *acquired.inventories[1:]))

        return ObservationPlan(requests=plan.requests, finalize=_apply_control)


@pytest.mark.parametrize(
    "control", ["unchanged", "unknown-member", "different-facts", "unestablished-metadata-facts", "failure"]
)
def test_acquisition_reconciliation_does_not_hide_unsettled_observations(tmp_path: Path, control: str) -> None:
    spec = _reconciliation_spec()
    base = build_live_stages(spec)
    stages = replace(base, request_planner=_ReconcilingPlanner(spec, control=control))

    def _handle(request: TransportRequest):
        if request.url.endswith("/Series"):
            return synthetic_json_document([])
        variant = str((request.params or {})["variant"])
        if control == "failure" and variant == "3":
            raise TransportFailure(request, TransportFailureReason.RETRY_EXHAUSTED, 3, status_code=503)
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
                            value=float(variant) * 10.0,
                            time_zone="+00:00",
                        )
                    ],
                )
            ]
        )

    transport = ScriptedTransport(_handle, retrieved_at=DEFAULT_RETRIEVED_AT)
    request = ObservationRequest(
        ProviderId(spec.provider_id),
        ("S1",),
        (ProductId("discharge_daily_mean"),),
        RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2024, 1, 2)),
            WindowEndpoint.from_datetime(datetime(2024, 1, 2, 23, 59, 59, 999999)),
        ),
        scope=SeriesScope(
            provider_ids=(spec.provider_id,),
            station_ids=("S1",),
            product_ids=("discharge_daily_mean",),
        ),
    )

    def run():
        return drive(
            request,
            stages,  # type: ignore[arg-type]
            provenance=ObservationProvenance(source="Synthetic", provider_id=ProviderId(spec.provider_id)),
            transport=transport,
            cache="reuse",
            store=StoreRoot(tmp_path / "store"),
        )

    first = run()
    assert first.canonical_rows.height == (2 if control == "failure" else 3)
    metadata_snapshots = [
        item
        for item in first.inventories
        if "reconciled" not in item.access and item.access.startswith("Synthetic Series")
    ]
    assert metadata_snapshots and metadata_snapshots[0].acquired_at == DEFAULT_RETRIEVED_AT
    settled = [item for item in first.inventories if "reconciled" in item.access]
    assert len(settled) == 1
    assert settled[0].window.start == datetime(2024, 1, 2)
    assert settled[0].window.end == datetime(2024, 1, 2, 23, 59, 59, 999999)
    assert settled[0].completeness == ("complete" if control == "unchanged" else "incomplete")
    assert any("source-inventory:" in evidence for evidence in settled[0].evidence)
    second = run()
    pl_testing.assert_frame_equal(second.canonical_rows, first.canonical_rows)
    assert len(transport.calls) == (4 if control == "unchanged" else 8)
    if control in ("different-facts", "unestablished-metadata-facts"):
        assert not any(issue.severity in ("warning", "error") for issue in first.issues)
