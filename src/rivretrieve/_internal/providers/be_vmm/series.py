"""Published Belgium (Flanders) Waterinfo VMM (`be_vmm`) KiWIS series identities and physical facts.

Step 3 establishes full physical meaning across VMM's 73-product observed hydrological ladder
on ``datasource=1`` (``Q``/``Qhis`` river discharge, ``H``/``Hopw``/``Hafw`` river stage
including ``O.Hist.DagGem`` and ``O.Hist.60`` historical series, and ``WT``/``Tw`` water
temperature):

- Fixed CET ``+01:00`` ``time_zone`` across all 73 products (queried monotonically via KiWIS
  ``timezone=UTC`` and losslessly re-expressed in ``+01:00``):
  - Regular ``DagGem``/``DagMin``/``DagMax`` (``P1D``), ``Maand*`` (``P1M``), ``KalJaar*``
    (``P1Y`` calendar year), and ``HydJaar*`` (``P1Y`` hydrological year anchored Oct 1) emit
    ``23:00:00Z`` (= ``00:00:00+01:00``) interval-start timestamps. Daily products declare
    ``day_definition="+01:00"``, ``label_time="00:00"``, and ``ClippingAxis.CALENDAR_DATE``.
  - Historical daily stage ``O.Hist.DagGem`` (64 ``HIS_*`` stations) emits ``00:00:00Z``
    (= ``01:00:00+01:00``) year-round (verified across 3,490 rows 1972–1981 on ``HIS_L_134``
    and ``HIS_L_10-2``), so it declares ``label_time="01:00"``, ``day_definition=None``,
    and ``timestamp_anchor=None``.
  - Sub-daily ``Pv.15`` (``PT15M``) and hourly ``P.60`` / ``O.Hist.60`` (``PT1H``) carry
    explicit source cadence without inferring a statistic beyond VMM's ``cmd*`` type.
- Stage vertical reference:
  - ``15m.Cmd.Pv.RelAbs`` stores gauge-zero-relative depth in ``Value`` and ``m TAW`` in
    ``Absolute Value``; ``be_vmm`` reads ``Absolute Value`` for ``*.RelAbs`` series and
    ``Value`` for ``*.Abs`` series.
  - Because ``ARW_MPS`` / ``ARW_EC*`` water-quality ``stage_15min`` stations lack a surveyed
    TAW datum (``station_gauge_datum=0.0``, ``station_gauge_datum_unit="---"``) and historical
    ``O.Hist.*`` series have unverified datum provenance, ``stage*_15min`` and
    ``stage_historical_*`` leave ``vertical_reference=None`` and ``vertical_datum=None``.
  - Aggregated ``.Abs`` stage products (``hourly``, ``daily_*``, ``monthly_*``, ``yearly_*``,
    ``hydrological_yearly_*``) set ``vertical_reference="above_sea_level"`` with
    ``vertical_datum=None`` (because ``station_gauge_datum_unit`` is blank/``"---"`` on
    provincial and cooperation stations).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import Literal

import polars as pl

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_series import SeriesMapping
from rivretrieve._internal.source_series import PhysicalFacts, SourceIdentity, SourceSeries, stable_id

from .plugin import PROVIDER_ID

KIWIS_NAMESPACE = "KiWIS.ts_id"
KIWIS_URL = "https://download.waterinfo.be/tsmdownload/KiWIS/KiWIS"
_ASSOCIATION_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.kiwis_tslist"
_FIELD_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.fields"
_TEMPORAL_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.temporal_semantics"
_VERTICAL_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.stage_vertical_reference"

type FamilyName = Literal[
    "discharge",
    "stage",
    "stage_upstream",
    "stage_downstream",
    "water_temperature",
]
type FrequencyLiteral = Literal["PT15M", "PT1H", "P1D", "P1M", "P1Y"]
type StatisticLiteral = Literal["mean", "min", "max"]


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """Native KiWIS mapping and verified physical contract for one VMM Waterinfo product."""

    product_id: str
    family: FamilyName
    parametertype_name: Literal["Q", "H", "WT"]
    stationparameter_names: tuple[str, ...]
    native_id: str
    allowed_shortnames: tuple[str, ...]
    quantity: Literal["discharge", "stage", "temperature"]
    source_unit: str
    normalized_unit: str
    frequency: FrequencyLiteral
    statistic: StatisticLiteral | None
    is_historical_daily_utc_midnight: bool = False
    reads_absolute_value_column: bool = False
    vertical_reference: Literal["above_sea_level"] | None = None

    def shortname_rank(self, ts_shortname: str) -> int | None:
        """Return priority index for ``ts_shortname`` (lower is preferred), or ``None`` if disallowed."""
        try:
            return self.allowed_shortnames.index(ts_shortname)
        except ValueError:
            return None

    def series_mapping(self, *, published_id: str | None = None) -> SeriesMapping:
        """Build verified Step 3 source mapping across temporal, vertical, and unit dimensions."""
        is_subdaily = self.frequency in {"PT15M", "PT1H"}
        is_daily = self.frequency == "P1D"
        is_aggregate = not is_subdaily
        evidence = (
            (_ASSOCIATION_EVIDENCE, _TEMPORAL_EVIDENCE, _VERTICAL_EVIDENCE)
            if self.quantity == "stage"
            else (_ASSOCIATION_EVIDENCE, _TEMPORAL_EVIDENCE)
        )
        if self.is_historical_daily_utc_midnight:
            temporal_support: Literal["interval"] | None = "interval"
            timestamp_anchor: Literal["start"] | None = None
            day_definition: str | None = None
            label_time: str | None = "01:00"
        elif is_aggregate:
            temporal_support = "interval"
            timestamp_anchor = "start"
            day_definition = "+01:00" if is_daily else None
            label_time = "00:00"
        else:
            temporal_support = None
            timestamp_anchor = None
            day_definition = None
            label_time = None

        return SeriesMapping(
            namespace=KIWIS_NAMESPACE,
            published_id=published_id or self.native_id,
            quantity=self.quantity,
            source_unit=self.source_unit,
            normalized_unit=self.normalized_unit,
            frequency=self.frequency,
            statistic=self.statistic,
            time_zone="+01:00",
            evidence=evidence,
            identity_evidence=(_FIELD_EVIDENCE,),
            temporal_support=temporal_support,
            day_definition=day_definition,
            timestamp_anchor=timestamp_anchor,
            vertical_reference=self.vertical_reference,
            vertical_datum=None,
            label_time=label_time,
        )


def _build_product_specs() -> tuple[ProductSpec, ...]:
    specs: list[ProductSpec] = []

    # 1. River Discharge (Q + Qhis, 0 station overlap -> 15 products)
    q_params = ("Q", "Qhis")
    q_defs: tuple[tuple[str, str, tuple[str, ...], FrequencyLiteral, StatisticLiteral | None], ...] = (
        ("15min", "Pv.15", ("15m.Cmd.Pv.RunOff",), "PT15M", None),
        ("hourly", "P.60", ("h.Cmd", "h.Cmd.P", "h.Cmd.P.RunOff"), "PT1H", None),
        ("historical_hourly", "O.Hist.60", ("h.Cmd.O.Hist",), "PT1H", None),
        ("daily_mean", "DagGem", ("Day.Mean",), "P1D", "mean"),
        ("daily_min", "DagMin", ("Day.Min",), "P1D", "min"),
        ("daily_max", "DagMax", ("Day.Max",), "P1D", "max"),
        ("monthly_mean", "MaandGem", ("Month.Mean",), "P1M", "mean"),
        ("monthly_min", "MaandMin", ("Month.Min",), "P1M", "min"),
        ("monthly_max", "MaandMax", ("Month.Max",), "P1M", "max"),
        ("yearly_mean", "KalJaarGem", ("Year.Mean",), "P1Y", "mean"),
        ("yearly_min", "KalJaarMin", ("Year.Min",), "P1Y", "min"),
        ("yearly_max", "KalJaarMax", ("Year.Max",), "P1Y", "max"),
        ("hydrological_yearly_mean", "HydJaarGem", ("HYear.Mean",), "P1Y", "mean"),
        ("hydrological_yearly_min", "HydJaarMin", ("HYear.Min",), "P1Y", "min"),
        ("hydrological_yearly_max", "HydJaarMax", ("HYear.Max",), "P1Y", "max"),
    )
    for suffix, ts_name, shortnames, freq, stat in q_defs:
        specs.append(
            ProductSpec(
                product_id=f"discharge_{suffix}",
                family="discharge",
                parametertype_name="Q",
                stationparameter_names=q_params,
                native_id=ts_name,
                allowed_shortnames=shortnames,
                quantity="discharge",
                source_unit="m³/s",
                normalized_unit="m3/s",
                frequency=freq,
                statistic=stat,
            )
        )

    # 2. River Stage: main H (16 products), upstream Hopw (14 products), downstream Hafw (14 products)
    stage_common_defs: tuple[
        tuple[
            str,
            str,
            tuple[str, ...],
            FrequencyLiteral,
            StatisticLiteral | None,
            bool,
            Literal["above_sea_level"] | None,
        ],
        ...,
    ] = (
        ("15min", "Pv.15", ("15m.Cmd.Pv.RelAbs", "15m.Cmd.Pv.Abs"), "PT15M", None, True, None),
        ("hourly", "P.60", ("h.Cmd.Abs", "60m.Cmd.Abs"), "PT1H", None, False, "above_sea_level"),
        ("daily_mean", "DagGem", ("Day.Mean.Abs",), "P1D", "mean", False, "above_sea_level"),
        ("daily_min", "DagMin", ("Day.Min.Abs",), "P1D", "min", False, "above_sea_level"),
        ("daily_max", "DagMax", ("Day.Max.Abs", "Day.Max"), "P1D", "max", False, "above_sea_level"),
        ("monthly_mean", "MaandGem", ("Month.Mean.Abs",), "P1M", "mean", False, "above_sea_level"),
        ("monthly_min", "MaandMin", ("Month.Min.Abs",), "P1M", "min", False, "above_sea_level"),
        ("monthly_max", "MaandMax", ("Month.Max.Abs",), "P1M", "max", False, "above_sea_level"),
        ("yearly_mean", "KalJaarGem", ("Year.Mean.Abs",), "P1Y", "mean", False, "above_sea_level"),
        ("yearly_min", "KalJaarMin", ("Year.Min.Abs",), "P1Y", "min", False, "above_sea_level"),
        ("yearly_max", "KalJaarMax", ("Year.Max.Abs",), "P1Y", "max", False, "above_sea_level"),
        ("hydrological_yearly_mean", "HydJaarGem", ("HYear.Mean.Abs",), "P1Y", "mean", False, "above_sea_level"),
        ("hydrological_yearly_min", "HydJaarMin", ("HYear.Min.Abs",), "P1Y", "min", False, "above_sea_level"),
        ("hydrological_yearly_max", "HydJaarMax", ("HYear.Max.Abs",), "P1Y", "max", False, "above_sea_level"),
    )
    stage_families: tuple[tuple[FamilyName, str, str], ...] = (
        ("stage", "stage", "H"),
        ("stage_upstream", "stage_upstream", "Hopw"),
        ("stage_downstream", "stage_downstream", "Hafw"),
    )
    for family, prefix, sp_name in stage_families:
        for suffix, ts_name, shortnames, freq, stat, reads_abs, vref in stage_common_defs:
            specs.append(
                ProductSpec(
                    product_id=f"{prefix}_{suffix}",
                    family=family,
                    parametertype_name="H",
                    stationparameter_names=(sp_name,),
                    native_id=ts_name,
                    allowed_shortnames=shortnames,
                    quantity="stage",
                    source_unit="m",
                    normalized_unit="m",
                    frequency=freq,
                    statistic=stat,
                    reads_absolute_value_column=reads_abs,
                    vertical_reference=vref,
                )
            )
    # Historical main stage products (H only)
    specs.append(
        ProductSpec(
            product_id="stage_historical_hourly",
            family="stage",
            parametertype_name="H",
            stationparameter_names=("H",),
            native_id="O.Hist.60",
            allowed_shortnames=("h.Cmd.O.Hist", "60m.Cmd.O.Hist"),
            quantity="stage",
            source_unit="m",
            normalized_unit="m",
            frequency="PT1H",
            statistic=None,
            vertical_reference=None,
        )
    )
    specs.append(
        ProductSpec(
            product_id="stage_historical_daily_mean",
            family="stage",
            parametertype_name="H",
            stationparameter_names=("H",),
            native_id="O.Hist.DagGem",
            allowed_shortnames=("Day.Cmd.His.O",),
            quantity="stage",
            source_unit="m",
            normalized_unit="m",
            frequency="P1D",
            statistic="mean",
            is_historical_daily_utc_midnight=True,
            vertical_reference=None,
        )
    )

    # 3. Water Temperature (WT / Tw -> 14 products)
    wt_defs: tuple[tuple[str, str, tuple[str, ...], FrequencyLiteral, StatisticLiteral | None], ...] = (
        ("15min", "Pv.15", ("15m.Cmd.Pv",), "PT15M", None),
        ("hourly", "P.60", ("h.Cmd",), "PT1H", None),
        ("daily_mean", "DagGem", ("Day.Mean",), "P1D", "mean"),
        ("daily_min", "DagMin", ("Day.Min",), "P1D", "min"),
        ("daily_max", "DagMax", ("Day.Max",), "P1D", "max"),
        ("monthly_mean", "MaandGem", ("Month.Mean",), "P1M", "mean"),
        ("monthly_min", "MaandMin", ("Month.Min",), "P1M", "min"),
        ("monthly_max", "MaandMax", ("Month.Max",), "P1M", "max"),
        ("yearly_mean", "KalJaarGem", ("Year.Mean",), "P1Y", "mean"),
        ("yearly_min", "KalJaarMin", ("Year.Min",), "P1Y", "min"),
        ("yearly_max", "KalJaarMax", ("Year.Max",), "P1Y", "max"),
        ("hydrological_yearly_mean", "HydJaarGem", ("HYear.Mean",), "P1Y", "mean"),
        ("hydrological_yearly_min", "HydJaarMin", ("HYear.Min",), "P1Y", "min"),
        ("hydrological_yearly_max", "HydJaarMax", ("HYear.Max",), "P1Y", "max"),
    )
    for suffix, ts_name, shortnames, freq, stat in wt_defs:
        specs.append(
            ProductSpec(
                product_id=f"water_temperature_{suffix}",
                family="water_temperature",
                parametertype_name="WT",
                stationparameter_names=("Tw",),
                native_id=ts_name,
                allowed_shortnames=shortnames,
                quantity="temperature",
                source_unit="°C",
                normalized_unit="degC",
                frequency=freq,
                statistic=stat,
            )
        )

    return tuple(specs)


PRODUCT_SPECS: tuple[ProductSpec, ...] = _build_product_specs()
PRODUCT_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}
SPEC_BY_ROUTE_KEY: dict[tuple[str, str, str], ProductSpec] = {
    (spec.parametertype_name, param_name, spec.native_id): spec
    for spec in PRODUCT_SPECS
    for param_name in spec.stationparameter_names
}


def validate_station_id(station_id: str) -> str:
    """Validate a VMM ``station_no`` identifier cleanly before HTTP parameterization."""
    if (
        not isinstance(station_id, str)
        or not station_id
        or not station_id.isascii()
        or station_id.strip() != station_id
        or any(ch in "/?#" or ch.isspace() for ch in station_id)
    ):
        raise FatalContractError(f"{PROVIDER_ID} station_id must be a canonical non-blank identifier: {station_id!r}")
    return station_id


def validate_ts_id(ts_id: str) -> str:
    """Validate a KiWIS positive integer ``ts_id`` identifier string."""
    if not isinstance(ts_id, str) or not ts_id or not ts_id.isascii() or not ts_id.isdigit() or int(ts_id) <= 0:
        raise FatalContractError(f"{PROVIDER_ID} KiWIS ts_id must be a positive ASCII digit string: {ts_id!r}")
    return ts_id


@cache
def physical_facts(product_id: str) -> PhysicalFacts:
    """Return cached canonical PhysicalFacts for one VMM product."""
    spec = PRODUCT_BY_ID.get(product_id)
    if spec is None:
        raise FatalContractError(f"Unsupported {PROVIDER_ID} product {product_id!r}")
    return spec.series_mapping().physical_facts()


def source_series(
    station_id: str,
    product_id: str,
    *,
    ts_id: str,
    origin: Literal["catalogue", "mapping", "response"] = "response",
) -> SourceSeries:
    """Build one concrete ``SourceSeries`` matching packaged ``source_series.parquet`` identities and facts."""
    validate_station_id(station_id)
    validate_ts_id(ts_id)
    fact = physical_facts(product_id)
    return SourceSeries(
        series_id=stable_id(str(PROVIDER_ID), station_id, KIWIS_NAMESPACE, ts_id),
        provider_id=str(PROVIDER_ID),
        station_id=station_id,
        product_id=product_id,
        identity=SourceIdentity(
            namespace=KIWIS_NAMESPACE,
            published_id=ts_id,
            origin=origin,
            evidence=(_ASSOCIATION_EVIDENCE,),
        ),
        variant=ts_id,
        facts=(fact,),
    )


def catalogue_product_rows() -> list[dict[str, object]]:
    """Build deterministic product catalogue rows matching ``PRODUCT_CATALOG_SCHEMA``."""
    return [
        product_row(
            provider_id=str(PROVIDER_ID),
            product_id=spec.product_id,
            native_id=f"{spec.stationparameter_names[0]}:{spec.native_id}",
            facts=physical_facts(spec.product_id),
        )
        for spec in sorted(PRODUCT_SPECS, key=lambda item: item.product_id)
    ]


def describe_associations(associations: pl.DataFrame) -> SourceDescriptions:
    """Emit concrete ``KiWIS.ts_id`` source descriptions for every listed station-product pair."""
    ordered = associations.filter(pl.col("available")).sort("station_id", "product_id")
    seen_pairs: set[tuple[str, str]] = set()
    descriptions: list[SourceDescription] = []
    for station_id, product_id, ts_id, ts_name in ordered.select(
        "station_id", "product_id", "ts_id", "ts_name"
    ).iter_rows():
        pair = (str(station_id), str(product_id))
        if pair in seen_pairs:
            raise FatalContractError(f"Duplicate {PROVIDER_ID} association for {pair!r}")
        seen_pairs.add(pair)
        spec = PRODUCT_BY_ID.get(str(product_id))
        if spec is None:
            raise FatalContractError(f"Unsupported {PROVIDER_ID} product {product_id!r}")
        if str(ts_name) != spec.native_id:
            raise FatalContractError(f"{PROVIDER_ID} ts_name {ts_name!r} disagrees with {spec.native_id!r}")
        ts_id_str = validate_ts_id(str(ts_id))
        mapping = spec.series_mapping(published_id=ts_id_str)
        descriptions.append(
            SourceDescription(
                product_id=spec.product_id,
                station_id=str(station_id),
                native_coordinate=f"{spec.stationparameter_names[0]}:{spec.native_id}",
                identity=SourceIdentity(
                    namespace=mapping.namespace,
                    published_id=ts_id_str,
                    origin="catalogue",
                    evidence=(_ASSOCIATION_EVIDENCE,),
                ),
                variant=ts_id_str,
                facts=(physical_facts(spec.product_id),),
            )
        )
    return SourceDescriptions(provider_id=str(PROVIDER_ID), descriptions=tuple(descriptions))
