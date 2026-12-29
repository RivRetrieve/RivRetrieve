"""Physical facts of the Environment Agency Hydrology API (``uk_ea``) products.

Each fact is adopted from a retained Environment Agency publication and cites
the catalogue fact that binds it:

- **Unit, frequency and statistic:** each measure's published ``unitName``,
  ``period`` and ``valueStatistic``, as the Hydrology API reference defines them.
  Temporal support follows from the same two fields: ``instantaneous`` for
  15-minute readings, ``interval`` for daily values.
- **Time zone:** ``+00:00`` for every product. The Environment Agency states that
  all its hydrological data is recorded in GMT; 15-minute readings across UK
  clock changes show no missing or repeated hour.
- **Day definition:** the Environment Agency's water day, 09:00 GMT to 08:59 GMT
  the next day, for the five daily discharge and stage products. Daily mean water
  temperature is stamped ``00:00``, while daily minimum and maximum are stamped at
  varying times of day, and the Environment Agency's water-day statement does not
  state whether it covers temperature, so ``day_definition`` remains unestablished
  for all three daily water-temperature products.
- **Timestamp anchor:** ``start`` only for the daily mean discharge, whose
  published example names the day by the 09:00 that begins it. What ``dateTime``
  marks on every other product is not stated.
- **Vertical reference and datum:** stage is published in "meters with an
  unspecified datum", and no river-level measure carries ``datumType``; both
  facts are ``source_silent``.

Every row keeps its published ``dateTime``. Daily products clip on source
timestamps, never on calendar dates.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    stable_id,
)

from .plugin import PROVIDER_ID

__all__ = [
    "PRODUCT_FACTS",
    "WATER_DAY",
    "ProductFacts",
    "physical_facts",
]

_PROVIDER = str(PROVIDER_ID)
_INVENTORIES = f"catalogue:{_PROVIDER}:source.product.measure_inventories"
_FIELD_DEFINITIONS = f"catalogue:{_PROVIDER}:source.series.field_definitions"
_GMT_STATEMENT = f"catalogue:{_PROVIDER}:source.series.recorded_in_gmt"
_GMT_DATASET_NOTE = f"catalogue:{_PROVIDER}:source.series.dataset_gmt_note"
_WATER_DAY = f"catalogue:{_PROVIDER}:source.series.water_day"

#: The Environment Agency water day: from 09:00 at offset ``+00:00`` (GMT) to 08:59 the next day.
WATER_DAY = "09:00+00:00"

_PUBLISHED_FIELDS = (_INVENTORIES, _FIELD_DEFINITIONS)
_TIME_ZONE_EVIDENCE = (_GMT_STATEMENT, _GMT_DATASET_NOTE)


@dataclass(frozen=True, slots=True)
class ProductFacts:
    """Published physical meaning of one ``uk_ea`` product."""

    quantity: Literal["discharge", "stage", "temperature"]
    source_unit: Literal["m3/s", "m", "°C"]
    normalized_unit: Literal["m3/s", "m", "degC"]
    frequency: Literal["PT15M", "P1D"]
    statistic: Literal["instantaneous", "mean", "min", "max"]
    water_day: bool = False
    start_anchored: bool = False

    @property
    def temporal_support(self) -> str:
        return "instantaneous" if self.statistic == "instantaneous" else "interval"


def _facts(quantity, unit, normalized, frequency, statistic, *, water_day=False, start_anchored=False):
    return ProductFacts(quantity, unit, normalized, frequency, statistic, water_day, start_anchored)


PRODUCT_FACTS: Mapping[str, ProductFacts] = MappingProxyType(
    {
        "discharge_15min_instantaneous": _facts("discharge", "m3/s", "m3/s", "PT15M", "instantaneous"),
        "discharge_daily_max": _facts("discharge", "m3/s", "m3/s", "P1D", "max", water_day=True),
        "discharge_daily_mean": _facts("discharge", "m3/s", "m3/s", "P1D", "mean", water_day=True, start_anchored=True),
        "discharge_daily_min": _facts("discharge", "m3/s", "m3/s", "P1D", "min", water_day=True),
        "stage_15min_instantaneous": _facts("stage", "m", "m", "PT15M", "instantaneous"),
        "stage_daily_max": _facts("stage", "m", "m", "P1D", "max", water_day=True),
        "stage_daily_min": _facts("stage", "m", "m", "P1D", "min", water_day=True),
        "water_temperature_15min_instantaneous": _facts("temperature", "°C", "degC", "PT15M", "instantaneous"),
        "water_temperature_daily_max": _facts("temperature", "°C", "degC", "P1D", "max"),
        "water_temperature_daily_mean": _facts("temperature", "°C", "degC", "P1D", "mean"),
        "water_temperature_daily_min": _facts("temperature", "°C", "degC", "P1D", "min"),
    }
)


def _known(value: str, evidence: tuple[str, ...]) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def physical_facts(product_id: str) -> PhysicalFacts:
    """Return the evidenced physical facts of one ``uk_ea`` product."""
    spec = PRODUCT_FACTS.get(product_id)
    if spec is None:
        raise FatalContractError(f"{PROVIDER_ID} has no physical facts for product {product_id!r}")
    stage_silence = EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=_PUBLISHED_FIELDS)
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, (_INVENTORIES,)),
        source_unit=_known(spec.source_unit, _PUBLISHED_FIELDS),
        normalized_unit=spec.normalized_unit,
        frequency=_known(spec.frequency, _PUBLISHED_FIELDS),
        statistic=_known(spec.statistic, _PUBLISHED_FIELDS),
        temporal_support=_known(spec.temporal_support, _PUBLISHED_FIELDS),
        day_definition=_known(WATER_DAY, (_WATER_DAY,)) if spec.water_day else EvidenceFact(),
        timestamp_anchor=_known("start", (_WATER_DAY,)) if spec.start_anchored else EvidenceFact(),
        time_zone=_known("+00:00", _TIME_ZONE_EVIDENCE),
        vertical_reference=stage_silence if spec.quantity == "stage" else EvidenceFact(),
        vertical_datum=stage_silence if spec.quantity == "stage" else EvidenceFact(),
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})
