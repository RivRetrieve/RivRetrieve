"""Engine stage seams ≔ wall-clock WindowEndpoint × RequestedWindow × FetchWindow × WindowGranularity × WindowRenderingVocabulary × StopConvention × WindowDeclaration × ProductWindowDeclarations × RenderedWindow × ObservationRequest × SourceCoordinates × SourceCallParameter × UnknownOriginReason × UnknownOriginFact × SourceQuery × SourceCallOrigin × Payload × WithIssues[A] × Rows × CanonicalRows × Unit × Instant × Daily × DayDefinition × DailyLabelTime × ZoneValue × CacheConfig × ProductConfig × ProviderConfig.

Payload ≔ SourceCoordinates × station-product tags × FetchWindow × bytes × SourceCallOrigin × ordered SecretCallTrace*.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from math import isfinite
from types import MappingProxyType
from typing import NewType, Self
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import polars as pl

from rivretrieve._internal.acquisition_dependencies import validate_prerequisite_ids
from rivretrieve._internal.catalogues.schemas import CatalogueColumn, CatalogueSchema
from rivretrieve._internal.issues import Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.source_acquisition import FailedSourceRequest
from rivretrieve._internal.source_series import (
    InventorySnapshot,
    ParsedSeries,
    RetrievalOutcome,
    ScopeState,
    SeriesScope,
    SourceSeries,
)
from rivretrieve._internal.time_axis import TimeAxis
from rivretrieve._internal.transport import SecretCallTrace, TransportAttempt, TransportResponse


@dataclass(frozen=True, slots=True, order=True)
class WindowEndpoint:
    """An immutable wall-clock endpoint exposing rendering fields only."""

    year: int
    month: int
    day: int
    hour: int
    minute: int
    second: int
    microsecond: int

    def __post_init__(self) -> None:
        """Require integer fields and a valid calendar value."""
        values = (
            self.year,
            self.month,
            self.day,
            self.hour,
            self.minute,
            self.second,
            self.microsecond,
        )
        if any(type(value) is not int for value in values):
            raise TypeError("wall-clock endpoint fields must be integers")
        datetime(*values)

    @classmethod
    def from_datetime(cls, value: datetime) -> Self:
        """Create an endpoint from a naive standard-library datetime.

        Parameters
        ----------
        value
            Naive wall-clock datetime.
        """
        if not isinstance(value, datetime):
            raise TypeError("wall-clock endpoint requires a datetime")
        if value.tzinfo is not None:
            raise TypeError("wall-clock endpoint must not carry a time zone")
        return cls(
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            value.second,
            value.microsecond,
        )

    @property
    def date(self) -> str:
        """Return the calendar date in ISO form."""
        return f"{self.year:04d}-{self.month:02d}-{self.day:02d}"

    def isoformat(self) -> str:
        """Return the wall-clock endpoint in standard datetime ISO form."""
        return datetime(
            self.year,
            self.month,
            self.day,
            self.hour,
            self.minute,
            self.second,
            self.microsecond,
        ).isoformat()


@dataclass(frozen=True, slots=True)
class RequestedWindow:
    """A requested interval closed at both ends."""

    start: WindowEndpoint
    end: WindowEndpoint

    def __post_init__(self) -> None:
        if not isinstance(self.start, WindowEndpoint) or not isinstance(self.end, WindowEndpoint):
            raise TypeError("requested window endpoints must be WindowEndpoint values")
        if self.start > self.end:
            raise ValueError("requested window start must not be after end")


@dataclass(frozen=True, slots=True, init=False)
class FetchWindow:
    """A fetch interval closed at both ends."""

    start: WindowEndpoint
    end: WindowEndpoint

    def __init__(self, *, start: WindowEndpoint, end: WindowEndpoint) -> None:
        raise TypeError("FetchWindow is engine-owned and cannot be constructed by providers")


def _make_fetch_window(start: WindowEndpoint, end: WindowEndpoint) -> FetchWindow:
    if not isinstance(start, WindowEndpoint) or not isinstance(end, WindowEndpoint):
        raise TypeError("fetch window endpoints must be WindowEndpoint values")
    if start > end:
        raise ValueError("fetch window start must not be after end")
    window = object.__new__(FetchWindow)
    object.__setattr__(window, "start", start)
    object.__setattr__(window, "end", end)
    return window


def _clamp_fetch_window(received: FetchWindow, own: FetchWindow | None) -> FetchWindow:
    if own is None:
        return received
    start = max(received.start, own.start)
    end = min(received.end, own.end)
    if start > end or (start == received.start and end == received.end):
        return received
    return _make_fetch_window(start, end)


WindowGranularity = NewType("WindowGranularity", str)


class WindowRenderingVocabulary(StrEnum):
    ISO_INSTANT = "iso-instant"
    DATE = "date"
    DATE_DMY = "date-dmy"
    YEAR = "year"
    YEAR_MONTH = "year-month"
    NONE = "none"


class StopConvention(StrEnum):
    INCLUSIVE = "inclusive"
    EXCLUSIVE = "exclusive"


class CalendarLabelConvention(StrEnum):
    """Published labels within calendar-date requests, independent of temporal support."""

    CALENDAR_DATES = "calendar-dates"
    HOURS_1_TO_24 = "hours-1-to-24"


_FIXED_OFFSET_RE = re.compile(r"^[+-](?:[01]\d|2[0-3]):[0-5]\d$")


@dataclass(frozen=True, slots=True)
class WindowDeclaration:
    """Source request rendering rules, independent of observation cadence.

    ``timestamp_precision`` is an optional positive timedelta defining a tested
    filter grid for exclusive ISO-instant windows. The engine rounds acquisition
    bounds outward to this grid; final observation clipping remains unchanged.
    Other renderings leave it unset. ``year_start_month`` selects the first
    calendar month of annual date windows; the default is January.

    ``start_extension`` is an optional positive whole-day timedelta for
    inclusive date ``capped-span`` sources whose rendered wall-clock display
    shifts past midnight relative to the underlying query date (for example,
    MEZ-filtered queries displayed in MESZ). Each chunk's rendered request
    start extends backward by ``start_extension`` while ``RenderedWindow.bounds``
    preserves the unextended disjoint ownership partition.

    ``stop_extension`` is an optional positive timedelta for inclusive
    ISO-instant sources that filter start-anchored observation intervals
    ``[timestart, timeend)`` by upper-bound containment (``timeend <= stop``).
    The rendered request stop extends past ``bounds.end`` by ``stop_extension``
    while ``RenderedWindow.bounds`` preserves the unextended partition.

    ``fetch_padding`` optionally overrides the engine's default ``±2`` day fetch
    window padding (for example, ``timedelta(0)`` when source query parameters
    are established to filter directly on the native calendar or wall-clock axis
    without timezone drift). ``None`` retains the shared engine default.
    """

    granularity: WindowGranularity
    rendering: WindowRenderingVocabulary
    stop_convention: StopConvention
    size: int | None = None
    calendar_labels: CalendarLabelConvention = field(default=CalendarLabelConvention.CALENDAR_DATES, kw_only=True)
    timestamp_precision: timedelta | None = field(default=None, kw_only=True)
    start_extension: timedelta | None = field(default=None, kw_only=True)
    stop_extension: timedelta | None = field(default=None, kw_only=True)
    year_start_month: int = field(default=1, kw_only=True)
    fetch_padding: timedelta | None = field(default=None, kw_only=True)
    render_zone: str | None = field(default=None, kw_only=True)
    millisecond_precision: bool = field(default=False, kw_only=True)

    def __post_init__(self) -> None:
        if self.fetch_padding is not None:
            if not isinstance(self.fetch_padding, timedelta):
                raise TypeError("window fetch padding must be a timedelta or None")
            if self.fetch_padding < timedelta(0):
                raise ValueError("window fetch padding must be non-negative")
        if type(self.year_start_month) is not int or not 1 <= self.year_start_month <= 12:
            raise ValueError("year start month must be an integer from 1 to 12")
        if self.year_start_month != 1 and (
            self.granularity != "year" or self.rendering is not WindowRenderingVocabulary.DATE
        ):
            raise ValueError("non-January year start month requires annual date windows")
        if self.timestamp_precision is not None and (
            self.timestamp_precision <= timedelta(0)
            or self.granularity != "iso-instant"
            or self.stop_convention is not StopConvention.EXCLUSIVE
        ):
            raise ValueError("Timestamp precision requires positive exclusive ISO-instant bounds")
        if self.start_extension is not None:
            if not isinstance(self.start_extension, timedelta):
                raise TypeError("window start extension must be a timedelta or None")
            if (
                self.start_extension <= timedelta(0)
                or self.start_extension.seconds != 0
                or self.start_extension.microseconds != 0
                or self.granularity != "capped-span"
                or self.rendering is not WindowRenderingVocabulary.DATE
                or self.stop_convention is not StopConvention.INCLUSIVE
            ):
                raise ValueError("Start extension requires positive whole-day inclusive date capped-span bounds")
        if self.stop_extension is not None:
            if not isinstance(self.stop_extension, timedelta):
                raise TypeError("window stop extension must be a timedelta or None")
            if (
                self.stop_extension <= timedelta(0)
                or self.granularity not in ("iso-instant", "capped-span")
                or self.rendering is not WindowRenderingVocabulary.ISO_INSTANT
                or self.stop_convention is not StopConvention.INCLUSIVE
            ):
                raise ValueError("Stop extension requires positive inclusive ISO-instant bounds")
        if self.render_zone is not None:
            if not isinstance(self.render_zone, str) or not self.render_zone:
                raise ValueError("window render_zone must be a non-empty fixed offset or IANA zone")
            if (
                self.granularity not in ("iso-instant", "capped-span")
                or self.rendering is not WindowRenderingVocabulary.ISO_INSTANT
            ):
                raise ValueError("window render_zone requires ISO-instant rendering")
            if not _FIXED_OFFSET_RE.match(self.render_zone):
                try:
                    ZoneInfo(self.render_zone)
                except ZoneInfoNotFoundError as error:
                    raise ValueError(f"unknown window render_zone {self.render_zone!r}") from error
        if not isinstance(self.millisecond_precision, bool):
            raise TypeError("window millisecond_precision must be a bool")
        if self.millisecond_precision and (
            self.granularity not in ("iso-instant", "capped-span")
            or self.rendering is not WindowRenderingVocabulary.ISO_INSTANT
        ):
            raise ValueError("window millisecond_precision requires ISO-instant rendering")
        if not isinstance(self.calendar_labels, CalendarLabelConvention):
            raise TypeError("calendar labels must be CalendarLabelConvention")
        if self.calendar_labels is CalendarLabelConvention.HOURS_1_TO_24 and (
            self.granularity != "year-month" or self.rendering is not WindowRenderingVocabulary.DATE
        ):
            raise ValueError("hours-1-to-24 labels require monthly date windows")
        if not isinstance(self.granularity, str) or not self.granularity:
            raise TypeError("window granularity must be a non-empty string")
        if not isinstance(self.rendering, WindowRenderingVocabulary):
            raise TypeError("window rendering must be WindowRenderingVocabulary")
        if not isinstance(self.stop_convention, StopConvention):
            raise TypeError("window stop convention must be StopConvention")
        if self.size is not None and (type(self.size) is not int or self.size <= 0):
            raise TypeError("window granularity size must be a positive integer or None")


@dataclass(frozen=True, slots=True)
class ProductWindowDeclarations:
    products: Mapping[ProductId, WindowDeclaration]

    def __post_init__(self) -> None:
        if not isinstance(self.products, Mapping):
            raise TypeError("product window declarations must be a mapping")
        for product_id, declaration in self.products.items():
            if not isinstance(product_id, str) or not product_id:
                raise TypeError("product window declaration keys must be non-empty ProductId values")
            if not isinstance(declaration, WindowDeclaration):
                raise TypeError("product window declaration values must be WindowDeclaration values")
        object.__setattr__(self, "products", MappingProxyType(dict(self.products)))


@dataclass(frozen=True, slots=True)
class RenderedWindow:
    start: str
    stop: str | None
    bounds: FetchWindow | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.start, str) or not self.start:
            raise TypeError("rendered window start must be a non-empty string")
        if self.stop is not None and (not isinstance(self.stop, str) or not self.stop):
            raise TypeError("rendered window stop must be a non-empty string or None")
        if self.bounds is not None and not isinstance(self.bounds, FetchWindow):
            raise TypeError("rendered window bounds must be a FetchWindow or None")


@dataclass(frozen=True, slots=True)
class ObservationRequest:
    provider_id: ProviderId
    stations: tuple[str, ...]
    products: tuple[ProductId, ...]
    window: RequestedWindow
    scope: SeriesScope | None = None
    known_series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    station_products: tuple[tuple[str, ProductId], ...] | None = None

    def __post_init__(self) -> None:
        if self.station_products is None:
            return
        if not self.station_products:
            raise ValueError("station_products cannot be empty when supplied")
        allowed_stations = set(self.stations)
        allowed_products = set(self.products)
        seen: set[tuple[str, ProductId]] = set()
        for station, product in self.station_products:
            if station not in allowed_stations:
                raise ValueError(f"station_products references unknown station {station!r}")
            if product not in allowed_products:
                raise ValueError(f"station_products references unknown product {product!r}")
            if (station, product) in seen:
                raise ValueError("station_products cannot contain duplicate station-product pairs")
            seen.add((station, product))

    @property
    def pairs(self) -> tuple[tuple[str, ProductId], ...]:
        """Requested ``(station, product)`` consumer pairs in request order."""
        if self.station_products is not None:
            return self.station_products
        return tuple((station, product) for station in self.stations for product in self.products)


@dataclass(frozen=True, slots=True)
class SourceCoordinates:
    value: object


type SourceCallParameter = str | int | float | bytes | None


class UnknownOriginReason(StrEnum):
    UNKNOWN = "unknown"
    NOT_PUBLISHED = "not_published"
    NOT_APPLICABLE = "not_applicable"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class UnknownOriginFact:
    reason: UnknownOriginReason = UnknownOriginReason.UNKNOWN

    def __post_init__(self) -> None:
        if not isinstance(self.reason, UnknownOriginReason):
            raise TypeError("unknown source-call fact reason must be an UnknownOriginReason")


def _is_source_call_parameter(value: object) -> bool:
    return (
        value is None
        or isinstance(value, str | bytes)
        or type(value) is int
        or (type(value) is float and isfinite(value))
    )


@dataclass(frozen=True, slots=True)
class SourceQuery:
    statement: str
    parameters: tuple[SourceCallParameter, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.statement, str) or not self.statement:
            raise TypeError("source query statement must be a non-empty string")
        if not isinstance(self.parameters, tuple):
            raise TypeError("source query parameters must be a tuple")
        if any(not _is_source_call_parameter(value) for value in self.parameters):
            raise TypeError("source query parameters contain an unsupported value")


@dataclass(frozen=True, slots=True)
class SourceCallOrigin:
    """Source-call facts carried with retained receipt bytes.

    Attributes
    ----------
    url : str or UnknownOriginFact
        Source URL when applicable.
    request_parameters : Mapping[str, SourceCallParameter] or UnknownOriginFact
        Source query parameters. Request headers are never stored here.
    status_code : int or UnknownOriginFact
        Source response status when applicable.
    retrieved_at : datetime or UnknownOriginFact
        UTC source retrieval instant when established.
    content_type : str or UnknownOriginFact
        Published content type when established.
    source_path : str or UnknownOriginFact
        Local input path when applicable.
    query : SourceQuery or UnknownOriginFact
        Executed local statement and parameters when applicable. UnknownOriginFact
        carries a reason rather than filling an inapplicable fact by assumption.
    attempts : int or None
        Transport attempt count when retained. Payload attempt traces carry the
        individual outcomes when the transport exposes them.
    attempt_traces : tuple of TransportAttempt
        Actual attempts retained for auxiliary calls without observation payloads.
    acquisition_id : str or None
        Explicit identity when this call supports child acquisitions. Otherwise
        the driver derives an identity from the retained call facts.
    prerequisite_acquisition_ids : tuple of str
        Earlier acquisitions required to attempt this call.
    """

    url: str | UnknownOriginFact
    request_parameters: Mapping[str, SourceCallParameter] | UnknownOriginFact
    status_code: int | UnknownOriginFact
    retrieved_at: datetime | UnknownOriginFact
    content_type: str | UnknownOriginFact
    source_path: str | UnknownOriginFact
    query: SourceQuery | UnknownOriginFact
    # Transport may retain a retry count without retaining each intermediate response.
    attempts: int | None = field(default=None, kw_only=True)
    attempt_traces: tuple[TransportAttempt, ...] = field(default=(), kw_only=True)
    acquisition_id: str | None = field(default=None, kw_only=True)
    prerequisite_acquisition_ids: tuple[str, ...] = field(default=(), kw_only=True)

    def __post_init__(self) -> None:
        if not isinstance(self.attempt_traces, tuple) or any(
            not isinstance(attempt, TransportAttempt) for attempt in self.attempt_traces
        ):
            raise TypeError("source-call attempt traces must be TransportAttempt values")
        validate_prerequisite_ids(self.prerequisite_acquisition_ids)
        if self.acquisition_id is not None and (
            not isinstance(self.acquisition_id, str) or not self.acquisition_id.strip()
        ):
            raise TypeError("source-call acquisition identity must be nonempty when supplied")
        if self.prerequisite_acquisition_ids and self.acquisition_id is None:
            raise TypeError("source-call prerequisites require an explicit acquisition identity")
        if self.attempts is not None and (type(self.attempts) is not int or self.attempts < 1):
            raise TypeError("source-call attempts must be a positive integer when known")
        for name in ("url", "content_type", "source_path"):
            value = getattr(self, name)
            if not isinstance(value, UnknownOriginFact) and (not isinstance(value, str) or not value):
                raise TypeError(f"known source-call {name} must be a non-empty string")

        parameters = self.request_parameters
        if isinstance(parameters, UnknownOriginFact):
            pass
        elif isinstance(parameters, Mapping):
            if any(not isinstance(key, str) for key in parameters):
                raise TypeError("source-call request parameter names must be strings")
            if any(not _is_source_call_parameter(value) for value in parameters.values()):
                raise TypeError("source-call request parameters contain an unsupported value")
            object.__setattr__(self, "request_parameters", MappingProxyType(dict(parameters)))
        else:
            raise TypeError("source-call request parameters must be a mapping or UnknownOriginFact")

        if not isinstance(self.status_code, UnknownOriginFact) and (type(self.status_code) is not int):
            raise TypeError("known source-call status code must be an integer")

        retrieved_at = self.retrieved_at
        if not isinstance(retrieved_at, UnknownOriginFact):
            if not isinstance(retrieved_at, datetime):
                raise TypeError("source-call retrieval instant must be a datetime or UnknownOriginFact")
            if retrieved_at.tzinfo is None or retrieved_at.utcoffset() != timedelta(0):
                raise ValueError("known source-call retrieval instant must be timezone-aware UTC")

        if not isinstance(self.query, SourceQuery | UnknownOriginFact):
            raise TypeError("source-call query must be SourceQuery or UnknownOriginFact")

    @classmethod
    def from_response(cls, response: TransportResponse) -> Self:
        """Build a source-call origin from a completed ``TransportResponse``."""
        return cls(
            url=response.url,
            request_parameters=response.request_parameters,
            status_code=response.status_code,
            retrieved_at=response.retrieved_at,
            content_type=response.content_type if response.content_type else UnknownOriginFact(),
            source_path=UnknownOriginFact(),
            query=UnknownOriginFact(),
            attempts=response.attempts,
        )


@dataclass(frozen=True, slots=True)
class Payload:
    source_coordinates: SourceCoordinates
    station_products: tuple[tuple[str, ProductId], ...]
    fetch_window: FetchWindow
    content: bytes
    origin: SourceCallOrigin
    prerequisite_calls: tuple[SecretCallTrace, ...]
    scope: SeriesScope | None = None
    known_series: tuple[SourceSeries, ...] = ()
    attempt_traces: tuple[TransportAttempt, ...] = field(default=(), kw_only=True)
    acquisition_id: str = field(default_factory=lambda: uuid4().hex, kw_only=True)
    acquisition_axis: TimeAxis = field(default=TimeAxis.NATIVE, kw_only=True)
    # Actual acquisition support, distinct from sanitized credential exchanges.
    prerequisite_acquisition_ids: tuple[str, ...] = field(default=(), kw_only=True)

    def __post_init__(self) -> None:
        validate_prerequisite_ids(self.prerequisite_acquisition_ids)
        if not isinstance(self.attempt_traces, tuple) or any(
            not isinstance(attempt, TransportAttempt) for attempt in self.attempt_traces
        ):
            raise TypeError("payload attempt traces must be a tuple of TransportAttempt values")
        if type(self.content) is not bytes:
            raise TypeError("payload content must be bytes")
        if not isinstance(self.origin, SourceCallOrigin):
            raise TypeError("payload origin must be SourceCallOrigin")
        if not isinstance(self.prerequisite_calls, tuple) or any(
            not isinstance(call, SecretCallTrace) for call in self.prerequisite_calls
        ):
            raise TypeError("payload prerequisite calls must be a tuple of SecretCallTrace values")


@dataclass(frozen=True, slots=True)
class InterpretationContext:
    """Effective response and request inputs determining how one payload is interpreted.

    Compare values by equality rather than hashing because source coordinates
    and origin request parameters may wrap non-hashable mappings.
    """

    acquisition_id: str
    source_coordinates: SourceCoordinates
    station_products: tuple[tuple[str, ProductId], ...]
    fetch_window: FetchWindow
    acquisition_axis: TimeAxis
    scope: SeriesScope | None
    known_series: tuple[SourceSeries, ...]
    origin: SourceCallOrigin
    attempt_traces: tuple[TransportAttempt, ...]

    @classmethod
    def from_payload(cls, payload: Payload) -> Self:
        """Capture the effective interpretation context of ``payload``."""
        return cls(
            acquisition_id=payload.acquisition_id,
            source_coordinates=payload.source_coordinates,
            station_products=payload.station_products,
            fetch_window=payload.fetch_window,
            acquisition_axis=payload.acquisition_axis,
            scope=payload.scope,
            known_series=payload.known_series,
            origin=payload.origin,
            attempt_traces=payload.attempt_traces,
        )


@dataclass(frozen=True, slots=True)
class InterpretedPayload:
    """A ``ParsedSeries`` produced during acquisition bound to its exact ``InterpretationContext``."""

    context: InterpretationContext
    parsed: ParsedSeries

    def __post_init__(self) -> None:
        if not isinstance(self.context, InterpretationContext):
            raise TypeError("interpreted payload context must be InterpretationContext")
        if not isinstance(self.parsed, ParsedSeries):
            raise TypeError("interpreted payload parsed value must be ParsedSeries")

    @classmethod
    def from_payload(cls, payload: Payload, parsed: ParsedSeries) -> Self:
        """Bind ``parsed`` to the effective interpretation context of ``payload``."""
        return cls(context=InterpretationContext.from_payload(payload), parsed=parsed)


def narrow_payload_for_pair(payload: Payload, station: str, product: ProductId) -> Payload:
    """Return a single station-product view of ``payload`` matching the driver's parse boundary."""
    pair_known = tuple(
        item for item in payload.known_series if item.station_id == station and item.product_id == str(product)
    )
    pair_scope = payload.scope
    if pair_scope is not None:
        updates: dict[str, object] = {
            "station_ids": (station,),
            "product_ids": (str(product),),
        }
        if pair_scope.series_ids:
            known_identities = {item.series_id: item for item in payload.known_series}
            local_ids = tuple(
                key
                for key in pair_scope.series_ids
                if key not in known_identities
                or (known_identities[key].station_id == station and known_identities[key].product_id == str(product))
            )
            updates["series_ids"] = local_ids
            if not local_ids and not pair_scope.variants:
                updates["state"] = ScopeState.EMPTY
        pair_scope = pair_scope.model_copy(update=updates)
    return replace(
        payload,
        station_products=((station, product),),
        scope=pair_scope,
        known_series=pair_known,
    )


@dataclass(frozen=True, slots=True)
class WithIssues[A]:
    value: A
    issues: tuple[Issue, ...] = ()


@dataclass(frozen=True, slots=True)
class SourceAcquisition(WithIssues[tuple[Payload, ...]]):
    """Acquired payloads and bounded source-call evidence, including independent failures."""

    series: tuple[SourceSeries, ...] = ()
    inventories: tuple[InventorySnapshot, ...] = ()
    outcomes: tuple[RetrievalOutcome, ...] = ()
    calls: tuple[SourceCallOrigin, ...] = ()
    failed_requests: tuple[FailedSourceRequest, ...] = ()
    interpretations: tuple[InterpretedPayload, ...] = ()
    call_station_products: tuple[tuple[str, tuple[tuple[str, ProductId], ...]], ...] = ()


type Rows = pl.DataFrame
type CanonicalRows = pl.DataFrame

RowsSchema = CatalogueSchema(
    name="Rows",
    columns=(
        CatalogueColumn("station_id", pl.Utf8),
        CatalogueColumn("product_id", pl.Utf8),
        CatalogueColumn("time", pl.Datetime()),
        CatalogueColumn("value", pl.Float64, nullable=True),
        CatalogueColumn("time_zone", pl.Utf8),
        CatalogueColumn("series_id", pl.Utf8),
        CatalogueColumn("facts_id", pl.Utf8),
        CatalogueColumn("source_unit", pl.Utf8),
    ),
)

CanonicalRowsSchema = CatalogueSchema(
    name="CanonicalRows",
    columns=(
        CatalogueColumn("time", pl.Datetime()),
        CatalogueColumn("time_zone", pl.Utf8),
        CatalogueColumn("station_id", pl.Utf8),
        CatalogueColumn("product_id", pl.Utf8),
        CatalogueColumn("series_id", pl.Utf8),
        CatalogueColumn("facts_id", pl.Utf8),
        CatalogueColumn("quantity", pl.Utf8),
        CatalogueColumn("source_unit", pl.Utf8),
        CatalogueColumn("unit", pl.Utf8),
        CatalogueColumn("value", pl.Float64, nullable=True),
    ),
)


class Unit(StrEnum):
    M3_S = "m3/s"
    M = "m"
    CM = "cm"
    FT3_S = "ft3/s"
    FT = "ft"
    L_S = "l/s"
    MM = "mm"
    DEG_C = "degC"
    K = "K"


@dataclass(frozen=True, slots=True)
class Instant:
    pass


@dataclass(frozen=True, slots=True)
class UnknownTemporalSupport:
    """A source time label whose represented temporal support is not published."""


@dataclass(frozen=True, slots=True)
class DayDefinition:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise TypeError("day definition must be a string")
        if self.value == "unknown":
            return
        if re.fullmatch(r"[0-9]{2}:[0-9]{2}", self.value) is None:
            raise ValueError("day definition must be 'unknown' or a strict HH:MM clock value")
        hours, minutes = (int(part) for part in self.value.split(":"))
        if hours > 23 or minutes > 59:
            raise ValueError("day definition clock value is out of range")


@dataclass(frozen=True, slots=True)
class DailyLabelTime:
    """DailyLabelTime ≔ the exact source wall-clock label of a daily value."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise TypeError("daily label time must be a string")
        match = re.fullmatch(r"([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]{1,6}))?)?", self.value)
        if match is None:
            raise ValueError("daily label time must have strict shape HH:MM[:SS[.ffffff]]")
        hours, minutes, seconds = (int(value or 0) for value in match.group(1, 2, 3))
        if hours > 23 or minutes > 59 or seconds > 59:
            raise ValueError("daily label time is out of range")

    @property
    def components(self) -> tuple[int, int, int, int]:
        clock, _, fraction = self.value.partition(".")
        parts = tuple(int(value) for value in clock.split(":"))
        hours, minutes = parts[:2]
        seconds = parts[2] if len(parts) == 3 else 0
        microseconds = int(fraction.ljust(6, "0")) if fraction else 0
        return hours, minutes, seconds, microseconds


@dataclass(frozen=True, slots=True)
class Daily:
    day_definition: DayDefinition
    label_time: DailyLabelTime

    def __post_init__(self) -> None:
        if not isinstance(self.day_definition, DayDefinition):
            raise TypeError("daily semantics require a DayDefinition")
        if not isinstance(self.label_time, DailyLabelTime):
            raise TypeError("daily semantics require a DailyLabelTime")


@dataclass(frozen=True, slots=True)
class IntervalDefinition:
    """How a source timestamp labels its reported interval."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise TypeError("interval definition must be a string")
        if self.value != "unknown":
            raise ValueError("interval definition must be 'unknown'")


@dataclass(frozen=True, slots=True)
class Hourly:
    """An hourly interval statistic whose label anchoring is explicit."""

    interval_definition: IntervalDefinition

    def __post_init__(self) -> None:
        if not isinstance(self.interval_definition, IntervalDefinition):
            raise TypeError("hourly semantics require an IntervalDefinition")


@dataclass(frozen=True, slots=True)
class ZoneValue:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise TypeError("zone value must be a string")
        if self.value == "unknown":
            return
        if self.value.startswith(("+", "-")):
            if re.fullmatch(r"[+-][0-9]{2}:[0-9]{2}", self.value) is None:
                raise ValueError("zone offset must have the strict shape ±HH:MM")
            hours, minutes = (int(part) for part in self.value[1:].split(":"))
            if hours > 23 or minutes > 59:
                raise ValueError("zone offset is out of range")
            return
        if "/" in self.value:
            try:
                ZoneInfo(self.value)
            except ZoneInfoNotFoundError as error:
                raise ValueError(f"unknown IANA zone: {self.value}") from error
            return
        raise ValueError("zone value must be an IANA identifier, a strict ±HH:MM offset, or 'unknown'")


@dataclass(frozen=True, slots=True)
class ObservationStoreConfig:
    """Store revision and pre-download free-space estimate in bytes.

    Admission checks the filesystem used for managed storage and workspaces.
    The estimate does not reserve space or guarantee capacity for every source
    release. A late resource failure preserves committed data and reports residue.
    """

    format_version: int
    required_free_bytes: int = 6_000_000_000

    def __post_init__(self) -> None:
        if type(self.format_version) is not int or self.format_version < 1:
            raise ValueError("observation store format version must be a positive integer")
        if type(self.required_free_bytes) is not int or self.required_free_bytes < 1:
            raise ValueError("observation store required free bytes must be a positive integer")


@dataclass(frozen=True, slots=True)
class CacheConfig:
    """Provider cache policy: a compiled store revision or a retention bound."""

    store: ObservationStoreConfig | None = None
    max_retention: timedelta | None = None

    def __post_init__(self) -> None:
        if self.store is not None and not isinstance(self.store, ObservationStoreConfig):
            raise TypeError("cache store must be ObservationStoreConfig or None")
        if self.max_retention is not None:
            if type(self.max_retention) is not timedelta:
                raise TypeError("cache max_retention must be a timedelta or None")
            if self.max_retention <= timedelta(0):
                raise ValueError("cache max_retention must be a positive timedelta")
        if self.store is not None and self.max_retention is not None:
            raise ValueError("cache cannot declare both a compiled store and max_retention")


@dataclass(frozen=True, slots=True)
class ProductConfig:
    coordinates: SourceCoordinates
    unit: Unit
    semantics: Instant | Daily | Hourly | UnknownTemporalSupport

    def __post_init__(self) -> None:
        if not isinstance(self.coordinates, SourceCoordinates):
            raise TypeError("product coordinates must be SourceCoordinates")
        if not isinstance(self.unit, Unit):
            raise TypeError("product unit must be Unit")
        if not isinstance(self.semantics, (Instant, Daily, Hourly, UnknownTemporalSupport)):
            raise TypeError("product semantics must be Instant, Daily, Hourly, or UnknownTemporalSupport")


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    zone: ZoneValue
    products: Mapping[ProductId, ProductConfig]
    cache: CacheConfig | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.zone, ZoneValue):
            raise TypeError("provider zone must be ZoneValue")
        if not isinstance(self.products, Mapping):
            raise TypeError("provider products must be a mapping")
        for product_id, product in self.products.items():
            if not isinstance(product_id, str) or not product_id:
                raise TypeError("product keys must be non-empty strings")
            if not isinstance(product, ProductConfig):
                raise TypeError("product values must be ProductConfig")
        if self.cache is not None and not isinstance(self.cache, CacheConfig):
            raise TypeError("provider cache must be CacheConfig or None")
        object.__setattr__(self, "products", MappingProxyType(dict(self.products)))
