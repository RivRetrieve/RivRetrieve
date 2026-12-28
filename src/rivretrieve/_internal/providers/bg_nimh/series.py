"""Official Bulgaria NIMH (``bg_nimh``) series identities and physical facts contract.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, source certification, and response parsing share one
deterministic contract for NIMH's daily operational river-runoff CSVs
(``WEB_stations_HYDRO{YYYYMMDD}.csv``).
"""

from __future__ import annotations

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

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.source_series import SourceDescription

from .plugin import PROVIDER_ID

NAMESPACE_DAILY_CSV = "nimh.opendata.river_runoff"

SEDIMENT_UNRELIABLE_STATIONS: frozenset[str] = frozenset({"51880"})
DIVERSION_CANAL_STATIONS: frozenset[str] = frozenset({"51371", "71801"})

CSV_COLUMNS: tuple[str, ...] = ("N", "H", "Q", "dH", "condition1", "condition2")
MISSING_SENTINEL = "n.a."

_OPENDATA_EVIDENCE = (
    f"catalogue:{PROVIDER_ID}:source.product.opendata_csv_schema",
    f"catalogue:{PROVIDER_ID}:source.product.hydro_bg_semantics",
)
_GAUGE_ZERO_EVIDENCE = (f"catalogue:{PROVIDER_ID}:source.product.hydro_bg_semantics",)


def _known_many(value: str, *evidence: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=evidence)


@dataclass(frozen=True, slots=True)
class BgNimhProductSpec:
    """Verified NIMH daily CSV product coordinates, physical facts, and clipping rule."""

    product_id: Literal["discharge_daily_instantaneous", "stage_daily_instantaneous"]
    csv_column: Literal["Q", "H"]
    quantity: Literal["discharge", "stage"]
    source_unit: Literal["m3/s", "cm"]
    normalized_unit: Literal["m3/s", "cm"]
    target_unit: Literal["m3/s", "m"]
    provisional_rating_curve: bool


PRODUCT_SPECS: tuple[BgNimhProductSpec, ...] = (
    BgNimhProductSpec(
        product_id="discharge_daily_instantaneous",
        csv_column="Q",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        target_unit="m3/s",
        provisional_rating_curve=True,
    ),
    BgNimhProductSpec(
        product_id="stage_daily_instantaneous",
        csv_column="H",
        quantity="stage",
        source_unit="cm",
        normalized_unit="cm",
        target_unit="m",
        provisional_rating_curve=False,
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, BgNimhProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}
SPECS_BY_CSV_COLUMN: dict[str, BgNimhProductSpec] = {spec.csv_column: spec for spec in PRODUCT_SPECS}


def validate_station_id(station_id: str) -> str:
    """Validate NIMH 5-digit hydrometric station code (``№ ХМС``)."""
    clean = station_id.strip()
    if len(clean) != 5 or not clean.isdigit():
        raise FatalContractError(f"{PROVIDER_ID} station_id must be a 5-digit numeric code, got {station_id!r}")
    return clean


@lru_cache(maxsize=64)
def physical_facts(spec: BgNimhProductSpec) -> PhysicalFacts:
    """Construct verified ``PhysicalFacts`` for one NIMH daily instantaneous product."""
    vertical_reference = (
        _known_many("gauge_zero", *_GAUGE_ZERO_EVIDENCE)
        if spec.quantity == "stage"
        else EvidenceFact(state=EvidenceState.SOURCE_SILENT)
    )
    draft = PhysicalFacts(
        facts_id="pending",
        quantity=_known_many(spec.quantity, *_OPENDATA_EVIDENCE),
        source_unit=_known_many(spec.source_unit, *_OPENDATA_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=_known_many("P1D", *_OPENDATA_EVIDENCE),
        statistic=_known_many("instantaneous", *_OPENDATA_EVIDENCE),
        temporal_support=_known_many("instantaneous", *_OPENDATA_EVIDENCE),
        day_definition=EvidenceFact(state=EvidenceState.SOURCE_SILENT),
        timestamp_anchor=_known_many("measurement_time", *_OPENDATA_EVIDENCE),
        time_zone=_known_many("Europe/Sofia", *_OPENDATA_EVIDENCE),
        vertical_reference=vertical_reference,
        vertical_datum=EvidenceFact(state=EvidenceState.SOURCE_SILENT),
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        label_time="08:00",
    )
    return draft.model_copy(update={"facts_id": stable_id(draft.model_dump_json(exclude={"facts_id"}))})


def source_series(station_id: str, spec: BgNimhProductSpec) -> SourceSeries:
    """Construct the canonical ``SourceSeries`` for one NIMH station-product pair."""
    clean_station = validate_station_id(station_id)
    facts = physical_facts(spec)
    identity = SourceIdentity(
        namespace=NAMESPACE_DAILY_CSV,
        published_id=f"{clean_station}/{spec.csv_column}",
        description=f"NIMH daily 08:00 Europe/Sofia {spec.quantity} ({spec.csv_column})",
        origin="mapping",
        evidence=_OPENDATA_EVIDENCE,
    )
    return SourceSeries(
        series_id=stable_id(str(PROVIDER_ID), "series", clean_station, spec.product_id, spec.csv_column),
        provider_id=str(PROVIDER_ID),
        station_id=clean_station,
        product_id=spec.product_id,
        identity=identity,
        facts=(facts,),
    )


def source_description(station_id: str, spec: BgNimhProductSpec) -> SourceDescription:
    """Construct catalogue ``SourceDescription`` for offline discovery."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription

    series = source_series(station_id, spec)
    return SourceDescription(
        product_id=spec.product_id,
        station_id=series.station_id,
        series_id=series.series_id,
        native_coordinate=spec.csv_column,
        identity=series.identity,
        facts=series.facts,
    )


__all__ = [
    "CSV_COLUMNS",
    "DIVERSION_CANAL_STATIONS",
    "MISSING_SENTINEL",
    "NAMESPACE_DAILY_CSV",
    "PRODUCT_SPECS",
    "SEDIMENT_UNRELIABLE_STATIONS",
    "SPECS_BY_CSV_COLUMN",
    "SPECS_BY_PRODUCT_ID",
    "BgNimhProductSpec",
    "physical_facts",
    "source_description",
    "source_series",
    "validate_station_id",
]
