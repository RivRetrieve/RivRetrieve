"""Published Germany (Baden-Württemberg) LUBW UDO 4.0 (``de_bw``) series definitions and row parser.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, private source certification, and live parsing share one
deterministic contract across the four stateless UDO 4.0 ``EXPORTVIEWS``
products:

- ``daily_discharge`` (``landespegel-bw-tagesmittelwert``, ``parameter-id=1``)
- ``daily_stage`` (``landespegel-bw-tagesmittelwert``, ``parameter-id=2``)
- ``15min_discharge`` (``landespegel-bw-tagesaktuelle-werte``, ``parameter-id=1``)
- ``15min_stage`` (``landespegel-bw-tagesaktuelle-werte``, ``parameter-id=2``)

Quantity, native unit (``m³/s`` -> ``m3/s``; ``cm`` -> ``m``), frequency
(``P1D`` / ``PT15M``), statistic (``mean``), and clipping axis are established
from retained LUBW UDO 4.0 workbook metadata and multi-station observation
witnesses. Temporal metadata (``time_zone``, ``temporal_support``,
``day_definition``, ``timestamp_anchor``) and stage vertical metadata
(``vertical_reference``, ``vertical_datum``) are explicitly ``SOURCE_SILENT``.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Final, Literal

from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    stable_id,
)

from .plugin import PROVIDER_ID as _PROVIDER_ID

PROVIDER_ID = str(_PROVIDER_ID)
EXPORTVIEWS_NAMESPACE = f"{PROVIDER_ID}.udo_exportviews.v1"

EXPORTVIEWS_EVIDENCE: Final[str] = f"catalogue:{PROVIDER_ID}:source.product.exportviews"
SERIES_MEANING_EVIDENCE: Final[str] = f"catalogue:{PROVIDER_ID}:source.product.series_meaning_witnesses"

_IDENTITY_EVIDENCE: tuple[str, ...] = (EXPORTVIEWS_EVIDENCE,)
_UNIT_EVIDENCE: tuple[str, ...] = (EXPORTVIEWS_EVIDENCE,)
_MEANING_EVIDENCE: tuple[str, ...] = (EXPORTVIEWS_EVIDENCE, SERIES_MEANING_EVIDENCE)
_SILENT_FACT = EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=(SERIES_MEANING_EVIDENCE,))
_NOT_ESTABLISHED_FACT = EvidenceFact()

MISSING_SENTINEL: Final[float] = -999.0

DAILY_COLUMNS: Final[tuple[str, ...]] = ("messstellen_id", "messzeitpunkt", "messwert", "dimension")
SUBDAILY_COLUMNS: Final[tuple[str, ...]] = ("messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter")

_MESSWERT_RE: Final[re.Pattern[str]] = re.compile(r"\A[ \t]*(?:-[ \t]*)?[0-9]+(?:,[0-9]+)?[ \t]*\Z")
_TIMESTAMP_RE: Final[re.Pattern[str]] = re.compile(r"\A([0-9]{2})\.([0-9]{2})\.([0-9]{4}) ([0-9]{2}):([0-9]{2})\Z")
_STATION_ID_RE: Final[re.Pattern[str]] = re.compile(r"\A[1-9][0-9]*\Z")
_QUARTER_HOUR_MINUTES: Final[frozenset[int]] = frozenset({0, 15, 30, 45})


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    """Published stateless UDO 4.0 ``EXPORTVIEWS`` specification for one ``de_bw`` product."""

    product_id: Literal["daily_discharge", "daily_stage", "15min_discharge", "15min_stage"]
    native_id: str
    endpoint_slug: Literal["landespegel-bw-tagesmittelwert", "landespegel-bw-tagesaktuelle-werte"]
    parameter_id: Literal[1, 2]
    expected_parameter: Literal["Abfluss Q", "Wasserstand W"]
    expected_columns: tuple[str, ...]
    quantity: Literal["discharge", "stage"]
    source_unit: Literal["m³/s", "cm"]
    normalized_unit: Literal["m3/s", "cm"]
    frequency: Literal["P1D", "PT15M"]
    statistic: Literal["mean"]
    clipping_axis: ClippingAxis
    description: str


@dataclass(frozen=True, slots=True)
class ParsedObservationRow:
    """One validated observation row decoded from a LUBW UDO 4.0 ``EXPORTVIEWS`` JSON payload."""

    station_id: str
    timestamp: datetime
    value: float | None


SERIES_SPECS: tuple[SeriesSpec, ...] = (
    SeriesSpec(
        product_id="daily_discharge",
        native_id="landespegel-bw-tagesmittelwert:parameter-id=1",
        endpoint_slug="landespegel-bw-tagesmittelwert",
        parameter_id=1,
        expected_parameter="Abfluss Q",
        expected_columns=DAILY_COLUMNS,
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        description="LUBW UDO 4.0 stateless EXPORTVIEWS historical daily discharge (Abfluss Q)",
    ),
    SeriesSpec(
        product_id="daily_stage",
        native_id="landespegel-bw-tagesmittelwert:parameter-id=2",
        endpoint_slug="landespegel-bw-tagesmittelwert",
        parameter_id=2,
        expected_parameter="Wasserstand W",
        expected_columns=DAILY_COLUMNS,
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        frequency="P1D",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        description="LUBW UDO 4.0 stateless EXPORTVIEWS historical daily stage (Wasserstand W)",
    ),
    SeriesSpec(
        product_id="15min_discharge",
        native_id="landespegel-bw-tagesaktuelle-werte:parameter-id=1",
        endpoint_slug="landespegel-bw-tagesaktuelle-werte",
        parameter_id=1,
        expected_parameter="Abfluss Q",
        expected_columns=SUBDAILY_COLUMNS,
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="PT15M",
        statistic="mean",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        description="LUBW UDO 4.0 stateless EXPORTVIEWS rolling 5-day 15-minute discharge (Abfluss Q, ungeprüfte Rohdaten)",
    ),
    SeriesSpec(
        product_id="15min_stage",
        native_id="landespegel-bw-tagesaktuelle-werte:parameter-id=2",
        endpoint_slug="landespegel-bw-tagesaktuelle-werte",
        parameter_id=2,
        expected_parameter="Wasserstand W",
        expected_columns=SUBDAILY_COLUMNS,
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        frequency="PT15M",
        statistic="mean",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        description="LUBW UDO 4.0 stateless EXPORTVIEWS rolling 5-day 15-minute stage (Wasserstand W, ungeprüfte Rohdaten)",
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, SeriesSpec] = {spec.product_id: spec for spec in SERIES_SPECS}


def _spec_for_product(product_id: str) -> SeriesSpec:
    spec = SPECS_BY_PRODUCT_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported de_bw product_id {product_id!r}")
    return spec


def validate_station_id(station_id: str) -> str:
    """Validate a canonical positive ASCII integer LUBW ``Messstellennummer``."""
    if not isinstance(station_id, str) or _STATION_ID_RE.fullmatch(station_id) is None:
        raise FatalContractError(
            f"{PROVIDER_ID} station_id must be a canonical positive ASCII integer string, got {station_id!r}"
        )
    return station_id


def parse_messwert(raw: object) -> float | None:
    """Parse one LUBW UDO 4.0 ``messwert`` string strictly.

    Handles German decimal commas, leading whitespace on ``[0, 1)``,
    space-after-minus on ``(-1, 0)``, plain integers ``>= 1,000`` without
    thousands separators, ``-0.0`` normalization to ``0.0``, and maps the
    published ``-999`` missing sentinel to ``None`` while preserving all other
    finite negative values verbatim.
    """
    if not isinstance(raw, str):
        raise UnsupportedSourceStructureError(f"de_bw messwert must be a string, got {type(raw).__name__}: {raw!r}")
    if _MESSWERT_RE.fullmatch(raw) is None:
        raise UnsupportedSourceStructureError(f"de_bw messwert has unsupported format: {raw!r}")
    normalized = raw.replace(" ", "").replace("\t", "").replace(",", ".")
    try:
        value = float(normalized)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(f"de_bw messwert is not a valid number: {raw!r}") from exc
    if not math.isfinite(value):
        raise UnsupportedSourceStructureError(f"de_bw messwert is non-finite: {raw!r}")
    if value == 0.0:
        return 0.0
    if value == MISSING_SENTINEL:
        return None
    return value


def _parse_timestamp(raw: object, *, product_id: str, frequency: Literal["P1D", "PT15M"]) -> datetime:
    if not isinstance(raw, str):
        raise UnsupportedSourceStructureError(
            f"de_bw {product_id} messzeitpunkt must be a string, got {type(raw).__name__}: {raw!r}"
        )
    match = _TIMESTAMP_RE.fullmatch(raw)
    if match is None:
        raise UnsupportedSourceStructureError(f"de_bw {product_id} messzeitpunkt has unsupported format: {raw!r}")
    day, month, year, hour, minute = (int(part) for part in match.groups())
    try:
        dt = datetime(year, month, day, hour, minute)
    except ValueError as exc:
        raise UnsupportedSourceStructureError(
            f"de_bw {product_id} messzeitpunkt is not a valid calendar timestamp: {raw!r}"
        ) from exc
    if frequency == "P1D":
        if dt.hour != 0 or dt.minute != 0:
            raise UnsupportedSourceStructureError(f"de_bw {product_id} daily messzeitpunkt must be 00:00, got {raw!r}")
    elif dt.minute not in _QUARTER_HOUR_MINUTES:
        raise UnsupportedSourceStructureError(
            f"de_bw {product_id} 15-minute messzeitpunkt must fall on a quarter-hour boundary, got {raw!r}"
        )
    return dt


def parse_payload_rows(
    raw_bytes: bytes,
    *,
    product_id: str,
    station_id: str | None = None,
) -> tuple[ParsedObservationRow, ...]:
    """Parse and validate one LUBW UDO 4.0 ``EXPORTVIEWS`` JSON observation payload."""
    spec = _spec_for_product(product_id)
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UnsupportedSourceStructureError(f"de_bw {product_id} payload is not valid UTF-8 JSON") from exc
    if not isinstance(payload, dict):
        raise UnsupportedSourceStructureError(f"de_bw {product_id} payload must be a JSON object")

    columns = payload.get("columns")
    if not isinstance(columns, list) or tuple(columns) != spec.expected_columns:
        raise UnsupportedSourceStructureError(
            f"de_bw {product_id} payload columns {columns!r} do not match expected {list(spec.expected_columns)!r}"
        )
    values = payload.get("values")
    if not isinstance(values, list):
        raise UnsupportedSourceStructureError(f"de_bw {product_id} payload 'values' must be a list")

    expected_width = len(spec.expected_columns)
    has_parameter = expected_width == 5
    parsed: list[ParsedObservationRow] = []
    seen_keys: set[tuple[str, datetime]] = set()

    for idx, row in enumerate(values):
        if not isinstance(row, list) or len(row) != expected_width:
            raise UnsupportedSourceStructureError(
                f"de_bw {product_id} row {idx} has unexpected width; expected {expected_width}, got {row!r}"
            )
        raw_id = row[0]
        if type(raw_id) is not int or raw_id <= 0:
            raise UnsupportedSourceStructureError(
                f"de_bw {product_id} row {idx} has invalid messstellen_id: {raw_id!r}"
            )
        row_sid = str(raw_id)
        if station_id is not None and row_sid != station_id:
            raise UnsupportedSourceStructureError(
                f"de_bw {product_id} row {idx} station_id {row_sid!r} does not match requested {station_id!r}"
            )
        ts = _parse_timestamp(row[1], product_id=spec.product_id, frequency=spec.frequency)
        val = parse_messwert(row[2])
        dimension = row[3]
        if dimension != spec.source_unit:
            raise UnsupportedSourceStructureError(
                f"de_bw {product_id} row {idx} dimension {dimension!r} does not match expected {spec.source_unit!r}"
            )
        if has_parameter:
            parameter = row[4]
            if parameter != spec.expected_parameter:
                raise UnsupportedSourceStructureError(
                    f"de_bw {product_id} row {idx} parameter {parameter!r} "
                    f"does not match expected {spec.expected_parameter!r}"
                )
        key = (row_sid, ts)
        if key in seen_keys:
            raise UnsupportedSourceStructureError(
                f"de_bw {product_id} payload contains duplicate timestamp for station {row_sid!r} at {ts.isoformat()}"
            )
        seen_keys.add(key)
        parsed.append(ParsedObservationRow(station_id=row_sid, timestamp=ts, value=val))

    return tuple(parsed)


@lru_cache(maxsize=16)
def product_identity(product_id: str) -> SourceIdentity:
    """Return the established ``SourceIdentity`` for one ``de_bw`` product."""
    spec = _spec_for_product(product_id)
    return SourceIdentity(
        namespace=EXPORTVIEWS_NAMESPACE,
        published_id=spec.native_id,
        description=spec.description,
        origin="mapping",
        evidence=_IDENTITY_EVIDENCE,
    )


@lru_cache(maxsize=16)
def product_facts(product_id: str) -> PhysicalFacts:
    """Return established ``PhysicalFacts`` for one ``de_bw`` product."""
    spec = _spec_for_product(product_id)
    if spec.quantity == "stage":
        vertical_reference = _SILENT_FACT
        vertical_datum = _SILENT_FACT
    else:
        vertical_reference = _NOT_ESTABLISHED_FACT
        vertical_datum = _NOT_ESTABLISHED_FACT

    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=EvidenceFact(value=spec.quantity, state=EvidenceState.KNOWN, evidence=_IDENTITY_EVIDENCE),
        source_unit=EvidenceFact(value=spec.source_unit, state=EvidenceState.KNOWN, evidence=_UNIT_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=EvidenceFact(value=spec.frequency, state=EvidenceState.KNOWN, evidence=_MEANING_EVIDENCE),
        statistic=EvidenceFact(value=spec.statistic, state=EvidenceState.KNOWN, evidence=_MEANING_EVIDENCE),
        temporal_support=_SILENT_FACT,
        day_definition=_SILENT_FACT,
        timestamp_anchor=_SILENT_FACT,
        time_zone=_SILENT_FACT,
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        clipping_axis=spec.clipping_axis,
        label_time=None,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_series(station_id: str, product_id: str) -> SourceSeries:
    """Return the canonical ``SourceSeries`` for one ``de_bw`` station and product."""
    identity = product_identity(product_id)
    facts = product_facts(product_id)
    series_id = stable_id(PROVIDER_ID, station_id, identity.namespace, identity.published_id)
    return SourceSeries(
        series_id=series_id,
        provider_id=PROVIDER_ID,
        station_id=station_id,
        product_id=product_id,
        identity=identity,
        variant=None,
        facts=(facts,),
    )


def source_descriptions() -> SourceDescriptions:
    """Return all four catalogue ``SourceDescription`` entries for ``de_bw``."""
    return SourceDescriptions(
        provider_id=PROVIDER_ID,
        descriptions=tuple(
            SourceDescription(
                product_id=spec.product_id,
                native_coordinate=spec.native_id,
                identity=product_identity(spec.product_id),
                variant=None,
                facts=(product_facts(spec.product_id),),
            )
            for spec in SERIES_SPECS
        ),
    )


__all__ = [
    "DAILY_COLUMNS",
    "EXPORTVIEWS_EVIDENCE",
    "EXPORTVIEWS_NAMESPACE",
    "MISSING_SENTINEL",
    "PROVIDER_ID",
    "SERIES_MEANING_EVIDENCE",
    "SERIES_SPECS",
    "SPECS_BY_PRODUCT_ID",
    "SUBDAILY_COLUMNS",
    "ParsedObservationRow",
    "SeriesSpec",
    "parse_messwert",
    "parse_payload_rows",
    "product_facts",
    "product_identity",
    "source_descriptions",
    "source_series",
    "validate_station_id",
]
