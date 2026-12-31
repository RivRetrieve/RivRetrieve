"""Published Germany (Berlin) Wasserportal Berlin (``de_berlin``) Step 3 series identity and physical meaning contract.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, private source certification, and Steps 4-5 live
retrieval/parsing share one deterministic semantic contract across all 15
surface-water products:

- Stage (3 products: ``stage_daily_mean``, ``stage_monthly_mean``, ``stage_15min``):
  native ``m+NHN`` normalized to ``m`` with ``vertical_reference="above_sea_level"``
  and ``vertical_datum="NHN"``. Daily/monthly use WaterML XML (``smode=x``,
  ``0.01 m`` precision); 15-min uses CSV (``smode=c``, ``0.01 m`` precision).
  Whole-meter-rounded ``stage_monthly_min`` and ``stage_monthly_max`` remain excluded.
- Discharge (5 products: ``discharge_daily_mean``, ``discharge_monthly_min/mean/max``,
  ``discharge_15min``): native ``m³/s`` normalized to ``m3/s`` via CSV (``smode=c``).
- Water temperature (7 products: ``water_temperature_daily_min/mean/max``,
  ``water_temperature_monthly_min/mean/max``, ``water_temperature_15min``):
  native ``°C`` normalized to ``degC`` via CSV (``smode=c``, recognizing upstream
  ``"Wasssertemperatur in °C"`` triple-s header spelling).

15-minute (``ew``) products carry ``statistic=KNOWN("mean")`` backed by Berlin's
CKAN record and WaterML 2.0 ``ConstPrec`` metadata. Temporal metadata
(``time_zone``, ``temporal_support``, ``day_definition``, ``timestamp_anchor``)
remains honestly ``EvidenceState.SOURCE_SILENT`` (and ``label_time=None``)
because the portal publishes no explicit timezone statement and WaterML XML
stamps literal ``+00:00`` onto fixed-CET wall-clock timestamps.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import cache
from typing import Final, Literal

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    reuse_known_series,
    stable_id,
)

from .plugin import PROVIDER_ID

__all__ = [
    "CSV_WATER_TEMP_UNIT_HEADER",
    "MISSING_SENTINEL",
    "PRODUCT_SPECS",
    "PRODUCT_SPECS_BY_ID",
    "ROUTES_EVIDENCE",
    "SERIES_MEANING_EVIDENCE",
    "SOURCE_ENCODING",
    "SOURCE_NAMESPACE",
    "STAGE_SENTINEL_OFFSET_M",
    "ProductSpec",
    "catalogue_product_rows",
    "decode_wasserportal_bytes",
    "deduplicate_calendar_rows",
    "describe_associations",
    "is_ew_fifteen_minute_cadence",
    "is_missing_stage_value",
    "is_missing_standard_value",
    "physical_facts",
    "product_identity",
    "resolve_source_series",
    "stage_missing_sentinel_m",
]

SOURCE_NAMESPACE: Final[str] = f"{PROVIDER_ID}.wasserportal"
SOURCE_ENCODING: Final[str] = "iso-8859-15"
MISSING_SENTINEL: Final[float] = -777.0
STAGE_SENTINEL_OFFSET_M: Final[float] = 7.77
CSV_WATER_TEMP_UNIT_HEADER: Final[str] = "Wasssertemperatur in °C"

ROUTES_EVIDENCE: Final[str] = f"catalogue:{PROVIDER_ID}:source.product.wasserportal_routes"
SERIES_MEANING_EVIDENCE: Final[str] = f"catalogue:{PROVIDER_ID}:source.product.series_meaning_witnesses"

_PRODUCT_EVIDENCE: tuple[str, ...] = (ROUTES_EVIDENCE, SERIES_MEANING_EVIDENCE)
_IDENTITY_EVIDENCE: tuple[str, ...] = (
    ROUTES_EVIDENCE,
    f"catalogue:{PROVIDER_ID}:source.station_product.messwerte_membership",
    SERIES_MEANING_EVIDENCE,
)


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _source_silent(*evidence: str) -> EvidenceFact:
    return EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=evidence)


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """Canonical ``de_berlin`` product specification."""

    product_id: str
    native_id: str
    quantity: Literal["stage", "discharge", "temperature"]
    source_unit: Literal["m+NHN", "m³/s", "°C"]
    normalized_unit: Literal["m", "m3/s", "degC"]
    frequency: Literal["P1D", "P1M", "PT15M"]
    statistic: Literal["mean", "min", "max"]
    sreihe: Literal["tw", "mw", "ew"]
    smode: Literal["c", "x"]
    clipping_axis: ClippingAxis
    membership_column: Literal["has_stage", "has_discharge", "has_water_temperature"]
    description: str
    unknown_reason: str


_STAGE_UNKNOWN_REASON = (
    "Station is listed in Wasserportal Berlin's stage inventory (messwerte.php?thema=ows Table 1 "
    "or tabelle_ow thema=wws), which establishes stage parameter membership without guaranteeing "
    "that every individual daily/monthly/15-minute aggregation is populated."
)
_DISCHARGE_UNKNOWN_REASON = (
    "Station is listed in Wasserportal Berlin's discharge overview (messwerte.php?thema=odf), "
    "which establishes discharge parameter membership without guaranteeing that every individual "
    "daily/monthly/15-minute aggregation is populated."
)
_TEMP_UNKNOWN_REASON = (
    "Station is listed in Wasserportal Berlin's water-temperature overview (messwerte.php?thema=owt), "
    "which establishes water-temperature parameter membership without guaranteeing that every "
    "individual daily/monthly/15-minute aggregation is populated."
)

PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    # Stage (3 products)
    ProductSpec(
        product_id="stage_daily_mean",
        native_id="stage.tw.mean",
        quantity="stage",
        source_unit="m+NHN",
        normalized_unit="m",
        frequency="P1D",
        statistic="mean",
        sreihe="tw",
        smode="x",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_stage",
        description="Wasserportal Berlin daily mean water level (ows/wws sreihe=tw; m+NHN via WaterML XML at 0.01 m).",
        unknown_reason=_STAGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="stage_monthly_mean",
        native_id="stage.mw.mean",
        quantity="stage",
        source_unit="m+NHN",
        normalized_unit="m",
        frequency="P1M",
        statistic="mean",
        sreihe="mw",
        smode="x",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_stage",
        description="Wasserportal Berlin monthly mean water level (ows/wws sreihe=mw; m+NHN via WaterML XML at 0.01 m).",
        unknown_reason=_STAGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="stage_15min",
        native_id="stage.ew",
        quantity="stage",
        source_unit="m+NHN",
        normalized_unit="m",
        frequency="PT15M",
        statistic="mean",
        sreihe="ew",
        smode="c",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        membership_column="has_stage",
        description="Wasserportal Berlin 15-minute mean water level (ows/wws sreihe=ew; rolling 5-year window, CSV at 0.01 m+NHN).",
        unknown_reason=_STAGE_UNKNOWN_REASON,
    ),
    # Discharge (5 products)
    ProductSpec(
        product_id="discharge_daily_mean",
        native_id="discharge.tw.mean",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        sreihe="tw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_discharge",
        description="Wasserportal Berlin daily mean discharge (odf/wdf sreihe=tw Tagesmittelwert; m³/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="discharge_monthly_min",
        native_id="discharge.mw.min",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="P1M",
        statistic="min",
        sreihe="mw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_discharge",
        description="Wasserportal Berlin monthly minimum discharge (odf/wdf sreihe=mw Monatsminimum; m³/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="discharge_monthly_mean",
        native_id="discharge.mw.mean",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="P1M",
        statistic="mean",
        sreihe="mw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_discharge",
        description="Wasserportal Berlin monthly mean discharge (odf/wdf sreihe=mw Monatsmittelwert; m³/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="discharge_monthly_max",
        native_id="discharge.mw.max",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="P1M",
        statistic="max",
        sreihe="mw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_discharge",
        description="Wasserportal Berlin monthly maximum discharge (odf/wdf sreihe=mw Monatsmaximum; m³/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="discharge_15min",
        native_id="discharge.ew",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="PT15M",
        statistic="mean",
        sreihe="ew",
        smode="c",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        membership_column="has_discharge",
        description="Wasserportal Berlin 15-minute mean discharge (odf/wdf sreihe=ew; rolling 5-year window, m³/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    # Water temperature (7 products)
    ProductSpec(
        product_id="water_temperature_daily_min",
        native_id="owt.tw.min",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        frequency="P1D",
        statistic="min",
        sreihe="tw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin daily minimum water temperature (owt sreihe=tw Tagesminimum; °C).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_daily_mean",
        native_id="owt.tw.mean",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        frequency="P1D",
        statistic="mean",
        sreihe="tw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin daily mean water temperature (owt sreihe=tw Tagesmittelwert; °C).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_daily_max",
        native_id="owt.tw.max",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        frequency="P1D",
        statistic="max",
        sreihe="tw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin daily maximum water temperature (owt sreihe=tw Tagesmaximum; °C).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_monthly_min",
        native_id="owt.mw.min",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        frequency="P1M",
        statistic="min",
        sreihe="mw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin monthly minimum water temperature (owt sreihe=mw Monatsminimum; °C).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_monthly_mean",
        native_id="owt.mw.mean",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        frequency="P1M",
        statistic="mean",
        sreihe="mw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin monthly mean water temperature (owt sreihe=mw Monatsmittelwert; °C).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_monthly_max",
        native_id="owt.mw.max",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        frequency="P1M",
        statistic="max",
        sreihe="mw",
        smode="c",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin monthly maximum water temperature (owt sreihe=mw Monatsmaximum; °C).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_15min",
        native_id="owt.ew",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        frequency="PT15M",
        statistic="mean",
        sreihe="ew",
        smode="c",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin 15-minute mean water temperature (owt sreihe=ew; rolling 5-year window, °C).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
)

PRODUCT_SPECS_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


def decode_wasserportal_bytes(raw: bytes) -> str:
    """Decode Wasserportal Berlin CSV/XML bytes strictly as ``iso-8859-15``."""
    try:
        return raw.decode(SOURCE_ENCODING, errors="strict")
    except UnicodeDecodeError as exc:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} response bytes are not valid {SOURCE_ENCODING}: {exc}"
        ) from exc


def stage_missing_sentinel_m(pegelnullpunkt_m: float) -> float:
    """Return the server-shifted stage missing sentinel ``round(Pegelnullpunkt - 7.77, 2)``."""
    return round(pegelnullpunkt_m - STAGE_SENTINEL_OFFSET_M, 2)


def is_missing_stage_value(value: float, *, pegelnullpunkt_m: float | None) -> bool:
    """Return ``True`` when a stage value matches ``-777`` or ``round(PNP - 7.77, 2)``."""
    if not math.isfinite(value):
        return True
    if math.isclose(value, MISSING_SENTINEL, rel_tol=0.0, abs_tol=1e-6):
        return True
    if pegelnullpunkt_m is not None:
        shifted = stage_missing_sentinel_m(pegelnullpunkt_m)
        if math.isclose(value, shifted, rel_tol=0.0, abs_tol=1e-6):
            return True
    return False


def is_missing_standard_value(value: float) -> bool:
    """Return ``True`` only for non-finite values or ``-777`` (preserving negative discharge)."""
    if not math.isfinite(value):
        return True
    return math.isclose(value, MISSING_SENTINEL, rel_tol=0.0, abs_tol=1e-6)


def deduplicate_calendar_rows(
    rows: Iterable[tuple[date, float | None, str | None]],
) -> list[tuple[date, float | None, str | None]]:
    """Collapse identical duplicate calendar-date/month rows; fail closed on value conflict.

    Wasserportal Berlin emits duplicate summer-DST rows (``T00:00:00+00:00`` and
    ``T01:00:00+00:00`` in XML, repeated ``Datum`` / ``Jahr;Monat`` in CSV) on
    Land Berlin ``ows``/``odf`` daily and monthly exports with identical values.
    """
    ordered: list[date] = []
    by_day: dict[date, tuple[float | None, str | None]] = {}
    for day, value, occurrence_ts in rows:
        if day not in by_day:
            ordered.append(day)
            by_day[day] = (value, occurrence_ts)
            continue
        prev_val, _ = by_day[day]
        same_val = (prev_val is None and value is None) or (
            prev_val is not None and value is not None and math.isclose(prev_val, value, rel_tol=0.0, abs_tol=1e-9)
        )
        if not same_val:
            raise UnsupportedSourceStructureError(
                f"{PROVIDER_ID} duplicate rows for {day.isoformat()} have conflicting values: {prev_val!r} vs {value!r}"
            )
    return [(day, by_day[day][0], by_day[day][1]) for day in ordered]


def is_ew_fifteen_minute_cadence(timestamps: Sequence[datetime]) -> bool:
    """Return ``True`` if ``ew`` timestamps represent 15-minute cadence rather than daily/hourly data."""
    if not timestamps:
        return True
    if any(ts.second != 0 or ts.minute % 15 != 0 for ts in timestamps):
        return False
    ordered = sorted(set(timestamps))
    if len(ordered) < 2:
        return True
    deltas = {int((b - a).total_seconds()) for a, b in zip(ordered, ordered[1:], strict=False)}
    return 900 in deltas or any(ts.minute in (15, 30, 45) for ts in ordered)


@cache
def product_identity(product_id: str) -> SourceIdentity:
    """Return catalogue ``SourceIdentity`` for one ``de_berlin`` product."""
    spec = PRODUCT_SPECS_BY_ID[product_id]
    return SourceIdentity(
        namespace=SOURCE_NAMESPACE,
        published_id=spec.native_id,
        description=spec.description,
        origin="catalogue",
        evidence=_IDENTITY_EVIDENCE,
    )


@cache
def physical_facts(product_id: str) -> PhysicalFacts:
    """Return Step 3 verified ``PhysicalFacts`` for one ``de_berlin`` product."""
    spec = PRODUCT_SPECS_BY_ID[product_id]
    if spec.quantity == "stage":
        vertical_reference = _known("above_sea_level", *_PRODUCT_EVIDENCE)
        vertical_datum = _known("NHN", *_PRODUCT_EVIDENCE)
    else:
        vertical_reference = EvidenceFact()
        vertical_datum = EvidenceFact()
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, *_PRODUCT_EVIDENCE),
        source_unit=_known(spec.source_unit, *_PRODUCT_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=_known(spec.frequency, *_PRODUCT_EVIDENCE),
        statistic=_known(spec.statistic, *_PRODUCT_EVIDENCE),
        time_zone=_source_silent(*_PRODUCT_EVIDENCE),
        temporal_support=_source_silent(*_PRODUCT_EVIDENCE),
        day_definition=_source_silent(*_PRODUCT_EVIDENCE),
        timestamp_anchor=_source_silent(*_PRODUCT_EVIDENCE),
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        clipping_axis=spec.clipping_axis,
        label_time=None,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def resolve_source_series(
    station_id: str,
    product_id: str,
    *,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceSeries:
    """Construct or reuse the canonical ``SourceSeries`` for one ``(station_id, product_id)``."""
    identity = product_identity(product_id)
    facts = physical_facts(product_id)
    series_id = stable_id(str(PROVIDER_ID), station_id, identity.namespace, identity.published_id)
    definition = SourceSeries(
        provider_id=str(PROVIDER_ID),
        station_id=station_id,
        product_id=product_id,
        series_id=series_id,
        identity=identity,
        variant=None,
        facts=(facts,),
    )
    return reuse_known_series(definition, known_series)


def catalogue_product_rows() -> list[dict[str, object]]:
    """Return canonical ``products.parquet`` rows derived from ``PRODUCT_SPECS``."""
    return [
        product_row(
            str(PROVIDER_ID),
            spec.product_id,
            spec.native_id,
            facts=physical_facts(spec.product_id),
        )
        for spec in PRODUCT_SPECS
    ]


def describe_associations(associations: Sequence[tuple[str, str]]) -> SourceDescriptions:
    """Build deterministic catalogue ``SourceDescriptions`` grouped by ``product_id``."""
    grouped: dict[str, list[str]] = defaultdict(list)
    for station_id, product_id in sorted(set(associations)):
        grouped[product_id].append(station_id)

    descriptions: list[SourceDescription] = []
    for product_id, station_ids in sorted(grouped.items()):
        spec = PRODUCT_SPECS_BY_ID[product_id]
        identity = product_identity(product_id)
        facts = physical_facts(product_id)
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
