"""Published Belgium (Flanders) Waterinfo HIC (``be_hic``) KiWIS series identities and physical facts."""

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
KIWIS_URL = "https://hicws.vlaanderen.be/KiWIS/KiWIS"
_ASSOCIATION_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.kiwis_tslist"
_FIELD_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.fields"
_TEMPORAL_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.temporal_semantics"
_VERTICAL_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.stage_vertical_reference"


@dataclass(frozen=True, slots=True)
class ProductSpec:
    """Native KiWIS mapping and verified physical contract for one HIC public Table 2 hydrological product."""

    product_id: str
    family: Literal["discharge", "stage", "stage_tidal", "water_temperature"]
    group_ids: tuple[str, ...]
    parametertype_name: str
    stationparameter_names: tuple[str, ...]
    native_id: str
    quantity: Literal["discharge", "stage", "temperature"]
    source_unit: str
    normalized_unit: str
    frequency: Literal["PT10M", "PT1H", "P1D"] | None
    statistic: Literal["mean", "max", "min"] | None
    is_cmdtide: bool = False

    def series_mapping(self, *, published_id: str | None = None) -> SeriesMapping:
        """Build verified Step 3 source mapping with empirically established temporal and vertical semantics."""
        is_stage = self.quantity == "stage"
        temporal_support: Literal["interval"] | None = None
        timestamp_anchor: Literal["start", "end"] | None = None
        day_definition: str | None = None
        label_time: str | None = None
        if self.frequency == "P1D":
            temporal_support = "interval"
            timestamp_anchor = "start"
            day_definition = "+01:00"
            label_time = "00:00"
        elif self.frequency == "PT1H":
            temporal_support = "interval"
            timestamp_anchor = "end"
        evidence_parts = [_ASSOCIATION_EVIDENCE]
        if temporal_support is not None:
            evidence_parts.append(_TEMPORAL_EVIDENCE)
        if is_stage:
            evidence_parts.append(_VERTICAL_EVIDENCE)
        return SeriesMapping(
            namespace=KIWIS_NAMESPACE,
            published_id=published_id or self.native_id,
            quantity=self.quantity,
            source_unit=self.source_unit,
            normalized_unit=self.normalized_unit,
            frequency=self.frequency,
            statistic=self.statistic,
            time_zone="+01:00",
            evidence=tuple(evidence_parts),
            identity_evidence=(_FIELD_EVIDENCE,),
            temporal_support=temporal_support,
            day_definition=day_definition,
            timestamp_anchor=timestamp_anchor,
            vertical_reference="above_sea_level" if is_stage else None,
            vertical_datum="TAW" if is_stage else None,
            label_time=label_time,
        )


PRODUCT_SPECS: tuple[ProductSpec, ...] = (
    ProductSpec(
        product_id="discharge_daily_mean",
        family="discharge",
        group_ids=("156169", "260592"),
        parametertype_name="Q",
        stationparameter_names=("Q",),
        native_id="DagGem",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
    ),
    ProductSpec(
        product_id="discharge_hourly_mean",
        family="discharge",
        group_ids=("156171",),
        parametertype_name="Q",
        stationparameter_names=("Q",),
        native_id="60Gem",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency="PT1H",
        statistic="mean",
    ),
    ProductSpec(
        product_id="discharge_high_resolution",
        family="discharge",
        group_ids=("156170",),
        parametertype_name="Q",
        stationparameter_names=("Q", "Q_uitHstuwen"),
        native_id="Pv",
        quantity="discharge",
        source_unit="m³/s",
        normalized_unit="m3/s",
        frequency=None,
        statistic=None,
    ),
    ProductSpec(
        product_id="stage_daily_mean",
        family="stage",
        group_ids=("156162",),
        parametertype_name="H",
        stationparameter_names=("H",),
        native_id="DagGem",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency="P1D",
        statistic="mean",
    ),
    ProductSpec(
        product_id="stage_hourly_mean",
        family="stage",
        group_ids=("156164",),
        parametertype_name="H",
        stationparameter_names=("H",),
        native_id="60Gem",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency="PT1H",
        statistic="mean",
    ),
    ProductSpec(
        product_id="stage_high_resolution",
        family="stage",
        group_ids=("156163",),
        parametertype_name="H",
        stationparameter_names=("H",),
        native_id="Pv",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency=None,
        statistic=None,
    ),
    ProductSpec(
        product_id="stage_tidal_10min",
        family="stage_tidal",
        group_ids=("156163",),
        parametertype_name="W",
        stationparameter_names=("W",),
        native_id="Pv.10",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency="PT10M",
        statistic=None,
    ),
    ProductSpec(
        product_id="stage_tidal_high_low",
        family="stage_tidal",
        group_ids=("156165",),
        parametertype_name="W",
        stationparameter_names=("W",),
        native_id="Pv.HWLW",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency=None,
        statistic=None,
        is_cmdtide=True,
    ),
    ProductSpec(
        product_id="stage_tidal_high",
        family="stage_tidal",
        group_ids=("510205",),
        parametertype_name="W",
        stationparameter_names=("W",),
        native_id="Pv.HW",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency=None,
        statistic="max",
        is_cmdtide=True,
    ),
    ProductSpec(
        product_id="stage_tidal_low",
        family="stage_tidal",
        group_ids=("510207",),
        parametertype_name="W",
        stationparameter_names=("W",),
        native_id="Pv.LW",
        quantity="stage",
        source_unit="m",
        normalized_unit="m",
        frequency=None,
        statistic="min",
        is_cmdtide=True,
    ),
    ProductSpec(
        product_id="water_temperature_high_resolution",
        family="water_temperature",
        group_ids=("156200",),
        parametertype_name="WT",
        stationparameter_names=("WT",),
        native_id="Pv",
        quantity="temperature",
        source_unit="°C",
        normalized_unit="degC",
        frequency=None,
        statistic=None,
    ),
)

PRODUCT_BY_ID: dict[str, ProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}
SPEC_BY_ROUTE_KEY: dict[tuple[str, str, str], ProductSpec] = {
    (spec.parametertype_name, param_name, spec.native_id): spec
    for spec in PRODUCT_SPECS
    for param_name in spec.stationparameter_names
}


def validate_station_id(station_id: str) -> str:
    """Validate an HIC ``station_no`` identifier cleanly before HTTP parameterization."""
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
    """Return cached canonical PhysicalFacts for one HIC product."""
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
            native_id=spec.native_id,
            facts=physical_facts(spec.product_id),
        )
        for spec in sorted(PRODUCT_SPECS, key=lambda item: item.product_id)
    ]


def describe_associations(associations: pl.DataFrame) -> SourceDescriptions:
    """Emit concrete ``KiWIS.ts_id`` source descriptions for every available station-product pair."""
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
                native_coordinate=spec.native_id,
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
