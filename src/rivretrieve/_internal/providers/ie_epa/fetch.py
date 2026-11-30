"""Download whole HydroNet full-history files and isolate each file's failure.

Each requested station-product downloads one static file,
``{site_no}/{station_no}/{S|Q}/{file}.zip``. Both ``stage_15min`` series come
from the one ``S/complete_15min.zip`` download, so its failure fails both. Every
other file succeeds or fails on its own.

The station file list is never fetched before a data request; a product that
the catalogue marks ``unknown`` is requested anyway. A ``404`` is a failure with
one of two reasons, depending on whether the catalogue lists the file; it never
becomes a covered empty answer. A downloaded file that fails validation
(``hosted_file.hosted_csv``) fails its series and is not handed to parsing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import uuid4

import polars as pl

from rivretrieve._internal.authentication import CredentialExchangeError
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    ProviderConfig,
    RenderedWindow,
    SourceAcquisition,
    SourceCallOrigin,
)
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.ie_epa.config import IeEpaFileCoordinates
from rivretrieve._internal.providers.ie_epa.hosted_file import IeEpaFailureReason, InvalidHostedFile, hosted_csv
from rivretrieve._internal.source_acquisition import FailedSourceRequest, SourceRequestTarget, attempt_request
from rivretrieve._internal.source_series import (
    OutcomeStatus,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
)
from rivretrieve._internal.transport import (
    HttpMethod,
    Transport,
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

__all__ = ["IeEpaFailureReason", "StationFiles", "fetch", "file_url", "read_station_files"]

_PROVIDER_ID = ProviderId("ie_epa")
_BASE_URL = "https://epawebapp.epa.ie/Hydronet/output/internet/stations"


def _path_segment(value: str, label: str) -> None:
    if (
        not value
        or value.strip() != value
        or value in {".", ".."}
        or any(ch in "/\\?#%" or ch.isspace() for ch in value)
    ):
        raise FatalContractError(f"ie_epa {label} is not a safe URL path segment: {value!r}")


@dataclass(frozen=True, slots=True)
class StationFiles:
    """Catalogue facts locating one station's HydroNet files.

    ``site_no`` is the regional folder in the file path. ``listed`` names the
    products whose full-history file the station's file list named when the
    catalogue was built (catalogue availability ``available``).
    """

    site_no: str
    listed: frozenset[ProductId]

    def __post_init__(self) -> None:
        _path_segment(self.site_no, "site_no")


def read_station_files(station_products: pl.DataFrame, site_numbers: Mapping[str, str]) -> dict[str, StationFiles]:
    """Combine catalogue availability with each station's regional folder.

    Every station in ``site_numbers`` must be a catalogue station. A product is
    listed when its ``station_products`` availability is ``available``.
    """
    listed: dict[str, set[ProductId]] = {}
    for station, product, availability in station_products.select(
        "station_id", "product_id", "availability"
    ).iter_rows():
        products = listed.setdefault(station, set())
        if availability == "available":
            products.add(ProductId(product))
    if missing := sorted(set(site_numbers) - set(listed)):
        raise FatalContractError(f"ie_epa site numbers name stations outside the catalogue: {missing[:5]!r}")
    return {
        station: StationFiles(site_no=site_no, listed=frozenset(listed[station]))
        for station, site_no in site_numbers.items()
    }


def file_url(site_no: str, station: str, coordinates: IeEpaFileCoordinates) -> str:
    _path_segment(site_no, "site_no")
    _path_segment(station, "station_id")
    return f"{_BASE_URL}/{site_no}/{station}/{coordinates.path}"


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
    station_files: Mapping[str, StationFiles],
) -> SourceAcquisition:
    """Download each station-product's full-history file once and validate it.

    Payloads carry the downloaded ``.zip`` bytes unchanged. Rendered windows are
    empty because every product's window is source-fixed.
    """
    if not stations or not products:
        raise FatalContractError("ie_epa fetch requires at least one station and product")
    coordinates = {product: _coordinates(product, config) for product in products}
    for product in products:
        if rendered_windows.get(product, ()) != ():
            raise FatalContractError(f"ie_epa source-fixed product received rendered windows: {product}")
    window = SeriesWindow(
        start=datetime.fromisoformat(fetch_window.start.isoformat()),
        end=datetime.fromisoformat(fetch_window.end.isoformat()),
    )

    payloads: list[Payload] = []
    failures: list[FailedSourceRequest] = []
    outcomes: list[RetrievalOutcome] = []
    issues: list[Issue] = []
    calls: list[SourceCallOrigin] = []
    call_station_products: list[tuple[str, tuple[tuple[str, ProductId], ...]]] = []

    for station in stations:
        files = station_files.get(station)
        if files is None:
            raise FatalContractError(f"ie_epa station has no catalogued regional folder: {station!r}")
        for product in products:
            file = coordinates[product]
            pair_scope = (scope or SeriesScope(provider_ids=(str(_PROVIDER_ID),))).model_copy(
                update={"station_ids": (station,), "product_ids": (str(product),)}
            )
            pair_known = tuple(
                item
                for item in known_series
                if item.station_id == station and item.product_id == str(product) and pair_scope.matches(item)
            )
            targets: tuple[SourceSeries | SourceRequestTarget, ...] = pair_known or (
                SourceRequestTarget(station, str(product)),
            )
            request = TransportRequest(method=HttpMethod.GET, url=file_url(files.site_no, station, file))
            attempted = attempt_request(transport, request)

            if isinstance(attempted, (TransportFailure, CredentialExchangeError)):
                call_id = uuid4().hex
                failures.extend(
                    FailedSourceRequest(uuid4().hex, target, window, request, attempted, call_id=call_id)
                    for target in targets
                )
                if _not_found(attempted):
                    reason = (
                        IeEpaFailureReason.LISTED_FILE_MISSING
                        if product in files.listed
                        else IeEpaFailureReason.FILE_NOT_LISTED
                    )
                    issues.append(_not_found_issue(reason, station, product, file, request.url, call_id))
                continue

            try:
                hosted_csv(attempted.content, file=file.file)
            except InvalidHostedFile as invalid:
                _record_invalid(
                    invalid,
                    attempted,
                    station,
                    product,
                    file,
                    targets,
                    window,
                    outcomes=outcomes,
                    issues=issues,
                    calls=calls,
                    call_station_products=call_station_products,
                )
                continue

            payloads.append(
                Payload(
                    source_coordinates=config.products[product].coordinates,
                    station_products=((station, product),),
                    fetch_window=fetch_window,
                    content=attempted.content,
                    origin=SourceCallOrigin.from_response(attempted),
                    prerequisite_calls=attempted.prerequisite_calls,
                    scope=pair_scope,
                    known_series=pair_known,
                    attempt_traces=attempted.attempt_traces,
                )
            )

    return SourceAcquisition(
        value=tuple(payloads),
        issues=tuple(issues),
        outcomes=tuple(outcomes),
        calls=tuple(calls),
        failed_requests=tuple(failures),
        call_station_products=tuple(call_station_products),
    )


def _coordinates(product: ProductId, config: ProviderConfig) -> IeEpaFileCoordinates:
    try:
        value = config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"ie_epa product is absent from provider config: {product}") from error
    if not isinstance(value, IeEpaFileCoordinates):
        raise FatalContractError(f"ie_epa product has invalid source coordinates: {product}")
    return value


def _not_found(failure: TransportFailure | CredentialExchangeError) -> bool:
    return (
        isinstance(failure, TransportFailure)
        and failure.reason is TransportFailureReason.HTTP_STATUS
        and failure.status_code == 404
    )


def _not_found_issue(
    reason: IeEpaFailureReason,
    station: str,
    product: ProductId,
    file: IeEpaFileCoordinates,
    url: str,
    call_id: str,
) -> Issue:
    if reason is IeEpaFailureReason.FILE_NOT_LISTED:
        message = (
            f"EPA HydroNet returned HTTP 404 for {file.path} at station {station}. The station's file list in "
            f"the catalogue does not list this file, so the source may not publish product {product}."
        )
    else:
        message = (
            f"EPA HydroNet returned HTTP 404 for {file.path} at station {station}, although the station's "
            f"file list in the catalogue lists it. The listed file is missing from the source."
        )
    return Issue(
        severity="warning",
        code=f"source.{reason.value}",
        message=message,
        details={
            "station_id": station,
            "product_id": str(product),
            "reason": reason.value,
            "request_url": url,
            "status_code": 404,
            "call_id": call_id,
        },
        provider_id=_PROVIDER_ID,
    )


def _record_invalid(
    invalid: InvalidHostedFile,
    response: TransportResponse,
    station: str,
    product: ProductId,
    file: IeEpaFileCoordinates,
    targets: tuple[SourceSeries | SourceRequestTarget, ...],
    window: SeriesWindow,
    *,
    outcomes: list[RetrievalOutcome],
    issues: list[Issue],
    calls: list[SourceCallOrigin],
    call_station_products: list[tuple[str, tuple[tuple[str, ProductId], ...]]],
) -> None:
    acquisition_id = uuid4().hex
    calls.append(
        replace(
            SourceCallOrigin.from_response(response),
            acquisition_id=acquisition_id,
            attempt_traces=response.attempt_traces,
        )
    )
    call_station_products.append((acquisition_id, ((station, product),)))
    message = f"EPA HydroNet {file.path} at station {station} failed validation: {invalid.detail}."
    for target in targets:
        outcomes.append(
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
        )
    issues.append(
        Issue(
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
    )
