"""Official Argentina SSRH SNIH (``ar_snih``) series identity and physical facts contract.

Kept free of network, filesystem, and runtime configuration I/O so offline
catalogue generation, source certification, and response parsing share one
deterministic contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    admission,
    known,
    stable_id,
)

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.source_series import SourceDescription

from .plugin import PROVIDER_ID

NAMESPACE = "snih.bdhi"

# From Script/MuestraDatos.js: var NoDataMin = -998.999
NO_DATA_MIN = -998.999

# From Script/MuestraDatos.js: var redesValidadas = ['1', '21', '22'];
VALIDATED_NETWORK_IDS: frozenset[int] = frozenset({1, 21, 22})

# From Script/Filtros.js: var redATUEL = 99 (excluded stub network injecting 2 duplicate rows)
EXCLUDED_STUB_NETWORK_ID = 99

CATALOGUE_IDENTITY_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.associations"
CATALOGUE_PARAMETER_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.codigos_medicion"
CATALOGUE_TEMPORAL_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.temporal_semantics"
CATALOGUE_STAGE_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.stage_gauge_zero"


@dataclass(frozen=True, slots=True)
class ArSnihProductSpec:
    """Verified SNIH product coordinates, units, route kind, and physical facts."""

    product_id: str
    codigo: int
    route: Literal["historical", "telemetry"]
    variant: str
    abreviatura: str
    source_description_es: str
    quantity: Literal["discharge", "stage", "temperature"]
    source_unit: str
    normalized_unit: Literal["m3/s", "m", "degC"]
    frequency: str | None
    statistic: str | None
    temporal_support: str | None
    timestamp_anchor: Literal["start", "measurement_time"] | None

    @property
    def native_id(self) -> str:
        return f"codigo={self.codigo};route={self.route}"

    @property
    def validation_tier(self) -> Literal["historical", "raw_telemetry"]:
        return "historical" if self.route == "historical" else "raw_telemetry"


PRODUCT_SPECS: tuple[ArSnihProductSpec, ...] = (
    ArSnihProductSpec(
        product_id="stage",
        codigo=1,
        route="historical",
        variant="1_historical",
        abreviatura="H",
        source_description_es="Altura",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency=None,
        statistic="instantaneous",
        temporal_support="instantaneous",
        timestamp_anchor="measurement_time",
    ),
    ArSnihProductSpec(
        product_id="stage_telemetry_raw",
        codigo=1,
        route="telemetry",
        variant="1_telemetry_raw",
        abreviatura="H",
        source_description_es="Altura (Últimos Registros sin validar)",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency=None,
        statistic="instantaneous",
        temporal_support="instantaneous",
        timestamp_anchor="measurement_time",
    ),
    ArSnihProductSpec(
        product_id="discharge_daily_mean",
        codigo=101,
        route="historical",
        variant="101",
        abreviatura="QMD",
        source_description_es="Caudal Medio Diario",
        quantity="discharge",
        source_unit="m3/seg",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        temporal_support="calendar_day",
        timestamp_anchor=None,
    ),
    ArSnihProductSpec(
        product_id="discharge_monthly_mean",
        codigo=102,
        route="historical",
        variant="102",
        abreviatura="QMM",
        source_description_es="Caudal Medio Mensual",
        quantity="discharge",
        source_unit="m3/seg",
        normalized_unit="m3/s",
        frequency="P1M",
        statistic="mean",
        temporal_support="calendar_month",
        timestamp_anchor=None,
    ),
    ArSnihProductSpec(
        product_id="discharge_daily_max_instantaneous",
        codigo=103,
        route="historical",
        variant="103",
        abreviatura="QMaxInst",
        source_description_es="QMax Instantáneo",
        quantity="discharge",
        source_unit="m3/seg",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="max",
        temporal_support="calendar_day",
        timestamp_anchor=None,
    ),
    ArSnihProductSpec(
        product_id="discharge_daily_min_instantaneous",
        codigo=104,
        route="historical",
        variant="104",
        abreviatura="QMinInst",
        source_description_es="QMin Instantáneo",
        quantity="discharge",
        source_unit="m3/seg",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="min",
        temporal_support="calendar_day",
        timestamp_anchor=None,
    ),
    ArSnihProductSpec(
        product_id="discharge_annual_max_daily_mean",
        codigo=105,
        route="historical",
        variant="105",
        abreviatura="QMDmax",
        source_description_es="Caudal Medio Diario Máximo",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        frequency=None,
        statistic="max",
        temporal_support=None,
        timestamp_anchor=None,
    ),
    ArSnihProductSpec(
        product_id="discharge_annual_min_daily_mean",
        codigo=106,
        route="historical",
        variant="106",
        abreviatura="QMDmin",
        source_description_es="Caudal Medio Diario Mínimo",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        frequency=None,
        statistic="min",
        temporal_support=None,
        timestamp_anchor=None,
    ),
    ArSnihProductSpec(
        product_id="water_temperature",
        codigo=206,
        route="historical",
        variant="206",
        abreviatura="Temp. Agua",
        source_description_es="Temperatura del Agua",
        quantity="temperature",
        source_unit="ºC",
        normalized_unit="degC",
        frequency=None,
        statistic="instantaneous",
        temporal_support="instantaneous",
        timestamp_anchor="measurement_time",
    ),
)

SPECS_BY_PRODUCT_ID: dict[str, ArSnihProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}
HISTORICAL_CODIGOS: frozenset[int] = frozenset(spec.codigo for spec in PRODUCT_SPECS if spec.route == "historical")


def validate_station_id(station_id: str) -> str:
    """Validate canonical positive integer SNIH station identifier (``Codigo``)."""
    clean = station_id.strip()
    if not clean or not clean.isascii() or not clean.isdigit() or int(clean) <= 0 or str(int(clean)) != clean:
        raise FatalContractError(
            f"{PROVIDER_ID} station_id must be a canonical positive integer string, got {station_id!r}"
        )
    return clean


@lru_cache(maxsize=64)
def physical_facts(spec: ArSnihProductSpec) -> PhysicalFacts:
    """Build established ``PhysicalFacts`` for one SNIH product.

    SNIH serializes timestamps as ASP.NET ``/Date(<epoch_ms>)/`` UTC instants.
    Across decades, daily series carry mixed local label hours (``09:00``,
    ``12:00``, and ``00:00`` local) and shift by 1 hour across pre-2009
    Argentina DST transitions (``UTC-03:00`` <-> ``UTC-02:00``). Accordingly,
    ``time_zone`` is ``"UTC"`` with ``ClippingAxis.SOURCE_TIMESTAMP`` while
    ``day_definition``, ``label_time``, and aggregate ``timestamp_anchor`` stay
    unset (``not_established``).
    """
    vertical_reference = known("gauge_zero", CATALOGUE_STAGE_EVIDENCE) if spec.quantity == "stage" else EvidenceFact()
    draft = PhysicalFacts(
        facts_id="pending",
        quantity=known(spec.quantity, CATALOGUE_PARAMETER_EVIDENCE),
        source_unit=known(spec.source_unit, CATALOGUE_PARAMETER_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=known(spec.frequency, CATALOGUE_TEMPORAL_EVIDENCE) if spec.frequency is not None else EvidenceFact(),
        statistic=known(spec.statistic, CATALOGUE_TEMPORAL_EVIDENCE) if spec.statistic is not None else EvidenceFact(),
        temporal_support=(
            known(spec.temporal_support, CATALOGUE_TEMPORAL_EVIDENCE)
            if spec.temporal_support is not None
            else EvidenceFact()
        ),
        day_definition=EvidenceFact(),
        timestamp_anchor=(
            known(spec.timestamp_anchor, CATALOGUE_TEMPORAL_EVIDENCE)
            if spec.timestamp_anchor is not None
            else EvidenceFact()
        ),
        time_zone=known("UTC", CATALOGUE_TEMPORAL_EVIDENCE),
        vertical_reference=vertical_reference,
        vertical_datum=EvidenceFact(),
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
    )
    facts = draft.model_copy(update={"facts_id": stable_id(draft.model_dump_json(exclude={"facts_id"}))})
    decision = admission(facts)
    if decision.status != "supported":
        raise FatalContractError(f"SNIH product {spec.product_id} failed dimensional admission: {decision.reason}")
    return facts


def source_series(station_id: str, spec: ArSnihProductSpec) -> SourceSeries:
    """Construct the canonical ``SourceSeries`` for one SNIH station-product pair."""
    clean_station = validate_station_id(station_id)
    facts = physical_facts(spec)
    identity = SourceIdentity(
        namespace=NAMESPACE,
        published_id=f"{clean_station}/{spec.variant}",
        description=f"SNIH {spec.source_description_es} ({spec.abreviatura}, {spec.validation_tier})",
        origin="mapping",
        evidence=(CATALOGUE_IDENTITY_EVIDENCE, CATALOGUE_PARAMETER_EVIDENCE),
    )
    return SourceSeries(
        series_id=stable_id(str(PROVIDER_ID), "series", clean_station, spec.product_id, spec.variant),
        provider_id=str(PROVIDER_ID),
        station_id=clean_station,
        product_id=spec.product_id,
        identity=identity,
        facts=(facts,),
        variant=spec.variant,
    )


def source_description(station_id: str, spec: ArSnihProductSpec) -> SourceDescription:
    """Construct catalogue ``SourceDescription`` for offline discovery."""
    from rivretrieve._internal.catalogues.source_series import SourceDescription

    series = source_series(station_id, spec)
    return SourceDescription(
        product_id=spec.product_id,
        station_id=series.station_id,
        series_id=series.series_id,
        native_coordinate=spec.native_id,
        identity=series.identity,
        facts=series.facts,
        variant=spec.variant,
    )


__all__ = [
    "CATALOGUE_IDENTITY_EVIDENCE",
    "CATALOGUE_PARAMETER_EVIDENCE",
    "CATALOGUE_STAGE_EVIDENCE",
    "CATALOGUE_TEMPORAL_EVIDENCE",
    "EXCLUDED_STUB_NETWORK_ID",
    "HISTORICAL_CODIGOS",
    "NAMESPACE",
    "NO_DATA_MIN",
    "PRODUCT_SPECS",
    "SPECS_BY_PRODUCT_ID",
    "VALIDATED_NETWORK_IDS",
    "ArSnihProductSpec",
    "physical_facts",
    "source_description",
    "source_series",
    "validate_station_id",
]
