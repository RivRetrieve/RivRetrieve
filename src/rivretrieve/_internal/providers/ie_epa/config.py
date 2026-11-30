"""Ireland EPA HydroNet file coordinates and source-fixed request windows.

Each product is one whole full-history file. HydroNet files take no query
parameters or date selectors, so every request window downloads the whole file
and the shared engine clips it. Rolling files (``1year_daymean``, ``3_months``)
are never retrieved.
"""

from __future__ import annotations

from dataclasses import dataclass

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
from rivretrieve._internal.providers.ie_epa.series import (
    FULL_HISTORY_FILES,
    PARAMETERS,
    PRODUCT_SPECS,
    FullHistoryFile,
    Parameter,
)


@dataclass(frozen=True, slots=True)
class IeEpaFileCoordinates:
    """One station-relative full-history HydroNet file, ``{parameter}/{file}.zip``."""

    parameter: Parameter
    file: FullHistoryFile

    def __post_init__(self) -> None:
        if self.parameter not in PARAMETERS or self.file not in FULL_HISTORY_FILES:
            raise FatalContractError(
                f"ie_epa retrieves only full-history S or Q files, not {self.parameter!r}/{self.file!r}"
            )

    @property
    def path(self) -> str:
        return f"{self.parameter}/{self.file}.zip"


_UNITS = {"m": Unit.M, "m3/s": Unit.M3_S}

_CONFIG = ProviderConfig(
    # Rows carry explicit per-row clock offsets (``clock.label_offsets``); no
    # single provider zone describes them.
    zone=ZoneValue("unknown"),
    products={
        ProductId(spec.product_id): ProductConfig(
            coordinates=SourceCoordinates(IeEpaFileCoordinates(spec.parameter, spec.file)),
            unit=_UNITS[spec.normalized_unit],
            # Fallbacks only: request intervals come from each series' fact
            # segments, whose daily label times differ by clock offset.
            semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")) if spec.daily else Instant(),
        )
        for spec in PRODUCT_SPECS
    },
)

_SOURCE_FIXED_WINDOW = WindowDeclaration(
    WindowGranularity("none"),
    WindowRenderingVocabulary.NONE,
    StopConvention.INCLUSIVE,
)

_WINDOW_DECLARATIONS = ProductWindowDeclarations(dict.fromkeys(_CONFIG.products, _SOURCE_FIXED_WINDOW))


def config() -> ProviderConfig:
    return _CONFIG


def window_declarations() -> ProductWindowDeclarations:
    return _WINDOW_DECLARATIONS
