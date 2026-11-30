"""Official Italy (Emilia-Romagna) ARPAE-SIMC (``it_arpae``) series identities and physical facts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from rivretrieve._internal.catalogues.source_series import SourceDescriptions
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

PROVIDER_ID = "it_arpae"
SOURCE_NAMESPACE = "it_arpae"

type ItArpaeRouteStream = Literal["eve_rest", "portata_istantanea", "rt_data"]
type ItArpaeValidationStatus = Literal["annali_validated", "operational_telemetry"]

# Evidence handles referenced in PhysicalFacts and SourceIdentity.
EV_DATASETS = "catalogue:it_arpae:source.product.eve_datasets"
EV_DBALLE_TRANGES = "catalogue:it_arpae:source.product.dballe_tranges"
EV_STATIONS = "catalogue:it_arpae:source.station.eve_stations"
EV_RT_STATIONS = "catalogue:it_arpae:source.station.rt_data_stations"
EV_PORTATA_ISTANTANEA = "catalogue:it_arpae:source.product.portata_istantanea"
EV_RT_DATA_TIMESERIES = "catalogue:it_arpae:source.product.rt_data_timeseries"

_NUMERIC_STATION_RE = re.compile(r"^[0-9]+$")
_DBALLE_STATION_RE = re.compile(r"^[^/\s]+/[0-9]+,[0-9]+/[a-z0-9_]+$")


@dataclass(frozen=True, slots=True)
class ItArpaeProductSpec:
    """Declarative specification for one supported ``it_arpae`` hydrological product."""

    product_id: str
    stream: ItArpaeRouteStream
    quantity: Literal["discharge", "stage", "temperature"]
    source_unit: str
    normalized_unit: str
    frequency: str | None  # Canonical ISO 8601 duration when fixed product-wide, else None (unknown)
    statistic: Literal["mean", "instantaneous"]
    validation_status: ItArpaeValidationStatus
    bcode: str
    timerange: tuple[int, int, int]
    vertical_reference: str | None = None
    eve_collection: str | None = None
    rt_variable_path: str | None = None
    description: str = ""


PRODUCT_SPECS: tuple[ItArpaeProductSpec, ...] = (
    ItArpaeProductSpec(
        product_id="discharge_daily_mean",
        stream="eve_rest",
        quantity="discharge",
        source_unit="M**3/S",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        validation_status="annali_validated",
        bcode="B13226",
        timerange=(0, 0, 86400),
        eve_collection="meteo_opendata_stazioni_annali_portata_media_giornaliera",
        description="Validated Annali Idrologici daily mean river discharge (end-of-interval UTC reftime)",
    ),
    ItArpaeProductSpec(
        product_id="discharge_daily_mean_realtime",
        stream="rt_data",
        quantity="discharge",
        source_unit="M**3/S",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        validation_status="operational_telemetry",
        bcode="B13226",
        timerange=(0, 0, 86400),
        rt_variable_path="0,0,86400/1,-,-,-/B13226",
        description="Rolling 15-day Meteozen rt_data daily mean river discharge (end-of-interval UTC timestamp)",
    ),
    ItArpaeProductSpec(
        product_id="discharge_subdaily_realtime",
        stream="portata_istantanea",
        quantity="discharge",
        source_unit="M**3/S",
        normalized_unit="m3/s",
        frequency=None,
        statistic="instantaneous",
        validation_status="operational_telemetry",
        bcode="B13226",
        timerange=(254, 0, 0),
        description="Rolling 10-day instantaneous Po mainstem river discharge (portata_istantanea.json)",
    ),
    ItArpaeProductSpec(
        product_id="stage_daily_noon",
        stream="eve_rest",
        quantity="stage",
        source_unit="M",
        normalized_unit="m",
        frequency="P1D",
        statistic="instantaneous",
        validation_status="annali_validated",
        bcode="B13215",
        timerange=(254, 0, 0),
        vertical_reference="gauge_zero",
        eve_collection="meteo_opendata_stazioni_annali_livello_idrometrico_giornaliero",
        description="Validated Annali Idrologici daily noon (11:00 UTC / 12:00 CET) instantaneous river stage",
    ),
    ItArpaeProductSpec(
        product_id="stage_subdaily_telemetry",
        stream="eve_rest",
        quantity="stage",
        source_unit="M",
        normalized_unit="m",
        frequency=None,
        statistic="instantaneous",
        validation_status="operational_telemetry",
        bcode="B13215",
        timerange=(254, 0, 0),
        vertical_reference="gauge_zero",
        eve_collection="meteo_opendata_stazioni_livello_idrometrico",
        description="Operational RIRER sub-daily instantaneous river stage telemetry (mixed 5–60 min cadence)",
    ),
    ItArpaeProductSpec(
        product_id="water_temperature_subdaily_realtime",
        stream="rt_data",
        quantity="temperature",
        source_unit="K",
        normalized_unit="K",
        frequency=None,
        statistic="instantaneous",
        validation_status="operational_telemetry",
        bcode="B13082",
        timerange=(254, 0, 0),
        rt_variable_path="254,0,0/1,-,-,-/B13082",
        description="Rolling 15-day Meteozen rt_data instantaneous river water temperature (Kelvin -> degC)",
    ),
)

SPECS_BY_PRODUCT_ID: Mapping[str, ItArpaeProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}

SPECS_BY_EVE_COLLECTION: Mapping[str, ItArpaeProductSpec] = {
    spec.eve_collection: spec for spec in PRODUCT_SPECS if spec.eve_collection is not None
}

_UNIT_CODE_DEFS: Mapping[str, SourceUnitCodeDefinition] = {
    "M**3/S": SourceUnitCodeDefinition(
        provider_id=PROVIDER_ID,
        namespace=SOURCE_NAMESPACE,
        code="M**3/S",
        unit="m3/s",
        evidence=(EV_DATASETS,),
    ),
    "M": SourceUnitCodeDefinition(
        provider_id=PROVIDER_ID,
        namespace=SOURCE_NAMESPACE,
        code="M",
        unit="m",
        evidence=(EV_DATASETS,),
    ),
    "K": SourceUnitCodeDefinition(
        provider_id=PROVIDER_ID,
        namespace=SOURCE_NAMESPACE,
        code="K",
        unit="K",
        evidence=(EV_RT_DATA_TIMESERIES,),
    ),
}


def validate_station_id(station_id: str) -> str:
    """Validate an ``it_arpae`` station identifier (numeric Eve ``_id`` or DB-All.e ``fidupo`` key)."""
    if not isinstance(station_id, str) or not station_id:
        raise FatalContractError(f"it_arpae station_id must be a non-empty string: {station_id!r}")
    if _NUMERIC_STATION_RE.fullmatch(station_id) or _DBALLE_STATION_RE.fullmatch(station_id):
        return station_id
    raise FatalContractError(f"it_arpae station_id has invalid format: {station_id!r}")


def product_native_coordinate(spec: ItArpaeProductSpec) -> str:
    """Return the canonical native identifier stored in ``products.parquet``."""
    if spec.eve_collection is not None:
        return spec.eve_collection
    if spec.rt_variable_path is not None:
        return spec.rt_variable_path
    return f"portata_istantanea:{spec.bcode}"


def _primary_evidence(spec: ItArpaeProductSpec) -> tuple[str, ...]:
    if spec.stream == "eve_rest":
        return (EV_DATASETS, EV_DBALLE_TRANGES)
    if spec.stream == "portata_istantanea":
        return (EV_PORTATA_ISTANTANEA, EV_DBALLE_TRANGES)
    return (EV_RT_DATA_TIMESERIES, EV_DBALLE_TRANGES)


def _known_fact(value: str, ev: tuple[str, ...]) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=ev)


def product_physical_facts(
    spec: ItArpaeProductSpec,
    *,
    frequency_override: str | None = None,
) -> PhysicalFacts:
    """Build immutable ``PhysicalFacts`` for ``spec`` (optionally with a station-verified frequency)."""
    ev = _primary_evidence(spec)
    freq_value = frequency_override if frequency_override is not None else spec.frequency
    freq_fact: EvidenceFact = _known_fact(freq_value, ev) if freq_value is not None else EvidenceFact()
    facts_suffix = f":{freq_value}" if frequency_override is not None else ""

    if spec.product_id in ("discharge_daily_mean", "discharge_daily_mean_realtime"):
        temporal_support = _known_fact("P1D", ev)
        day_definition = EvidenceFact()
        timestamp_anchor = _known_fact("end", ev)
        clipping_axis = ClippingAxis.CALENDAR_DATE
        label_time = "00:00"
    elif spec.product_id == "stage_daily_noon":
        temporal_support = _known_fact("instant", ev)
        day_definition = EvidenceFact()
        timestamp_anchor = _known_fact("instant", ev)
        clipping_axis = ClippingAxis.SOURCE_TIMESTAMP
        label_time = None
    else:
        temporal_support = _known_fact("instant", ev)
        day_definition = EvidenceFact()
        timestamp_anchor = _known_fact("instant", ev)
        clipping_axis = ClippingAxis.SOURCE_TIMESTAMP
        label_time = None

    vertical_ref = _known_fact(spec.vertical_reference, ev) if spec.vertical_reference is not None else EvidenceFact()
    return PhysicalFacts(
        facts_id=f"{PROVIDER_ID}:{spec.product_id}{facts_suffix}",
        quantity=_known_fact(spec.quantity, ev),
        source_unit=_known_fact(spec.source_unit, ev),
        normalized_unit=spec.normalized_unit,
        source_unit_definition=_UNIT_CODE_DEFS[spec.source_unit],
        frequency=freq_fact,
        statistic=_known_fact(spec.statistic, ev),
        temporal_support=temporal_support,
        day_definition=day_definition,
        timestamp_anchor=timestamp_anchor,
        time_zone=_known_fact("+00:00", ev),
        vertical_reference=vertical_ref,
        clipping_axis=clipping_axis,
        label_time=label_time,
    )


def source_series(
    station_id: str,
    product_id: str,
    *,
    frequency_override: str | None = None,
    origin: Literal["catalogue", "response", "mapping"] = "catalogue",
) -> SourceSeries:
    """Build the canonical ``SourceSeries`` for ``(station_id, product_id)``."""
    clean_station = validate_station_id(station_id)
    try:
        spec = SPECS_BY_PRODUCT_ID[product_id]
    except KeyError as error:
        raise FatalContractError(f"Unknown it_arpae product_id: {product_id!r}") from error
    ev = _primary_evidence(spec)
    facts = product_physical_facts(spec, frequency_override=frequency_override)
    native_coord = product_native_coordinate(spec)
    identity = SourceIdentity(
        namespace=SOURCE_NAMESPACE,
        published_id=native_coord,
        description=spec.description,
        origin=origin,
        evidence=ev,
    )
    return SourceSeries(
        series_id=stable_id(PROVIDER_ID, clean_station, identity.namespace, identity.published_id),
        provider_id=PROVIDER_ID,
        station_id=clean_station,
        product_id=product_id,
        identity=identity,
        variant=product_id,
        facts=(facts,),
    )


def build_source_descriptions(
    station_products: tuple[tuple[str, str, str | None], ...],
) -> SourceDescriptions:
    """Build compact station-grouped ``SourceDescriptions`` for packaged v3 catalogue publication."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription

    grouped: dict[tuple[str, str | None], list[str]] = {}
    for station_id, product_id, freq_override in station_products:
        grouped.setdefault((product_id, freq_override), []).append(validate_station_id(station_id))

    descriptions: list[SourceDescription] = []
    for (product_id, freq_override), station_ids in sorted(grouped.items(), key=lambda x: (x[0][0], x[0][1] or "")):
        spec = SPECS_BY_PRODUCT_ID[product_id]
        ev = _primary_evidence(spec)
        native_coord = product_native_coordinate(spec)
        identity = SourceIdentity(
            namespace=SOURCE_NAMESPACE,
            published_id=native_coord,
            description=spec.description,
            origin="catalogue",
            evidence=ev,
        )
        facts = product_physical_facts(spec, frequency_override=freq_override)
        descriptions.append(
            SourceDescription(
                product_id=spec.product_id,
                station_ids=tuple(sorted(station_ids)),
                identity_key=(identity.namespace, identity.published_id),
                native_coordinate=native_coord,
                identity=identity,
                variant=spec.product_id,
                facts=(facts,),
            )
        )
    return SourceDescriptions(provider_id=PROVIDER_ID, descriptions=tuple(descriptions))


__all__ = [
    "EV_DATASETS",
    "EV_DBALLE_TRANGES",
    "EV_PORTATA_ISTANTANEA",
    "EV_RT_DATA_TIMESERIES",
    "EV_RT_STATIONS",
    "EV_STATIONS",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SOURCE_NAMESPACE",
    "SPECS_BY_EVE_COLLECTION",
    "SPECS_BY_PRODUCT_ID",
    "ItArpaeProductSpec",
    "ItArpaeRouteStream",
    "ItArpaeValidationStatus",
    "build_source_descriptions",
    "product_native_coordinate",
    "product_physical_facts",
    "source_series",
    "validate_station_id",
]
