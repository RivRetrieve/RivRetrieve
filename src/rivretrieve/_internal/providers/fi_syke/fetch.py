"""Acquire SYKE Hydrologiarajapinta OData observation pages, following nextLink."""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit  # noqa: TID251 - URL validation only; no network access

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.fi_syke.config import FiSykeSourceCoordinates
from rivretrieve._internal.providers.fi_syke.parse import interpret_page
from rivretrieve._internal.providers.fi_syke.series import describe_series
from rivretrieve._internal.request_planning import (
    BatchPageStep,
    BatchPaginationSpec,
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    execute_planned_acquisition,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import SeriesScope, SeriesWindow, SourceSeries, TimeAxis
from rivretrieve._internal.transport import (
    HttpMethod,
    Transport,
    TransportRequest,
)

_BASE_URL = "https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata"


def _request(native_table: str, station: str, rendered: RenderedWindow) -> TransportRequest:
    if rendered.stop is None:
        raise FatalContractError("fi_syke requires a rendered window with an explicit stop")
    # Never $top: that suppresses odata.nextLink entirely (confirmed live,
    # 2026-11-08), which would silently truncate a long range to 500 rows.
    filt = f"Paikka_Id eq {station} and Aika ge datetime'{rendered.start}' and Aika le datetime'{rendered.stop}'"
    return TransportRequest(
        method=HttpMethod.GET,
        url=f"{_BASE_URL}/{native_table}",
        params={"$filter": filt, "$orderby": "Aika asc"},
    )


def _next_request_from_link(
    link: object, initial: TransportRequest
) -> tuple[TransportRequest | None, tuple[tuple[str, str], ...] | None]:
    """Validate one page's odata.nextLink without trusting it beyond origin, path and filter."""
    if link is None:
        return None, None
    if not isinstance(link, str) or not link:
        raise UnsupportedSourceStructureError("fi_syke odata.nextLink is present but not a non-empty string")
    parsed = urlsplit(link)
    expected = urlsplit(initial.url)
    if (parsed.scheme, parsed.netloc, parsed.path) != (
        expected.scheme,
        expected.netloc,
        expected.path,
    ) or parsed.fragment:
        raise UnsupportedSourceStructureError("fi_syke odata.nextLink changes publisher origin or entity set")
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    params = dict(pairs)
    base = {key: str(value) for key, value in (initial.params or {}).items()}
    if len(pairs) != len(params) or set(params) != set(base) | {"$skip"} or not params.get("$skip"):
        raise UnsupportedSourceStructureError("fi_syke odata.nextLink has malformed paging or query parameters")
    if any(params.get(key) != value for key, value in base.items()):
        raise UnsupportedSourceStructureError("fi_syke odata.nextLink changes request filters")
    identity = tuple(sorted(params.items()))
    request = TransportRequest(
        method=HttpMethod.GET, url=f"{expected.scheme}://{expected.netloc}{expected.path}", params=params
    )
    return request, identity


def _structure_issue(station: str, product: ProductId, message: str) -> Issue:
    return Issue(
        severity="error",
        code="source.unsupported_structure",
        message=message,
        details={"station_id": station, "product_id": str(product)},
        provider_id=ProviderId("fi_syke"),
    )


def _step_batch_page(
    payload: Payload,
    consumers: tuple[ConsumerNeed, ...],
    config: ProviderConfig,
) -> BatchPageStep:
    need = consumers[0]
    coords = payload.source_coordinates.value
    if not isinstance(coords, FiSykeSourceCoordinates):
        raise FatalContractError(f"fi_syke payload has invalid source coordinates: {need.product}")
    initial = _request(coords.native_table, need.station, need.rendered[0])
    interpreted = interpret_page(payload, config)
    if interpreted.parsed is None:
        reason = interpreted.error or "fi_syke malformed observation page"
        return BatchPageStep(
            interpretations={},
            stop_reason=reason,
            issues=(_structure_issue(need.station, need.product, reason),),
            extra_series=(describe_series(need.station, str(need.product)),),
        )
    interpretations = {(need.station, need.product): interpreted.parsed}
    try:
        next_request, cursor_key = _next_request_from_link(interpreted.next_link, initial)
    except UnsupportedSourceStructureError as error:
        reason = str(error)
        return BatchPageStep(
            interpretations=interpretations,
            stop_reason=reason,
            issues=(_structure_issue(need.station, need.product, reason),),
        )
    return BatchPageStep(
        interpretations=interpretations,
        next_request=next_request,
        cursor_key=cursor_key,
    )


def _on_batch_cycle(consumers: tuple[ConsumerNeed, ...]) -> tuple[str, tuple[Issue, ...]]:
    reason = "fi_syke pagination cursor cycle"
    issues = tuple(
        Issue(
            severity="error",
            code="source.acquisition_incomplete",
            message=reason,
            details={"station_id": need.station, "product_id": str(need.product)},
            provider_id=ProviderId("fi_syke"),
        )
        for need in consumers
    )
    return (reason, issues)


_PAGINATION_SPEC = BatchPaginationSpec(
    step_page=_step_batch_page,
    on_cycle=_on_batch_cycle,
)


class FiSykeRequestPlanner:
    """Plan singleton OData observation requests with ``odata.nextLink`` pagination."""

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
        lookups: Mapping[tuple[Hashable, str, ProductId], LookupResolution],
        config: ProviderConfig,
    ) -> ObservationPlan:
        del lookups
        requests: list[PlannedObservationRequest] = []
        for need in needs:
            if need.product not in config.products:
                raise FatalContractError(f"fi_syke product is absent from provider config: {need.product}")
            coords = config.products[need.product].coordinates.value
            if not isinstance(coords, FiSykeSourceCoordinates):
                raise FatalContractError(f"fi_syke product has invalid source coordinates: {need.product}")
            if len(need.rendered) != 1:
                raise FatalContractError(f"fi_syke product requires exactly one rendered window: {need.product}")
            initial = _request(coords.native_table, need.station, need.rendered[0])
            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=initial,
                    source_coordinates=config.products[need.product].coordinates,
                    fetch_window=need.fetch_window,
                    failure_targets=(_request_target(need.station, need.product, need.known_series),),
                    service_id="fi_syke.odata",
                    pagination=_PAGINATION_SPEC,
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
    """Fetch each station-product's whole rendered window, paging via odata.nextLink.

    Each page becomes its own Payload (matching usgs_nwis's cursor-chain
    convention); the driver merges rows across pages normally. No prerequisite
    lookup call is needed, unlike au_bom's getTimeseriesList: the catalogue
    (#754) already pins each station to exactly one product's native table.
    """
    if not stations or not products:
        raise FatalContractError("fi_syke fetch requires at least one station and product")

    for product in products:
        if product not in config.products:
            raise FatalContractError(f"fi_syke product is absent from provider config: {product}")
        if len(rendered_windows.get(product, ())) != 1:
            raise FatalContractError(f"fi_syke product requires exactly one rendered window: {product}")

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
                    update={"provider_ids": ("fi_syke",), "station_ids": (station,), "product_ids": (str(product),)}
                )
                if scope is not None
                else SeriesScope(provider_ids=("fi_syke",), station_ids=(station,), product_ids=(str(product),))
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
    return execute_planned_acquisition(FiSykeRequestPlanner(), needs, config, transport)


def _request_target(
    station: str, product: ProductId, known_series: tuple[SourceSeries, ...]
) -> SourceSeries | SourceRequestTarget:
    matching = tuple(item for item in known_series if item.station_id == station and item.product_id == str(product))
    if len(matching) == 1:
        return matching[0]
    return SourceRequestTarget(station, str(product))
