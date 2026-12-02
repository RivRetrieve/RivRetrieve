"""Plan whole HydroNet full-history file downloads and refuse invalid files before parsing.

Each requested station-product downloads one static file,
``{site_no}/{station_no}/{S|Q}/{file}.zip``. Both ``stage_15min`` series come
from the one ``S/complete_15min.zip`` download, so its failure fails both. Every
other file succeeds or fails on its own.

The station file list is never fetched before a data request; a product that
the catalogue marks ``unknown`` is requested anyway. Transport failures,
including ``404``, are retained as failed requests for the engine to classify,
with no declared "no observations" meaning, so a ``404`` never becomes a covered
empty answer.

Each planned request inspects its completed response before the engine builds a
payload. A downloaded file that fails validation (``hosted_file.hosted_csv``)
becomes a failed outcome and a ``source.<reason>`` issue for its series and
stops the request, so the file is never handed to parsing or written to the
observation store.
"""

from __future__ import annotations

import re
from collections.abc import Hashable, Mapping
from datetime import datetime
from types import MappingProxyType

from rivretrieve._internal.engine import FetchWindow, ProviderConfig
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.ie_epa.config import IeEpaFileCoordinates
from rivretrieve._internal.providers.ie_epa.hosted_file import InvalidHostedFile, hosted_csv
from rivretrieve._internal.request_planning import (
    ConsumerNeed,
    LookupResolution,
    ObservationPlan,
    PlannedLookup,
    PlannedObservationRequest,
    SubdivisionStep,
    WindowSubdivisionSpec,
)
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    RetrievalOutcome,
    SeriesWindow,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse

_PROVIDER_ID = ProviderId("ie_epa")
_BASE_URL = "https://epawebapp.epa.ie/Hydronet/output/internet/stations"
HYDRONET_SERVICE_ID = "ie_epa.hydronet"


_PATH_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")


def path_segment(value: object, label: str) -> str:
    """Return ``value`` when it is a plain HydroNet path segment (ASCII letters, digits, ``_`` or ``-``)."""
    if not isinstance(value, str) or _PATH_SEGMENT.fullmatch(value) is None:
        raise FatalContractError(f"ie_epa {label} is not a plain URL path segment: {value!r}")
    return value


def file_url(site_no: str, station: str, coordinates: IeEpaFileCoordinates) -> str:
    path_segment(site_no, "site_no")
    path_segment(station, "station_id")
    return f"{_BASE_URL}/{site_no}/{station}/{coordinates.path}"


class IeEpaRequestPlanner:
    """Plan one whole-file download per station-product from each station's regional folder.

    ``station_sites`` maps each catalogue station to its regional folder
    (``site_no``). Requests carry no rendered windows because every product's
    window is source-fixed; the engine clips the whole file.
    """

    def __init__(self, station_sites: Mapping[str, str]) -> None:
        self._station_sites: Mapping[str, str] = MappingProxyType(dict(station_sites))

    def plan_lookups(self, needs: tuple[ConsumerNeed, ...], config: ProviderConfig) -> tuple[PlannedLookup, ...]:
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
            site_no = self._station_sites.get(need.station)
            if site_no is None:
                raise FatalContractError(f"ie_epa station has no catalogued regional folder: {need.station!r}")
            if need.rendered != ():
                raise FatalContractError(f"ie_epa source-fixed product received rendered windows: {need.product}")
            file = _coordinates(need.product, config)
            targets = _request_targets(need)
            requests.append(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=TransportRequest(method=HttpMethod.GET, url=file_url(site_no, need.station, file)),
                    source_coordinates=config.products[need.product].coordinates,
                    fetch_window=need.fetch_window,
                    failure_targets=targets,
                    service_id=HYDRONET_SERVICE_ID,
                    subdivision=WindowSubdivisionSpec(on_response=_InvalidFileRefusal(need, file, targets)),
                )
            )
        return ObservationPlan(requests=tuple(requests))


def _request_targets(need: ConsumerNeed) -> tuple[SourceSeries | SourceRequestTarget, ...]:
    matched = tuple(
        item
        for item in need.known_series
        if item.station_id == need.station and item.product_id == str(need.product) and need.scope.matches(item)
    )
    return matched or (SourceRequestTarget(need.station, str(need.product)),)


def _coordinates(product: ProductId, config: ProviderConfig) -> IeEpaFileCoordinates:
    try:
        value = config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"ie_epa product is absent from provider config: {product}") from error
    if not isinstance(value, IeEpaFileCoordinates):
        raise FatalContractError(f"ie_epa product has invalid source coordinates: {product}")
    return value


class _InvalidFileRefusal:
    """Stop a request whose downloaded file fails validation, failing its series without a payload."""

    def __init__(
        self,
        need: ConsumerNeed,
        file: IeEpaFileCoordinates,
        targets: tuple[SourceSeries | SourceRequestTarget, ...],
    ) -> None:
        self._need = need
        self._file = file
        self._targets = targets

    def __call__(
        self,
        response: TransportResponse,
        consumers: tuple[ConsumerNeed, ...],
        acquisition_id: str,
        config: ProviderConfig,
    ) -> SubdivisionStep | None:
        del consumers, config
        try:
            hosted_csv(response.content, file=self._file.file)
        except InvalidHostedFile as invalid:
            return self._refused(invalid, response, acquisition_id)
        return None

    def _refused(self, invalid: InvalidHostedFile, response: TransportResponse, acquisition_id: str) -> SubdivisionStep:
        station, product = self._need.station, self._need.product
        window = _series_window(self._need.fetch_window)
        message = f"EPA HydroNet {self._file.path} at station {station} failed validation: {invalid.detail}."
        outcomes = tuple(
            RetrievalOutcome(
                outcome_id=stable_id(acquisition_id, station, str(product), target.series_id, "invalid"),
                series_id=target.series_id,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.FAILED,
                reason=message,
                retrieved_at=response.retrieved_at,
                calls=(acquisition_id,),
            )
            for target in self._targets
        )
        issue = Issue(
            severity="error",
            code=f"source.{invalid.reason.value}",
            message=message,
            details={
                "station_id": station,
                "product_id": str(product),
                "reason": invalid.reason.value,
                "request_url": response.url,
                "call_id": acquisition_id,
            },
            provider_id=_PROVIDER_ID,
        )
        return SubdivisionStep(
            children=(),
            series=tuple(target for target in self._targets if isinstance(target, SourceSeries)),
            outcomes=outcomes,
            issues=(issue,),
            stop_parent=True,
            record_parent_call=True,
        )


def _series_window(fetch_window: FetchWindow) -> SeriesWindow:
    return SeriesWindow(
        start=datetime.fromisoformat(fetch_window.start.isoformat()),
        end=datetime.fromisoformat(fetch_window.end.isoformat()),
    )
