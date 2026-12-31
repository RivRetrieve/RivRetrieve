"""South Africa (Inkomati-Usuthu) IUCMA Water DSS (`za_iucma`) product config and window declarations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    Instant,
    ProductConfig,
    ProductWindowDeclarations,
    ProviderConfig,
    SourceCoordinates,
    StopConvention,
    Unit,
    WindowDeclaration,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId

from .plugin import PROVIDER_ID
from .series import PRODUCT_SPEC_BY_ID, PRODUCT_SPECS


@dataclass(frozen=True, slots=True)
class ZaIucmaCoordinates:
    """WaterDSSWeb v2 stateless ``DashboardDataTable?dashboard_table=TimeSeries`` coordinates."""

    product_id: Literal["discharge_12min_dws", "discharge_12min_zednet", "discharge_daily_merged"]
    variant: Literal["dws_realtime", "zednet_realtime", "merged_daily"]

    def __post_init__(self) -> None:
        spec = PRODUCT_SPEC_BY_ID.get(self.product_id)
        if spec is None or spec.variant != self.variant:
            raise FatalContractError(
                f"Invalid {PROVIDER_ID} coordinates: product_id={self.product_id!r}, variant={self.variant!r}"
            )


def config() -> ProviderConfig:
    """Return the static ``ProviderConfig`` for ``za_iucma``."""
    products: dict[ProductId, ProductConfig] = {}
    for spec in PRODUCT_SPECS:
        semantics: Instant | Daily = (
            Daily(DayDefinition("unknown"), DailyLabelTime("00:00")) if spec.frequency == "P1D" else Instant()
        )
        products[ProductId(spec.product_id)] = ProductConfig(
            coordinates=SourceCoordinates(ZaIucmaCoordinates(product_id=spec.product_id, variant=spec.variant)),
            unit=Unit.M3_S,
            semantics=semantics,
        )
    return ProviderConfig(zone=ZoneValue("+02:00"), products=products)


def window_declarations() -> ProductWindowDeclarations:
    """Return inclusive ``+02:00`` ISO-instant window chunking rules for ``za_iucma``.

    WaterDSSWeb v2 accepts unbounded ISO-8601 ``datestart``/``dateend`` query
    bounds (verified byte-identical between UTC ``Z`` and ``+02:00`` SAST
    offsets, inclusive on both endpoints). A full year of 12-minute discharge is
    ~28 MB uncompressed JSON, so 12-minute feeds chunk at 90-day spans (~7 MB /
    ~10,800 rows per request) while daily ``MergedTS / Flow`` chunks at 10-year
    spans (~2.4 MB / ~3,650 rows per request).
    """
    return ProductWindowDeclarations(
        products={
            ProductId("discharge_12min_dws"): WindowDeclaration(
                granularity=WindowGranularity("capped-span"),
                size=90,
                rendering=WindowRenderingVocabulary.ISO_INSTANT,
                stop_convention=StopConvention.INCLUSIVE,
                render_zone="+02:00",
            ),
            ProductId("discharge_12min_zednet"): WindowDeclaration(
                granularity=WindowGranularity("capped-span"),
                size=90,
                rendering=WindowRenderingVocabulary.ISO_INSTANT,
                stop_convention=StopConvention.INCLUSIVE,
                render_zone="+02:00",
            ),
            ProductId("discharge_daily_merged"): WindowDeclaration(
                granularity=WindowGranularity("capped-span"),
                size=3650,
                rendering=WindowRenderingVocabulary.ISO_INSTANT,
                stop_convention=StopConvention.INCLUSIVE,
                render_zone="+02:00",
            ),
        }
    )
