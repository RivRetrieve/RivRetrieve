"""Published Germany (Berlin) Wasserportal Berlin (``de_berlin``) provisional Step 2 product and series definitions.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, source certification, and later Steps 3-5 share one
deterministic contract.

Step 2 scope (15 products across 3 parameter families):
- Stage (3 products: ``stage_daily_mean``, ``stage_monthly_mean``, ``stage_15min``;
  ``m+NHN`` normalized as ``m``). Excludes ``stage_monthly_min`` and
  ``stage_monthly_max`` because CSV monthly stage rounds ``m+NHN`` to integer
  metres while WaterML XML exports only the ``0.01 m`` monthly mean.
- Discharge (5 products: ``discharge_daily_mean``, ``discharge_monthly_min``,
  ``discharge_monthly_mean``, ``discharge_monthly_max``, ``discharge_15min``;
  ``m3/s``).
- Water temperature (7 products: ``water_temperature_daily_min``,
  ``water_temperature_daily_mean``, ``water_temperature_daily_max``,
  ``water_temperature_monthly_min``, ``water_temperature_monthly_mean``,
  ``water_temperature_monthly_max``, ``water_temperature_15min``; ``degC``).

Vertical reference/datum, time zone, temporal support, day definition, label
time, and 15-minute statistic remain honestly ``EvidenceState.SOURCE_SILENT``
until Step 3 (#1828) completes its series-meaning audit.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from typing import Literal

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    stable_id,
)

from .plugin import PROVIDER_ID

SOURCE_NAMESPACE = f"{PROVIDER_ID}.wasserportal"

_PRODUCT_EVIDENCE: tuple[str, ...] = (f"catalogue:{PROVIDER_ID}:source.product.wasserportal_routes",)
_IDENTITY_EVIDENCE: tuple[str, ...] = (
    f"catalogue:{PROVIDER_ID}:source.product.wasserportal_routes",
    f"catalogue:{PROVIDER_ID}:source.station_product.messwerte_membership",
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
    source_unit: Literal["m", "m3/s", "degC"]
    normalized_unit: Literal["m", "m3/s", "degC"]
    frequency: Literal["P1D", "P1M", "PT15M"]
    statistic: Literal["mean", "min", "max"] | None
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
        source_unit="m",
        normalized_unit="m",
        frequency="P1D",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_stage",
        description="Wasserportal Berlin daily mean water level (ows/wws sreihe=tw; m+NHN via WaterML XML at 0.01 m).",
        unknown_reason=_STAGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="stage_monthly_mean",
        native_id="stage.mw.mean",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency="P1M",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_stage",
        description="Wasserportal Berlin monthly mean water level (ows/wws sreihe=mw; m+NHN via WaterML XML at 0.01 m).",
        unknown_reason=_STAGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="stage_15min",
        native_id="stage.ew",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency="PT15M",
        statistic=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        membership_column="has_stage",
        description="Wasserportal Berlin 15-minute water level (ows/wws sreihe=ew; rolling 5-year window, m+NHN).",
        unknown_reason=_STAGE_UNKNOWN_REASON,
    ),
    # Discharge (5 products)
    ProductSpec(
        product_id="discharge_daily_mean",
        native_id="discharge.tw.mean",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_discharge",
        description="Wasserportal Berlin daily mean discharge (odf/wdf sreihe=tw; m3/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="discharge_monthly_min",
        native_id="discharge.mw.min",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        frequency="P1M",
        statistic="min",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_discharge",
        description="Wasserportal Berlin monthly minimum discharge (odf/wdf sreihe=mw Monatsminimum; m3/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="discharge_monthly_mean",
        native_id="discharge.mw.mean",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        frequency="P1M",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_discharge",
        description="Wasserportal Berlin monthly mean discharge (odf/wdf sreihe=mw Monatsmittelwert; m3/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="discharge_monthly_max",
        native_id="discharge.mw.max",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        frequency="P1M",
        statistic="max",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_discharge",
        description="Wasserportal Berlin monthly maximum discharge (odf/wdf sreihe=mw Monatsmaximum; m3/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="discharge_15min",
        native_id="discharge.ew",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        frequency="PT15M",
        statistic=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        membership_column="has_discharge",
        description="Wasserportal Berlin 15-minute discharge (odf/wdf sreihe=ew; rolling 5-year window, m3/s).",
        unknown_reason=_DISCHARGE_UNKNOWN_REASON,
    ),
    # Water temperature (7 products)
    ProductSpec(
        product_id="water_temperature_daily_min",
        native_id="owt.tw.min",
        quantity="temperature",
        source_unit="degC",
        normalized_unit="degC",
        frequency="P1D",
        statistic="min",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin daily minimum water temperature (owt sreihe=tw Tagesminimum; degC).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_daily_mean",
        native_id="owt.tw.mean",
        quantity="temperature",
        source_unit="degC",
        normalized_unit="degC",
        frequency="P1D",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin daily mean water temperature (owt sreihe=tw Tagesmittelwert; degC).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_daily_max",
        native_id="owt.tw.max",
        quantity="temperature",
        source_unit="degC",
        normalized_unit="degC",
        frequency="P1D",
        statistic="max",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin daily maximum water temperature (owt sreihe=tw Tagesmaximum; degC).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_monthly_min",
        native_id="owt.mw.min",
        quantity="temperature",
        source_unit="degC",
        normalized_unit="degC",
        frequency="P1M",
        statistic="min",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin monthly minimum water temperature (owt sreihe=mw Monatsminimum; degC).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_monthly_mean",
        native_id="owt.mw.mean",
        quantity="temperature",
        source_unit="degC",
        normalized_unit="degC",
        frequency="P1M",
        statistic="mean",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin monthly mean water temperature (owt sreihe=mw Monatsmittelwert; degC).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_monthly_max",
        native_id="owt.mw.max",
        quantity="temperature",
        source_unit="degC",
        normalized_unit="degC",
        frequency="P1M",
        statistic="max",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin monthly maximum water temperature (owt sreihe=mw Monatsmaximum; degC).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
    ProductSpec(
        product_id="water_temperature_15min",
        native_id="owt.ew",
        quantity="temperature",
        source_unit="degC",
        normalized_unit="degC",
        frequency="PT15M",
        statistic=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        membership_column="has_water_temperature",
        description="Wasserportal Berlin 15-minute water temperature (owt sreihe=ew; rolling 5-year window, degC).",
        unknown_reason=_TEMP_UNKNOWN_REASON,
    ),
)

PRODUCT_SPECS_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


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
    """Return provisional Step 2 ``PhysicalFacts`` for one ``de_berlin`` product."""
    spec = PRODUCT_SPECS_BY_ID[product_id]
    stat_fact = (
        _known(spec.statistic, *_PRODUCT_EVIDENCE) if spec.statistic is not None else _source_silent(*_PRODUCT_EVIDENCE)
    )
    vertical_reference = _source_silent(*_PRODUCT_EVIDENCE) if spec.quantity == "stage" else EvidenceFact()
    vertical_datum = _source_silent(*_PRODUCT_EVIDENCE) if spec.quantity == "stage" else EvidenceFact()
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, *_PRODUCT_EVIDENCE),
        source_unit=_known(spec.source_unit, *_PRODUCT_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=_known(spec.frequency, *_PRODUCT_EVIDENCE),
        statistic=stat_fact,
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
