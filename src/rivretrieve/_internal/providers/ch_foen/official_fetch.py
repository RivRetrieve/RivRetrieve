"""Acquire bounded anonymous official GraphQL queries and preserve partial results."""

from __future__ import annotations

import json
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import uuid4

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    InterpretedPayload,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCallOrigin,
    SourceCoordinates,
    SourceQuery,
    UnknownOriginFact,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.ch_foen.official_config import TIMESTAMP_PRECISION, OfficialRoute
from rivretrieve._internal.providers.ch_foen.official_parse import parse_records
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    SubdivisionStep,
    WindowSubdivisionSpec,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    TimeAxis,
)
from rivretrieve._internal.transport import (
    HttpMethod,
    ReplaySafety,
    Transport,
    TransportRequest,
    TransportResponse,
)
from rivretrieve._internal.window_planning import subdivide_window

_ENDPOINT = "https://data.bafu.admin.ch/api"
# Public pagination documentation defines this omitted-limit rejection.
_OVERFLOW = "Query returned more than 10000 rows. Please narrow your query using filters or specify a limit."


class _ResponseMeaning(StrEnum):
    COMPLETE = "complete"
    OVERFLOW = "overflow"


def _series_window_from_bounds(bounds: FetchWindow) -> SeriesWindow:
    return SeriesWindow(
        start=datetime.fromisoformat(bounds.start.isoformat()),
        end=datetime.fromisoformat(bounds.end.isoformat()),
    )


def _graphql_request(query: str) -> TransportRequest:
    return TransportRequest(
        HttpMethod.POST,
        _ENDPOINT,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        body=json.dumps({"query": query}),
        replay_safety=ReplaySafety.SAFE,
    )


@dataclass(frozen=True, slots=True)
class _WindowResponseHandler:
    coordinates: OfficialRoute
    window: RenderedWindow
    query: str
    timestamp_precision: timedelta

    def __call__(
        self,
        response: TransportResponse,
        consumers: tuple[ConsumerNeed, ...],
        acq_id: str,
        cfg: ProviderConfig,
    ) -> SubdivisionStep:
        if not consumers:
            raise FatalContractError("Official Swiss response handling requires at least one consumer")
        if self.window.bounds is None or self.window.stop is None:
            raise FatalContractError("Official Swiss acquisition requires engine-rendered bounds")
        bounds = self.window.bounds
        interval = _series_window_from_bounds(bounds)
        origin = SourceCallOrigin(
            response.url,
            response.request_parameters,
            response.status_code,
            response.retrieved_at,
            response.content_type or UnknownOriginFact(),
            UnknownOriginFact(),
            SourceQuery(self.query, ()),
            attempts=response.attempts,
            attempt_traces=response.attempt_traces,
            acquisition_id=acq_id,
        )
        meaning, reason, records = _decode_response_meaning(response.content, self.coordinates.route)
        if reason is not None:
            if meaning is _ResponseMeaning.OVERFLOW:
                children = subdivide_window(self.window, precision=self.timestamp_precision)
                if children:
                    child_requests = tuple(
                        _build_window_request(
                            tuple(replace(consumer, rendered=(child,)) for consumer in consumers),
                            self.coordinates,
                            child,
                            timestamp_precision=self.timestamp_precision,
                        )
                        for child in children
                    )
                    return SubdivisionStep(
                        children=child_requests,
                        stop_parent=True,
                        record_parent_call=True,
                        parent_origin=origin,
                    )
            failed_outcomes = tuple(
                RetrievalOutcome(
                    outcome_id=uuid4().hex,
                    series_id=None,
                    station_id=consumer.station,
                    product_id=str(consumer.product),
                    window=interval,
                    status=OutcomeStatus.FAILED,
                    reason=reason,
                    retrieved_at=response.retrieved_at,
                    calls=(acq_id,),
                )
                for consumer in consumers
            )
            return SubdivisionStep(
                children=(),
                outcomes=failed_outcomes,
                stop_parent=True,
                record_parent_call=True,
                parent_origin=origin,
            )

        if records is None:
            raise FatalContractError("Official Swiss successful response lacks decoded records")
        payloads: list[Payload] = []
        interpretations: list[InterpretedPayload] = []
        for idx, consumer in enumerate(consumers):
            payload_acq_id = acq_id if len(consumers) == 1 else f"{acq_id}:{idx}"
            payload = Payload(
                SourceCoordinates(self.coordinates),
                ((consumer.station, consumer.product),),
                bounds,
                response.content,
                origin,
                response.prerequisite_calls,
                consumer.scope,
                consumer.known_series,
                attempt_traces=response.attempt_traces,
                acquisition_id=payload_acq_id,
            )
            parsed = parse_records(payload, cfg, records)
            payloads.append(payload)
            interpretations.append(InterpretedPayload.from_payload(payload, parsed))
        del records
        return SubdivisionStep(
            children=(),
            payloads=tuple(payloads),
            interpretations=tuple(interpretations),
            stop_parent=True,
            record_parent_call=False,
        )


def _build_window_request(
    consumers: tuple[ConsumerNeed, ...],
    coordinates: OfficialRoute,
    window: RenderedWindow,
    *,
    timestamp_precision: timedelta,
) -> PlannedObservationRequest:
    if not consumers:
        raise FatalContractError("Official Swiss acquisition requires at least one consumer")
    if window.bounds is None or window.stop is None:
        raise FatalContractError("Official Swiss acquisition requires engine-rendered bounds")
    query = _query(consumers[0].station, coordinates, window)
    bounds = window.bounds
    handler = _WindowResponseHandler(
        coordinates=coordinates,
        window=window,
        query=query,
        timestamp_precision=timestamp_precision,
    )
    return PlannedObservationRequest(
        consumers=consumers,
        request=_graphql_request(query),
        source_coordinates=SourceCoordinates(coordinates),
        fetch_window=bounds,
        failure_targets=tuple(SourceRequestTarget(consumer.station, str(consumer.product)) for consumer in consumers),
        service_id="ch_foen.bafu_graphql",
        subdivision=WindowSubdivisionSpec(on_response=handler),
    )


class ChFoenRequestPlanner:
    """Plan BAFU Hydro Data GraphQL queries with overflow window bisection."""

    def __init__(self, *, timestamp_precision: timedelta = TIMESTAMP_PRECISION) -> None:
        self._timestamp_precision = timestamp_precision

    def plan_lookups(
        self,
        needs: tuple[ConsumerNeed, ...],
        config: ProviderConfig,
    ) -> tuple[PlannedLookup, ...]:
        del needs, config
        return ()

    def _window_request(
        self,
        need: ConsumerNeed,
        coordinates: OfficialRoute,
        window: RenderedWindow,
    ) -> PlannedObservationRequest:
        return _build_window_request(
            (need,),
            coordinates,
            window,
            timestamp_precision=self._timestamp_precision,
        )

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        del lookups
        requests: list[PlannedObservationRequest] = []
        for need in needs:
            coordinates = config.products[need.product].coordinates.value
            if not isinstance(coordinates, OfficialRoute):
                raise FatalContractError("Official Swiss acquisition requires official route coordinates")
            for window in need.rendered:
                requests.append(self._window_request(need, coordinates, window))
        return ObservationPlan(requests=tuple(requests))


def fetch(
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    rendered_windows: Mapping[ProductId, tuple[RenderedWindow, ...]],
    fetch_window: FetchWindow,
    config: ProviderConfig,
    transport: Transport,
    *,
    timestamp_precision: timedelta = TIMESTAMP_PRECISION,
    scope: SeriesScope | None = None,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceAcquisition:
    """Acquire bounded official FOEN GraphQL windows via the shared request planner."""
    start = datetime.fromisoformat(fetch_window.start.isoformat())
    end = datetime.fromisoformat(fetch_window.end.isoformat())
    interval = RequestedInterval(start, end, axis=TimeAxis.NATIVE)
    window = SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE)
    needs = tuple(
        ConsumerNeed(
            station=station,
            product=product,
            scope=(
                scope.model_copy(
                    update={"provider_ids": ("ch_foen",), "station_ids": (station,), "product_ids": (str(product),)}
                )
                if scope is not None
                else SeriesScope(provider_ids=("ch_foen",), station_ids=(station,), product_ids=(str(product),))
            ),
            known_series=known_series,
            interval=interval,
            window=window,
            fetch_window=fetch_window,
            rendered=rendered_windows[product],
        )
        for station in stations
        for product in products
    )
    return execute_planned_acquisition(
        ChFoenRequestPlanner(timestamp_precision=timestamp_precision),
        needs,
        config,
        transport,
    )


def _decode_response_meaning(content: bytes, route: str) -> tuple[_ResponseMeaning, str | None, list[object] | None]:
    """Decode and classify the envelope once, returning raw observation records on success."""
    try:
        document = json.loads(content)
    except (ValueError, UnicodeDecodeError):
        return _ResponseMeaning.COMPLETE, "Source response is not valid JSON", None
    if not isinstance(document, dict):
        return _ResponseMeaning.COMPLETE, "Source response is not an object", None
    errors = document.get("errors")
    if errors:
        overflow = (
            document.get("data") is None
            and isinstance(errors, list)
            and all(
                isinstance(error, dict)
                and error.get("errorType") == "ValidationError"
                and error.get("message") == _OVERFLOW
                and error.get("path") == ["water", "observations", route]
                for error in errors
            )
        )
        return (
            (_ResponseMeaning.OVERFLOW, "Source rejected the interval because it exceeds the row limit", None)
            if overflow
            else (
                _ResponseMeaning.COMPLETE,
                "Source GraphQL errors: "
                + json.dumps(
                    [
                        {key: error[key] for key in ("message", "errorType", "path") if key in error}
                        for error in errors
                        if isinstance(error, dict)
                    ]
                    if isinstance(errors, list)
                    else errors,
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                None,
            )
        )
    try:
        records = document["data"]["water"]["observations"][route]
    except (KeyError, TypeError):
        return _ResponseMeaning.COMPLETE, "Source response lacks the requested observation route", None
    if not isinstance(records, list):
        return _ResponseMeaning.COMPLETE, "Source observation route is not an array", None
    del document
    return _ResponseMeaning.COMPLETE, None, records


def _query(station: str, coordinates: OfficialRoute, window: RenderedWindow) -> str:
    station_filter = (
        f"stationNo: {{_eq: {json.dumps(station)}}}"
        if coordinates.route == "data_live"
        else (f"station: {{no: {{_eq: {json.dumps(station)}}}}}")
    )
    fields = (
        "stationNo parameterName timestamp value releaseStatus"
        if coordinates.route == "data_live"
        else ("station { no } parameterName tsName unitSymbol timestamp value releaseState")
    )
    return (
        "query { water { observations { "
        + coordinates.route
        + "(where: {"
        + station_filter
        + f", parameterName: {{_eq: {json.dumps(coordinates.parameter)}}}, timestamp: {{_gte: {json.dumps(window.start)}, _lt: {json.dumps(window.stop)}}}"
        + "}) { "
        + fields
        + " } } } }"
    )
