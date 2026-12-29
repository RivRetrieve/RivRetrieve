"""Official South Tyrol (Provincia Autonoma di Bolzano, ``it_bolzano``) series contract.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, source certification, and response parsing share one
deterministic contract for the Province's Open Meteo Data v1 timeseries API
(``https://geoservices.buergernetz.bz.it/services/meteo/v1/timeseries``).

Product identifiers match the exact native provider sensor codes (``Q``, ``W``,
``WT``) so callers can directly compare RivRetrieve outputs against their own
prior downloads from the provincial service.

Only facts explicitly documented by the publisher are marked ``known``:
``frequency``, ``statistic``, ``temporal_support``, ``day_definition``,
``timestamp_anchor``, ``vertical_reference``, and ``vertical_datum`` stay
``not_established`` (and ``time_zone`` stays ``not_established`` on
``PhysicalFacts`` because every observation row carries its own explicit
``CET``/``CEST`` offset, mapped to ``+01:00``/``+02:00`` in ``parse.py``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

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

from .plugin import PROVIDER_ID

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.source_series import SourceDescription

NAMESPACE = f"{PROVIDER_ID}.meteo_v1.timeseries"

_STATION_ID_RE = re.compile(r"^\d{5}PG$")

_PRODUCT_EVIDENCE = (
    f"catalogue:{PROVIDER_ID}:source.product.v1_sensors",
    f"catalogue:{PROVIDER_ID}:source.product.sensor_type_catalogue",
    f"catalogue:{PROVIDER_ID}:source.product.api_documentation",
)


def _known_many(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


@dataclass(frozen=True, slots=True)
class ItBolzanoProductSpec:
    """Verified South Tyrol ``v1/timeseries`` product code and physical-fact contract."""

    product_id: Literal["Q", "W", "WT"]
    sensor_code: Literal["Q", "W", "WT"]
    quantity: Literal["discharge", "stage", "temperature"]
    source_unit: Literal["m³/s", "cm", "°C"]
    normalized_unit: Literal["m3/s", "cm", "degC"]
    target_unit: Literal["m3/s", "m", "degC"]
    description_it: str
    description_de: str


PRODUCT_SPECS: tuple[ItBolzanoProductSpec, ...] = (
    ItBolzanoProductSpec(
        product_id="Q",
        sensor_code="Q",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        description_it="Portata",
        description_de="Durchfluss",
    ),
    ItBolzanoProductSpec(
        product_id="W",
        sensor_code="W",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        target_unit="m",
        description_it="Livello idrometrico",
        description_de="Wasserstand",
    ),
    ItBolzanoProductSpec(
        product_id="WT",
        sensor_code="WT",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        target_unit="degC",
        description_it="Temperatura acqua",
        description_de="Wassertemperatur",
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, ItBolzanoProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}
SPECS_BY_SENSOR_CODE: dict[str, ItBolzanoProductSpec] = {spec.sensor_code: spec for spec in PRODUCT_SPECS}
IN_SCOPE_SENSOR_CODES: frozenset[str] = frozenset(SPECS_BY_SENSOR_CODE)


def validate_station_id(station_id: str) -> str:
    """Validate a South Tyrol river-gauging station code (``\\d{5}PG``)."""
    clean = station_id.strip()
    if not _STATION_ID_RE.match(clean):
        raise FatalContractError(f"{PROVIDER_ID} station_id must match '<5 digits>PG', got {station_id!r}")
    return clean


@lru_cache(maxsize=32)
def physical_facts(spec: ItBolzanoProductSpec) -> PhysicalFacts:
    """Construct verified ``PhysicalFacts`` for one South Tyrol ``v1/timeseries`` sensor code."""
    not_established = EvidenceFact(state=EvidenceState.NOT_ESTABLISHED)
    draft = PhysicalFacts(
        facts_id="pending",
        quantity=_known_many(spec.quantity, *_PRODUCT_EVIDENCE),
        source_unit=_known_many(spec.source_unit, *_PRODUCT_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=not_established,
        statistic=not_established,
        temporal_support=not_established,
        day_definition=not_established,
        timestamp_anchor=not_established,
        time_zone=not_established,
        vertical_reference=not_established,
        vertical_datum=not_established,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        label_time=None,
    )
    return draft.model_copy(update={"facts_id": stable_id(draft.model_dump_json(exclude={"facts_id"}))})


def source_series(
    station_id: str,
    spec: ItBolzanoProductSpec,
    *,
    origin: Literal["catalogue", "response", "mapping"] = "catalogue",
) -> SourceSeries:
    """Construct the canonical ``SourceSeries`` for one South Tyrol station-sensor pair."""
    clean_station = validate_station_id(station_id)
    facts = physical_facts(spec)
    identity = SourceIdentity(
        namespace=NAMESPACE,
        published_id=f"{clean_station}/{spec.sensor_code}",
        description=f"Provincia Autonoma di Bolzano v1/timeseries {spec.sensor_code} ({spec.description_it} / {spec.description_de})",
        origin=origin,
        evidence=_PRODUCT_EVIDENCE,
    )
    return SourceSeries(
        series_id=stable_id(str(PROVIDER_ID), "series", clean_station, spec.product_id, spec.sensor_code),
        provider_id=str(PROVIDER_ID),
        station_id=clean_station,
        product_id=spec.product_id,
        identity=identity,
        facts=(facts,),
    )


def source_description(station_id: str, spec: ItBolzanoProductSpec) -> SourceDescription:
    """Construct catalogue ``SourceDescription`` for offline discovery."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription

    series = source_series(station_id, spec, origin="catalogue")
    return SourceDescription(
        product_id=spec.product_id,
        station_id=series.station_id,
        series_id=series.series_id,
        native_coordinate=spec.sensor_code,
        identity=series.identity,
        facts=series.facts,
    )


__all__ = [
    "IN_SCOPE_SENSOR_CODES",
    "NAMESPACE",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SPECS_BY_PRODUCT_ID",
    "SPECS_BY_SENSOR_CODE",
    "ItBolzanoProductSpec",
    "physical_facts",
    "source_description",
    "source_series",
    "validate_station_id",
]
