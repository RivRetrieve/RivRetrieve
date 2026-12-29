"""Estonia Keskkonnaagentuur runtime provider plugin descriptor."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Final

from rivretrieve._internal.catalogues.verified_json import load_verified_catalogue_json
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import ConstraintBasis, OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("ee_est")
ESTMODEL_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.estmodel"
KESKKONNAANDMED_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.keskkonnaandmed"

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_station_codes(catalogue: Path) -> Mapping[str, tuple[int, ...]]:
    """Verify and load packaged station_codes.json against croissant.json digest."""
    decoded = load_verified_catalogue_json(catalogue, "station_codes.json", label=str(PROVIDER_ID))
    codes: dict[str, tuple[int, ...]] = {}
    for station_id, raw_codes in decoded.items():
        if not isinstance(station_id, str) or not station_id or station_id.strip() != station_id:
            raise FatalContractError(f"{PROVIDER_ID} station_codes.json invalid station_id: {station_id!r}")
        if not isinstance(raw_codes, list):
            raise FatalContractError(f"{PROVIDER_ID} station_codes.json entry for {station_id!r} must be a list")
        parsed: list[int] = []
        seen: set[int] = set()
        for item in raw_codes:
            if type(item) is not int or item <= 0 or item in seen:
                raise FatalContractError(
                    f"{PROVIDER_ID} station_codes.json invalid or duplicate jaam_kood {item!r} on {station_id!r}"
                )
            seen.add(item)
            parsed.append(item)
        codes[station_id] = tuple(parsed)
    return MappingProxyType(codes)


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import EeEstRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = EeEstRequestPlanner(station_codes=_load_station_codes(_CATALOGUE_DIR))
        parse = staticmethod(_parse)

    return _Stages


def __getattr__(name: str) -> object:
    if name == "_STATION_CODES":
        value = _load_station_codes(_CATALOGUE_DIR)
        globals()["_STATION_CODES"] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


_ESTMODEL_POLICY = PublisherServicePolicy(
    service_id=ESTMODEL_SERVICE_ID,
    host_origins=("https://estmodel.envir.ee",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.2,
        max_in_flight=4,
        request_window_years=25,
        reason="Conservative RivRetrieve operating recommendation for EstModel daily endpoint.",
    ),
)

_KESKKONNAANDMED_POLICY = PublisherServicePolicy(
    service_id=KESKKONNAANDMED_SERVICE_ID,
    host_origins=("https://keskkonnaandmed.envir.ee",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        request_window_days=365,
        reason="Conservative RivRetrieve operating recommendation keeping hourly spans well under the 20,000-row ceiling.",
    ),
    max_page_size_restriction=(
        20_000,
        ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION,
        "Keskkonnaandmed PostgREST enforces a hard 20,000-row response limit on f_hydroseire.",
        ("https://keskkonnaandmed.envir.ee/",),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("EST",),
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_ESTMODEL_POLICY, _KESKKONNAANDMED_POLICY),
)
