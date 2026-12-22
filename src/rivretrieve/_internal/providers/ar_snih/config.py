"""Argentina SSRH SNIH (``ar_snih``) runtime product config and window declarations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from rivretrieve._internal.engine import (
    Instant,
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
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.ar_snih.series import (
    PRODUCT_SPECS,
    SPECS_BY_PRODUCT_ID,
    ArSnihProductSpec,
)

_UNITS: dict[str, Unit] = {
    "m3/s": Unit.M3_S,
    "m": Unit.M,
    "degC": Unit.DEG_C,
}


@dataclass(frozen=True, slots=True)
class ArSnihSourceCoordinates:
    """SNIH WebMethod coordinates for one in-scope product route."""

    product_id: str
    codigo: int
    route: Literal["historical", "telemetry"]

    def __post_init__(self) -> None:
        spec = SPECS_BY_PRODUCT_ID.get(self.product_id)
        if spec is None:
            raise ValueError(f"Unsupported ar_snih product_id: {self.product_id!r}")
        if type(self.codigo) is not int or self.codigo != spec.codigo:
            raise ValueError(f"codigo must match {spec.codigo} for {self.product_id!r}, got {self.codigo!r}")
        if self.route != spec.route:
            raise ValueError(f"route must match {spec.route!r} for {self.product_id!r}, got {self.route!r}")


def _semantics(spec: ArSnihProductSpec) -> Instant | UnknownTemporalSupport:
    if spec.temporal_support == "instantaneous":
        return Instant()
    # Daily, monthly, and hydrological-year aggregates carry mixed local label hours
    # (00:00, 09:00, 12:00) across decades and pre-2009 DST shifts in Buenos Aires time.
    return UnknownTemporalSupport()


def _window_declaration(spec: ArSnihProductSpec) -> WindowDeclaration:
    # Both SNIH WebMethods parse ISO-8601 UTC ("Z") timestamps with millisecond
    # precision: LeerDatosHistoricos evaluates exact inclusive UTC bounds (even
    # across pre-2009 Argentina DST and back to 1905), while date-only strings
    # are interpreted at 00:00 Buenos Aires local time (03:00Z post-2009), which
    # would drop 00:00Z-02:59Z readings across multi-chunk seams.
    # LeerUltimosRegistros floors fechaDesde to local-day midnight (<= start)
    # and extends past fechaHasta, returning a strict superset of the requested
    # UTC span; it takes ~11 s for 1 year and ~27 s for 3 years, so cap at
    # 365 days for code 1 (stage) and 3650 days for lower-cadence products.
    # fetch_padding=0 avoids spilling a 1-year span into two requests because
    # Z-suffixed instants filter directly on UTC without timezone drift.
    return WindowDeclaration(
        granularity=WindowGranularity("capped-span"),
        size=365 if spec.codigo == 1 else 3650,
        rendering=WindowRenderingVocabulary.ISO_INSTANT,
        stop_convention=StopConvention.INCLUSIVE,
        millisecond_precision=True,
        fetch_padding=timedelta(0),
    )


_CONFIG = ProviderConfig(
    zone=ZoneValue("+00:00"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(ArSnihSourceCoordinates(spec.product_id, spec.codigo, spec.route)),
            unit=_UNITS[spec.normalized_unit],
            semantics=_semantics(spec),
        )
        for spec in PRODUCT_SPECS
    },
    cache=None,
)

_WINDOWS = ProductWindowDeclarations(
    products={ProductId(spec.product_id): _window_declaration(spec) for spec in PRODUCT_SPECS}
)


def config() -> ProviderConfig:
    """Return immutable ``ar_snih`` provider configuration."""
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    """Return ``ar_snih`` per-product window declarations."""
    return _WINDOWS


__all__ = [
    "ArSnihSourceCoordinates",
    "config",
    "window_declarations",
]
