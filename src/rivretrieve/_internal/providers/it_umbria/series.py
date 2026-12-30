"""Published Italy (Umbria) Regione Umbria Servizio Idrografico (``it_umbria``) series definitions.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, private source certification, and later observation
compilation share one deterministic contract across the six daily statistic
products from the two admitted ``storico`` ZIP archives:

- ``discharge_daily_mean`` (``AVGDAY``), ``discharge_daily_min`` (``MINDAY``),
  ``discharge_daily_max`` (``MAXDAY``): daily river discharge in ``mc/s``
  (normalized to ``m3/s`` via explicit ``SourceUnitCodeDefinition``).
- ``stage_daily_mean`` (``AVGDAY``), ``stage_daily_min`` (``MINDAY``),
  ``stage_daily_max`` (``MAXDAY``): daily river stage in ``m``.

Temporal support, day definition, timestamp anchor, time zone, vertical
reference, and vertical datum remain ``NOT_ESTABLISHED`` until formally
established from observation-series evidence.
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
    SourceUnitCodeDefinition,
    stable_id,
)

from .plugin import PROVIDER_ID as _PROVIDER_ID

PROVIDER_ID = str(_PROVIDER_ID)
CKAN_STORICO_NAMESPACE = f"{PROVIDER_ID}.ckan_storico.v1"

_TRACCIATO_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.tracciatorecord"
_STORICO_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.storico_daily"

_IDENTITY_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE, _STORICO_EVIDENCE)
_UNIT_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE, _STORICO_EVIDENCE)
_FREQUENCY_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE, _STORICO_EVIDENCE)
_STATISTIC_EVIDENCE: tuple[str, ...] = (_TRACCIATO_EVIDENCE,)

_MC_PER_S_DEFINITION = SourceUnitCodeDefinition(
    provider_id=PROVIDER_ID,
    namespace=CKAN_STORICO_NAMESPACE,
    code="mc/s",
    unit="m3/s",
    evidence=_UNIT_EVIDENCE,
)


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    """Published CKAN daily storico archive specification for one ``it_umbria`` product."""

    product_id: Literal[
        "discharge_daily_mean",
        "discharge_daily_min",
        "discharge_daily_max",
        "stage_daily_mean",
        "stage_daily_min",
        "stage_daily_max",
    ]
    native_id: str
    value_column: Literal["AVGDAY", "MINDAY", "MAXDAY"]
    quantity: Literal["discharge", "stage"]
    source_unit: Literal["mc/s", "m"]
    normalized_unit: Literal["m3/s", "m"]
    statistic: Literal["mean", "min", "max"]


SERIES_SPECS: tuple[SeriesSpec, ...] = (
    SeriesSpec(
        product_id="discharge_daily_mean",
        native_id="portata_storico:AVGDAY",
        value_column="AVGDAY",
        quantity="discharge",
        source_unit="mc/s",
        normalized_unit="m3/s",
        statistic="mean",
    ),
    SeriesSpec(
        product_id="discharge_daily_min",
        native_id="portata_storico:MINDAY",
        value_column="MINDAY",
        quantity="discharge",
        source_unit="mc/s",
        normalized_unit="m3/s",
        statistic="min",
    ),
    SeriesSpec(
        product_id="discharge_daily_max",
        native_id="portata_storico:MAXDAY",
        value_column="MAXDAY",
        quantity="discharge",
        source_unit="mc/s",
        normalized_unit="m3/s",
        statistic="max",
    ),
    SeriesSpec(
        product_id="stage_daily_mean",
        native_id="livello_storico:AVGDAY",
        value_column="AVGDAY",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        statistic="mean",
    ),
    SeriesSpec(
        product_id="stage_daily_min",
        native_id="livello_storico:MINDAY",
        value_column="MINDAY",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        statistic="min",
    ),
    SeriesSpec(
        product_id="stage_daily_max",
        native_id="livello_storico:MAXDAY",
        value_column="MAXDAY",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        statistic="max",
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, SeriesSpec] = {spec.product_id: spec for spec in SERIES_SPECS}


def _spec_for_product(product_id: str) -> SeriesSpec:
    spec = SPECS_BY_PRODUCT_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported it_umbria product_id {product_id!r}")
    return spec


@lru_cache(maxsize=16)
def product_identity(product_id: str) -> SourceIdentity:
    """Return the established ``SourceIdentity`` for one ``it_umbria`` product."""
    spec = _spec_for_product(product_id)
    return SourceIdentity(
        namespace=CKAN_STORICO_NAMESPACE,
        published_id=spec.native_id,
        description=f"{spec.quantity} daily {spec.statistic} ({spec.value_column})",
        origin="mapping",
        evidence=_IDENTITY_EVIDENCE,
    )


@lru_cache(maxsize=16)
def product_facts(product_id: str) -> PhysicalFacts:
    """Return verified ``PhysicalFacts`` for one ``it_umbria`` product."""
    spec = _spec_for_product(product_id)
    unit_def = _MC_PER_S_DEFINITION if spec.source_unit == "mc/s" else None
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=EvidenceFact(value=spec.quantity, state=EvidenceState.KNOWN, evidence=_IDENTITY_EVIDENCE),
        source_unit=EvidenceFact(value=spec.source_unit, state=EvidenceState.KNOWN, evidence=_UNIT_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        source_unit_definition=unit_def,
        frequency=EvidenceFact(value="P1D", state=EvidenceState.KNOWN, evidence=_FREQUENCY_EVIDENCE),
        statistic=EvidenceFact(value=spec.statistic, state=EvidenceState.KNOWN, evidence=_STATISTIC_EVIDENCE),
        temporal_support=EvidenceFact(),
        day_definition=EvidenceFact(),
        timestamp_anchor=EvidenceFact(),
        time_zone=EvidenceFact(),
        vertical_reference=EvidenceFact(),
        vertical_datum=EvidenceFact(),
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        label_time=None,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_series(station_id: str, product_id: str) -> SourceSeries:
    """Return the canonical ``SourceSeries`` for one ``it_umbria`` station and product."""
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
    """Return all six catalogue ``SourceDescription`` entries for ``it_umbria``."""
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
