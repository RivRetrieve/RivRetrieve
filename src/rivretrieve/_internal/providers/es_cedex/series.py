"""Published Spain MITECO & CEDEX Anuario de Aforos (``es_cedex``) series identities, physical facts, and row classifier.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, source certification, and Steps 4-5 bulk compilation share
one deterministic contract for CEDEX daily river ``afliq.csv`` files.

Documentary basis (``Descripción_Tablas_Mto.pdf`` p. 2, ``AnuarioMemoria_2021_2022.pdf``):
- ``caudal``: *Caudal medio diario (m3/s)* -> ``quantity="discharge"``, ``source_unit="m3/s"``,
  ``frequency="P1D"``, ``statistic="mean"``, ``ClippingAxis.CALENDAR_DATE``.
- ``altura``: *Altura media diaria (m)* -> ``quantity="stage"``, ``source_unit="m"``,
  ``frequency="P1D"``, ``statistic="mean"``, ``ClippingAxis.CALENDAR_DATE``.
- Neither PDF publishes a provider-wide time zone, daily boundary clock hour,
  timestamp anchor, or vertical datum for ``altura``; in addition, ``estaf.csv``
  ``comentario`` flags 31 stations using an 08:00-to-08:00 hydrological day.
  Those unestablished temporal/vertical facts are therefore emitted explicitly as
  ``EvidenceState.SOURCE_SILENT`` via direct ``PhysicalFacts`` construction.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from functools import cache
from typing import Literal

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

SOURCE_NAMESPACE = f"{PROVIDER_ID}.anuarioaforos.afliq"
AFLIQ_HEADER: tuple[str, ...] = ("indroea", "fecha", "altura", "caudal")

_COLUMN_EVIDENCE: tuple[str, ...] = (f"catalogue:{PROVIDER_ID}:source.product.afliq_daily_columns",)
_IDENTITY_EVIDENCE: tuple[str, ...] = (
    f"catalogue:{PROVIDER_ID}:source.product.afliq_daily_columns",
    f"catalogue:{PROVIDER_ID}:source.station_product.afliq_membership",
)

_DATE_RE = re.compile(r"^(?P<day>[0-9]{2})/(?P<month>[0-9]{2})/(?P<year>[0-9]{4})$")
_NUM_RE = re.compile(r"^-?[0-9]+(?:\.[0-9]+)?$")


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _source_silent() -> EvidenceFact:
    return EvidenceFact(state=EvidenceState.SOURCE_SILENT)


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """Native CEDEX ``afliq.csv`` product coordinates and certified physical meaning."""

    product_id: Literal["caudal", "altura"]
    native_id: Literal["caudal", "altura"]
    quantity: Literal["discharge", "stage"]
    source_unit: Literal["m3/s", "m"]
    normalized_unit: Literal["m3/s", "m"]
    description: str
    membership_column: Literal["has_caudal", "has_altura"]
    available_reason: str
    unavailable_reason: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="caudal",
        native_id="caudal",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        description="CEDEX Anuario de Aforos daily mean river discharge (afliq.csv caudal, m3/s)",
        membership_column="has_caudal",
        available_reason=(
            "Station has non-empty daily discharge values in the retained 2021-2022 CEDEX afliq.csv snapshot; "
            "continuous coverage across requested periods is not implied."
        ),
        unavailable_reason=(
            "Station has zero non-empty daily discharge values in the retained 2021-2022 CEDEX afliq.csv snapshot."
        ),
    ),
    ProductSpec(
        product_id="altura",
        native_id="altura",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        description="CEDEX Anuario de Aforos daily mean river stage (afliq.csv altura, m)",
        membership_column="has_altura",
        available_reason=(
            "Station has non-empty daily stage values in the retained 2021-2022 CEDEX afliq.csv snapshot; "
            "continuous coverage across requested periods is not implied."
        ),
        unavailable_reason=(
            "Station has zero non-empty daily stage values in the retained 2021-2022 CEDEX afliq.csv snapshot."
        ),
    ),
)

PRODUCT_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


@dataclass(frozen=True, slots=True)
class ClassifiedAfliqRow:
    """Strictly validated ``afliq.csv`` daily row with empty cells mapped to ``None``."""

    station_id: str
    observation_date: date
    altura: float | None
    caudal: float | None


def _spec_for_product(product_id: str) -> ProductSpec:
    spec = PRODUCT_BY_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product {product_id!r}")
    return spec


@cache
def physical_facts(product_id: str) -> PhysicalFacts:
    """Construct certified Step 3 ``PhysicalFacts`` for ``caudal`` or ``altura``."""
    spec = _spec_for_product(product_id)
    is_stage = spec.quantity == "stage"
    draft = PhysicalFacts(
        facts_id="pending",
        quantity=_known(spec.quantity, *_COLUMN_EVIDENCE),
        source_unit=_known(spec.source_unit, *_COLUMN_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=_known("P1D", *_COLUMN_EVIDENCE),
        statistic=_known("mean", *_COLUMN_EVIDENCE),
        temporal_support=_source_silent(),
        day_definition=_source_silent(),
        timestamp_anchor=_source_silent(),
        time_zone=_source_silent(),
        vertical_reference=_source_silent() if is_stage else EvidenceFact(),
        vertical_datum=_source_silent() if is_stage else EvidenceFact(),
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        label_time=None,
    )
    return draft.model_copy(update={"facts_id": stable_id(draft.model_dump_json(exclude={"facts_id"}))})


def series_identity(
    product_id: str,
    *,
    origin: Literal["catalogue", "mapping", "response"] = "mapping",
) -> SourceIdentity:
    """Build the published ``SourceIdentity`` shared by catalogue and bulk retrieval."""
    spec = _spec_for_product(product_id)
    return SourceIdentity(
        namespace=SOURCE_NAMESPACE,
        published_id=spec.product_id,
        description=spec.description,
        origin=origin,
        evidence=_IDENTITY_EVIDENCE,
    )


def source_series(
    station_id: str,
    product_id: str,
    *,
    origin: Literal["catalogue", "mapping", "response"] = "mapping",
) -> SourceSeries:
    """Construct the deterministic ``SourceSeries`` matching packaged catalogue entries."""
    clean_station = station_id.strip()
    if not clean_station or not (clean_station.isascii() and clean_station.isdigit()):
        raise FatalContractError(f"{PROVIDER_ID} station_id must be a numeric indroea code, got {station_id!r}")
    spec = _spec_for_product(product_id)
    identity = series_identity(spec.product_id, origin=origin)
    return SourceSeries(
        series_id=stable_id(str(PROVIDER_ID), clean_station, identity.namespace, identity.published_id),
        provider_id=str(PROVIDER_ID),
        station_id=clean_station,
        product_id=spec.product_id,
        identity=identity,
        variant=None,
        facts=(physical_facts(spec.product_id),),
    )


def catalogue_product_rows() -> list[dict[str, object]]:
    """Build deterministic product catalogue rows from certified ``PhysicalFacts``."""
    return [
        product_row(
            str(PROVIDER_ID),
            spec.product_id,
            spec.native_id,
            physical_facts(spec.product_id),
        )
        for spec in sorted(PRODUCT_SPECS, key=lambda item: item.product_id)
    ]


def describe_associations() -> SourceDescriptions:
    """Emit product-scoped ``SourceDescriptions`` applied to available catalogue pairs."""
    descriptions = tuple(
        SourceDescription(
            product_id=spec.product_id,
            native_coordinate=spec.native_id,
            identity=series_identity(spec.product_id, origin="mapping"),
            variant=None,
            facts=(physical_facts(spec.product_id),),
        )
        for spec in sorted(PRODUCT_SPECS, key=lambda item: item.product_id)
    )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=descriptions)


def _parse_optional_measurement(raw: str, column: str, station_id: str, fecha: str) -> float | None:
    token = raw.strip()
    if not token:
        return None
    if _NUM_RE.match(token) is None:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} afliq.csv non-standard {column} value {raw!r} for indroea={station_id!r} fecha={fecha!r}"
        )
    value = float(token)
    if not math.isfinite(value):
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} afliq.csv non-finite {column} value {raw!r} for indroea={station_id!r} fecha={fecha!r}"
        )
    return value


def classify_afliq_row(row: Sequence[str]) -> ClassifiedAfliqRow:
    """Validate and classify one semicolon-split ``afliq.csv`` row (``indroea;fecha;altura;caudal``).

    Empty measurement cells become ``None`` (unmeasured); all finite dot-decimal
    values (including ``0.0`` discharge, negative stage, and extreme flood
    readings) are preserved verbatim with zero sentinel filtering. Malformed
    structure, dates, or numeric tokens fail closed with
    ``UnsupportedSourceStructureError``.
    """
    if len(row) != 4:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} afliq.csv row must have exactly 4 columns, got {len(row)}"
        )
    station_id = row[0].strip()
    if not station_id or not (station_id.isascii() and station_id.isdigit()):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} afliq.csv invalid indroea value {row[0]!r}")

    fecha_raw = row[1].strip()
    match = _DATE_RE.match(fecha_raw)
    if match is None:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} afliq.csv invalid fecha format {row[1]!r} for indroea={station_id!r}"
        )
    try:
        obs_date = date(int(match.group("year")), int(match.group("month")), int(match.group("day")))
    except ValueError as error:
        raise UnsupportedSourceStructureError(
            f"{PROVIDER_ID} afliq.csv invalid calendar fecha {row[1]!r} for indroea={station_id!r}"
        ) from error

    altura = _parse_optional_measurement(row[2], "altura", station_id, fecha_raw)
    caudal = _parse_optional_measurement(row[3], "caudal", station_id, fecha_raw)
    return ClassifiedAfliqRow(
        station_id=station_id,
        observation_date=obs_date,
        altura=altura,
        caudal=caudal,
    )


__all__ = [
    "AFLIQ_HEADER",
    "PRODUCT_BY_ID",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SOURCE_NAMESPACE",
    "ClassifiedAfliqRow",
    "ProductSpec",
    "catalogue_product_rows",
    "classify_afliq_row",
    "describe_associations",
    "physical_facts",
    "series_identity",
    "source_series",
]
