"""HydAPI series version identity and per-resolution physical evidence."""

from functools import lru_cache
from typing import Literal

from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceFact,
    PhysicalFacts,
    SourceIdentity,
    SourceSeries,
    known,
    stable_id,
)

from .plugin import PROVIDER_ID

NVE_EVIDENCE = "HydAPI station seriesList/versionNo/resolutionList and observation series metadata"
PARAMETERS = {1000: ("stage", "stage"), 1001: ("discharge", "discharge"), 1003: ("temperature", "water_temperature")}
UNITS = {"m": "m", "m³/s": "m3/s", "°C": "degC"}


@lru_cache(maxsize=1024)
def describe_series(
    station: str,
    parameter: int,
    version: int,
    resolution: int,
    method: str | None,
    source_unit: str | None,
    *,
    origin: Literal["catalogue", "response", "mapping"] = "response",
) -> SourceSeries:
    quantity, prefix = PARAMETERS[parameter]
    statistic = {"Mean": "mean", "Instantaneous": "instantaneous"}.get(method or "")
    frequency = {60: "PT1H", 1440: "P1D"}.get(resolution)
    # Product is an access coordinate, not authority for statistic or conversion.
    product = prefix + ("_instantaneous" if resolution == 0 else "_hourly_mean" if resolution == 60 else "_daily_mean")
    identity = stable_id(str(PROVIDER_ID), station, "HydAPI.version", str(parameter), str(version), str(resolution))
    facts = PhysicalFacts(
        facts_id=stable_id(identity, method, source_unit),
        quantity=known(quantity, NVE_EVIDENCE + "; parameter=" + str(parameter)),
        source_unit=known(source_unit, NVE_EVIDENCE + "; unit") if source_unit is not None else EvidenceFact(),
        normalized_unit=UNITS.get(source_unit or ""),
        frequency=(
            known(frequency, NVE_EVIDENCE + "; resTime=" + str(resolution)) if frequency is not None else EvidenceFact()
        ),
        statistic=(
            known(statistic, NVE_EVIDENCE + "; method=" + str(method)) if statistic is not None else EvidenceFact()
        ),
        time_zone=known("+00:00", NVE_EVIDENCE + "; explicit Z timestamp labels"),
        clipping_axis=ClippingAxis.CALENDAR_DATE if resolution == 1440 else ClippingAxis.SOURCE_TIMESTAMP,
    )
    return SourceSeries(
        series_id=identity,
        provider_id=str(PROVIDER_ID),
        station_id=station,
        product_id=product,
        identity=SourceIdentity(
            namespace="HydAPI.version", published_id=str(version), origin=origin, evidence=(NVE_EVIDENCE,)
        ),
        variant=str(version),
        facts=(facts,),
    )
