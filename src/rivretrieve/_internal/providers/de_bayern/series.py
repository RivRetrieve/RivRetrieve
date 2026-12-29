"""Germany (Bavaria) LfU GKD Bayern (``de_bayern``) source-series identity and physical facts.

Each of the 12 GKD Bayern products maps to a distinct ``SourceIdentity`` under the
``de_bayern.fluesse`` namespace, identified by its native HTML route/column coordinate
(for example ``abfluss/jahreswerte/Mittelwert``).

Because stage ``vertical_datum`` varies per station across Bavaria's published
*Pegelnullpunkt* datums (``m NHN (DHHN2016)``, ``m NN (DHHN12)``, ``m NN (Alt_System)``,
or ``source_silent`` on ``24118355`` *Großrehmühle*), this module follows ``de_pegelonline``
and ``at_ehyd``'s bespoke per-station/product builder pattern rather than a single static
per-product ``SeriesMapping``.

``wassertemperatur`` uses ``PhysicalFacts.quantity = "temperature"`` for dimensional
admission (while the catalogue's ``products.parquet`` records
``observed_property = "water_temperature"``), and ``wasserstand`` uses
``normalized_unit = "cm"`` so ``admission()`` applies the exact ``/ 100`` conversion to
canonical ``"m"``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    EvidenceState,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    known,
    stable_id,
)

from .plugin import PROVIDER_ID as _PROVIDER_ID

PROVIDER_ID = str(_PROVIDER_ID)
NAMESPACE = f"{PROVIDER_ID}.fluesse"

DOWNLOAD_METHODOLOGY_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.download_methodology"
DAILY_TABLE_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.daily_table_witnesses"
SUBDAILY_TABLE_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.subdaily_table_witnesses"
PEGELNULLPUNKT_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station.pegelnullpunkt_definition"
STAMMDATEN_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station.stammdaten_fields"
SERIES_MEANING_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.product.series_meaning_witnesses"

type QuantityKind = Literal["discharge", "stage", "temperature"]
type ThemeName = Literal["abfluss", "wasserstand", "wassertemperatur"]
type ResolutionKind = Literal["daily", "subdaily"]
type DailyStatKind = Literal["mean", "max", "min"]


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """One verified GKD Bayern river product definition."""

    product_id: str
    theme: ThemeName
    resolution: ResolutionKind
    daily_statistic: DailyStatKind | None
    quantity: QuantityKind
    source_unit: str
    normalized_unit: str
    native_coordinate: str
    description: str


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        "discharge_daily_max",
        "abfluss",
        "daily",
        "max",
        "discharge",
        "m3/s",
        "m3/s",
        "abfluss/jahreswerte/Maximum",
        "GKD Bayern daily maximum discharge (/jahreswerte/tabelle Maximum [m³/s])",
    ),
    ProductSpec(
        "discharge_daily_mean",
        "abfluss",
        "daily",
        "mean",
        "discharge",
        "m3/s",
        "m3/s",
        "abfluss/jahreswerte/Mittelwert",
        "GKD Bayern daily mean discharge (/jahreswerte/tabelle Mittelwert [m³/s])",
    ),
    ProductSpec(
        "discharge_daily_min",
        "abfluss",
        "daily",
        "min",
        "discharge",
        "m3/s",
        "m3/s",
        "abfluss/jahreswerte/Minimum",
        "GKD Bayern daily minimum discharge (/jahreswerte/tabelle Minimum [m³/s])",
    ),
    ProductSpec(
        "discharge_subdaily",
        "abfluss",
        "subdaily",
        None,
        "discharge",
        "m3/s",
        "m3/s",
        "abfluss/messwerte/Abfluss",
        "GKD Bayern sub-daily discharge (/messwerte/tabelle Abfluss [m³/s])",
    ),
    ProductSpec(
        "stage_daily_max",
        "wasserstand",
        "daily",
        "max",
        "stage",
        "cm",
        "cm",
        "wasserstand/jahreswerte/Maximum",
        "GKD Bayern daily maximum stage (/jahreswerte/tabelle Maximum [cm])",
    ),
    ProductSpec(
        "stage_daily_mean",
        "wasserstand",
        "daily",
        "mean",
        "stage",
        "cm",
        "cm",
        "wasserstand/jahreswerte/Mittelwert",
        "GKD Bayern daily mean stage (/jahreswerte/tabelle Mittelwert [cm])",
    ),
    ProductSpec(
        "stage_daily_min",
        "wasserstand",
        "daily",
        "min",
        "stage",
        "cm",
        "cm",
        "wasserstand/jahreswerte/Minimum",
        "GKD Bayern daily minimum stage (/jahreswerte/tabelle Minimum [cm])",
    ),
    ProductSpec(
        "stage_subdaily",
        "wasserstand",
        "subdaily",
        None,
        "stage",
        "cm",
        "cm",
        "wasserstand/messwerte/Wasserstand",
        "GKD Bayern sub-daily stage (/messwerte/tabelle Wasserstand [cm])",
    ),
    ProductSpec(
        "temperature_daily_max",
        "wassertemperatur",
        "daily",
        "max",
        "temperature",
        "degC",
        "degC",
        "wassertemperatur/jahreswerte/Maximum",
        "GKD Bayern daily maximum water temperature (/jahreswerte/tabelle Maximum [°C])",
    ),
    ProductSpec(
        "temperature_daily_mean",
        "wassertemperatur",
        "daily",
        "mean",
        "temperature",
        "degC",
        "degC",
        "wassertemperatur/jahreswerte/Wassertemperatur",
        "GKD Bayern daily mean water temperature (/jahreswerte/tabelle Wassertemperatur [°C])",
    ),
    ProductSpec(
        "temperature_daily_min",
        "wassertemperatur",
        "daily",
        "min",
        "temperature",
        "degC",
        "degC",
        "wassertemperatur/jahreswerte/Minimum",
        "GKD Bayern daily minimum water temperature (/jahreswerte/tabelle Minimum [°C])",
    ),
    ProductSpec(
        "temperature_subdaily",
        "wassertemperatur",
        "subdaily",
        None,
        "temperature",
        "degC",
        "degC",
        "wassertemperatur/messwerte/Wassertemperatur",
        "GKD Bayern sub-daily water temperature (/messwerte/tabelle Wassertemperatur [°C])",
    ),
)

PRODUCTS_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


def _vertical_facts(spec: ProductSpec, gauge_zero_unit: str | None) -> tuple[EvidenceFact, EvidenceFact]:
    if spec.theme != "wasserstand":
        return (
            EvidenceFact(state=EvidenceState.NOT_ESTABLISHED),
            EvidenceFact(state=EvidenceState.NOT_ESTABLISHED),
        )
    vertical_reference = known("gauge_zero", PEGELNULLPUNKT_EVIDENCE)
    if gauge_zero_unit:
        vertical_datum = known(gauge_zero_unit, STAMMDATEN_EVIDENCE)
    else:
        vertical_datum = EvidenceFact(
            state=EvidenceState.SOURCE_SILENT,
            evidence=(STAMMDATEN_EVIDENCE, SERIES_MEANING_EVIDENCE),
        )
    return vertical_reference, vertical_datum


def physical_facts(spec: ProductSpec, *, gauge_zero_unit: str | None = None) -> PhysicalFacts:
    """Build verified Step 3 ``PhysicalFacts`` for one ``de_bayern`` product (and optional stage datum)."""
    vertical_reference, vertical_datum = _vertical_facts(spec, gauge_zero_unit)

    if spec.resolution == "daily":
        assert spec.daily_statistic is not None
        temporal_support = (
            known("interval", DOWNLOAD_METHODOLOGY_EVIDENCE)
            if spec.daily_statistic == "mean"
            else EvidenceFact(
                state=EvidenceState.NOT_ESTABLISHED,
                evidence=(DAILY_TABLE_EVIDENCE, SERIES_MEANING_EVIDENCE),
            )
        )
        facts = PhysicalFacts(
            facts_id="unidentified",
            quantity=known(spec.quantity, DOWNLOAD_METHODOLOGY_EVIDENCE),
            source_unit=known(spec.source_unit, DAILY_TABLE_EVIDENCE),
            normalized_unit=spec.normalized_unit,
            frequency=known("P1D", DAILY_TABLE_EVIDENCE),
            statistic=known(spec.daily_statistic, DAILY_TABLE_EVIDENCE),
            temporal_support=temporal_support,
            day_definition=EvidenceFact(
                state=EvidenceState.NOT_ESTABLISHED,
                evidence=(DAILY_TABLE_EVIDENCE, SERIES_MEANING_EVIDENCE),
            ),
            timestamp_anchor=EvidenceFact(
                state=EvidenceState.NOT_ESTABLISHED,
                evidence=(DAILY_TABLE_EVIDENCE, SERIES_MEANING_EVIDENCE),
            ),
            time_zone=EvidenceFact(
                state=EvidenceState.NOT_ESTABLISHED,
                evidence=(DAILY_TABLE_EVIDENCE, SERIES_MEANING_EVIDENCE),
            ),
            vertical_reference=vertical_reference,
            vertical_datum=vertical_datum,
            clipping_axis=ClippingAxis.CALENDAR_DATE,
            label_time=None,
        )
    else:
        if spec.theme in {"wasserstand", "wassertemperatur"}:
            statistic = known("mean", DOWNLOAD_METHODOLOGY_EVIDENCE)
        else:
            statistic = EvidenceFact(
                state=EvidenceState.SOURCE_SILENT,
                evidence=(DOWNLOAD_METHODOLOGY_EVIDENCE, SERIES_MEANING_EVIDENCE),
            )
        facts = PhysicalFacts(
            facts_id="unidentified",
            quantity=known(spec.quantity, DOWNLOAD_METHODOLOGY_EVIDENCE),
            source_unit=known(spec.source_unit, SUBDAILY_TABLE_EVIDENCE),
            normalized_unit=spec.normalized_unit,
            frequency=EvidenceFact(
                state=EvidenceState.NOT_ESTABLISHED,
                evidence=(DOWNLOAD_METHODOLOGY_EVIDENCE, SUBDAILY_TABLE_EVIDENCE),
            ),
            statistic=statistic,
            temporal_support=EvidenceFact(
                state=EvidenceState.NOT_ESTABLISHED,
                evidence=(SUBDAILY_TABLE_EVIDENCE, SERIES_MEANING_EVIDENCE),
            ),
            day_definition=EvidenceFact(
                state=EvidenceState.NOT_ESTABLISHED,
                evidence=(SUBDAILY_TABLE_EVIDENCE, SERIES_MEANING_EVIDENCE),
            ),
            timestamp_anchor=EvidenceFact(
                state=EvidenceState.NOT_ESTABLISHED,
                evidence=(SUBDAILY_TABLE_EVIDENCE, SERIES_MEANING_EVIDENCE),
            ),
            time_zone=EvidenceFact(
                state=EvidenceState.NOT_ESTABLISHED,
                evidence=(SUBDAILY_TABLE_EVIDENCE, SERIES_MEANING_EVIDENCE),
            ),
            vertical_reference=vertical_reference,
            vertical_datum=vertical_datum,
            clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
            label_time=None,
        )

    return facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})


def source_identity(
    spec: ProductSpec,
    *,
    origin: Literal["catalogue", "response", "mapping"] = "catalogue",
) -> SourceIdentity:
    """Build the canonical ``SourceIdentity`` for one GKD Bayern product."""
    table_evidence = DAILY_TABLE_EVIDENCE if spec.resolution == "daily" else SUBDAILY_TABLE_EVIDENCE
    return SourceIdentity(
        namespace=NAMESPACE,
        published_id=spec.native_coordinate,
        description=spec.description,
        origin=origin,
        evidence=(DOWNLOAD_METHODOLOGY_EVIDENCE, table_evidence),
    )


def source_series(
    station_id: str,
    product_id: str,
    *,
    gauge_zero_unit: str | None = None,
    origin: Literal["catalogue", "response", "mapping"] = "catalogue",
) -> SourceSeries:
    """Build a ``SourceSeries`` for one ``de_bayern`` ``(station_id, product_id)`` pair."""
    if not station_id.strip():
        raise FatalContractError(f"{PROVIDER_ID} source series requires a nonblank station identifier")
    spec = PRODUCTS_BY_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product_id: {product_id!r}")
    ident = source_identity(spec, origin=origin)
    facts = physical_facts(spec, gauge_zero_unit=gauge_zero_unit)
    series_id = stable_id(PROVIDER_ID, station_id, ident.namespace, ident.published_id)
    return SourceSeries(
        series_id=series_id,
        provider_id=PROVIDER_ID,
        station_id=station_id,
        product_id=product_id,
        identity=ident,
        facts=(facts,),
    )


__all__ = [
    "DAILY_TABLE_EVIDENCE",
    "DOWNLOAD_METHODOLOGY_EVIDENCE",
    "NAMESPACE",
    "PEGELNULLPUNKT_EVIDENCE",
    "PRODUCTS_BY_ID",
    "PRODUCT_SPECS",
    "PROVIDER_ID",
    "SERIES_MEANING_EVIDENCE",
    "STAMMDATEN_EVIDENCE",
    "SUBDAILY_TABLE_EVIDENCE",
    "ProductSpec",
    "physical_facts",
    "source_identity",
    "source_series",
]
