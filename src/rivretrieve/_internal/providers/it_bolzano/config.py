"""Runtime product config and window declarations for South Tyrol (``it_bolzano``).

The provincial Open Meteo Data ``v1/timeseries`` endpoint serves one
``(station_code, sensor_code)`` series per request and silently truncates any
response at 120,000 rows (dropping the oldest rows). It also filters on naive
local wall-clock ``YYYYMMDDHHMM`` strings and drops the ``CEST`` fold when a
query boundary lands inside the autumn DST fallback hour (``02:00``–``02:59``).

Accordingly, ``window_declarations()`` uses inclusive full-calendar-day
``capped-span`` windows of 365 days rendered as ISO dates (``YYYY-MM-DD``).
``fetch.py`` appends ``0000`` to ``date_from`` and ``2359`` to ``date_to`` so
every request spans complete ``Europe/Rome`` local days (never landing inside
the ambiguous ``02:00`` hour), staying at <= 52,566 rows for observed 10-minute
data (well below the 120,000-row cap).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from rivretrieve._internal.engine import (
    ProductConfig,
    ProductWindowDeclarations,
    ProviderConfig,
    SourceCoordinates,
    StopConvention,
    Unit,
    UnknownTemporalSupport,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.it_bolzano.series import PRODUCT_SPECS, SPECS_BY_SENSOR_CODE

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "m": Unit.M,
    "degC": Unit.DEG_C,
}

# 365 inclusive local calendar days keeps 10-minute telemetry at <= 52,566 rows
# (and even 5-minute telemetry at <= 105,132 rows), comfortably below the
# server's 120,000-row truncation ceiling.
MAX_WINDOW_DAYS = 365

_WINDOW = WindowDeclaration(
    granularity=WindowGranularity("capped-span"),
    rendering=WindowRenderingVocabulary.DATE,
    stop_convention=StopConvention.INCLUSIVE,
    size=MAX_WINDOW_DAYS,
    fetch_padding=timedelta(0),
)


@dataclass(frozen=True, slots=True)
class ItBolzanoTimeseriesRoute:
    """Product-level route coordinates on ``services/meteo/v1/timeseries``."""

    sensor_code: Literal["Q", "W", "WT"]

    def __post_init__(self) -> None:
        if self.sensor_code not in SPECS_BY_SENSOR_CODE:
            raise FatalContractError(f"Unsupported it_bolzano sensor_code: {self.sensor_code!r}")


def config() -> ProviderConfig:
    """Return immutable ``it_bolzano`` provider configuration."""
    return ProviderConfig(
        zone=ZoneValue("Europe/Rome"),
        products={
            ProductId(spec.product_id): ProductConfig(
                coordinates=SourceCoordinates(ItBolzanoTimeseriesRoute(spec.sensor_code)),
                unit=_UNITS[spec.target_unit],
                semantics=UnknownTemporalSupport(),
            )
            for spec in PRODUCT_SPECS
        },
        cache=None,
    )


def window_declarations() -> ProductWindowDeclarations:
    """Return ``it_bolzano`` inclusive 365-day ``capped-span`` window declarations."""
    return ProductWindowDeclarations(products=dict.fromkeys(config().products, _WINDOW))


__all__ = [
    "MAX_WINDOW_DAYS",
    "ItBolzanoTimeseriesRoute",
    "config",
    "window_declarations",
]
