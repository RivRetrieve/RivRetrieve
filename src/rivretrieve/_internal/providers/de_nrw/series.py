"""Published Germany NRW LANUK OpenGeodata (``de_nrw``) Step 3 product, series, and CSV contract definitions.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, private source certification, and Step 4-5 ``BulkStore``
compilation share one deterministic contract.

Step 3 established physical meaning (evidenced across 15 ``hydro/`` ZIPs,
73 CSVs, 5,878,407 rows spanning 1900-2026 and all 5 native unit headers):
- ``discharge`` (``hydro/q/``): checked discharge archives with CSV header
  ``value[m³/s]`` (241 gauges, ``normalized_unit="m3/s"``, factor ``1.0``) or
  ``value[l/s]`` (5 gauges, ``normalized_unit="l/s"``, factor ``0.001``) → target ``m3/s``.
- ``stage`` (``hydro/w/``): checked stage archives above gauge zero
  (``vertical_reference="gauge_zero"``, ``vertical_datum=SOURCE_SILENT``) with
  CSV header ``value[cm]`` (239 gauges, factor ``0.01``), ``value[mm]``
  (3 gauges, factor ``0.001``), or ``value[m]`` (1 gauge, ``2785710000100``
  *Hovestadt*, factor ``1.0``) → target ``m``.
- Time zone: two-segment ``PhysicalFacts`` model — primary ``time_zone="+01:00"``
  (fixed CET/MEZ year-round across 1910-2026 summer and winter) for ISO-8601
  ``+01:00`` rows, and secondary ``time_zone=SOURCE_SILENT`` (``"unknown"``)
  for legacy space-separated naive timestamps (e.g. ``3448310000300``
  *Gravenhorst-Ostfeld* ``1900-1910``). Unexpected non-``+01:00`` explicit
  offsets fail closed with ``UnsupportedSourceStructureError``.
- ``frequency``, ``statistic``, ``temporal_support``, ``day_definition``, and
  ``timestamp_anchor`` remain honestly ``EvidenceState.SOURCE_SILENT``
  (``label_time=None``, ``clipping_axis=ClippingAxis.SOURCE_TIMESTAMP``)
  because single streams mix once-daily ``1910s`` rows, irregular chart
  breakpoints, and modern 5-15 min logger grids with off-grid daily maxima.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from typing import Final, Literal

from rivretrieve._internal.catalogues.products import product_row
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

from .plugin import PROVIDER_ID

SOURCE_NAMESPACE = f"{PROVIDER_ID}.opengeodata.hydro"

_PRODUCT_EVIDENCE: tuple[str, ...] = (f"catalogue:{PROVIDER_ID}:source.product.hydro_archive_columns",)
_SERIES_MEANING_EVIDENCE: tuple[str, ...] = (f"catalogue:{PROVIDER_ID}:source.series.meaning_witnesses",)
_UNIT_EVIDENCE: tuple[str, ...] = (
    f"catalogue:{PROVIDER_ID}:source.product.hydro_archive_columns",
    f"catalogue:{PROVIDER_ID}:source.series.meaning_witnesses",
)
_IDENTITY_EVIDENCE: tuple[str, ...] = (
    f"catalogue:{PROVIDER_ID}:source.product.hydro_archive_columns",
    f"catalogue:{PROVIDER_ID}:source.station_product.zip_cd_membership",
)
_TIMEZONE_EVIDENCE: tuple[str, ...] = _SERIES_MEANING_EVIDENCE
_VERTICAL_EVIDENCE: tuple[str, ...] = (
    f"catalogue:{PROVIDER_ID}:source.product.hydro_archive_columns",
    f"catalogue:{PROVIDER_ID}:source.series.meaning_witnesses",
)
_TEMPORAL_SILENCE_EVIDENCE: tuple[str, ...] = (
    f"catalogue:{PROVIDER_ID}:source.product.hydro_archive_columns",
    f"catalogue:{PROVIDER_ID}:source.series.meaning_witnesses",
)

UnitCode = Literal["m3/s", "l/s", "cm", "mm", "m"]
SourceUnitLabel = Literal["m³/s", "l/s", "cm", "mm", "m"]
ProductName = Literal["discharge", "stage"]

_CSV_FILENAME_RE = re.compile(
    r"^(?P<station_id>[0-9]+)_(?P<station_name>.+?)_(?P<year_range>\d{4}-\d{4})_"
    r"(?P<suffix>Abfluss_m3s|Abfluss_ls|Wasserstand_cm|Wasserstand_mm|Wasserstand_m)\.csv$",
    re.ASCII,
)

# Keep ASCII unit codes here so Step 2 native.parquet reconstruction stays byte-identical.
_SUFFIX_TO_PRODUCT_UNIT: dict[str, tuple[ProductName, UnitCode]] = {
    "Abfluss_m3s": ("discharge", "m3/s"),
    "Abfluss_ls": ("discharge", "l/s"),
    "Wasserstand_cm": ("stage", "cm"),
    "Wasserstand_mm": ("stage", "mm"),
    "Wasserstand_m": ("stage", "m"),
}

_UNIT_CODE_TO_SOURCE_UNIT: dict[str, SourceUnitLabel] = {
    "m3/s": "m³/s",
    "l/s": "l/s",
    "cm": "cm",
    "mm": "mm",
    "m": "m",
}

_HEADER_TO_PRODUCT_UNIT: dict[str, tuple[ProductName, UnitCode, SourceUnitLabel]] = {
    "station_name;station_no;dateTime;value[m³/s]": ("discharge", "m3/s", "m³/s"),
    "station_name;station_no;dateTime;value[l/s]": ("discharge", "l/s", "l/s"),
    "station_name;station_no;dateTime;value[cm]": ("stage", "cm", "cm"),
    "station_name;station_no;dateTime;value[mm]": ("stage", "mm", "mm"),
    "station_name;station_no;dateTime;value[m]": ("stage", "m", "m"),
}

_ISO_FIXED_CET_RE = re.compile(
    r"^(?P<date_part>\d{4}-\d{2}-\d{2})T(?P<time_part>\d{2}:\d{2}:\d{2})\+01:00$",
    re.ASCII,
)
_SPACE_NAIVE_RE = re.compile(r"^(?P<date_part>\d{4}-\d{2}-\d{2}) (?P<time_part>\d{2}:\d{2}:\d{2})$", re.ASCII)


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _source_silent(*evidence: str) -> EvidenceFact:
    return EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=evidence)


@dataclass(frozen=True, slots=True)
class ParsedHydroCsvFilename:
    """Station, product, and ASCII native unit code parsed from one LANUK ``hydro/`` ZIP CSV member name."""

    station_id: str
    station_name: str
    year_range: str
    product_id: ProductName
    source_unit: UnitCode


def parse_hydro_csv_filename(filename: str) -> ParsedHydroCsvFilename:
    """Parse one LANUK ``hydro/q/`` or ``hydro/w/`` ZIP CSV member filename."""
    match = _CSV_FILENAME_RE.match(filename)
    if match is None:
        raise FatalContractError(f"{PROVIDER_ID} unrecognized hydro CSV member filename: {filename!r}")
    product_id, source_unit = _SUFFIX_TO_PRODUCT_UNIT[match.group("suffix")]
    return ParsedHydroCsvFilename(
        station_id=match.group("station_id"),
        station_name=match.group("station_name").strip(),
        year_range=match.group("year_range"),
        product_id=product_id,
        source_unit=source_unit,
    )


@dataclass(frozen=True, slots=True)
class ParsedHydroCsvHeader:
    """Verified product and unit extracted from one LANUK ``hydro/`` CSV header line."""

    product_id: ProductName
    unit_code: UnitCode
    source_unit: SourceUnitLabel


def parse_hydro_csv_header(
    header_line: str,
    *,
    expected_product_id: str | None = None,
    expected_unit_code: str | None = None,
) -> ParsedHydroCsvHeader:
    """Validate one LANUK ``hydro/`` CSV header and enforce optional filename-parity checks."""
    cleaned = header_line.lstrip("\ufeff").strip()
    mapped = _HEADER_TO_PRODUCT_UNIT.get(cleaned)
    if mapped is None:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} unexpected hydro CSV header: {cleaned!r}")
    product_id, unit_code, source_unit = mapped
    if expected_product_id is not None and product_id != expected_product_id:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} hydro CSV header product {product_id!r} disagrees with expected {expected_product_id!r}"
        )
    if expected_unit_code is not None and unit_code != expected_unit_code:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} hydro CSV header unit {unit_code!r} disagrees with expected {expected_unit_code!r}"
        )
    return ParsedHydroCsvHeader(product_id=product_id, unit_code=unit_code, source_unit=source_unit)


def validate_hydro_csv_row_columns(parts: Sequence[str]) -> tuple[str, str, str, str]:
    """Require strictly 4 semicolon-delimited columns on every LANUK ``hydro/`` CSV row."""
    if len(parts) != 4:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} expected 4 columns in hydro CSV row, got {len(parts)}")
    return parts[0], parts[1], parts[2], parts[3]


@dataclass(frozen=True, slots=True)
class ParsedHydroTimestamp:
    """Parsed local timestamp and explicit two-segment ``time_zone`` classification."""

    naive_local: datetime
    time_zone: Literal["+01:00", "unknown"]
    time_zone_known: bool


def parse_hydro_csv_timestamp(raw: str) -> ParsedHydroTimestamp:
    """Parse fixed CET ``+01:00`` ISO-8601 timestamps or legacy space-separated naive timestamps.

    Unexpected explicit offsets (such as ``+02:00`` or ``Z``) or malformed
    timestamps fail closed with ``UnsupportedSourceStructureError``.
    """
    text = raw.strip()
    if match := _ISO_FIXED_CET_RE.match(text):
        try:
            naive = datetime.fromisoformat(f"{match.group('date_part')}T{match.group('time_part')}")
        except ValueError as exc:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} invalid hydro CSV timestamp: {raw!r}") from exc
        return ParsedHydroTimestamp(naive_local=naive, time_zone="+01:00", time_zone_known=True)
    if match := _SPACE_NAIVE_RE.match(text):
        try:
            naive = datetime.fromisoformat(f"{match.group('date_part')}T{match.group('time_part')}")
        except ValueError as exc:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} invalid hydro CSV timestamp: {raw!r}") from exc
        return ParsedHydroTimestamp(naive_local=naive, time_zone="unknown", time_zone_known=False)
    raise UnsupportedSourceStructureError(f"{PROVIDER_ID} unsupported hydro CSV timestamp format or offset: {raw!r}")


def parse_hydro_csv_value(raw: str) -> float | None:
    """Parse a dot-decimal LANUK ``hydro/`` CSV value or ``NA`` missing token; fail closed otherwise."""
    text = raw.strip()
    if text == "NA":
        return None
    if not text or not text.isascii() or "," in text or "_" in text:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} unsupported hydro CSV value token: {raw!r}")
    try:
        value = float(text)
    except (ValueError, OverflowError) as exc:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} non-numeric hydro CSV value token: {raw!r}") from exc
    if not math.isfinite(value):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} non-finite hydro CSV value token: {raw!r}")
    return value


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """Canonical ``de_nrw`` checked ``hydro/`` product specification."""

    product_id: ProductName
    native_id: Literal["hydro/q", "hydro/w"]
    quantity: ProductName
    normalized_unit: Literal["m3/s", "m"]
    description: str
    membership_column: Literal["has_discharge", "has_stage"]
    unit_column: Literal["discharge_unit", "stage_unit"]
    available_reason: str
    unavailable_reason: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="discharge",
        native_id="hydro/q",
        quantity="discharge",
        normalized_unit="m3/s",
        description="LANUK NRW checked river discharge archive (hydro/q/; m³/s or l/s per station, normalized to m3/s)",
        membership_column="has_discharge",
        unit_column="discharge_unit",
        available_reason=(
            "Station has published CSV file(s) in the retained 2026-12-31 hydro/q/ ZIP Central Directories; "
            "non-null row coverage across individual decades is not implied."
        ),
        unavailable_reason="Station has no published CSV files in the retained 2026-12-31 hydro/q/ ZIP Central Directories.",
    ),
    ProductSpec(
        product_id="stage",
        native_id="hydro/w",
        quantity="stage",
        normalized_unit="m",
        description="LANUK NRW checked river stage archive above gauge zero (hydro/w/; cm, mm, or m per station, normalized to m)",
        membership_column="has_stage",
        unit_column="stage_unit",
        available_reason=(
            "Station has published CSV file(s) in the retained 2026-12-31 hydro/w/ ZIP Central Directories; "
            "non-null row coverage across individual decades is not implied."
        ),
        unavailable_reason="Station has no published CSV files in the retained 2026-12-31 hydro/w/ ZIP Central Directories.",
    ),
)

PRODUCT_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}

# Live 262-ZIP full-archive audit confirmed 3448310000300 (Gravenhorst-Ostfeld) publishes
# only the legacy 1900-1902 space-separated naive stage rows (zero +01:00 rows).
NAIVE_ONLY_STAGE_STATION_IDS: Final[frozenset[str]] = frozenset({"3448310000300"})


@cache
def product_identity(product_id: str) -> SourceIdentity:
    """Return the established ``SourceIdentity`` for one ``de_nrw`` ``hydro/`` product."""
    spec = PRODUCT_BY_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"{PROVIDER_ID} unknown product_id {product_id!r}")
    return SourceIdentity(
        namespace=SOURCE_NAMESPACE,
        published_id=spec.native_id,
        description=spec.description,
        origin="catalogue",
        evidence=_IDENTITY_EVIDENCE,
    )


@cache
def physical_facts(product_id: str, unit_code: str, *, time_zone_known: bool = True) -> PhysicalFacts:
    """Return established Step 3 ``PhysicalFacts`` for one ``(product_id, unit_code, time_zone_known)`` segment."""
    spec = PRODUCT_BY_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"{PROVIDER_ID} unknown product_id {product_id!r}")
    source_unit_label = _UNIT_CODE_TO_SOURCE_UNIT.get(unit_code)
    if source_unit_label is None:
        raise FatalContractError(f"{PROVIDER_ID} unsupported native unit_code {unit_code!r}")

    if spec.quantity == "stage":
        vertical_reference = _known("gauge_zero", *_VERTICAL_EVIDENCE)
        vertical_datum = _source_silent(*_VERTICAL_EVIDENCE)
    else:
        vertical_reference = EvidenceFact()
        vertical_datum = EvidenceFact()

    time_zone = _known("+01:00", *_TIMEZONE_EVIDENCE) if time_zone_known else _source_silent(*_TIMEZONE_EVIDENCE)
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, *_UNIT_EVIDENCE),
        source_unit=_known(source_unit_label, *_UNIT_EVIDENCE),
        normalized_unit=unit_code,
        frequency=_source_silent(*_TEMPORAL_SILENCE_EVIDENCE),
        statistic=_source_silent(*_TEMPORAL_SILENCE_EVIDENCE),
        temporal_support=_source_silent(*_TEMPORAL_SILENCE_EVIDENCE),
        day_definition=_source_silent(*_TEMPORAL_SILENCE_EVIDENCE),
        timestamp_anchor=_source_silent(*_TEMPORAL_SILENCE_EVIDENCE),
        time_zone=time_zone,
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        label_time=None,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_series(
    station_id: str,
    product_id: str,
    unit_code: str,
    *,
    include_known_timezone: bool = True,
    include_naive_timezone: bool = False,
) -> SourceSeries:
    """Build the canonical ``SourceSeries`` for one ``(station_id, product_id)`` pair."""
    if not include_known_timezone and not include_naive_timezone:
        raise FatalContractError(f"{PROVIDER_ID} source_series requires at least one timezone segment")
    identity = product_identity(product_id)
    facts_list: list[PhysicalFacts] = []
    if include_known_timezone:
        facts_list.append(physical_facts(product_id, unit_code, time_zone_known=True))
    if include_naive_timezone:
        facts_list.append(physical_facts(product_id, unit_code, time_zone_known=False))
    series_id = stable_id(str(PROVIDER_ID), station_id, identity.namespace, identity.published_id)
    return SourceSeries(
        series_id=series_id,
        provider_id=str(PROVIDER_ID),
        station_id=station_id,
        product_id=product_id,
        identity=identity,
        variant=None,
        facts=tuple(facts_list),
    )


def catalogue_product_rows() -> list[dict[str, object]]:
    """Project Step 3 ``de_nrw`` products into ``products.parquet`` rows."""
    return [
        product_row(
            str(PROVIDER_ID),
            spec.product_id,
            spec.native_id,
            observed_property=spec.quantity,
            unit=spec.normalized_unit,
            frequency="unknown",
            statistic="unknown",
            period_type="unknown",
            period_anchor="unknown",
        )
        for spec in PRODUCT_SPECS
    ]


def describe_associations(associations: Sequence[tuple[str, str, str]]) -> SourceDescriptions:
    """Build offline ``SourceDescriptions`` grouped by ``(product_id, unit_code, time_zone_known)``."""
    grouped: dict[tuple[str, str, bool], list[str]] = defaultdict(list)
    for station_id, product_id, unit_code in associations:
        tz_known = not (product_id == "stage" and station_id in NAIVE_ONLY_STAGE_STATION_IDS)
        grouped[(product_id, unit_code, tz_known)].append(station_id)

    descriptions: list[SourceDescription] = []
    for (product_id, unit_code, tz_known), station_ids in sorted(grouped.items()):
        spec = PRODUCT_BY_ID[product_id]
        identity = product_identity(product_id)
        facts = physical_facts(product_id, unit_code, time_zone_known=tz_known)
        descriptions.append(
            SourceDescription(
                product_id=product_id,
                station_ids=tuple(sorted(station_ids)),
                identity_key=(identity.namespace, identity.published_id),
                native_coordinate=spec.native_id,
                identity=identity,
                variant=None,
                facts=(facts,),
            )
        )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=tuple(descriptions))
