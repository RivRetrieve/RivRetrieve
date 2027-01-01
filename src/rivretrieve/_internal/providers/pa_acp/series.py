"""Source series of the Panama Canal Authority's AQUARIUS WebPortal and what each one means.

Each portal series stays separate under its exact ``DisplayText``. ``variant`` groups the
discharge series ACP publishes in parallel, so one selector works across gauges; stage and
water-temperature series keep ACP's own sensor name.

ACP can change monthly labels without notice. On 2026-12-31 it moved the ``QAVGM`` and
``QAVGM_CONTINUO`` labels from the first of the month averaged to the first of the following month;
the values compared did not change beyond rounding. The facts
here describe the labels as exported on 2027-01-01. Before changing how monthly series are
described, requested or parsed, export some again and check the labels, units and column names:
a moved label puts every value in the wrong month without causing an error. In ``QAVGM`` and
``QAVGM_CONTINUO``, January 1934 appears twice, at ``1934-02-01`` and at a leftover
``1934-01-01``; the earlier row is not a mean for December 1933.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import polars as pl

from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    stable_id,
)

from .plugin import PROVIDER_ID

SERIES_NAMESPACE = "AQUARIUS.DisplayText"
TIME_ZONE = "-05:00"

LISTING_FACT = "source.series.portal_series_lists"
EXPORT_FACT = "source.series.portal_exports"
DAILY_EXPORT_FACT = "source.series.daily_mean_comparison"
DAILY_YEARBOOK_FACT = "source.series.yearbook_daily_means"
MONTHLY_EXPORT_FACT = "source.series.monthly_mean_comparison"

# Spot measurements, and the monthly and annual extremes, are outside the provider's scope.
_FIELD_VISITS = "Field Visits"
_EXTREME_PREFIXES = ("Qmax_", "Qmin_")

# ACP exports this gauge's level in metres, but its field visits give almost the same numbers in feet.
UNIT_CONFLICT_SERIES = frozenset({"Stage.Telemetria_BUBBLER AMAZON 4110@GTC"})

OMITTED_SERIES: Mapping[str, str] = {
    "Stage.OP@BURA": "about two readings a day, with no established meaning",
    "Stage.OP@THE": "about two readings a day, with no established meaning",
    "Discharge.QAVGMCHR_CAL@CHR": "ft^3/s copy of Discharge.QAVGMCHR_CAL(m3/s)@CHR",
    "Discharge.QVGM_PEL_CALC@PEL": "ft^3/s copy of Discharge.QAVGMPEL_CALC@PEL",
}

SERIES_SCHEMA = pl.Schema(
    {"station_id": pl.String, "product_id": pl.String, "ParameterName": pl.String, "DisplayText": pl.String}
)


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """One product and the facts shared by all its series; ``None`` marks an unestablished fact."""

    product_id: str
    parameter_name: str
    quantity: Literal["discharge", "stage", "temperature"]
    source_unit: str
    frequency: str | None = None
    statistic: str | None = None
    temporal_support: str | None = None
    day_definition: str | None = None


DISCHARGE_SUBDAILY = ProductSpec("discharge_subdaily", "Discharge", "discharge", "ft^3/s")
DISCHARGE_DAILY = ProductSpec(
    "discharge_daily_mean",
    "Discharge",
    "discharge",
    "ft^3/s",
    frequency="P1D",
    statistic="mean",
    temporal_support="interval",
    day_definition=TIME_ZONE,
)
DISCHARGE_MONTHLY = ProductSpec(
    "discharge_monthly_mean",
    "Discharge",
    "discharge",
    "m^3/s",
    frequency="P1M",
    statistic="mean",
    temporal_support="interval",
)
STAGE = ProductSpec("stage", "Height of Gauge (River Stage)", "stage", "ft")
WATER_TEMPERATURE = ProductSpec("water_temperature", "Temperature of Water", "temperature", "°C")
PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    DISCHARGE_SUBDAILY,
    DISCHARGE_DAILY,
    DISCHARGE_MONTHLY,
    STAGE,
    WATER_TEMPERATURE,
)
_SPEC_BY_PRODUCT = {spec.product_id: spec for spec in PRODUCT_SPECS}
_PARAMETERS = frozenset(spec.parameter_name for spec in PRODUCT_SPECS)
_NORMALIZED_UNITS = {"ft^3/s": "ft3/s", "m^3/s": "m3/s", "ft": "ft", "°C": "degC"}

# The same daily mean is labelled with the following day in Qdiario and with its own day in QPD.
_DAILY_ANCHORS: Mapping[str, Literal["start", "end"]] = {"Qdiario": "end", "QPD": "start"}
_SUBDAILY_IDENTIFIERS = frozenset({"Q15min", "Q15min.Calc"})
_MONTHLY_MEAN_OF_DAILY = "Qmensual"
# What shows the statistic and label of each monthly series; ACP's Qdiario export is the check for Qmensual.
_MONTHLY_EVIDENCE: Mapping[str, tuple[str, ...]] = {
    "QAVGM": (DAILY_YEARBOOK_FACT,),
    "QAVGM_CONTINUO": (DAILY_YEARBOOK_FACT, MONTHLY_EXPORT_FACT),
    "QAVGM_CALC": (MONTHLY_EXPORT_FACT,),
    _MONTHLY_MEAN_OF_DAILY: (EXPORT_FACT,),
}
# ACP spells the calculated monthly means differently at each gauge.
_MONTHLY_CALCULATED = frozenset(
    {
        "Discharge.QAVGMCDL_CALC_m3/s@CDL",
        "Discharge.QAVGMCHR_CAL(m3/s)@CHR",
        "Discharge.QAVGMPEL_CALC@PEL",
        "Discharge.QAVGMCQB_CALC_m3/s@CQA",
        "Discharge.QAVGCALC_m3/s@GRM",
    }
)


def _series_label(display_text: str) -> str:
    """Return ACP's series name without the parameter prefix and station suffix."""
    return display_text.split(".", 1)[1].rsplit("@", 1)[0]


def _is_current_discharge(display_text: str) -> bool:
    """Whether this is ACP's ``<station>_Q`` series, such as ``Discharge.CAN_Q@CAN``."""
    return _series_label(display_text) == f"{display_text.rsplit('@', 1)[1]}_Q"


def _monthly_variant(display_text: str) -> str | None:
    """Return the selector of a reviewed monthly mean, or ``None`` for any other series."""
    label, station_id = _series_label(display_text), display_text.rsplit("@", 1)[1]
    if display_text in _MONTHLY_CALCULATED:
        return "QAVGM_CALC"
    return {
        f"QAVGM{station_id}": "QAVGM",
        f"QAVGM{station_id}_CONTINUO": "QAVGM_CONTINUO",
        _MONTHLY_MEAN_OF_DAILY: _MONTHLY_MEAN_OF_DAILY,
    }.get(label)


def _product(parameter: str, display_text: str) -> ProductSpec:
    if parameter != DISCHARGE_SUBDAILY.parameter_name:
        return STAGE if parameter == STAGE.parameter_name else WATER_TEMPERATURE
    label = _series_label(display_text)
    if _is_current_discharge(display_text) or label in _SUBDAILY_IDENTIFIERS:
        return DISCHARGE_SUBDAILY
    if label in _DAILY_ANCHORS:
        return DISCHARGE_DAILY
    if _monthly_variant(display_text) is not None:
        return DISCHARGE_MONTHLY
    raise FatalContractError(f"{PROVIDER_ID} lists an unreviewed discharge series: {display_text}")


def listed_series(series_lists: Mapping[str, Sequence[Mapping[str, Any]]]) -> pl.DataFrame:
    """Select the in-scope series from each gauge's series list, keeping ``DisplayText`` exact."""
    rows: list[dict[str, str]] = []
    for station_id, entries in sorted(series_lists.items()):
        for entry in entries:
            values = [entry.get(name) for name in ("LocationIdentifier", "ParameterName", "Id", "DisplayText")]
            if any(not isinstance(value, str) or not value for value in values):
                raise FatalContractError(f"{PROVIDER_ID} series list for {station_id} has an incomplete entry")
            listed_station, parameter, identifier, display_text = (str(value) for value in values)
            if listed_station != station_id:
                raise FatalContractError(
                    f"{PROVIDER_ID} series list for {station_id} contains a series of {listed_station}"
                )
            if (
                parameter not in _PARAMETERS
                or identifier == _FIELD_VISITS
                or identifier.startswith(_EXTREME_PREFIXES)
                or display_text in OMITTED_SERIES
            ):
                continue
            rows.append(
                {
                    "station_id": station_id,
                    "product_id": _product(parameter, display_text).product_id,
                    "ParameterName": parameter,
                    "DisplayText": display_text,
                }
            )
    frame = pl.DataFrame(rows, schema=SERIES_SCHEMA).sort("station_id", "product_id", "DisplayText")
    if frame["DisplayText"].n_unique() != frame.height:
        raise FatalContractError(f"{PROVIDER_ID} series lists repeat a DisplayText")
    if missing := sorted(set(series_lists) - set(frame["station_id"])):
        raise FatalContractError(f"{PROVIDER_ID} gauges without an in-scope series: {missing}")
    return frame


def _source_unit(spec: ProductSpec, display_text: str | None) -> str:
    """Return the unit ACP prints; ``Qmensual`` keeps the cubic feet of the daily means behind it."""
    if spec is DISCHARGE_MONTHLY and display_text is not None and _series_label(display_text) == _MONTHLY_MEAN_OF_DAILY:
        return DISCHARGE_DAILY.source_unit
    return spec.source_unit


def verify_export_header(series: pl.DataFrame, display_text: str, header: str) -> None:
    """Check a retained export's column header against the unit and time zone stated for its series."""
    product_ids = series.filter(pl.col("DisplayText") == display_text)["product_id"].to_list()
    if len(product_ids) != 1:
        raise FatalContractError(f"{PROVIDER_ID} export names a series outside the catalogue: {display_text}")
    unit = "m" if display_text in UNIT_CONFLICT_SERIES else _source_unit(_SPEC_BY_PRODUCT[product_ids[0]], display_text)
    columns = header.strip().split(",")[:2]
    if columns != [f"Timestamp (UTC{TIME_ZONE})", f"Value ({unit})"]:
        raise FatalContractError(f"{PROVIDER_ID} export of {display_text} has an unexpected header: {columns}")


def _fact(value: str | None, *facts: str) -> EvidenceFact:
    if value is None:
        return EvidenceFact()
    evidence = tuple(f"catalogue:{PROVIDER_ID}:{name}" for name in facts)
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def physical_facts(spec: ProductSpec, display_text: str | None = None) -> PhysicalFacts:
    """State the facts of a product, or of one of its series, and leave the rest unestablished."""
    unit = None if display_text in UNIT_CONFLICT_SERIES else _source_unit(spec, display_text)
    means = (DAILY_YEARBOOK_FACT, DAILY_EXPORT_FACT)
    if spec is DISCHARGE_MONTHLY:
        variant = None if display_text is None else _monthly_variant(display_text)
        means = (DAILY_YEARBOOK_FACT, MONTHLY_EXPORT_FACT, EXPORT_FACT)
        if variant is not None:
            means = _MONTHLY_EVIDENCE[variant]
    anchor = EvidenceFact()
    if spec is DISCHARGE_MONTHLY:
        anchor = _fact("end", *means)
    elif spec is DISCHARGE_DAILY and display_text is not None:
        anchor = _fact(_DAILY_ANCHORS[_series_label(display_text)], *means)
    elif spec is DISCHARGE_SUBDAILY and display_text is not None and _is_current_discharge(display_text):
        # The Q15min series can repeat an earlier reading on a regular grid, so their labels stay unexplained.
        anchor = _fact("measurement_time", EXPORT_FACT)
    # No label time is stated for the means: gap rows at 23:59:59 and 00:00:01 would contradict it.
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_fact(spec.quantity, LISTING_FACT),
        source_unit=_fact(unit, EXPORT_FACT),
        normalized_unit=None if unit is None else _NORMALIZED_UNITS[unit],
        frequency=_fact(spec.frequency, *means),
        statistic=_fact(spec.statistic, *means),
        temporal_support=_fact(spec.temporal_support, *means),
        day_definition=_fact(spec.day_definition, DAILY_EXPORT_FACT),
        timestamp_anchor=anchor,
        time_zone=_fact(TIME_ZONE, EXPORT_FACT),
        clipping_axis=ClippingAxis.CALENDAR_DATE if spec.frequency == "P1D" else ClippingAxis.SOURCE_TIMESTAMP,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def series_variant(product_id: str, display_text: str) -> str:
    """Return the selector: shared across gauges for reviewed discharge, ACP's own name otherwise."""
    if product_id == DISCHARGE_MONTHLY.product_id and (variant := _monthly_variant(display_text)) is not None:
        return variant
    return "Q" if _is_current_discharge(display_text) else _series_label(display_text)


def describe_series(series: pl.DataFrame) -> SourceDescriptions:
    """Describe each series separately, so parallel sensors stay distinct."""
    return SourceDescriptions(
        provider_id=str(PROVIDER_ID),
        descriptions=tuple(
            SourceDescription(
                product_id=row["product_id"],
                station_id=row["station_id"],
                native_coordinate=row["DisplayText"],
                identity=SourceIdentity(
                    namespace=SERIES_NAMESPACE,
                    published_id=row["DisplayText"],
                    origin="catalogue",
                    evidence=(f"catalogue:{PROVIDER_ID}:{LISTING_FACT}",),
                ),
                variant=series_variant(row["product_id"], row["DisplayText"]),
                facts=(physical_facts(_SPEC_BY_PRODUCT[row["product_id"]], row["DisplayText"]),),
            )
            for row in series.iter_rows(named=True)
        ),
    )
