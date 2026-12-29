"""Official Italy (Piedmont) ARPA Piemonte MeteoIdro (``it_piemonte``) series identities and physical facts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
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
    stable_id,
)

from .plugin import PROVIDER_ID

SOURCE_NAMESPACE = str(PROVIDER_ID)

type ItPiemonteStream = Literal["daily", "monthly", "annual", "realtime", "flora"]
type ItPiemonteValidationStatus = Literal[
    "manually_validated_annual_archive",
    "automatically_validated_realtime",
    "published_annual_peak_catalogue",
]

# Evidence handles referenced in PhysicalFacts and SourceIdentity.
EV_HYDRO_GUIDE = f"catalogue:{PROVIDER_ID}:source.product.hydro_guide"
EV_METEO_GUIDE = f"catalogue:{PROVIDER_ID}:source.product.meteo_guide"
EV_REALTIME_GUIDE = f"catalogue:{PROVIDER_ID}:source.product.realtime_guide"
EV_WIDGET_IDRO = f"catalogue:{PROVIDER_ID}:source.product.widget_dati_idro"
EV_METEOIDRO_SCHEMA = f"catalogue:{PROVIDER_ID}:source.product.meteoidro_schema"
EV_MONTHLY_INVENTORY = f"catalogue:{PROVIDER_ID}:source.product.monthly_inventory"
EV_FLORA_COLMI = f"catalogue:{PROVIDER_ID}:source.product.flora_colmi"
EV_FLORA_TABLE = f"catalogue:{PROVIDER_ID}:source.product.flora_table"

# The 7 measurement points carrying paired irrigation-diversion sensors (IDRODER, PORTDER, PORT_NAT).
DIVERSION_STATION_IDS: frozenset[str] = frozenset(
    {
        "PIE-001066-900",  # Spineto Orco + Canale Caluso
        "PIE-002016-901",  # Borgosesia Sesia (present in API; omitted from July 2025 PDF list)
        "PIE-004197-900",  # Rossana Varaita + Canale di Piasco
        "PIE-006012-700",  # Basaluzzo Orba + Canale Fresonara
        "PIE-006043-700",  # Cassine Bormida Q.A. (precursor)
        "PIE-006043-900",  # Cassine Bormida + Canale Carlo Alberto
        "PIE-018107-700",  # Palestro Sesia + Roggione Sartirana
    }
)

MONTH_FIELDS: tuple[tuple[str, int], ...] = (
    ("gennaio", 1),
    ("febbraio", 2),
    ("marzo", 3),
    ("aprile", 4),
    ("maggio", 5),
    ("giugno", 6),
    ("luglio", 7),
    ("agosto", 8),
    ("settembre", 9),
    ("ottobre", 10),
    ("novembre", 11),
    ("dicembre", 12),
)

_STATION_ID_RE = re.compile(r"^PIE-(\d{6})-(\d{3})$")
_ID9_RE = re.compile(r"^(\d{6})(\d{3})$")


def validate_station_id(station_id: str) -> str:
    """Validate an ``it_piemonte`` canonical station identifier (``PIE-NNNNNN-NNN``)."""
    if not isinstance(station_id, str) or not _STATION_ID_RE.fullmatch(station_id):
        raise FatalContractError(f"{PROVIDER_ID} station_id must match PIE-NNNNNN-NNN: {station_id!r}")
    return station_id


def station_id_to_id9(station_id: str) -> str:
    """Convert ``PIE-001034-700`` to the 9-digit ``001034700`` code used by realtime and FLORA routes."""
    match = _STATION_ID_RE.fullmatch(validate_station_id(station_id))
    assert match is not None
    return f"{match.group(1)}{match.group(2)}"


def id9_to_station_id(id9: str) -> str:
    """Convert a 9-digit ARPA Piemonte code (``001034700``) to ``PIE-001034-700``."""
    match = _ID9_RE.fullmatch(id9.strip())
    if match is None:
        raise FatalContractError(f"{PROVIDER_ID} 9-digit station code is invalid: {id9!r}")
    return f"PIE-{match.group(1)}-{match.group(2)}"


@dataclass(frozen=True, slots=True)
class ItPiemonteProductSpec:
    """Declarative specification for one supported ``it_piemonte`` hydrological product."""

    product_id: str
    stream: ItPiemonteStream
    quantity: Literal["discharge", "stage"]
    source_unit: Literal["m3/s", "m"]
    frequency: Literal["PT1H", "P1D", "P1M", "P1Y"]
    statistic: Literal["mean", "max", "min", "instantaneous"] | None
    validation_status: ItPiemonteValidationStatus
    source_endpoint: str
    source_parameter: str
    native_coordinate: str
    description: str
    vertical_reference: Literal["gauge_zero"] | None = None
    # Daily stream specifics
    daily_column: str | None = None
    class_column: Literal["lclasse", "pclasse"] | None = None
    class_slot_index: int | None = None
    required_sensor_param: str | None = None
    # Monthly/annual stream specifics
    monthly_param: Literal["PORTATA", "PORT_FIU", "PORT_NAT"] | None = None
    monthly_agg: Literal[31, 53, 72] | None = None


def _monthly_and_annual_specs() -> tuple[ItPiemonteProductSpec, ...]:
    param_groups: tuple[tuple[Literal["PORTATA", "PORT_FIU", "PORT_NAT"], str, str], ...] = (
        (
            "PORTATA",
            "discharge",
            "river discharge (PORTATA; net of diversion at paired sites when reported as PORTATA)",
        ),
        ("PORT_FIU", "discharge_river", "in-channel river discharge (PORT_FIU; 4 weir-influenced stations, 2020-2025)"),
        ("PORT_NAT", "discharge_natural", "natural reconstructed discharge (PORT_NAT; river plus diversion canal sum)"),
    )
    stat_groups: tuple[tuple[Literal[53, 31, 72], Literal["mean", "max", "min"], str, str], ...] = (
        (53, "mean", "mean", "QMED (mean of daily means)"),
        (31, "max", "max", "QMAX (maximum daily mean)"),
        (72, "min", "min", "QMIN (minimum daily mean)"),
    )
    specs: list[ItPiemonteProductSpec] = []
    for param, prefix, param_desc in param_groups:
        for agg, stat, stat_slug, stat_desc in stat_groups:
            specs.append(
                ItPiemonteProductSpec(
                    product_id=f"{prefix}_monthly_{stat_slug}",
                    stream="monthly",
                    quantity="discharge",
                    source_unit="m3/s",
                    frequency="P1M",
                    statistic=stat,
                    validation_status="manually_validated_annual_archive",
                    source_endpoint="dati_mensili_idro",
                    source_parameter=param,
                    native_coordinate=f"dati_mensili_idro:{param}:{agg}:month",
                    description=f"Monthly {stat_desc} {param_desc} (m3/s)",
                    monthly_param=param,
                    monthly_agg=agg,
                )
            )
    for param, prefix, param_desc in param_groups:
        for agg, stat, stat_slug, stat_desc in stat_groups:
            specs.append(
                ItPiemonteProductSpec(
                    product_id=f"{prefix}_annual_{stat_slug}",
                    stream="annual",
                    quantity="discharge",
                    source_unit="m3/s",
                    frequency="P1Y",
                    statistic=stat,
                    validation_status="manually_validated_annual_archive",
                    source_endpoint="dati_mensili_idro",
                    source_parameter=param,
                    native_coordinate=f"dati_mensili_idro:{param}:{agg}:val_anno",
                    description=f"Calendar-year (val_anno) {stat_desc} {param_desc} (m3/s; labelled YYYY-01-01)",
                    monthly_param=param,
                    monthly_agg=agg,
                )
            )
    return tuple(specs)


PRODUCT_SPECS: tuple[ItPiemonteProductSpec, ...] = (
    # Daily MeteoIdro (5)
    ItPiemonteProductSpec(
        product_id="discharge_daily_mean",
        stream="daily",
        quantity="discharge",
        source_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        validation_status="manually_validated_annual_archive",
        source_endpoint="dati_giornalieri_idro",
        source_parameter="portatamedia",
        native_coordinate="dati_giornalieri_idro:portatamedia",
        description=(
            "Validated daily mean river discharge (Portata fiume, m3/s; net of diversion canal at the "
            "7 paired-diversion stations; water-balance estimate when stage is null)"
        ),
        daily_column="portatamedia",
        class_column="pclasse",
        class_slot_index=1,
        required_sensor_param="PORTATA",
    ),
    ItPiemonteProductSpec(
        product_id="discharge_canal_daily_mean",
        stream="daily",
        quantity="discharge",
        source_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        validation_status="manually_validated_annual_archive",
        source_endpoint="dati_giornalieri_idro",
        source_parameter="portatamedia1",
        native_coordinate="dati_giornalieri_idro:portatamedia1",
        description="Validated daily mean irrigation-diversion canal discharge (Portata canale, m3/s; 7 stations)",
        daily_column="portatamedia1",
        class_column="pclasse",
        class_slot_index=2,
        required_sensor_param="PORTDER",
    ),
    ItPiemonteProductSpec(
        product_id="discharge_natural_daily_mean",
        stream="daily",
        quantity="discharge",
        source_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        validation_status="manually_validated_annual_archive",
        source_endpoint="dati_giornalieri_idro",
        source_parameter="portatamediat",
        native_coordinate="dati_giornalieri_idro:portatamediat",
        description=(
            "Validated daily mean natural reconstructed discharge (Portata naturale = river + canal, "
            "m3/s; 7 paired-diversion stations)"
        ),
        daily_column="portatamediat",
        class_column="pclasse",
        class_slot_index=3,
        required_sensor_param="PORT_NAT",
    ),
    ItPiemonteProductSpec(
        product_id="stage_daily",
        stream="daily",
        quantity="stage",
        source_unit="m",
        frequency="P1D",
        statistic=None,
        validation_status="manually_validated_annual_archive",
        source_endpoint="dati_giornalieri_idro",
        source_parameter="livellomedio",
        native_coordinate="dati_giornalieri_idro:livellomedio",
        description=(
            "Validated daily river or lake stage above zero idrometrico (Livello idrometrico fiume, m; "
            "statistic left unestablished because the hydro PDF omits the word 'medio')"
        ),
        vertical_reference="gauge_zero",
        daily_column="livellomedio",
        class_column="lclasse",
        class_slot_index=1,
        required_sensor_param="IDRO",
    ),
    ItPiemonteProductSpec(
        product_id="stage_canal_daily",
        stream="daily",
        quantity="stage",
        source_unit="m",
        frequency="P1D",
        statistic=None,
        validation_status="manually_validated_annual_archive",
        source_endpoint="dati_giornalieri_idro",
        source_parameter="livellomedio1",
        native_coordinate="dati_giornalieri_idro:livellomedio1",
        description=(
            "Validated daily irrigation-diversion canal stage above zero idrometrico "
            "(Livello Idrometrico Canale, m; 7 stations; statistic left unestablished)"
        ),
        vertical_reference="gauge_zero",
        daily_column="livellomedio1",
        class_column="lclasse",
        class_slot_index=2,
        required_sensor_param="IDRODER",
    ),
    # Real-time hourly GeoJSON (1)
    ItPiemonteProductSpec(
        product_id="stage_hourly_realtime",
        stream="realtime",
        quantity="stage",
        source_unit="m",
        frequency="PT1H",
        statistic="instantaneous",
        validation_status="automatically_validated_realtime",
        source_endpoint="rischi_naturali_tr_idro",
        source_parameter="idro",
        native_coordinate="rischi_naturali/data/tr/idro",
        description=(
            "Rolling ~7-day automatically validated hourly instantaneous stage at top of hour in UTC "
            "(m above zero idrometrico; updated every 15 min)"
        ),
        vertical_reference="gauge_zero",
    ),
    # Monthly (9) and Annual (9) MeteoIdro
    *_monthly_and_annual_specs(),
    # FLORA annual peak flood discharge (1)
    ItPiemonteProductSpec(
        product_id="discharge_annual_peak",
        stream="flora",
        quantity="discharge",
        source_unit="m3/s",
        frequency="P1Y",
        statistic="max",
        validation_status="published_annual_peak_catalogue",
        source_endpoint="flora_portate_al_colmo",
        source_parameter="q_colmo",
        native_coordinate="Portate_al_colmo/MapServer/2:q_colmo",
        description=(
            "Annual maximum instantaneous flood peak discharge (Colmo di piena, m3/s; FLORA/RESBA, "
            "1926-2022; calendar-year label YYYY-01-01, not the peak date)"
        ),
    ),
)

SPECS_BY_PRODUCT_ID: Mapping[str, ItPiemonteProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}
MONTHLY_ANNUAL_SPECS: tuple[ItPiemonteProductSpec, ...] = tuple(
    spec for spec in PRODUCT_SPECS if spec.stream in ("monthly", "annual")
)
DAILY_SPECS: tuple[ItPiemonteProductSpec, ...] = tuple(spec for spec in PRODUCT_SPECS if spec.stream == "daily")


def _known(value: str, ev: tuple[str, ...]) -> EvidenceFact:
    return EvidenceFact(value=value, state=EvidenceState.KNOWN, evidence=ev)


def _primary_evidence(spec: ItPiemonteProductSpec) -> tuple[str, ...]:
    if spec.stream == "daily":
        return (EV_HYDRO_GUIDE, EV_WIDGET_IDRO, EV_METEOIDRO_SCHEMA)
    if spec.stream in ("monthly", "annual"):
        return (EV_HYDRO_GUIDE, EV_MONTHLY_INVENTORY, EV_METEOIDRO_SCHEMA)
    if spec.stream == "realtime":
        return (EV_REALTIME_GUIDE,)
    return (EV_FLORA_COLMI, EV_FLORA_TABLE)


def diversion_role_for(station_id: str, spec: ItPiemonteProductSpec) -> str:
    """Return the documented diversion role for ``(station_id, spec)``."""
    if spec.source_parameter in ("portatamedia1", "livellomedio1"):
        return "diversion_canal"
    if spec.source_parameter in ("portatamediat", "PORT_NAT"):
        return "natural_reconstructed_sum"
    if station_id in DIVERSION_STATION_IDS and spec.source_parameter in ("portatamedia", "PORTATA", "PORT_FIU"):
        return "river_net_of_diversion"
    return "standard"


@lru_cache(maxsize=64)
def product_physical_facts(spec: ItPiemonteProductSpec) -> PhysicalFacts:
    """Build immutable ``PhysicalFacts`` for ``spec``."""
    ev = _primary_evidence(spec)
    stat_fact = _known(spec.statistic, ev) if spec.statistic is not None else EvidenceFact()
    vert_fact = _known(spec.vertical_reference, ev) if spec.vertical_reference is not None else EvidenceFact()

    if spec.stream == "daily":
        temporal_support = _known("interval", ev) if spec.statistic == "mean" else EvidenceFact()
        timestamp_anchor = EvidenceFact()
        time_zone = EvidenceFact()
        clipping_axis = ClippingAxis.CALENDAR_DATE
        label_time: str | None = "00:00"
    elif spec.stream == "realtime":
        temporal_support = _known("instantaneous", ev)
        timestamp_anchor = _known("end", ev)
        time_zone = _known("+00:00", ev)
        clipping_axis = ClippingAxis.SOURCE_TIMESTAMP
        label_time = None
    elif spec.stream == "monthly":
        temporal_support = _known("calendar_month", ev)
        timestamp_anchor = _known("start", ev)
        time_zone = EvidenceFact()
        clipping_axis = ClippingAxis.CALENDAR_MONTH
        label_time = "00:00"
    else:  # annual or flora (P1Y)
        temporal_support = _known("calendar_year", ev)
        timestamp_anchor = _known("start", ev)
        time_zone = EvidenceFact()
        clipping_axis = ClippingAxis.SOURCE_TIMESTAMP
        label_time = "00:00"

    facts = PhysicalFacts(
        facts_id="unidentified",
        quantity=_known(spec.quantity, ev),
        source_unit=_known(spec.source_unit, ev),
        normalized_unit=spec.source_unit,
        frequency=_known(spec.frequency, ev),
        statistic=stat_fact,
        temporal_support=temporal_support,
        day_definition=EvidenceFact(),
        timestamp_anchor=timestamp_anchor,
        time_zone=time_zone,
        vertical_reference=vert_fact,
        clipping_axis=clipping_axis,
        label_time=label_time,
    )
    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_series(
    station_id: str,
    product_id: str,
    *,
    origin: Literal["catalogue", "response", "mapping"] = "catalogue",
) -> SourceSeries:
    """Build the canonical ``SourceSeries`` for ``(station_id, product_id)``."""
    clean_station = validate_station_id(station_id)
    try:
        spec = SPECS_BY_PRODUCT_ID[product_id]
    except KeyError as error:
        raise FatalContractError(f"Unknown {PROVIDER_ID} product_id: {product_id!r}") from error
    ev = _primary_evidence(spec)
    facts = product_physical_facts(spec)
    identity = SourceIdentity(
        namespace=SOURCE_NAMESPACE,
        published_id=spec.native_coordinate,
        description=spec.description,
        origin=origin,
        evidence=ev,
    )
    return SourceSeries(
        series_id=stable_id(str(PROVIDER_ID), clean_station, identity.namespace, identity.published_id),
        provider_id=str(PROVIDER_ID),
        station_id=clean_station,
        product_id=product_id,
        identity=identity,
        variant=product_id,
        facts=(facts,),
    )


def build_source_descriptions(
    station_products: tuple[tuple[str, str], ...],
) -> SourceDescriptions:
    """Build compact station-grouped ``SourceDescriptions`` for packaged v3 catalogue publication."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription

    grouped: dict[str, list[str]] = {}
    for station_id, product_id in station_products:
        grouped.setdefault(product_id, []).append(validate_station_id(station_id))

    descriptions: list[SourceDescription] = []
    for product_id, station_ids in sorted(grouped.items()):
        spec = SPECS_BY_PRODUCT_ID[product_id]
        ev = _primary_evidence(spec)
        identity = SourceIdentity(
            namespace=SOURCE_NAMESPACE,
            published_id=spec.native_coordinate,
            description=spec.description,
            origin="catalogue",
            evidence=ev,
        )
        facts = product_physical_facts(spec)
        descriptions.append(
            SourceDescription(
                product_id=spec.product_id,
                station_ids=tuple(sorted(station_ids)),
                identity_key=(identity.namespace, identity.published_id),
                native_coordinate=spec.native_coordinate,
                identity=identity,
                variant=spec.product_id,
                facts=(facts,),
            )
        )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=tuple(descriptions))


__all__ = [
    "DAILY_SPECS",
    "DIVERSION_STATION_IDS",
    "EV_FLORA_COLMI",
    "EV_FLORA_TABLE",
    "EV_HYDRO_GUIDE",
    "EV_METEOIDRO_SCHEMA",
    "EV_METEO_GUIDE",
    "EV_MONTHLY_INVENTORY",
    "EV_REALTIME_GUIDE",
    "EV_WIDGET_IDRO",
    "MONTHLY_ANNUAL_SPECS",
    "MONTH_FIELDS",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SOURCE_NAMESPACE",
    "SPECS_BY_PRODUCT_ID",
    "ItPiemonteProductSpec",
    "ItPiemonteStream",
    "ItPiemonteValidationStatus",
    "build_source_descriptions",
    "diversion_role_for",
    "id9_to_station_id",
    "product_physical_facts",
    "source_series",
    "station_id_to_id9",
    "validate_station_id",
]
