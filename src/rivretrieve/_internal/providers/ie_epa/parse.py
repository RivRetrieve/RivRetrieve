"""Read validated HydroNet files into the ``ie_epa`` series and their coverage.

A file's rows split at ``\\n`` on the raw bytes, as download validation
(``hosted_file``) counts them. Rows without a value are unmeasured slots. Each
row's ``time_zone`` and ``facts_id`` come from one ``clock.label_offsets``
result, so the three fact segments of a series interleave through the year.

Coverage is decided per file. The file's last row bounds coverage for every
series read from it, whether or not that series has a value there. Requested
time after it stays unresolved, so a later request reaching it downloads
again. A daily file also leaves every date on or after the day before the
download's UTC date unresolved: until the next exports, the newest daily
means are partial or missing. Daily dates are export-label dates, which equal
UTC dates. A ``#Rows;0`` file covers nothing.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.ie_epa.annotations import IE_EPA_OBSERVATION_SCHEMA, IE_EPA_STATION_DATUM_SCHEMA
from rivretrieve._internal.providers.ie_epa.clock import label_offsets
from rivretrieve._internal.providers.ie_epa.config import IeEpaFileCoordinates
from rivretrieve._internal.providers.ie_epa.hosted_file import InvalidHostedFile, hosted_csv
from rivretrieve._internal.providers.ie_epa.series import (
    DAILY_LABEL_TIMES,
    FILE_LAYOUTS,
    PRODUCT_BY_FILE,
    PROVIDER_ID,
    SERIES_DEFINITIONS,
    SeriesDefinition,
)
from rivretrieve._internal.source_annotations import (
    OBSERVATION_STRUCTURAL_SCHEMA,
    AnnotationBundle,
    ObservationAnnotationTable,
    SeriesAnnotationTable,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    PhysicalFacts,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    stable_id,
)

_PROVIDER_ID = ProviderId(PROVIDER_ID)
_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}")
_DECIMAL = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
_ONE_MICROSECOND = timedelta(microseconds=1)
_RECENT_DAYS_REASON = (
    "EPA HydroNet daily means for the download date and the day before are incomplete until the next "
    "exports; they are neither returned nor stored"
)
_AFTER_LAST_ROW_REASON = "Requested interval extends beyond the last row of the downloaded EPA HydroNet file"
_NO_ROWS_REASON = "The downloaded EPA HydroNet file has no rows (#Rows;0) and covers no interval"
_UNKNOWN_DOWNLOAD_DATE_REASON = (
    "The download date of this EPA HydroNet daily file is unknown, so its newest daily means cannot be qualified"
)


@dataclass(frozen=True, slots=True)
class _File:
    """The parts of one hosted CSV the series need, in file order."""

    headers: dict[str, str]
    labels: list[datetime]
    offsets: tuple[str, ...]
    columns: dict[str, list[str]]


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    """Parse one downloaded HydroNet file into its product's series.

    Parameters
    ----------
    payload : Payload
        One station-product's downloaded ``.zip``, as ``fetch`` returned it.
    provider_config : ProviderConfig
        The ``ie_epa`` provider configuration.

    Returns
    -------
    ParsedSeries
        Rows, unmeasured slots and annotations of every series in the file,
        with coverage outcomes. A file whose structure is not supported fails
        each of its series with a ``source.unsupported_structure`` issue.
    """
    if len(payload.station_products) != 1:
        raise FatalContractError("ie_epa payload requires exactly one station-product pair")
    station, product = payload.station_products[0]
    coordinates = _coordinates(payload, product, provider_config)
    spec = PRODUCT_BY_FILE[(coordinates.parameter, coordinates.file)]
    if spec.product_id != str(product):
        raise FatalContractError(f"ie_epa product {product} contradicts its file {coordinates.path}")
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
        axis=payload.acquisition_axis,
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    if retrieved is not None and retrieved.tzinfo is None:
        raise FatalContractError("ie_epa payload retrieval time must be timezone-aware")
    scope = payload.scope or SeriesScope(
        provider_ids=(PROVIDER_ID,), station_ids=(station,), product_ids=(str(product),)
    )
    definitions = tuple(
        (item, _reused(_source_series(station, item), payload.known_series))
        for item in SERIES_DEFINITIONS
        if item.product_id == spec.product_id
    )
    try:
        source = _read_file(payload.content, coordinates, station)
        return _interpret(payload, station, product, coordinates, definitions, source, window, retrieved, scope)
    except UnsupportedSourceStructureError as error:
        return _failed(payload, station, product, coordinates, definitions, window, retrieved, scope, str(error))


def _coordinates(payload: Payload, product: ProductId, provider_config: ProviderConfig) -> IeEpaFileCoordinates:
    try:
        configured = provider_config.products[product].coordinates.value
    except KeyError as error:
        raise FatalContractError(f"ie_epa product is absent from provider config: {product}") from error
    if not isinstance(configured, IeEpaFileCoordinates) or payload.source_coordinates.value != configured:
        raise FatalContractError(f"ie_epa payload coordinates contradict product {product}")
    return configured


def _source_series(station: str, definition: SeriesDefinition) -> SourceSeries:
    identity = definition.identity()
    return SourceSeries(
        series_id=stable_id(PROVIDER_ID, station, identity.namespace, identity.published_id),
        provider_id=PROVIDER_ID,
        station_id=station,
        product_id=definition.product_id,
        identity=identity,
        variant=definition.variant,
        facts=definition.segments(),
    )


def _reused(definition: SourceSeries, known_series: tuple[SourceSeries, ...]) -> SourceSeries:
    """Keep a known series' identity and fact IDs when its segments match the definition's."""
    candidate = next((item for item in known_series if item.series_id == definition.series_id), None)
    if candidate is None:
        return definition
    known = {_fact_signature(fact): fact for fact in candidate.facts}
    return definition.model_copy(
        update={
            "identity": candidate.identity,
            "facts": tuple(known.get(_fact_signature(fact), fact) for fact in definition.facts),
        }
    )


def _fact_signature(fact: PhysicalFacts) -> str:
    return fact.model_dump_json(exclude={"facts_id"})


def _read_file(content: bytes, coordinates: IeEpaFileCoordinates, station: str) -> _File:
    try:
        raw = hosted_csv(content, file=coordinates.file)
    except InvalidHostedFile as invalid:
        raise UnsupportedSourceStructureError(f"EPA HydroNet {coordinates.path}: {invalid.detail}") from invalid
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UnsupportedSourceStructureError(f"EPA HydroNet {coordinates.path} is not UTF-8 text") from error
    if "\r" in text:
        raise UnsupportedSourceStructureError(f"EPA HydroNet {coordinates.path} has a carriage return")
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    header_count = 0
    while header_count < len(lines) and lines[header_count].startswith("#"):
        header_count += 1
    headers: dict[str, str] = {}
    for line in lines[: header_count - 1]:
        key, separator, value = line[1:].partition(";")
        if not separator or key in headers:
            raise UnsupportedSourceStructureError(f"EPA HydroNet {coordinates.path} has header line {line!r}")
        headers[key] = value
    layout = FILE_LAYOUTS[(coordinates.parameter, coordinates.file)]
    columns = tuple(lines[header_count - 1][1:].split(";"))
    if columns != layout.columns or headers.get("Timeseries Name") != layout.timeseries_name:
        raise UnsupportedSourceStructureError(
            f"EPA HydroNet {coordinates.path} has layout {headers.get('Timeseries Name')!r} {columns!r}, "
            f"expected {layout.timeseries_name!r} {layout.columns!r}"
        )
    spec = PRODUCT_BY_FILE[(coordinates.parameter, coordinates.file)]
    if headers.get("Station Number") != station:
        raise UnsupportedSourceStructureError(
            f"EPA HydroNet {coordinates.path} names station {headers.get('Station Number')!r}, not {station!r}"
        )
    if headers.get("Unit Symbol") != spec.source_unit:
        raise UnsupportedSourceStructureError(
            f"EPA HydroNet {coordinates.path} has unit {headers.get('Unit Symbol')!r}, expected {spec.source_unit!r}"
        )
    if coordinates.parameter == "S" and "station_gauge_datum_unit" not in headers:
        raise UnsupportedSourceStructureError(f"EPA HydroNet {coordinates.path} lacks #station_gauge_datum_unit")

    cells: dict[str, list[str]] = {name: [] for name in columns}
    labels: list[datetime] = []
    for number, line in enumerate(lines[header_count:], start=header_count + 1):
        fields = line.split(";")
        if len(fields) != len(columns):
            raise UnsupportedSourceStructureError(
                f"EPA HydroNet {coordinates.path} line {number} has {len(fields)} fields, expected {len(columns)}"
            )
        try:
            if _TIMESTAMP.fullmatch(fields[0]) is None:
                raise ValueError(fields[0])
            labels.append(datetime.strptime(fields[0], _TIMESTAMP_FORMAT))
        except ValueError as error:
            raise UnsupportedSourceStructureError(
                f"EPA HydroNet {coordinates.path} line {number} has timestamp {fields[0]!r}"
            ) from error
        for name, value in zip(columns, fields, strict=True):
            cells[name].append(value)
    offsets = label_offsets(labels)
    _check_order(labels, offsets, coordinates)
    if spec.daily:
        for label, offset in zip(labels, offsets, strict=True):
            if label.strftime("%H:%M") != DAILY_LABEL_TIMES[offset] or label.second:
                raise UnsupportedSourceStructureError(
                    f"EPA HydroNet {coordinates.path} daily label {label} is not the start of a GMT day"
                )
        for name in ("Absolute Value", "AV Quality Code Name"):
            if any(cells.get(name, ())):
                raise UnsupportedSourceStructureError(f"EPA HydroNet {coordinates.path} has values in {name!r}")
    return _File(headers=headers, labels=labels, offsets=offsets, columns=cells)


def _check_order(labels: Sequence[datetime], offsets: Sequence[str], coordinates: IeEpaFileCoordinates) -> None:
    previous: datetime | None = None
    for label, offset in zip(labels, offsets, strict=True):
        instant = label - timedelta(hours=int(offset[1:3]))
        if previous is not None and instant <= previous:
            raise UnsupportedSourceStructureError(
                f"EPA HydroNet {coordinates.path} row {label} ({offset}) does not follow the previous row in time"
            )
        previous = instant


def _interpret(
    payload: Payload,
    station: str,
    product: ProductId,
    coordinates: IeEpaFileCoordinates,
    definitions: tuple[tuple[SeriesDefinition, SourceSeries], ...],
    source: _File,
    window: SeriesWindow,
    retrieved: datetime | None,
    scope: SeriesScope,
) -> ParsedSeries:
    daily = coordinates.file == "complete_daymean"
    covered_until, unresolved_reason = _covered_until(source, daily=daily, retrieved=retrieved)
    frames: list[pl.DataFrame] = []
    slot_frames: list[pl.DataFrame] = []
    outcomes: list[RetrievalOutcome] = []
    series_rows: list[dict[str, str]] = []
    for definition, series in definitions:
        rows, slots = _series_rows(station, product, definition, series, source)
        frames.append(rows)
        slot_frames.append(slots)
        any_covered = False
        for fact in series.facts:
            # Each segment's native labels sit its offset ahead of UTC, and the engine reads
            # each segment's window on its own labels.
            covered_end = None if covered_until is None else covered_until + _offset(fact.time_zone.value)
            if covered_end is not None and window.start <= covered_end:
                any_covered = True
                covered = SeriesWindow(start=window.start, end=min(window.end, covered_end), axis=window.axis)
                measured = rows.filter(
                    (pl.col("facts_id") == fact.facts_id) & pl.col("time").is_between(covered.start, covered.end)
                )
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(payload.acquisition_id, series.series_id, fact.facts_id, "covered"),
                        series_id=series.series_id,
                        station_id=station,
                        product_id=str(product),
                        window=covered,
                        status=OutcomeStatus.SUCCESS if measured.height else OutcomeStatus.EMPTY,
                        facts_ids=(fact.facts_id,),
                        retrieved_at=retrieved,
                    )
                )
                unresolved_start = covered.end + _ONE_MICROSECOND
            else:
                unresolved_start = window.start
            if unresolved_start <= window.end:
                outcomes.append(
                    RetrievalOutcome(
                        outcome_id=stable_id(payload.acquisition_id, series.series_id, fact.facts_id, "unresolved"),
                        series_id=series.series_id,
                        station_id=station,
                        product_id=str(product),
                        window=SeriesWindow(start=unresolved_start, end=window.end, axis=window.axis),
                        status=OutcomeStatus.UNRESOLVED,
                        facts_ids=(fact.facts_id,),
                        reason=unresolved_reason,
                        retrieved_at=retrieved,
                    )
                )
        if any_covered and definition.reference == "gauge_datum":
            series_rows.append(
                {
                    "series_id": series.series_id,
                    "station_gauge_datum_unit": source.headers["station_gauge_datum_unit"],
                }
            )
    members = tuple(series.series_id for _, series in definitions)
    # The +00:00 segment's window is the narrowest: labels there equal UTC.
    inventory_window = (
        SeriesWindow(start=window.start, end=min(window.end, covered_until), axis=window.axis)
        if covered_until is not None and window.start <= covered_until
        else None
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, *members, "inventory"),
        scope=scope,
        members=members,
        member_facts=tuple((series.series_id, tuple(f.facts_id for f in series.facts)) for _, series in definitions),
        completeness=InventoryCompleteness.COMPLETE if inventory_window else InventoryCompleteness.INCOMPLETE,
        access=coordinates.path,
        origin="response",
        acquired_at=retrieved,
        window=inventory_window or window,
        evidence=(f"source-call:{payload.acquisition_id}",),
        reason=None if inventory_window else unresolved_reason,
    )
    rows = pl.concat(frames)
    return ParsedSeries(
        rows.drop("_code"),
        tuple(series for _, series in definitions),
        (inventory,),
        tuple(outcomes),
        (),
        _annotations(rows, pl.concat(slot_frames), series_rows),
    )


def _offset(time_zone: str | None) -> timedelta:
    if time_zone is None:
        raise FatalContractError("ie_epa fact segment lacks a fixed clock offset")
    return timedelta(hours=int(time_zone[1:3]))


def _covered_until(source: _File, *, daily: bool, retrieved: datetime | None) -> tuple[datetime | None, str]:
    """Return the last covered instant in UTC, or ``None``, and why later time stays unresolved.

    A daily file is covered through the end of a GMT day; a 15-minute file through the
    instant of its last row.
    """
    if not source.labels:
        return None, _NO_ROWS_REASON
    last = source.labels[-1]
    if not daily:
        return last - _offset(source.offsets[-1]), _AFTER_LAST_ROW_REASON
    if retrieved is None:
        return None, _UNKNOWN_DOWNLOAD_DATE_REASON
    last_complete: date = retrieved.astimezone(UTC).date() - timedelta(days=2)
    if last.date() <= last_complete:
        return datetime.combine(last.date(), time.max), _AFTER_LAST_ROW_REASON
    return datetime.combine(last_complete, time.max), _RECENT_DAYS_REASON


def _series_rows(
    station: str,
    product: ProductId,
    definition: SeriesDefinition,
    series: SourceSeries,
    source: _File,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Return measured rows and unmeasured slots, each with its quality code name, in file order."""
    facts = {fact.time_zone.value: fact for fact in series.facts}
    texts = source.columns[definition.column]
    codes = source.columns["Quality Code Name"]
    measured: dict[str, list[object]] = {"time": [], "value": [], "time_zone": [], "facts_id": [], "code": []}
    slots: dict[str, list[object]] = {"time": [], "time_zone": [], "facts_id": [], "code": []}
    for label, offset, text, code in zip(source.labels, source.offsets, texts, codes, strict=True):
        fact = facts.get(offset)
        if fact is None:
            raise FatalContractError(f"ie_epa series {series.series_id} has no {offset} fact segment")
        target = slots if text == "" else measured
        target["time"].append(label)
        target["time_zone"].append(offset)
        target["facts_id"].append(fact.facts_id)
        target["code"].append(code)
        if text != "":
            measured["value"].append(_value(text, label))
    unit = series.facts[0].source_unit.value
    rows = pl.DataFrame(
        {
            "station_id": pl.repeat(station, len(measured["time"]), dtype=pl.String, eager=True),
            "product_id": pl.repeat(str(product), len(measured["time"]), dtype=pl.String, eager=True),
            "time": pl.Series(measured["time"], dtype=pl.Datetime("us")),
            "value": pl.Series(measured["value"], dtype=pl.Float64),
            "time_zone": pl.Series(measured["time_zone"], dtype=pl.String),
            "series_id": pl.repeat(series.series_id, len(measured["time"]), dtype=pl.String, eager=True),
            "facts_id": pl.Series(measured["facts_id"], dtype=pl.String),
            "source_unit": pl.repeat(unit, len(measured["time"]), dtype=pl.String, eager=True),
        },
        schema=RowsSchema.polars_schema,
    ).with_columns(pl.Series("_code", measured["code"], dtype=pl.String))
    unmeasured = pl.DataFrame(
        {
            "series_id": pl.repeat(series.series_id, len(slots["time"]), dtype=pl.String, eager=True),
            "facts_id": pl.Series(slots["facts_id"], dtype=pl.String),
            "station_id": pl.repeat(station, len(slots["time"]), dtype=pl.String, eager=True),
            "product_id": pl.repeat(str(product), len(slots["time"]), dtype=pl.String, eager=True),
            "time": pl.Series(slots["time"], dtype=pl.Datetime("us")),
            "time_zone": pl.Series(slots["time_zone"], dtype=pl.String),
            "measured": pl.repeat(False, len(slots["time"]), dtype=pl.Boolean, eager=True),
            "quality_code_name": pl.Series(slots["code"], dtype=pl.String),
        }
    )
    return rows, unmeasured


def _value(text: str, label: datetime) -> float:
    if _DECIMAL.fullmatch(text) is None:
        raise UnsupportedSourceStructureError(f"EPA HydroNet value {text!r} at {label} is not a decimal number")
    value = float(text)
    if not math.isfinite(value):
        raise UnsupportedSourceStructureError(f"EPA HydroNet value at {label} does not fit a finite float")
    return value


def _annotations(rows: pl.DataFrame, slots: pl.DataFrame, series_rows: list[dict[str, str]]) -> AnnotationBundle:
    structural = [name for name in OBSERVATION_STRUCTURAL_SCHEMA if name != "measured"]
    measured = rows.select(*structural).with_columns(
        pl.lit(True).alias("measured"), rows["_code"].alias("quality_code_name")
    )
    table = ObservationAnnotationTable.from_rows(
        schema=IE_EPA_OBSERVATION_SCHEMA,
        rows=pl.concat([measured, slots.select(measured.columns)]),
        measurement_indices=[*range(rows.height), *([None] * slots.height)],
    )
    series_tables = {}
    if series_rows:
        series_tables[IE_EPA_STATION_DATUM_SCHEMA.schema_id] = SeriesAnnotationTable.from_rows(
            schema=IE_EPA_STATION_DATUM_SCHEMA,
            rows=pl.DataFrame(series_rows, schema={"series_id": pl.String, "station_gauge_datum_unit": pl.String}),
        )
    return AnnotationBundle(
        observation_tables={IE_EPA_OBSERVATION_SCHEMA.schema_id: table},
        series_tables=series_tables,
    )


def _failed(
    payload: Payload,
    station: str,
    product: ProductId,
    coordinates: IeEpaFileCoordinates,
    definitions: tuple[tuple[SeriesDefinition, SourceSeries], ...],
    window: SeriesWindow,
    retrieved: datetime | None,
    scope: SeriesScope,
    reason: str,
) -> ParsedSeries:
    series = tuple(item for _, item in definitions)
    outcomes = tuple(
        RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, item.series_id, "failed"),
            series_id=item.series_id,
            station_id=station,
            product_id=str(product),
            window=window,
            status=OutcomeStatus.FAILED,
            reason=reason,
            retrieved_at=retrieved,
        )
        for item in series
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, *(item.series_id for item in series), "failed-inventory"),
        scope=scope,
        members=tuple(item.series_id for item in series),
        completeness=InventoryCompleteness.INCOMPLETE,
        access=coordinates.path,
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(f"source-call:{payload.acquisition_id}",),
        reason=reason,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        details={
            "station_id": station,
            "product_id": str(product),
            "outcome_ids": [outcome.outcome_id for outcome in outcomes],
        },
        provider_id=_PROVIDER_ID,
    )
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), series, (inventory,), outcomes, (issue,))
