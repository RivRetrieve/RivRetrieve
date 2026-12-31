"""Published Germany NRW LANUK OpenGeodata (``de_nrw``) provisional Step 2 product and series definitions.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, source certification, and later Steps 3-5 share one
deterministic contract.

Step 2 scope:
- ``discharge`` (``hydro/q/``): checked discharge archives (``m3/s`` on 241 gauges,
  ``l/s`` on 5 small headwater gauges), normalized to ``m3/s``.
- ``stage`` (``hydro/w/``): checked stage archives (``cm`` on 239 gauges, ``mm``
  on 3 gauges, ``m`` on 1 gauge), normalized to ``m``.
- Cadence/frequency, statistic, time zone, temporal support, day definition,
  timestamp anchor, vertical reference, and vertical datum remain honestly
  ``EvidenceState.SOURCE_SILENT`` until Step 3 (#1778) completes its multi-decade
  semantics audit.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from typing import Literal

from rivretrieve._internal.catalogues.products import product_row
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

from .plugin import PROVIDER_ID

SOURCE_NAMESPACE = f"{PROVIDER_ID}.opengeodata.hydro"

_PRODUCT_EVIDENCE: tuple[str, ...] = (f"catalogue:{PROVIDER_ID}:source.product.hydro_archive_columns",)
_IDENTITY_EVIDENCE: tuple[str, ...] = (
    f"catalogue:{PROVIDER_ID}:source.product.hydro_archive_columns",
    f"catalogue:{PROVIDER_ID}:source.station_product.zip_cd_membership",
)

_CSV_FILENAME_RE = re.compile(
    r"^(?P<station_id>[0-9]+)_(?P<station_name>.+?)_(?P<year_range>\d{4}-\d{4})_"
    r"(?P<suffix>Abfluss_m3s|Abfluss_ls|Wasserstand_cm|Wasserstand_mm|Wasserstand_m)\.csv$"
)

_SUFFIX_TO_PRODUCT_UNIT: dict[str, tuple[Literal["discharge", "stage"], Literal["m3/s", "l/s", "cm", "mm", "m"]]] = {
    "Abfluss_m3s": ("discharge", "m3/s"),
    "Abfluss_ls": ("discharge", "l/s"),
    "Wasserstand_cm": ("stage", "cm"),
    "Wasserstand_mm": ("stage", "mm"),
    "Wasserstand_m": ("stage", "m"),
}


def _known(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


def _source_silent(*evidence: str) -> EvidenceFact:
    return EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=evidence)


@dataclass(frozen=True, slots=True)
class ParsedHydroCsvFilename:
    """Station, product, and native unit parsed from one LANUK ``hydro/`` ZIP CSV member name."""

    station_id: str
    station_name: str
    year_range: str
    product_id: Literal["discharge", "stage"]
    source_unit: Literal["m3/s", "l/s", "cm", "mm", "m"]


def parse_hydro_csv_filename(filename: str) -> ParsedHydroCsvFilename:
    """Parse one LANUK ``hydro/q/`` or ``hydro/w/`` ZIP CSV member filename."""
    match = _CSV_FILENAME_RE.match(filename)
    if match is None:
        raise FatalContractError(f"{PROVIDER_ID} unrecognized hydro CSV member filename: {filename!r}")
    product_id, source_unit = _SUFFIX_TO_PRODUCT_UNIT[match.group("suffix")]
    return ParsedHydroCsvFilename(
        station_id=match.group("station_id"),
        station_name=match.group("station_name").strip(),
        year_range=match.group("year_range"),
        product_id=product_id,
        source_unit=source_unit,
    )


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """Canonical ``de_nrw`` checked ``hydro/`` product specification."""

    product_id: Literal["discharge", "stage"]
    native_id: Literal["hydro/q", "hydro/w"]
    quantity: Literal["discharge", "stage"]
    normalized_unit: Literal["m3/s", "m"]
    description: str
    membership_column: Literal["has_discharge", "has_stage"]
    unit_column: Literal["discharge_unit", "stage_unit"]
    available_reason: str
    unavailable_reason: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="discharge",
        native_id="hydro/q",
        quantity="discharge",
        normalized_unit="m3/s",
        description="LANUK NRW checked river discharge archive (hydro/q/; m3/s or l/s per station, normalized to m3/s)",
        membership_column="has_discharge",
        unit_column="discharge_unit",
        available_reason=(
            "Station has published CSV file(s) in the retained 2026-12-31 hydro/q/ ZIP Central Directories; "
            "non-null row coverage across individual decades is not implied."
        ),
        unavailable_reason="Station has no published CSV files in the retained 2026-12-31 hydro/q/ ZIP Central Directories.",
    ),
    ProductSpec(
        product_id="stage",
        native_id="hydro/w",
        quantity="stage",
        normalized_unit="m",
        description="LANUK NRW checked river stage archive (hydro/w/; cm, mm, or m per station, normalized to m)",
        membership_column="has_stage",
        unit_column="stage_unit",
        available_reason=(
            "Station has published CSV file(s) in the retained 2026-12-31 hydro/w/ ZIP Central Directories; "
            "non-null row coverage across individual decades is not implied."
        ),
        unavailable_reason="Station has no published CSV files in the retained 2026-12-31 hydro/w/ ZIP Central Directories.",
    ),
)

PRODUCT_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


@cache
def product_identity(product_id: str) -> SourceIdentity:
    """Return the established ``SourceIdentity`` for one ``de_nrw`` ``hydro/`` product."""
    spec = PRODUCT_BY_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"{PROVIDER_ID} unknown product_id {product_id!r}")
    return SourceIdentity(
        namespace=SOURCE_NAMESPACE,
        published_id=spec.native_id,
        description=spec.description,
        origin="catalogue",
        evidence=_IDENTITY_EVIDENCE,
    )


@cache
def physical_facts(product_id: str, source_unit: str) -> PhysicalFacts:
    """Return Step 2 provisional physical facts for one ``(product_id, source_unit)`` pair."""
    spec = PRODUCT_BY_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"{PROVIDER_ID} unknown product_id {product_id!r}")
    vertical_reference = _source_silent(*_PRODUCT_EVIDENCE) if spec.quantity == "stage" else EvidenceFact()
    vertical_datum = _source_silent(*_PRODUCT_EVIDENCE) if spec.quantity == "stage" else EvidenceFact()
    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, *_PRODUCT_EVIDENCE),
        source_unit=_known(source_unit, *_PRODUCT_EVIDENCE),
        normalized_unit=source_unit,
        frequency=_source_silent(*_PRODUCT_EVIDENCE),
        statistic=_source_silent(*_PRODUCT_EVIDENCE),
        temporal_support=_source_silent(*_PRODUCT_EVIDENCE),
        day_definition=_source_silent(*_PRODUCT_EVIDENCE),
        timestamp_anchor=_source_silent(*_PRODUCT_EVIDENCE),
        time_zone=_source_silent(*_PRODUCT_EVIDENCE),
        vertical_reference=vertical_reference,
        vertical_datum=vertical_datum,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        label_time=None,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_series(station_id: str, product_id: str, source_unit: str) -> SourceSeries:
    """Build the catalogue ``SourceSeries`` identity for one ``(station_id, product_id)`` pair."""
    identity = product_identity(product_id)
    facts = physical_facts(product_id, source_unit)
    series_id = stable_id(str(PROVIDER_ID), station_id, identity.namespace, identity.published_id)
    return SourceSeries(
        series_id=series_id,
        provider_id=str(PROVIDER_ID),
        station_id=station_id,
        product_id=product_id,
        identity=identity,
        variant=None,
        facts=(facts,),
    )


def catalogue_product_rows() -> list[dict[str, object]]:
    """Project provisional Step 2 ``de_nrw`` products into ``products.parquet`` rows."""
    return [
        product_row(
            str(PROVIDER_ID),
            spec.product_id,
            spec.native_id,
            observed_property=spec.quantity,
            unit=spec.normalized_unit,
            frequency="unknown",
            statistic="unknown",
            period_type="unknown",
            period_anchor="unknown",
        )
        for spec in PRODUCT_SPECS
    ]


def describe_associations(associations: Sequence[tuple[str, str, str]]) -> SourceDescriptions:
    """Build offline ``SourceDescriptions`` grouped by ``(product_id, source_unit)``."""
    grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
    for station_id, product_id, source_unit in associations:
        grouped[(product_id, source_unit)].append(station_id)

    descriptions: list[SourceDescription] = []
    for (product_id, source_unit), station_ids in sorted(grouped.items()):
        spec = PRODUCT_BY_ID[product_id]
        identity = product_identity(product_id)
        facts = physical_facts(product_id, source_unit)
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
