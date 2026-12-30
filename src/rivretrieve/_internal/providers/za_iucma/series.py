"""South Africa (Inkomati-Usuthu) IUCMA Water DSS (`za_iucma`) series identity and physical facts.

Kept free of network, filesystem, and catalogue-builder I/O so offline catalogue
generation, private source certification, and live WaterDSSWeb retrieval share
one deterministic contract across the three admitted discharge series families:

- ``discharge_12min_dws`` (variant ``dws_realtime``): 12-minute instantaneous
  river discharge (``m^3/s``) from DWS near-real-time telemetry (40 gauges,
  ``2025-06-01`` onward).
- ``discharge_12min_zednet`` (variant ``zednet_realtime``): 12-minute
  instantaneous river discharge (``m^3/s``) from IUCMA Zednet logger telemetry
  (31 gauges, ``2025-08-01`` onward). Kept strictly separate from DWS Real-time
  because the 23 shared stations run independent sensor/rating pipelines with
  divergent readings.
- ``discharge_daily_merged`` (variant ``merged_daily``): daily mean river
  discharge (``m^3/s``) from WaterDSSWeb's ``MergedTS / Flow`` branch (29
  populated gauges; 19 reach back to ``1990-01-01`` or ``1999-09-01``), which
  splices historical DWS verified daily mean discharge (``D AVG F/R``) with
  post-Apr/May 2026 trapezoidal ``[00:00, 24:00]`` SAST daily means of Zednet
  12-minute telemetry. Because the historical DWS segment's day definition is
  not stated by DWS documentation, ``day_definition`` and ``timestamp_anchor``
  remain unestablished while ``label_time="00:00"`` and ``time_zone="+02:00"``
  are established.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache, lru_cache
from typing import Literal

import polars as pl

from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    known,
    stable_id,
)

from .plugin import PROVIDER_ID as _PROVIDER_ID

PROVIDER_ID = str(_PROVIDER_ID)

DWS_REALTIME_NAMESPACE = f"{PROVIDER_ID}.waterdss.dws_realtime"
ZEDNET_REALTIME_NAMESPACE = f"{PROVIDER_ID}.waterdss.zednet_realtime"
MERGED_DAILY_NAMESPACE = f"{PROVIDER_ID}.waterdss.merged_daily"

_CATALOGUE_SERIES_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.station_product.jstree_links"
_SERIES_MEANING_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.physical_meaning"
_TEMPORAL_EVIDENCE = f"catalogue:{PROVIDER_ID}:source.series.temporal_semantics"


@dataclass(frozen=True, slots=True)
class ZaIucmaProductSpec:
    """Verified WaterDSSWeb v2 product specification."""

    product_id: Literal["discharge_12min_dws", "discharge_12min_zednet", "discharge_daily_merged"]
    variant: Literal["dws_realtime", "zednet_realtime", "merged_daily"]
    namespace: str
    jstree_prefix: str
    native_id: str
    source_unit: Literal["m^3/s"]
    normalized_unit: Literal["m3/s"]
    frequency: Literal["PT12M", "P1D"]
    statistic: Literal["instantaneous", "mean"]
    temporal_support: Literal["instant", "interval"]
    timestamp_anchor: Literal["measurement_time"] | None
    label_time: Literal["00:00"] | None
    clipping_axis: ClippingAxis
    uuid_col: str
    catalogue_description: str


PRODUCT_SPECS: tuple[ZaIucmaProductSpec, ...] = (
    ZaIucmaProductSpec(
        product_id="discharge_12min_dws",
        variant="dws_realtime",
        namespace=DWS_REALTIME_NAMESPACE,
        jstree_prefix="DWS Real-time / Flows /",
        native_id="DWS Real-time/Flows:Discharge",
        source_unit="m^3/s",
        normalized_unit="m3/s",
        frequency="PT12M",
        statistic="instantaneous",
        temporal_support="instant",
        timestamp_anchor="measurement_time",
        label_time=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        uuid_col="dws_realtime_uuid",
        catalogue_description="IUCMA Water DSS DWS Real-time 12-minute instantaneous river discharge (m^3/s)",
    ),
    ZaIucmaProductSpec(
        product_id="discharge_12min_zednet",
        variant="zednet_realtime",
        namespace=ZEDNET_REALTIME_NAMESPACE,
        jstree_prefix="Zednet Real-time / Flows /",
        native_id="Zednet Real-time/Flows:Discharge",
        source_unit="m^3/s",
        normalized_unit="m3/s",
        frequency="PT12M",
        statistic="instantaneous",
        temporal_support="instant",
        timestamp_anchor="measurement_time",
        label_time=None,
        clipping_axis=ClippingAxis.SOURCE_TIMESTAMP,
        uuid_col="zednet_realtime_uuid",
        catalogue_description="IUCMA Water DSS Zednet Real-time 12-minute instantaneous river discharge (m^3/s)",
    ),
    ZaIucmaProductSpec(
        product_id="discharge_daily_merged",
        variant="merged_daily",
        namespace=MERGED_DAILY_NAMESPACE,
        jstree_prefix="MergedTS / Flow /",
        native_id="MergedTS/Flow:Discharge",
        source_unit="m^3/s",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        temporal_support="interval",
        timestamp_anchor=None,
        label_time="00:00",
        clipping_axis=ClippingAxis.CALENDAR_DATE,
        uuid_col="merged_daily_uuid",
        catalogue_description=(
            "IUCMA Water DSS MergedTS/Flow daily mean river discharge (m^3/s), splicing "
            "historical DWS verified daily means with post-Apr/May 2026 Zednet daily means"
        ),
    ),
)

PRODUCT_SPEC_BY_ID: dict[str, ZaIucmaProductSpec] = {spec.product_id: spec for spec in PRODUCT_SPECS}


def get_product_spec(product_id: str) -> ZaIucmaProductSpec:
    """Return the verified product specification for ``product_id``."""
    try:
        return PRODUCT_SPEC_BY_ID[product_id]
    except KeyError as exc:
        raise FatalContractError(f"{PROVIDER_ID} unknown product_id: {product_id!r}") from exc


@cache
def physical_facts(product_id: str) -> PhysicalFacts:
    """Return memoized ``PhysicalFacts`` for one admitted ``za_iucma`` product."""
    spec = get_product_spec(product_id)
    facts_id = stable_id(
        PROVIDER_ID,
        spec.product_id,
        spec.variant,
        spec.source_unit,
        spec.frequency,
        spec.statistic,
    )
    return PhysicalFacts(
        facts_id=facts_id,
        quantity=known("discharge", _SERIES_MEANING_EVIDENCE),
        source_unit=known(spec.source_unit, _SERIES_MEANING_EVIDENCE),
        normalized_unit=spec.normalized_unit,
        frequency=known(spec.frequency, _SERIES_MEANING_EVIDENCE),
        statistic=known(spec.statistic, _SERIES_MEANING_EVIDENCE),
        temporal_support=known(spec.temporal_support, _TEMPORAL_EVIDENCE),
        day_definition=EvidenceFact(),
        timestamp_anchor=(
            known(spec.timestamp_anchor, _TEMPORAL_EVIDENCE) if spec.timestamp_anchor is not None else EvidenceFact()
        ),
        time_zone=known("+02:00", _TEMPORAL_EVIDENCE),
        vertical_reference=EvidenceFact(),
        vertical_datum=EvidenceFact(),
        clipping_axis=spec.clipping_axis,
        label_time=spec.label_time,
    )


@lru_cache(maxsize=512)
def source_series(
    station_id: str,
    product_id: str,
    timeseries_id: str,
    *,
    origin: Literal["catalogue", "response", "mapping"] = "mapping",
) -> SourceSeries:
    """Construct the concrete ``SourceSeries`` for one station/product/UUID triple."""
    spec = get_product_spec(product_id)
    ts_uuid = timeseries_id.lower()
    series_id = stable_id(PROVIDER_ID, station_id, spec.namespace, ts_uuid)
    return SourceSeries(
        series_id=series_id,
        provider_id=PROVIDER_ID,
        station_id=station_id,
        product_id=spec.product_id,
        identity=SourceIdentity(
            namespace=spec.namespace,
            published_id=ts_uuid,
            description=spec.catalogue_description,
            origin=origin,
            evidence=(_CATALOGUE_SERIES_EVIDENCE, _SERIES_MEANING_EVIDENCE),
        ),
        variant=spec.variant,
        facts=(physical_facts(spec.product_id),),
    )


def product_catalogue_rows() -> list[dict[str, object]]:
    """Project admitted ``za_iucma`` products into canonical ``products.parquet`` rows."""
    return [
        product_row(
            PROVIDER_ID,
            spec.product_id,
            spec.native_id,
            physical_facts(spec.product_id),
        )
        for spec in PRODUCT_SPECS
    ]


def catalogue_source_descriptions(native_frame: pl.DataFrame) -> SourceDescriptions:
    """Build offline catalogue ``SourceDescriptions`` from the verified native station table."""
    descriptions: list[SourceDescription] = []
    for row in native_frame.sort("feature_id").to_dicts():
        station_id = str(row["feature_id"])
        for spec in PRODUCT_SPECS:
            raw_uuid = row.get(spec.uuid_col)
            if isinstance(raw_uuid, str) and raw_uuid:
                series = source_series(station_id, spec.product_id, raw_uuid, origin="catalogue")
                descriptions.append(
                    SourceDescription(
                        product_id=spec.product_id,
                        station_id=station_id,
                        native_coordinate=spec.native_id,
                        identity=series.identity,
                        variant=spec.variant,
                        facts=series.facts,
                    )
                )
    return SourceDescriptions(provider_id=PROVIDER_ID, descriptions=tuple(descriptions))
