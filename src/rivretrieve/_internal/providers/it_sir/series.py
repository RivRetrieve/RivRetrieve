"""Published Italy (Tuscany) Regione Toscana SIR (``it_sir``) series identities and physical facts.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, private source certification, and Step 4/5 observation
parsing share one deterministic contract across SIR's three in-scope daily
archive CSV products:

1. ``discharge_daily`` (``idro_p``, *Portate idrometriche medie giornaliere -
   Sez. C*): ``P1D`` calendar-day mean river discharge in ``mc/s`` (normalized
   to ``m3/s`` via explicit ``SourceUnitCodeDefinition``).
2. ``stage_daily`` (``idro_l``, *Livelli idrometrici medi giornalieri*): ``P1D``
   calendar-day mean river stage in ``m`` above staff-gauge zero
   (``vertical_reference="gauge_zero"``, ``vertical_datum=SOURCE_SILENT``).
3. ``stage_daily_historical`` (``idro_h12``, *Osservazioni idrometriche
   giornaliere - Sez. B, Tab. 1*): ``P1D`` historical river stage in ``m`` above
   staff-gauge zero; ``statistic`` and ``temporal_support`` remain
   ``SOURCE_SILENT`` because SIR's digital archive never states whether
   ``idro_h12`` represents a noon instantaneous reading or a daily mean.

River ``day_definition``, ``timestamp_anchor``, and ``time_zone`` stay
``SOURCE_SILENT`` across all three products (Section 5 of
``/criteri-validazione`` states ``00:00–24:00`` only for groundwater
*freatimetrici*, not Section 4 *idrometrici*).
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
ARCHIVIO_NAMESPACE = f"{PROVIDER_ID}.archivio.v1"

_LEGENDS_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.archive_legends"
_DOCS_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.validation_and_archive_docs"
_WITNESS_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.observation_witnesses"
_MULTISTATION_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.multistation_witnesses"
_WFS_IDROMETRI_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station.wfs_idrometri"
_ZERO_IDROMETRICO_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station.zero_idrometrico_unit"

_IDENTITY_EVIDENCE: tuple[str, ...] = (
    _LEGENDS_EVIDENCE,
    _DOCS_EVIDENCE,
    _WITNESS_EVIDENCE,
    _MULTISTATION_EVIDENCE,
)
_UNIT_EVIDENCE: tuple[str, ...] = (_WITNESS_EVIDENCE, _MULTISTATION_EVIDENCE)
_FREQUENCY_EVIDENCE: tuple[str, ...] = (_LEGENDS_EVIDENCE, _WITNESS_EVIDENCE, _MULTISTATION_EVIDENCE)
_MEAN_STATISTIC_EVIDENCE: tuple[str, ...] = (_LEGENDS_EVIDENCE, _DOCS_EVIDENCE)
_CALENDAR_DAY_EVIDENCE: tuple[str, ...] = (_LEGENDS_EVIDENCE, _WITNESS_EVIDENCE, _MULTISTATION_EVIDENCE)
_TEMPORAL_SILENCE_EVIDENCE: tuple[str, ...] = (_DOCS_EVIDENCE, _WITNESS_EVIDENCE, _MULTISTATION_EVIDENCE)
_H12_SILENCE_EVIDENCE: tuple[str, ...] = (
    _LEGENDS_EVIDENCE,
    _DOCS_EVIDENCE,
    _WITNESS_EVIDENCE,
    _MULTISTATION_EVIDENCE,
)
_GAUGE_ZERO_EVIDENCE: tuple[str, ...] = (
    _DOCS_EVIDENCE,
    _WFS_IDROMETRI_EVIDENCE,
    _ZERO_IDROMETRICO_EVIDENCE,
    _WITNESS_EVIDENCE,
    _MULTISTATION_EVIDENCE,
)
_VERTICAL_DATUM_SILENCE_EVIDENCE: tuple[str, ...] = (
    _DOCS_EVIDENCE,
    _WFS_IDROMETRI_EVIDENCE,
    _ZERO_IDROMETRICO_EVIDENCE,
)

_MC_PER_S_DEFINITION = SourceUnitCodeDefinition(
    provider_id=PROVIDER_ID,
    namespace=ARCHIVIO_NAMESPACE,
    code="mc/s",
    unit="m3/s",
    evidence=_UNIT_EVIDENCE,
)


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    """Native archive coordinate and verified Step 3 physical contract for one SIR product."""

    product_id: Literal["discharge_daily", "stage_daily", "stage_daily_historical"]
    native_id: Literal["idro_p", "idro_l", "idro_h12"]
    sir_title: str
    quantity: Literal["discharge", "stage"]
    source_unit: Literal["mc/s", "m"]
    normalized_unit: Literal["m3/s", "m"]
    statistic: Literal["mean"] | None
    temporal_support: Literal["calendar_day"] | None
    vertical_reference: Literal["gauge_zero"] | None


SERIES_SPECS: tuple[SeriesSpec, ...] = (
    SeriesSpec(
        product_id="discharge_daily",
        native_id="idro_p",
        sir_title="Portate idrometriche medie giornaliere - Sez. C",
        quantity="discharge",
        source_unit="mc/s",
        normalized_unit="m3/s",
        statistic="mean",
        temporal_support="calendar_day",
        vertical_reference=None,
    ),
    SeriesSpec(
        product_id="stage_daily",
        native_id="idro_l",
        sir_title="Livelli idrometrici medi giornalieri",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        statistic="mean",
        temporal_support="calendar_day",
        vertical_reference="gauge_zero",
    ),
    SeriesSpec(
        product_id="stage_daily_historical",
        native_id="idro_h12",
        sir_title="Osservazioni idrometriche giornaliere - Sez. B, Tab. 1",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        statistic=None,
        temporal_support=None,
        vertical_reference="gauge_zero",
    ),
)

PRODUCT_IDS: tuple[str, ...] = tuple(spec.product_id for spec in SERIES_SPECS)
SERIES_SPECS_BY_PRODUCT: dict[str, SeriesSpec] = {spec.product_id: spec for spec in SERIES_SPECS}
SERIES_SPECS_BY_NATIVE_ID: dict[str, SeriesSpec] = {spec.native_id: spec for spec in SERIES_SPECS}


def _spec_for_product(product_id: str) -> SeriesSpec:
    spec = SERIES_SPECS_BY_PRODUCT.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product {product_id!r}")
    return spec


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _silent(*evidence: str) -> EvidenceFact:
    return EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=evidence)


@lru_cache(maxsize=16)
def product_identity(product_id: str) -> SourceIdentity:
    """Return the established ``SourceIdentity`` for one in-scope ``it_sir`` product."""
    spec = _spec_for_product(product_id)
    return SourceIdentity(
        namespace=ARCHIVIO_NAMESPACE,
        published_id=spec.native_id,
        description=spec.sir_title,
        origin="mapping",
        evidence=_IDENTITY_EVIDENCE,
    )


@lru_cache(maxsize=16)
def product_facts(product_id: str) -> PhysicalFacts:
    """Return the independently evidenced ``PhysicalFacts`` for one in-scope ``it_sir`` product."""
    spec = _spec_for_product(product_id)
    statistic = (
        _known(spec.statistic, *_MEAN_STATISTIC_EVIDENCE)
        if spec.statistic is not None
        else _silent(*_H12_SILENCE_EVIDENCE)
    )
    temporal_support = (
        _known(spec.temporal_support, *_CALENDAR_DAY_EVIDENCE)
        if spec.temporal_support is not None
        else _silent(*_H12_SILENCE_EVIDENCE)
    )
    if spec.vertical_reference is not None:
        vertical_reference = _known(spec.vertical_reference, *_GAUGE_ZERO_EVIDENCE)
        vertical_datum = _silent(*_VERTICAL_DATUM_SILENCE_EVIDENCE)
    else:
        vertical_reference = EvidenceFact()
        vertical_datum = EvidenceFact()

    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, *_IDENTITY_EVIDENCE),
        source_unit=_known(spec.source_unit, *_UNIT_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        source_unit_definition=_MC_PER_S_DEFINITION if spec.source_unit == "mc/s" else None,
        frequency=_known("P1D", *_FREQUENCY_EVIDENCE),
        statistic=statistic,
        temporal_support=temporal_support,
        day_definition=_silent(*_TEMPORAL_SILENCE_EVIDENCE),
        timestamp_anchor=_silent(*_TEMPORAL_SILENCE_EVIDENCE),
        time_zone=_silent(*_TEMPORAL_SILENCE_EVIDENCE),
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        label_time=None,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_series(station_id: str, product_id: str) -> SourceSeries:
    """Return the canonical ``SourceSeries`` for one ``it_sir`` station and product."""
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
    """Return the catalogue-level ``SourceDescriptions`` for all three ``it_sir`` products."""
    return SourceDescriptions(
        provider_id=PROVIDER_ID,
        descriptions=tuple(
            SourceDescription(
                product_id=spec.product_id,
                native_coordinate=f"archivio/download.php?IDST={spec.native_id}",
                identity=product_identity(spec.product_id),
                variant=None,
                facts=(product_facts(spec.product_id),),
            )
            for spec in SERIES_SPECS
        ),
    )


__all__ = [
    "ARCHIVIO_NAMESPACE",
    "PRODUCT_IDS",
    "PROVIDER_ID",
    "SERIES_SPECS",
    "SERIES_SPECS_BY_NATIVE_ID",
    "SERIES_SPECS_BY_PRODUCT",
    "SeriesSpec",
    "product_facts",
    "product_identity",
    "source_descriptions",
    "source_series",
]
