"""Acquire Environment Agency Hydrology API (``uk_ea``) readings, one measure per request.

Each station-product is requested through its published measure ``@id``:

1. The measure resource (``/hydrology/id/measures/{notation}.json``) establishes
   whether the measure exists. Its ``404`` "No results found" is reported as
   ``no_match``. The readings route cannot make this distinction: it answers
   ``200`` with ``items: []`` for an unknown measure as well as for an empty window.
2. Readings (``/readings.json``) are requested per planned span with
   ``mineq-dateTime``/``max-dateTime``, ``_limit`` and ``_view=full``. A response
   whose item count reaches its ``meta.limit`` is split in two and requested
   again; a window that cannot be split further fails rather than being reported
   as complete.

Any other HTTP failure is kept as a failed request for its station-product, and
independent station-products still return their readings.
"""

from __future__ import annotations

import json
import re
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from types import MappingProxyType
from typing import Literal
from uuid import uuid4

from rivretrieve._internal.authentication import CredentialExchangeError
from rivretrieve._internal.engine import (
    InterpretedPayload,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceCallOrigin,
    SourceCoordinates,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.uk_ea.config import (
    MEASURE_NAMESPACE,
    READINGS_LIMIT,
    TIMESTAMP_PRECISION,
    UkEaMeasureCoordinates,
    UkEaReadingsCoordinates,
)
from rivretrieve._internal.providers.uk_ea.parse import decode_readings, failed_readings, parse_decoded
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupFailureOutcome,
    LookupFailureResult,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    ResolvedLookup,
    SubdivisionStep,
    WindowSubdivisionSpec,
    failure_targets_for_consumers,
)
from rivretrieve._internal.source_acquisition import (
    FailedSourceRequest,
    SourceResponseMeaning,
    http_response_meaning,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    stable_id,
)
from rivretrieve._internal.transport import (
    HttpMethod,
    TransportFailure,
    TransportRequest,
    TransportResponse,
)
from rivretrieve._internal.window_planning import subdivide_window

__all__ = ["UK_EA_SERVICE_ID", "UkEaRequestPlanner", "measure_url"]

UK_EA_SERVICE_ID = "uk_ea.hydrology"

_PROVIDER_ID = ProviderId("uk_ea")
_ORIGIN = "https://environment.data.gov.uk"
_MEASURE_ID_PREFIX = "http://environment.data.gov.uk/hydrology/id/measures/"
_MEASURE_LOOKUP = "uk_ea_measure"
_NOT_FOUND_MESSAGE = "No results found"
# The measure resource answers an unknown measure with 404 "No results found". This mapping only
# classifies the failure for _is_unknown_measure, which reports no_match. Never pass it as a lookup's
# response_meanings: the driver treats NO_OBSERVATIONS as an empty answer, which an unknown measure is not.
_MEASURE_STATUS_MEANINGS = MappingProxyType({404: SourceResponseMeaning.NO_OBSERVATIONS})
_HEADERS = {"Accept": "application/json"}
# Published notations are URL-safe: SUIDs, composite keys and short codes joined by hyphens.
_NOTATION = re.compile(r"[A-Za-z0-9._~-]+")


def measure_url(measure: str) -> str:
    """Return the HTTPS measure resource route for a published measure ``@id``.

    The ``@id`` is the series identity, published over ``http://``; requests use
    ``https://environment.data.gov.uk``, the only origin of the service policy.
    """
    notation = measure.removeprefix(_MEASURE_ID_PREFIX)
    if notation == measure or _NOTATION.fullmatch(notation) is None:
        raise FatalContractError(f"uk_ea measure identity is not a published measure @id: {measure!r}")
    return f"{_ORIGIN}/hydrology/id/measures/{notation}"


def _need_measure(need: ConsumerNeed) -> str:
    measures = {
        item.identity.published_id
        for item in need.known_series
        if item.station_id == need.station
        and item.product_id == str(need.product)
        and item.identity.namespace == MEASURE_NAMESPACE
        and item.identity.published_id
    }
    if len(measures) != 1:
        raise FatalContractError(
            f"uk_ea station-product {need.station}/{need.product} requires exactly one known measure identity"
        )
    measure = next(iter(measures))
    assert measure is not None
    measure_url(measure)
    return measure


def _validate_need(need: ConsumerNeed, config: ProviderConfig) -> str:
    if not need.station:
        raise FatalContractError("uk_ea requires non-empty station identifiers")
    product_config = config.products.get(need.product)
    if product_config is None or product_config.coordinates.value != UkEaReadingsCoordinates(str(need.product)):
        raise FatalContractError(f"uk_ea product is absent from provider config: {need.product}")
    for window in need.rendered:
        if window.bounds is None or window.stop is None:
            raise FatalContractError(f"uk_ea readings require bounded rendered windows: {need.product}")
    return _need_measure(need)


def _series_window(need: ConsumerNeed) -> SeriesWindow:
    return SeriesWindow(
        start=datetime.fromisoformat(need.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(need.fetch_window.end.isoformat()),
    )


def _failed_outcome(need: ConsumerNeed, call_id: str, reason: str, retrieved: datetime | None) -> RetrievalOutcome:
    return RetrievalOutcome(
        outcome_id=stable_id(call_id, need.station, str(need.product), "failed"),
        series_id=None,
        station_id=need.station,
        product_id=str(need.product),
        window=_series_window(need),
        status=OutcomeStatus.FAILED,
        reason=reason,
        retrieved_at=retrieved,
        calls=(call_id,),
    )


def _error_issue(code: str, outcome: RetrievalOutcome, severity: Literal["warning", "error"] = "error") -> Issue:
    return Issue(
        severity=severity,
        code=code,
        message=outcome.reason or code,
        details={"station_id": outcome.station_id, "product_id": outcome.product_id, "outcome_id": outcome.outcome_id},
        provider_id=_PROVIDER_ID,
    )


def _measure_identity_in(content: bytes) -> str:
    try:
        document = json.loads(content)
    except (UnicodeDecodeError, ValueError) as error:
        raise UnsupportedSourceStructureError("uk_ea measure response is not valid JSON") from error
    items = document.get("items") if isinstance(document, dict) else None
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise UnsupportedSourceStructureError("uk_ea measure response does not describe exactly one measure")
    identity = items[0].get("@id")
    if not isinstance(identity, str):
        raise UnsupportedSourceStructureError("uk_ea measure response has no @id")
    return identity


def _resolve_measure(
    response: TransportResponse,
    consumers: tuple[ConsumerNeed, ...],
    acquisition_id: str,
    config: ProviderConfig,
) -> ResolvedLookup:
    del config
    measures = {_need_measure(need) for need in consumers}
    if len(measures) != 1:
        raise FatalContractError("uk_ea measure lookup must serve exactly one measure")
    measure = next(iter(measures))
    try:
        published = _measure_identity_in(response.content)
        if published != measure:
            raise UnsupportedSourceStructureError(f"uk_ea measure response describes {published}, not {measure}")
    except UnsupportedSourceStructureError as error:
        outcomes = tuple(_failed_outcome(need, acquisition_id, str(error), response.retrieved_at) for need in consumers)
        return ResolvedLookup(
            value=None,
            outcomes=outcomes,
            issues=tuple(_error_issue("source.unsupported_structure", outcome) for outcome in outcomes),
        )
    return ResolvedLookup(value=measure)


def _is_unknown_measure(failure: TransportFailure | CredentialExchangeError) -> bool:
    if http_response_meaning(failure, _MEASURE_STATUS_MEANINGS) is not SourceResponseMeaning.NO_OBSERVATIONS:
        return False
    response = failure.response if isinstance(failure, TransportFailure) else None
    if response is None:
        return False
    try:
        document = json.loads(response.content)
    except (UnicodeDecodeError, ValueError):
        return False
    return isinstance(document, dict) and document.get("message") == _NOT_FOUND_MESSAGE


def _on_measure_failure(
    failure: TransportFailure | CredentialExchangeError,
    request: TransportRequest,
    consumers: tuple[ConsumerNeed, ...],
    call_id: str,
    acquisition_id: str,
) -> LookupFailureOutcome | Iterable[FailedSourceRequest]:
    if not _is_unknown_measure(failure):
        return tuple(
            FailedSourceRequest(uuid4().hex, target, _series_window(need), request, failure, call_id=call_id)
            for need in consumers
            for target in failure_targets_for_consumers((need,))
        )
    assert isinstance(failure, TransportFailure) and failure.response is not None
    response = failure.response
    origin = replace(SourceCallOrigin.from_response(response), acquisition_id=acquisition_id)
    inventories: list[InventorySnapshot] = []
    outcomes: list[RetrievalOutcome] = []
    for need in consumers:
        window = _series_window(need)
        scope = need.scope or SeriesScope(
            provider_ids=(str(_PROVIDER_ID),), station_ids=(need.station,), product_ids=(str(need.product),)
        )
        inventories.append(
            InventorySnapshot(
                snapshot_id=stable_id(acquisition_id, need.station, str(need.product), "unknown-measure-inventory"),
                scope=scope,
                members=(),
                completeness=InventoryCompleteness.COMPLETE,
                access="measure",
                origin="response",
                acquired_at=response.retrieved_at,
                window=window,
                evidence=(f"source-call:{acquisition_id}",),
            )
        )
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(acquisition_id, need.station, str(need.product), "no-match"),
                series_id=None,
                station_id=need.station,
                product_id=str(need.product),
                window=window,
                status=OutcomeStatus.NO_MATCH,
                reason=f"The Environment Agency publishes no measure {_need_measure(need)} (HTTP 404, No results found)",
                retrieved_at=response.retrieved_at,
                calls=(acquisition_id,),
            )
        )
    return LookupFailureOutcome(
        inventories=tuple(inventories),
        outcomes=tuple(outcomes),
        issues=tuple(_error_issue("source.no_match", outcome, "warning") for outcome in outcomes),
        calls=(origin,),
    )


@dataclass(frozen=True, slots=True)
class _ReadingsResponse:
    """Interpret one readings response, splitting its window when it reached the limit."""

    coordinates: UkEaReadingsCoordinates
    window: RenderedWindow
    prerequisite_ids: tuple[str, ...]

    def __call__(
        self,
        response: TransportResponse,
        consumers: tuple[ConsumerNeed, ...],
        acquisition_id: str,
        config: ProviderConfig,
    ) -> SubdivisionStep:
        if len(consumers) != 1 or self.window.bounds is None or self.coordinates.measure is None:
            raise FatalContractError("uk_ea readings response requires one consumer and a bounded window")
        need = consumers[0]
        bounds = self.window.bounds
        origin = replace(
            SourceCallOrigin.from_response(response),
            acquisition_id=acquisition_id,
            attempt_traces=response.attempt_traces,
        )
        payload = Payload(
            SourceCoordinates(self.coordinates),
            ((need.station, need.product),),
            bounds,
            response.content,
            origin,
            response.prerequisite_calls,
            need.scope,
            need.known_series,
            attempt_traces=response.attempt_traces,
            acquisition_id=acquisition_id,
            prerequisite_acquisition_ids=self.prerequisite_ids,
        )
        try:
            decoded = decode_readings(
                response.content,
                measure=self.coordinates.measure,
                start=datetime.fromisoformat(bounds.start.isoformat()),
                end=datetime.fromisoformat(bounds.end.isoformat()),
            )
        except UnsupportedSourceStructureError as error:
            parsed = failed_readings(payload, need.station, str(need.product), str(error))
            return SubdivisionStep(
                children=(),
                outcomes=parsed.outcomes,
                issues=parsed.issues,
                record_parent_call=True,
                parent_origin=origin,
            )
        if decoded.reached_limit:
            halves = subdivide_window(self.window, precision=TIMESTAMP_PRECISION)
            if halves:
                return SubdivisionStep(
                    children=tuple(
                        _readings_request(need, self.coordinates, half, self.prerequisite_ids) for half in halves
                    ),
                    record_parent_call=True,
                    parent_origin=origin,
                )
            reason = (
                f"uk_ea readings reached their limit of {decoded.limit} rows within one second "
                f"({self.window.start}) and cannot be split further"
            )
            outcome = _failed_outcome(need, acquisition_id, reason, response.retrieved_at)
            return SubdivisionStep(
                children=(),
                outcomes=(outcome,),
                issues=(_error_issue("source.acquisition_incomplete", outcome),),
                record_parent_call=True,
                parent_origin=origin,
            )
        parsed = parse_decoded(payload, config, decoded)
        del decoded
        return SubdivisionStep(
            children=(),
            payloads=(payload,),
            interpretations=(InterpretedPayload.from_payload(payload, parsed),),
            record_parent_call=False,
        )


def _readings_request(
    need: ConsumerNeed,
    coordinates: UkEaReadingsCoordinates,
    window: RenderedWindow,
    prerequisite_ids: tuple[str, ...],
) -> PlannedObservationRequest:
    if window.bounds is None or window.stop is None or coordinates.measure is None:
        raise FatalContractError("uk_ea readings require a planned measure and a bounded window")
    consumer = replace(need, rendered=(window,), fetch_window=window.bounds)
    return PlannedObservationRequest(
        consumers=(consumer,),
        request=TransportRequest(
            method=HttpMethod.GET,
            url=f"{measure_url(coordinates.measure)}/readings.json",
            params={
                "mineq-dateTime": window.start,
                "max-dateTime": window.stop,
                "_limit": str(READINGS_LIMIT),
                "_view": "full",
            },
            headers=_HEADERS,
        ),
        source_coordinates=SourceCoordinates(coordinates),
        fetch_window=window.bounds,
        prerequisite_acquisition_ids=prerequisite_ids,
        failure_targets=failure_targets_for_consumers((consumer,)),
        service_id=UK_EA_SERVICE_ID,
        subdivision=WindowSubdivisionSpec(
            on_response=_ReadingsResponse(coordinates=coordinates, window=window, prerequisite_ids=prerequisite_ids)
        ),
    )


class UkEaRequestPlanner:
    """Plan one measure check and the span-bounded readings requests of each station-product."""

    def plan_lookups(self, needs: tuple[ConsumerNeed, ...], config: ProviderConfig) -> tuple[PlannedLookup, ...]:
        lookups: list[PlannedLookup] = []
        for need in needs:
            measure = _validate_need(need, config)
            lookups.append(
                PlannedLookup(
                    key=_MEASURE_LOOKUP,
                    consumers=(need,),
                    request=TransportRequest(
                        method=HttpMethod.GET, url=f"{measure_url(measure)}.json", headers=_HEADERS
                    ),
                    source_coordinates=SourceCoordinates(UkEaMeasureCoordinates(measure)),
                    fetch_window=need.fetch_window,
                    service_id=UK_EA_SERVICE_ID,
                    on_response=_resolve_measure,
                    on_failure=_on_measure_failure,
                )
            )
        return tuple(lookups)

    def plan_observations(
        self,
        needs: tuple[ConsumerNeed, ...],
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        requests: list[PlannedObservationRequest] = []
        for need in needs:
            measure = _validate_need(need, config)
            resolved = lookups.get((_MEASURE_LOOKUP, need.station, need.product))
            if resolved is None:
                raise FatalContractError(f"uk_ea measure lookup has no resolution for {need.station}/{need.product}")
            if isinstance(resolved, LookupFailureResult) or resolved.value != measure:
                continue
            coordinates = UkEaReadingsCoordinates(str(need.product), measure)
            requests.extend(
                _readings_request(need, coordinates, window, (resolved.acquisition_id,)) for window in need.rendered
            )
        return ObservationPlan(requests=tuple(requests))
