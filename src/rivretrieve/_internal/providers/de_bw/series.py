"""Published Germany (Baden-Württemberg) LUBW UDO 4.0 (``de_bw``) series definitions.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, private source certification, and later live parsing
share one deterministic contract across the four stateless UDO 4.0
``EXPORTVIEWS`` products:

- ``daily_discharge`` (``landespegel-bw-tagesmittelwert``, ``parameter-id=1``)
- ``daily_stage`` (``landespegel-bw-tagesmittelwert``, ``parameter-id=2``)
- ``15min_discharge`` (``landespegel-bw-tagesaktuelle-werte``, ``parameter-id=1``)
- ``15min_stage`` (``landespegel-bw-tagesaktuelle-werte``, ``parameter-id=2``)

Quantity and native source unit (``m³/s`` -> ``m3/s``; ``cm`` -> ``m``) are
witnessed in Step 1 retained ``EXPORTVIEWS`` responses. Frequency, statistic,
temporal support, day definition, timestamp anchor, time zone, vertical
reference, and vertical datum remain ``NOT_ESTABLISHED`` until Step 3 formally
establishes them.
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
EXPORTVIEWS_NAMESPACE = f"{PROVIDER_ID}.udo_exportviews.v1"

_EXPORTVIEWS_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.exportviews"
_IDENTITY_EVIDENCE: tuple[str, ...] = (_EXPORTVIEWS_EVIDENCE,)
_UNIT_EVIDENCE: tuple[str, ...] = (_EXPORTVIEWS_EVIDENCE,)


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    """Published stateless UDO 4.0 ``EXPORTVIEWS`` specification for one ``de_bw`` product."""

    product_id: Literal["daily_discharge", "daily_stage", "15min_discharge", "15min_stage"]
    native_id: str
    endpoint_slug: Literal["landespegel-bw-tagesmittelwert", "landespegel-bw-tagesaktuelle-werte"]
    parameter_id: Literal[1, 2]
    quantity: Literal["discharge", "stage"]
    source_unit: Literal["m³/s", "cm"]
    normalized_unit: Literal["m3/s", "cm"]
    clipping_axis: ClippingAxis
    description: str


SERIES_SPECS: tuple[SeriesSpec, ...] = (
    SeriesSpec(
        product_id="daily_discharge",
        native_id="landespegel-bw-tagesmittelwert:parameter-id=1",
        endpoint_slug="landespegel-bw-tagesmittelwert",
        parameter_id=1,
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        description="LUBW UDO 4.0 stateless EXPORTVIEWS historical daily discharge (Abfluss Q)",
    ),
    SeriesSpec(
        product_id="daily_stage",
        native_id="landespegel-bw-tagesmittelwert:parameter-id=2",
        endpoint_slug="landespegel-bw-tagesmittelwert",
        parameter_id=2,
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        description="LUBW UDO 4.0 stateless EXPORTVIEWS historical daily stage (Wasserstand W)",
    ),
    SeriesSpec(
        product_id="15min_discharge",
        native_id="landespegel-bw-tagesaktuelle-werte:parameter-id=1",
        endpoint_slug="landespegel-bw-tagesaktuelle-werte",
        parameter_id=1,
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        description="LUBW UDO 4.0 stateless EXPORTVIEWS rolling 5-day 15-minute discharge (Abfluss Q, ungeprüfte Rohdaten)",
    ),
    SeriesSpec(
        product_id="15min_stage",
        native_id="landespegel-bw-tagesaktuelle-werte:parameter-id=2",
        endpoint_slug="landespegel-bw-tagesaktuelle-werte",
        parameter_id=2,
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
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
    """Return conservative Step 2 ``PhysicalFacts`` for one ``de_bw`` product."""
    spec = _spec_for_product(product_id)
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=EvidenceFact(value=spec.quantity, state=EvidenceState.KNOWN, evidence=_IDENTITY_EVIDENCE),
        source_unit=EvidenceFact(value=spec.source_unit, state=EvidenceState.KNOWN, evidence=_UNIT_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=EvidenceFact(),
        statistic=EvidenceFact(),
        temporal_support=EvidenceFact(),
        day_definition=EvidenceFact(),
        timestamp_anchor=EvidenceFact(),
        time_zone=EvidenceFact(),
        vertical_reference=EvidenceFact(),
        vertical_datum=EvidenceFact(),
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
