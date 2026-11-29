"""Acquire NRFA ``/time-series`` and shared ``/station-info`` peak metadata payloads."""

from __future__ import annotations

import calendar
import json
from collections.abc import Hashable, Mapping
from datetime import datetime, time
from typing import cast

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCoordinates,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.uk_nrfa.config import (
    UkNrfaPeakMetadataCoordinates,
    UkNrfaSourceCoordinates,
)
from rivretrieve._internal.providers.uk_nrfa.series import (
    PEAK_REJECTED_PERIOD_PRODUCTS,
    build_peak_rejection_annotations,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupFailureResult,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, SourceSeries
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import (
    HttpMethod,
    Transport,
    TransportRequest,
)

_BASE_URL = "https://nrfaapps.ceh.ac.uk/nrfa/ws"
_MONTHLY_PRODUCTS: frozenset[str] = frozenset({"gmf", "nmf"})
_PEAK_METADATA_LOOKUP_KEY = "uk_nrfa_peak_metadata"
UK_NRFA_SERVICE_ID = "uk_nrfa.ws"


def extract_peak_metadata_row(content: bytes, station: str) -> Mapping[str, object]:
    """Decode and validate one station's ``/station-info`` ``peak-flow-metadata`` JSON row."""
    try:
        text = content.decode("utf-8")
        document = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise UnsupportedSourceStructureError(
            f"NRFA station-info payload for station {station} is not valid JSON"
        ) from exc

    if not isinstance(document, dict):
        raise UnsupportedSourceStructureError(f"NRFA station-info payload for station {station} must be a JSON object")
    rows = document.get("data")
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise UnsupportedSourceStructureError(
            f"NRFA station-info payload for station {station} must carry one station row in data"
        )
    row = cast("Mapping[str, object]", rows[0])
    raw_id = row.get("id")
    if type(raw_id) is not int or raw_id < 0 or str(raw_id) != station:
        raise UnsupportedSourceStructureError(
            f"NRFA station-info row id {raw_id!r} differs from requested station {station!r}"
        )
    build_peak_rejection_annotations(row, series=())
    return row


def _validate_need(need: ConsumerNeed, config: ProviderConfig) -> None:
    if not isinstance(need.station, str) or not need.station:
        raise FatalContractError("uk_nrfa fetch requires non-empty station identifiers")
    product_cfg = config.products.get(need.product)
    if product_cfg is None:
        raise FatalContractError(f"uk_nrfa product is absent from provider config: {need.product}")
    coords = product_cfg.coordinates.value
    if (
        not isinstance(coords, UkNrfaSourceCoordinates)
        or coords.data_type != str(need.product)
        or coords.peak_metadata_content is not None
    ):
        raise FatalContractError(f"uk_nrfa product has invalid configured source coordinates: {need.product}")
    if str(need.product) in _MONTHLY_PRODUCTS:
        if need.rendered != ():
            raise FatalContractError(f"uk_nrfa unwindowed monthly product received rendered windows: {need.product}")
    elif len(need.rendered) != 1 or need.rendered[0].stop is None:
        raise FatalContractError(f"uk_nrfa windowed product requires one bounded rendered window: {need.product}")


def _request_target(
    station: str, product: ProductId, known_series: tuple[SourceSeries, ...]
) -> SourceSeries | SourceRequestTarget:
    matching = tuple(item for item in known_series if item.station_id == station and item.product_id == str(product))
    if len(matching) == 1:
        return matching[0]
    return SourceRequestTarget(station, str(product))


class UkNrfaRequestPlanner:
    """Plan NRFA ``/time-series`` calls with one deduplicated ``/station-info`` peak lookup per station."""

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        for need in needs:
            _validate_need(need, config)

        peak_by_station: dict[str, list[ConsumerNeed]] = {}
        for need in needs:
            if str(need.product) in PEAK_REJECTED_PERIOD_PRODUCTS:
                peak_by_station.setdefault(need.station, []).append(need)

        lookups: list[PlannedLookup] = []
        for station, station_needs in peak_by_station.items():
            consumers = tuple(station_needs)
            lookups.append(
                PlannedLookup(
                    key=_PEAK_METADATA_LOOKUP_KEY,
                    consumers=consumers,
                    request=TransportRequest(
                        method=HttpMethod.GET,
                        url=f"{_BASE_URL}/station-info",
                        params={"station": station, "format": "json-object", "fields": "id,peak-flow-metadata"},
                        headers={"Accept": "application/json"},
                    ),
                    source_coordinates=SourceCoordinates(UkNrfaPeakMetadataCoordinates()),
                    fetch_window=consumers[0].fetch_window,
                    emit_payload=True,
                    record_auxiliary_call=False,
                    service_id=UK_NRFA_SERVICE_ID,
                )
            )
        return tuple(lookups)

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        for need in needs:
            _validate_need(need, config)

        validated_peak_by_station: dict[str, bytes | None] = {}
        requests: list[PlannedObservationRequest] = []
        for need in needs:
            if str(need.product) in PEAK_REJECTED_PERIOD_PRODUCTS:
                resolved = lookups.get((_PEAK_METADATA_LOOKUP_KEY, need.station, need.product))
                if resolved is None or isinstance(resolved, LookupFailureResult):
                    continue
                if isinstance(resolved.value, Payload):
                    raw_peak = resolved.value.content
                elif isinstance(resolved.value, bytes):
                    raw_peak = resolved.value
                else:
                    continue
                if need.station not in validated_peak_by_station:
                    try:
                        extract_peak_metadata_row(raw_peak, need.station)
                    except UnsupportedSourceStructureError:
                        validated_peak_by_station[need.station] = None
                    else:
                        validated_peak_by_station[need.station] = raw_peak
                peak_metadata_content = validated_peak_by_station[need.station]
                if peak_metadata_content is None:
                    continue
                prerequisite_ids: tuple[str, ...] = (resolved.acquisition_id,)
            else:
                prerequisite_ids = ()
                peak_metadata_content = None

            params: dict[str, str] = {
                "station": need.station,
                "data-type": str(need.product),
                "format": "json-object",
                "dates": "true",
                "flags": "true",
            }
            obs_fetch_window = need.fetch_window
            if str(need.product) not in _MONTHLY_PRODUCTS:
                window_item = need.rendered[0]
                assert window_item.stop is not None
                params["start-date"] = window_item.start
                params["end-date"] = window_item.stop
            else:
                fw_start = datetime.fromisoformat(need.fetch_window.start.isoformat())
                fw_end = datetime.fromisoformat(need.fetch_window.end.isoformat())
                last_day = calendar.monthrange(fw_end.year, fw_end.month)[1]
                obs_fetch_window = _make_fetch_window(
                    WindowEndpoint.from_datetime(datetime.combine(fw_start.date().replace(day=1), time.min)),
                    WindowEndpoint.from_datetime(datetime.combine(fw_end.date().replace(day=last_day), time.max)),
                )

            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=TransportRequest(
                        method=HttpMethod.GET,
                        url=f"{_BASE_URL}/time-series",
                        params=params,
                        headers={"Accept": "application/json"},
                    ),
                    source_coordinates=SourceCoordinates(
                        UkNrfaSourceCoordinates(
                            data_type=str(need.product),
                            peak_metadata_content=peak_metadata_content,
                        )
                    ),
                    fetch_window=obs_fetch_window,
                    prerequisite_acquisition_ids=prerequisite_ids,
                    failure_targets=(_request_target(need.station, need.product, need.known_series),),
                    service_id=UK_NRFA_SERVICE_ID,
                )
            )

        return ObservationPlan(requests=tuple(requests))


def fetch(
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    rendered_windows: Mapping[ProductId, tuple[RenderedWindow, ...]],
    fetch_window: FetchWindow,
    config: ProviderConfig,
    transport: Transport,
    *,
    scope: SeriesScope | None = None,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceAcquisition:
    """Fetch bounded NRFA time-series responses with one shared peak-metadata lookup per station."""
    if not stations or not products or any(not isinstance(s, str) or not s for s in stations):
        raise FatalContractError("uk_nrfa fetch requires non-empty stations and products")
    start = datetime.fromisoformat(fetch_window.start.isoformat())
    end = datetime.fromisoformat(fetch_window.end.isoformat())
    interval = RequestedInterval(start, end, axis=TimeAxis.NATIVE)
    window = SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE)
    needs = tuple(
        ConsumerNeed(
            station=station,
            product=product,
            scope=(
                scope
                if scope is not None
                else SeriesScope(
                    provider_ids=("uk_nrfa",),
                    station_ids=(station,),
                    product_ids=(str(product),),
                )
            ),
            known_series=known_series,
            interval=interval,
            window=window,
            fetch_window=fetch_window,
            rendered=rendered_windows.get(product, ()),
        )
        for station in stations
        for product in products
    )
    return execute_planned_acquisition(UkNrfaRequestPlanner(), needs, config, transport)


__all__ = ("UK_NRFA_SERVICE_ID", "UkNrfaRequestPlanner", "extract_peak_metadata_row", "fetch")
