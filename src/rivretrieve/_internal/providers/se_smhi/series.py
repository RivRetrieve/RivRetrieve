"""Published Sweden SMHI HydroObs (``se_smhi``) series identities and physical facts.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, private source certification, and Step 5 live observation
parsing share one deterministic physical-meaning contract across Sweden's four
in-scope river parameters:

1. ``discharge_daily`` (parameter ``1``, ``Vattenföring (Dygn)``): ``P1D``
   discharge in ``m³/s`` (``m3/s``), fixed Swedish summer time ``+02:00``
   year-round (ISO 19139: ``startar kl 22 UTC dygnet innan``), start anchor,
   ``calendar_day`` support, ``CALENDAR_DATE`` clipping, ``label_time="00:00"``.
2. ``discharge_15min`` (parameter ``2``, ``Vattenföring (15 min)``): ``PT15M``
   discharge in ``m³/s`` (``m3/s``), UTC (``+00:00``), start anchor,
   ``SOURCE_TIMESTAMP`` clipping.
3. ``discharge_monthly`` (parameter ``10``, ``Vattenföring (Månad)``): ``P1M``
   discharge in ``m³/s`` (``m3/s``), ``calendar_month`` support,
   ``CALENDAR_MONTH`` clipping; ``time_zone`` and ``label_time`` stay
   unestablished because CSV publishes bare ``YYYY-MM`` labels while SMHI
   station period timestamps mix ``22:00:00Z`` (622 stations) and ``00:00:00Z``
   (59 stations).
4. ``water_temperature`` (parameter ``4``, ``Vattendragstemperatur``): ``P1D``
   historical (1946–2003) river temperature in ``°C`` (``degC``), fixed
   ``+02:00`` ``time_zone`` and ``label_time="00:00"`` verified across four
   stations spanning 55.45°N–68.36°N (``Datum (svensk sommartid)``) and 176/176
   ``22:00:00Z`` station period timestamps, ``CALENDAR_DATE`` clipping;
   ``day_definition``, ``timestamp_anchor``, and ``temporal_support`` stay
   ``source_silent`` because ISO 19139 omits the 22:00 UTC day-boundary clause.

All four products share one ``SourceSeries`` per ``(station, parameter)``
across ``corrected-archive``, ``latest-day``, and ``latest-hour``
(``variant=None``), and keep ``statistic=source_silent`` because SMHI's
HydroObs ISO 19139 records, API docs, portal JS, and CSV headers never state a
uniform aggregation statistic across the full historical record (which mixes
1800s–1950s manual staff-gauge readings with modern loggers).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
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
HYDROOBS_NAMESPACE = f"{PROVIDER_ID}.hydroobs.v1"

_PARAM_LISTINGS_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.parameter_listings"
_ISO_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.iso_metadata"
_DOCS_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.hydroobs_docs"
_WITNESS_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.observation_witnesses"
_MULTISTATION_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.multistation_witnesses"

_SILENCE_EVIDENCE: tuple[str, ...] = (_ISO_EVIDENCE, _DOCS_EVIDENCE)


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    """Native parameter identity and verified Step 3 physical contract for one SMHI product."""

    product_id: Literal["discharge_daily", "discharge_15min", "discharge_monthly", "water_temperature"]
    parameter_id: Literal["1", "2", "10", "4"]
    smhi_title: str
    quantity: Literal["discharge", "temperature"]
    source_unit: Literal["m³/s", "°C"]
    normalized_unit: Literal["m3/s", "degC"]
    frequency: Literal["P1D", "PT15M", "P1M"]
    clipping_axis: ClippingAxis
    time_zone: str | None
    day_definition: str | None
    timestamp_anchor: str | None
    temporal_support: str | None
    label_time: str | None
    day_definition_silent: bool = False
    timestamp_anchor_silent: bool = False
    temporal_support_silent: bool = False


SERIES_SPECS: tuple[SeriesSpec, ...] = (
    SeriesSpec(
        product_id="discharge_daily",
        parameter_id="1",
        smhi_title="Vattenföring (Dygn)",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="P1D",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        time_zone="+02:00",
        day_definition="+02:00",
        timestamp_anchor="start",
        temporal_support="calendar_day",
        label_time="00:00",
    ),
    SeriesSpec(
        product_id="discharge_15min",
        parameter_id="2",
        smhi_title="Vattenföring (15 min)",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="PT15M",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        time_zone="+00:00",
        day_definition=None,
        timestamp_anchor="start",
        temporal_support=None,
        label_time=None,
        temporal_support_silent=True,
    ),
    SeriesSpec(
        product_id="discharge_monthly",
        parameter_id="10",
        smhi_title="Vattenföring (Månad)",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="P1M",
        clipping_axis=ClippingAxis.CALENDAR_MONTH,
        time_zone=None,
        day_definition=None,
        timestamp_anchor=None,
        temporal_support="calendar_month",
        label_time=None,
        timestamp_anchor_silent=True,
    ),
    SeriesSpec(
        product_id="water_temperature",
        parameter_id="4",
        smhi_title="Vattendragstemperatur",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        frequency="P1D",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        time_zone="+02:00",
        day_definition=None,
        timestamp_anchor=None,
        temporal_support=None,
        label_time="00:00",
        day_definition_silent=True,
        timestamp_anchor_silent=True,
        temporal_support_silent=True,
    ),
)

SERIES_SPECS_BY_PRODUCT: dict[str, SeriesSpec] = {spec.product_id: spec for spec in SERIES_SPECS}
SERIES_SPECS_BY_PARAMETER: dict[str, SeriesSpec] = {spec.parameter_id: spec for spec in SERIES_SPECS}
PRODUCT_IDS: tuple[str, ...] = tuple(spec.product_id for spec in SERIES_SPECS)


def _spec_for_product(product_id: str) -> SeriesSpec:
    spec = SERIES_SPECS_BY_PRODUCT.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product {product_id!r}")
    return spec


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _silent() -> EvidenceFact:
    return EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=_SILENCE_EVIDENCE)


@lru_cache(maxsize=16)
def product_identity(product_id: str) -> SourceIdentity:
    """Return the established ``SourceIdentity`` for one in-scope ``se_smhi`` product."""
    spec = _spec_for_product(product_id)
    return SourceIdentity(
        namespace=HYDROOBS_NAMESPACE,
        published_id=spec.parameter_id,
        description=spec.smhi_title,
        origin="mapping",
        evidence=(_PARAM_LISTINGS_EVIDENCE, _ISO_EVIDENCE, _DOCS_EVIDENCE),
    )


@lru_cache(maxsize=16)
def product_facts(product_id: str) -> PhysicalFacts:
    """Return the independently evidenced ``PhysicalFacts`` for one in-scope ``se_smhi`` product."""
    spec = _spec_for_product(product_id)
    has_multistation = spec.parameter_id in {"1", "10", "4"}
    core_evidence = (
        (_PARAM_LISTINGS_EVIDENCE, _ISO_EVIDENCE, _WITNESS_EVIDENCE, _MULTISTATION_EVIDENCE)
        if has_multistation
        else (_PARAM_LISTINGS_EVIDENCE, _ISO_EVIDENCE, _WITNESS_EVIDENCE)
    )

    temporal_support_evidence = (
        (_ISO_EVIDENCE, _WITNESS_EVIDENCE, _MULTISTATION_EVIDENCE)
        if spec.parameter_id == "10"
        else (_ISO_EVIDENCE, _WITNESS_EVIDENCE)
    )
    temporal_support = (
        _known(spec.temporal_support, *temporal_support_evidence)
        if spec.temporal_support is not None
        else (_silent() if spec.temporal_support_silent else EvidenceFact())
    )
    day_definition = (
        _known(spec.day_definition, _ISO_EVIDENCE, _WITNESS_EVIDENCE, _MULTISTATION_EVIDENCE)
        if spec.day_definition is not None
        else (_silent() if spec.day_definition_silent else EvidenceFact())
    )
    timestamp_anchor = (
        _known(spec.timestamp_anchor, _ISO_EVIDENCE, _WITNESS_EVIDENCE)
        if spec.timestamp_anchor is not None
        else (_silent() if spec.timestamp_anchor_silent else EvidenceFact())
    )
    if spec.time_zone is not None:
        if spec.parameter_id == "4":
            tz_evidence: tuple[str, ...] = (_PARAM_LISTINGS_EVIDENCE, _WITNESS_EVIDENCE, _MULTISTATION_EVIDENCE)
        elif has_multistation:
            tz_evidence = (_ISO_EVIDENCE, _WITNESS_EVIDENCE, _MULTISTATION_EVIDENCE)
        else:
            tz_evidence = (_ISO_EVIDENCE, _WITNESS_EVIDENCE)
        time_zone = _known(spec.time_zone, *tz_evidence)
    else:
        time_zone = EvidenceFact()

    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, *core_evidence),
        source_unit=_known(spec.source_unit, *core_evidence),
        normalized_unit=spec.normalized_unit,
        frequency=_known(spec.frequency, *core_evidence),
        statistic=_silent(),
        temporal_support=temporal_support,
        day_definition=day_definition,
        timestamp_anchor=timestamp_anchor,
        time_zone=time_zone,
        clipping_axis=spec.clipping_axis,
        label_time=spec.label_time,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_series(station_id: str, product_id: str) -> SourceSeries:
    """Return the canonical ``SourceSeries`` for one ``se_smhi`` station and product."""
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
    """Return the catalogue-level ``SourceDescriptions`` for all four ``se_smhi`` products."""
    return SourceDescriptions(
        provider_id=PROVIDER_ID,
        descriptions=tuple(
            SourceDescription(
                product_id=spec.product_id,
                native_coordinate=f"parameter/{spec.parameter_id}",
                identity=product_identity(spec.product_id),
                variant=None,
                facts=(product_facts(spec.product_id),),
            )
            for spec in SERIES_SPECS
        ),
    )


__all__ = [
    "HYDROOBS_NAMESPACE",
    "PRODUCT_IDS",
    "PROVIDER_ID",
    "SERIES_SPECS",
    "SERIES_SPECS_BY_PARAMETER",
    "SERIES_SPECS_BY_PRODUCT",
    "SeriesSpec",
    "product_facts",
    "product_identity",
    "source_descriptions",
    "source_series",
]
