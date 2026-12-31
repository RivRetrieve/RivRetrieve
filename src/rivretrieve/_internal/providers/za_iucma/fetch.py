"""Acquire South Africa (Inkomati-Usuthu) IUCMA Water DSS v2 JSON observation payloads."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from rivretrieve._internal.engine import (
    ProviderConfig,
    SourceCoordinates,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    failure_targets_for_consumers,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    RetrievalOutcome,
    TimeAxis,
    stable_id,
)
from rivretrieve._internal.transport import HttpMethod, TransportRequest

from .config import ZaIucmaCoordinates
from .plugin import PROVIDER_ID, WATERDSS_SERVICE_ID

WATERDSS_DATATABLE_URL = "https://riverops.iucma.co.za/Dashboard/ApiGet/DashboardDataTable"


def build_timeseries_request(timeseries_id: str, start: str, stop: str) -> TransportRequest:
    """Build one stateless WaterDSSWeb v2 ``TimeSeries`` GET request."""
    return TransportRequest(
        method=HttpMethod.GET,
        url=WATERDSS_DATATABLE_URL,
        params={
            "dashboard_type": "Dashboard",
            "dashboard_name": "Timeseries View",
            "dashboard_id": "TimeseriesView",
            "dashboard_view": "TimeseriesView",
            "dashboard_table": "TimeSeries",
            "timeseries_id": timeseries_id,
            "datestart": start,
            "dateend": stop,
        },
        headers={"Accept": "application/json"},
    )


def _resolve_timeseries_uuid(
    need: ConsumerNeed,
    series_uuids: Mapping[tuple[str, str], str],
) -> str | None:
    key = (need.station, str(need.product))
    packaged = series_uuids.get(key)
    if packaged is not None:
        return packaged
    for series in need.known_series:
        if (
            series.station_id == need.station
            and series.product_id == str(need.product)
            and series.identity.published_id is not None
        ):
            return series.identity.published_id
    return None


@dataclass(frozen=True, slots=True)
class ZaIucmaRequestPlanner:
    """Stateless request planner for IUCMA Water DSS v2 observation endpoints."""

    series_uuids: Mapping[tuple[str, str], str]

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        del needs, config
        return ()

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[object, LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        del lookups
        requests: list[PlannedObservationRequest] = []
        inventories: list[InventorySnapshot] = []
        outcomes: list[RetrievalOutcome] = []

        for need in needs:
            try:
                configured = config.products[need.product].coordinates.value
            except KeyError as exc:
                raise FatalContractError(f"{PROVIDER_ID} product absent from provider config: {need.product}") from exc
            if not isinstance(configured, ZaIucmaCoordinates):
                raise FatalContractError(f"{PROVIDER_ID} product has invalid source coordinates: {need.product}")

            ts_uuid = _resolve_timeseries_uuid(need, self.series_uuids)
            if ts_uuid is None:
                inv_id = stable_id(str(PROVIDER_ID), need.station, str(need.product), "absent_series_uuid")
                reason = f"Station {need.station} has no published {configured.variant} series in IUCMA Water DSS"
                inventories.append(
                    InventorySnapshot(
                        snapshot_id=inv_id,
                        scope=need.scope,
                        members=(),
                        completeness=InventoryCompleteness.COMPLETE,
                        access=f"WaterDSSWeb v2 catalogue ({configured.variant})",
                        origin="catalogue",
                        evidence=(f"catalogue:{PROVIDER_ID}:source.station_product.jstree_links",),
                        window=need.window,
                        reason=reason,
                    )
                )
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(
                            str(PROVIDER_ID),
                            need.station,
                            str(need.product),
                            need.window.model_dump_json(),
                            OutcomeStatus.NO_MATCH,
                        ),
                        series_id=None,
                        station_id=need.station,
                        product_id=str(need.product),
                        window=need.window,
                        status=OutcomeStatus.NO_MATCH,
                        reason=reason,
                    )
                )
                continue

            if not need.rendered:
                raise FatalContractError(f"{PROVIDER_ID} requires rendered windows for {need.station}/{need.product}")

            for rendered in need.rendered:
                if rendered.start is None or rendered.stop is None:
                    raise FatalContractError(
                        f"{PROVIDER_ID} requires explicit start and stop bounds for {need.station}/{need.product}"
                    )
                bounds = rendered.bounds if rendered.bounds is not None else need.fetch_window
                requests.append(
                    PlannedObservationRequest(
                        consumers=(need,),
                        request=build_timeseries_request(ts_uuid, rendered.start, rendered.stop),
                        source_coordinates=SourceCoordinates(configured),
                        fetch_window=bounds,
                        acquisition_axis=TimeAxis.NATIVE,
                        failure_targets=failure_targets_for_consumers((need,)),
                        service_id=WATERDSS_SERVICE_ID,
                    )
                )

        return ObservationPlan(
            requests=tuple(requests),
            inventories=tuple(inventories),
            outcomes=tuple(outcomes),
        )


__all__ = [
    "WATERDSS_DATATABLE_URL",
    "ZaIucmaRequestPlanner",
    "build_timeseries_request",
]
