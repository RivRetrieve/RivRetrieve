"""Official Israel Water Authority (``il_iwa``) series identities and physical facts contract.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, source certification, and future live parsing share one
deterministic contract across the three admitted ``data.gov.il`` CKAN DataStore
packages (``level_discharge``, ``hidrograph``, and ``maxdischarge_yearlyvolume``).
"""

from __future__ import annotations

from collections.abc import Mapping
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
    SourceUnitCodeDefinition,
    stable_id,
)

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.source_series import SourceDescriptions

PROVIDER_ID = "il_iwa"
SOURCE_NAMESPACE = "il_iwa.data_gov_il"

# Evidence handles bound in origins.py / declarations/il_iwa/catalogue.json.
EV_CKAN_PACKAGES = "catalogue:il_iwa:source.product.ckan_packages"
EV_SERIES_MEANING = "catalogue:il_iwa:source.product.series_meaning_witnesses"
_PRODUCT_EVIDENCE: tuple[str, ...] = (EV_CKAN_PACKAGES, EV_SERIES_MEANING)

_SILENT = EvidenceFact(state=EvidenceState.SOURCE_SILENT)


def _known(value: str) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=_PRODUCT_EVIDENCE)


@dataclass(frozen=True, slots=True)
class IlIwaProductSpec:
    """Verified Israel Water Authority CKAN product coordinates, physical facts, and clipping rule."""

    product_id: Literal[
        "level_discharge_daily_discharge",
        "hidrograph_event_discharge",
        "hidrograph_event_stage",
        "maxdischarge_annual_peak_discharge",
        "maxdischarge_annual_peak_stage",
    ]
    package_name: Literal["level_discharge", "hidrograph", "maxdischarge_yearlyvolume"]
    native_id: str
    quantity: Literal["discharge", "stage"]
    source_unit: str
    normalized_unit: Literal["m3/s", "m"]
    frequency: str | None
    statistic: str | None
    temporal_support: str | None
    timestamp_anchor: str | None
    clipping_axis: ClippingAxis
    annotation_schema_id: Literal[
        "il_iwa.level_discharge",
        "il_iwa.hidrograph",
        "il_iwa.maxdischarge_yearlyvolume",
    ]
    membership_column: str
    available_reason: str
    unknown_reason: str
    description: str


PRODUCT_SPECS: tuple[IlIwaProductSpec, ...] = (
    IlIwaProductSpec(
        product_id="level_discharge_daily_discharge",
        package_name="level_discharge",
        native_id="level_discharge:ספיקה יומית ממוצעת",
        quantity="discharge",
        source_unit="מ''ק/שניה",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        temporal_support=None,
        timestamp_anchor=None,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        annotation_schema_id="il_iwa.level_discharge",
        membership_column="has_level_discharge_q",
        available_reason="Non-null daily discharge witnessed in retained level_discharge CKAN resources.",
        unknown_reason="No non-null daily discharge witnessed in retained level_discharge CKAN resources.",
        description="Israel Water Authority level_discharge daily mean river discharge (ספיקה יומית ממוצעת)",
    ),
    IlIwaProductSpec(
        product_id="hidrograph_event_discharge",
        package_name="hidrograph",
        native_id="hidrograph:ספיקה",
        quantity="discharge",
        source_unit="מ''ק/שנייה",
        normalized_unit="m3/s",
        frequency=None,
        statistic="instantaneous",
        temporal_support="instantaneous",
        timestamp_anchor="measurement_time",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        annotation_schema_id="il_iwa.hidrograph",
        membership_column="has_hidrograph_q",
        available_reason="Non-null event discharge witnessed in retained hidrograph CKAN resources.",
        unknown_reason="No non-null event discharge witnessed in retained hidrograph CKAN resources.",
        description="Israel Water Authority hidrograph irregular instantaneous breakpoint discharge (ספיקה)",
    ),
    IlIwaProductSpec(
        product_id="hidrograph_event_stage",
        package_name="hidrograph",
        native_id="hidrograph:רום המים",
        quantity="stage",
        source_unit="מ'",
        normalized_unit="m",
        frequency=None,
        statistic="instantaneous",
        temporal_support="instantaneous",
        timestamp_anchor="measurement_time",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        annotation_schema_id="il_iwa.hidrograph",
        membership_column="has_hidrograph_stage",
        available_reason="Non-null event stage witnessed in retained hidrograph CKAN resources.",
        unknown_reason="No non-null event stage witnessed in retained hidrograph CKAN resources.",
        description="Israel Water Authority hidrograph irregular instantaneous breakpoint water level (רום המים)",
    ),
    IlIwaProductSpec(
        product_id="maxdischarge_annual_peak_discharge",
        package_name="maxdischarge_yearlyvolume",
        native_id="maxdischarge_yearlyvolume:ספיקה מקסימלית",
        quantity="discharge",
        source_unit="מ''ק/שניה",
        normalized_unit="m3/s",
        frequency="P1Y",
        statistic="max",
        temporal_support=None,
        timestamp_anchor="start",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        annotation_schema_id="il_iwa.maxdischarge_yearlyvolume",
        membership_column="has_maxdischarge_q",
        available_reason="Non-null annual peak discharge witnessed in retained maxdischarge_yearlyvolume CKAN resource.",
        unknown_reason="No non-null annual peak discharge witnessed in retained maxdischarge_yearlyvolume CKAN resource.",
        description=(
            "Israel Water Authority maxdischarge_yearlyvolume hydrological-year maximum instantaneous "
            "discharge (ספיקה מקסימלית), anchored to hydrological year start (YYYY-10-01 00:00:00)"
        ),
    ),
    IlIwaProductSpec(
        product_id="maxdischarge_annual_peak_stage",
        package_name="maxdischarge_yearlyvolume",
        native_id="maxdischarge_yearlyvolume:רום המים",
        quantity="stage",
        source_unit="מ'",
        normalized_unit="m",
        frequency="P1Y",
        statistic=None,
        temporal_support=None,
        timestamp_anchor="start",
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        annotation_schema_id="il_iwa.maxdischarge_yearlyvolume",
        membership_column="has_maxdischarge_stage",
        available_reason=(
            "Non-null annual peak concurrent stage witnessed in retained maxdischarge_yearlyvolume CKAN resource."
        ),
        unknown_reason=(
            "No non-null annual peak concurrent stage witnessed in retained maxdischarge_yearlyvolume CKAN resource."
        ),
        description=(
            "Israel Water Authority maxdischarge_yearlyvolume water level concurrent with annual peak "
            "discharge (רום המים), anchored to hydrological year start (YYYY-10-01 00:00:00)"
        ),
    ),
)

SPECS_BY_PRODUCT_ID: Mapping[str, IlIwaProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}

# Explicit Hebrew source unit code definitions, including LD[1] (1960-1980) alternate spelling
# "מטר קוב/שניה" used by future Step 4/5 multi-resource parsing.
UNIT_CODE_DEFINITIONS: Mapping[str, SourceUnitCodeDefinition] = {
    "מ''ק/שניה": SourceUnitCodeDefinition(
        provider_id=PROVIDER_ID,
        namespace=SOURCE_NAMESPACE,
        code="מ''ק/שניה",
        unit="m3/s",
        evidence=_PRODUCT_EVIDENCE,
    ),
    "מטר קוב/שניה": SourceUnitCodeDefinition(
        provider_id=PROVIDER_ID,
        namespace=SOURCE_NAMESPACE,
        code="מטר קוב/שניה",
        unit="m3/s",
        evidence=_PRODUCT_EVIDENCE,
    ),
    "מ''ק/שנייה": SourceUnitCodeDefinition(
        provider_id=PROVIDER_ID,
        namespace=SOURCE_NAMESPACE,
        code="מ''ק/שנייה",
        unit="m3/s",
        evidence=_PRODUCT_EVIDENCE,
    ),
    "מ'": SourceUnitCodeDefinition(
        provider_id=PROVIDER_ID,
        namespace=SOURCE_NAMESPACE,
        code="מ'",
        unit="m",
        evidence=_PRODUCT_EVIDENCE,
    ),
}


def validate_station_id(station_id: str) -> str:
    """Validate an ``il_iwa`` positive integer hydrometric station identifier."""
    if not isinstance(station_id, str):
        raise FatalContractError(f"il_iwa station_id must be a string, got {station_id!r}")
    clean = station_id.strip()
    if not clean or not clean.isascii() or not clean.isdigit():
        raise FatalContractError(f"il_iwa station_id must be a positive integer string, got {station_id!r}")
    numeric = int(clean)
    if numeric <= 0:
        raise FatalContractError(f"il_iwa station_id must be positive, got {station_id!r}")
    return str(numeric)


@lru_cache(maxsize=64)
def physical_facts(spec: IlIwaProductSpec) -> PhysicalFacts:
    """Construct verified immutable ``PhysicalFacts`` for one ``il_iwa`` product."""
    draft = PhysicalFacts(
        facts_id="pending",
        quantity=_known(spec.quantity),
        source_unit=_known(spec.source_unit),
        normalized_unit=spec.normalized_unit,
        source_unit_definition=UNIT_CODE_DEFINITIONS[spec.source_unit],
        frequency=_known(spec.frequency) if spec.frequency is not None else _SILENT,
        statistic=_known(spec.statistic) if spec.statistic is not None else _SILENT,
        temporal_support=_known(spec.temporal_support) if spec.temporal_support is not None else _SILENT,
        day_definition=_SILENT,
        timestamp_anchor=_known(spec.timestamp_anchor) if spec.timestamp_anchor is not None else _SILENT,
        time_zone=_SILENT,
        vertical_reference=_SILENT,
        vertical_datum=_SILENT,
        clipping_axis=spec.clipping_axis,
        label_time=None,
    )
    return draft.model_copy(update={"facts_id": stable_id(draft.model_dump_json(exclude={"facts_id"}))})


@lru_cache(maxsize=1)
def level_discharge_ld1_physical_facts() -> PhysicalFacts:
    """Construct verified ``PhysicalFacts`` for the ``level_discharge`` 1960-1980 (LD[1]) header spelling."""
    draft = PhysicalFacts(
        facts_id="pending",
        quantity=_known("discharge"),
        source_unit=_known("מטר קוב/שניה"),
        normalized_unit="m3/s",
        source_unit_definition=UNIT_CODE_DEFINITIONS["מטר קוב/שניה"],
        frequency=_known("P1D"),
        statistic=_known("mean"),
        temporal_support=_SILENT,
        day_definition=_SILENT,
        timestamp_anchor=_SILENT,
        time_zone=_SILENT,
        vertical_reference=_SILENT,
        vertical_datum=_SILENT,
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        label_time=None,
    )
    return draft.model_copy(update={"facts_id": stable_id(draft.model_dump_json(exclude={"facts_id"}))})


def source_series_for_facts(
    station_id: str,
    product_id: str,
    facts: PhysicalFacts,
    *,
    origin: Literal["catalogue", "response", "mapping"] = "response",
) -> SourceSeries:
    """Build ``SourceSeries`` under the canonical ``series_id`` with a specific ``PhysicalFacts`` segment."""
    clean_station = validate_station_id(station_id)
    try:
        spec = SPECS_BY_PRODUCT_ID[product_id]
    except KeyError as exc:
        raise FatalContractError(f"Unknown il_iwa product_id: {product_id!r}") from exc
    identity = _source_identity(spec, origin=origin)
    return SourceSeries(
        series_id=stable_id(PROVIDER_ID, clean_station, identity.namespace, identity.published_id),
        provider_id=PROVIDER_ID,
        station_id=clean_station,
        product_id=spec.product_id,
        identity=identity,
        variant=None,
        facts=(facts,),
    )


def _source_identity(
    spec: IlIwaProductSpec,
    *,
    origin: Literal["catalogue", "response", "mapping"],
) -> SourceIdentity:
    return SourceIdentity(
        namespace=SOURCE_NAMESPACE,
        published_id=spec.native_id,
        description=spec.description,
        origin=origin,
        evidence=_PRODUCT_EVIDENCE,
    )


def source_series(
    station_id: str,
    product_id: str,
    *,
    origin: Literal["catalogue", "response", "mapping"] = "catalogue",
) -> SourceSeries:
    """Build the canonical ``SourceSeries`` for one ``(station_id, product_id)`` pair."""
    clean_station = validate_station_id(station_id)
    try:
        spec = SPECS_BY_PRODUCT_ID[product_id]
    except KeyError as exc:
        raise FatalContractError(f"Unknown il_iwa product_id: {product_id!r}") from exc
    identity = _source_identity(spec, origin=origin)
    facts = physical_facts(spec)
    return SourceSeries(
        series_id=stable_id(PROVIDER_ID, clean_station, identity.namespace, identity.published_id),
        provider_id=PROVIDER_ID,
        station_id=clean_station,
        product_id=spec.product_id,
        identity=identity,
        variant=None,
        facts=(facts,),
    )


def build_source_descriptions(
    station_products: tuple[tuple[str, str], ...],
) -> SourceDescriptions:
    """Build compact station-grouped ``SourceDescriptions`` for packaged v3 catalogue publication."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions

    grouped: dict[str, list[str]] = {}
    for station_id, product_id in station_products:
        grouped.setdefault(product_id, []).append(validate_station_id(station_id))

    descriptions: list[SourceDescription] = []
    for product_id, station_ids in sorted(grouped.items()):
        try:
            spec = SPECS_BY_PRODUCT_ID[product_id]
        except KeyError as exc:
            raise FatalContractError(f"Unknown il_iwa product_id: {product_id!r}") from exc
        identity = _source_identity(spec, origin="catalogue")
        facts = physical_facts(spec)
        descriptions.append(
            SourceDescription(
                product_id=spec.product_id,
                station_ids=tuple(sorted(set(station_ids))),
                identity_key=(identity.namespace, identity.published_id),
                native_coordinate=spec.native_id,
                identity=identity,
                variant=None,
                facts=(facts,),
            )
        )
    return SourceDescriptions(provider_id=PROVIDER_ID, descriptions=tuple(descriptions))


__all__ = [
    "EV_CKAN_PACKAGES",
    "EV_SERIES_MEANING",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SOURCE_NAMESPACE",
    "SPECS_BY_PRODUCT_ID",
    "UNIT_CODE_DEFINITIONS",
    "IlIwaProductSpec",
    "build_source_descriptions",
    "level_discharge_ld1_physical_facts",
    "physical_facts",
    "source_series",
    "source_series_for_facts",
    "validate_station_id",
]
