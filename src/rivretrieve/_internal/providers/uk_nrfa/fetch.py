"""Acquire NRFA ``/time-series`` and shared ``/station-info`` peak metadata payloads."""

from __future__ import annotations

import json
from collections.abc import Hashable, Mapping
from datetime import datetime
from typing import cast

import polars as pl

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    RowsSchema,
    SourceAcquisition,
    SourceCoordinates,
    StopConvention,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.uk_nrfa.config import (
    UkNrfaPeakMetadataCoordinates,
    UkNrfaPeakRejectionMetadata,
    UkNrfaSourceCoordinates,
)
from rivretrieve._internal.providers.uk_nrfa.series import (
    PEAK_REJECTED_PERIOD_PRODUCTS,
    parse_peak_rejection_metadata,
)
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupFailureResult,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    execute_planned_acquisition,
    merge_fetch_windows,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import (
    HttpMethod,
    Transport,
    TransportRequest,
)
from rivretrieve._internal.window_planning import plan_windows

_BASE_URL = "https://nrfaapps.ceh.ac.uk/nrfa/ws"
_MONTHLY_PRODUCTS: frozenset[str] = frozenset({"gmf", "nmf"})
_PEAK_METADATA_LOOKUP_KEY = "uk_nrfa_peak_metadata"
_PROVIDER_ID = ProviderId("uk_nrfa")
_MONTHLY_BOUNDS_DECLARATION = WindowDeclaration(
    WindowGranularity("capped-month-span"),
    WindowRenderingVocabulary.DATE,
    StopConvention.INCLUSIVE,
    size=12000,
)
UK_NRFA_SERVICE_ID = "uk_nrfa.ws"


def _extract_peak_metadata(content: bytes, station: str) -> tuple[Mapping[str, object], UkNrfaPeakRejectionMetadata]:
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
    return row, parse_peak_rejection_metadata(row)


def extract_peak_metadata_row(content: bytes, station: str) -> Mapping[str, object]:
    """Decode and validate one station's ``/station-info`` ``peak-flow-metadata`` JSON row."""
    row, _ = _extract_peak_metadata(content, station)
    return row


def _resolve_peak_metadata_lookup(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
) -> tuple[UkNrfaPeakRejectionMetadata | None, Mapping[tuple[str, ProductId], ParsedSeries]]:
    del config
    stations = {station for station, _ in pair_payloads}
    if len(stations) != 1:
        raise FatalContractError("uk_nrfa peak-metadata lookup must target exactly one station")
    station = next(iter(stations))
    try:
        _, metadata = _extract_peak_metadata(payload.content, station)
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
        failed_by_pair: dict[tuple[str, ProductId], ParsedSeries] = {}
        for pair_key, pair_payload in pair_payloads.items():
            pair_station, pair_product = pair_key
            window = SeriesWindow(
                start=datetime.fromisoformat(pair_payload.fetch_window.start.isoformat()),
                end=datetime.fromisoformat(pair_payload.fetch_window.end.isoformat()),
                axis=pair_payload.acquisition_axis,
            )
            outcome = RetrievalOutcome(
                outcome_id=stable_id(pair_payload.acquisition_id, pair_station, str(pair_product), "failed"),
                series_id=None,
                station_id=pair_station,
                product_id=str(pair_product),
                window=window,
                status=OutcomeStatus.FAILED,
                reason=reason,
                retrieved_at=retrieved,
            )
            issue = Issue(
                severity="error",
                code="source.unsupported_structure",
                message=reason,
                details={
                    "station_id": pair_station,
                    "product_id": str(pair_product),
                    "outcome_id": outcome.outcome_id,
                },
                provider_id=_PROVIDER_ID,
            )
            failed_by_pair[pair_key] = ParsedSeries(
                pl.DataFrame(schema=RowsSchema.polars_schema),
                (),
                (),
                (outcome,),
                (issue,),
            )
        return None, failed_by_pair
    empty = ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), ())
    return metadata, dict.fromkeys(pair_payloads, empty)


def _full_month_fetch_window(fetch_window: FetchWindow) -> FetchWindow:
    month_windows = plan_windows(fetch_window, _MONTHLY_BOUNDS_DECLARATION)
    bounds = [window.bounds for window in month_windows if window.bounds is not None]
    if not bounds:
        raise FatalContractError("uk_nrfa monthly window planning produced no bounded windows")
    return merge_fetch_windows(bounds)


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
        or coords.peak_metadata is not None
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
                    fetch_window=merge_fetch_windows([need.fetch_window for need in consumers]),
                    emit_payload=True,
                    record_auxiliary_call=False,
                    service_id=UK_NRFA_SERVICE_ID,
                    resolve_payload=_resolve_peak_metadata_lookup,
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

        requests: list[PlannedObservationRequest] = []
        for need in needs:
            if str(need.product) in PEAK_REJECTED_PERIOD_PRODUCTS:
                resolved = lookups.get((_PEAK_METADATA_LOOKUP_KEY, need.station, need.product))
                if resolved is None or isinstance(resolved, LookupFailureResult):
                    continue
                if not isinstance(resolved.value, UkNrfaPeakRejectionMetadata):
                    continue
                peak_metadata: UkNrfaPeakRejectionMetadata | None = resolved.value
                prerequisite_ids: tuple[str, ...] = (resolved.acquisition_id,)
            else:
                prerequisite_ids = ()
                peak_metadata = None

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
                obs_fetch_window = _full_month_fetch_window(need.fetch_window)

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
                            peak_metadata=peak_metadata,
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
