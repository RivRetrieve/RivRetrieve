"""Italy (Piedmont) ARPA Piemonte MeteoIdro runtime provider plugin descriptor."""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from math import isfinite
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, cast

from rivretrieve._internal.catalogues.verified_json import load_verified_catalogue_json
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

if TYPE_CHECKING:
    from .parse import ItPiemonteStationCodeEntry

PROVIDER_ID: Final[ProviderId] = ProviderId("it_piemonte")
SERVICE_METEOIDRO: Final[str] = f"{PROVIDER_ID}.meteoidro"
SERVICE_REALTIME: Final[str] = f"{PROVIDER_ID}.rischi_naturali"
SERVICE_FLORA: Final[str] = f"{PROVIDER_ID}.webgis_flora"

_CATALOGUE_DIR: Final[Path] = Path(__file__).with_name("catalogue")


def _optional_str(item: Mapping[str, object], key: str, station_id: str) -> str | None:
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise FatalContractError(f"{PROVIDER_ID} station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    return value


def _optional_float(item: Mapping[str, object], key: str, station_id: str) -> float | None:
    value = item.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FatalContractError(f"{PROVIDER_ID} station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    result = float(value)
    if not isfinite(result):
        raise FatalContractError(f"{PROVIDER_ID} station_codes.json {station_id!r} non-finite {key!r}: {value!r}")
    return result


def _require_bool(item: Mapping[str, object], key: str, station_id: str) -> bool:
    value = item.get(key, False)
    if type(value) is not bool:
        raise FatalContractError(f"{PROVIDER_ID} station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    return value


@lru_cache(maxsize=2)
def _load_station_codes(catalogue: Path) -> Mapping[str, ItPiemonteStationCodeEntry]:
    """Verify and load packaged ``station_codes.json`` against ``croissant.json`` digest."""
    from .parse import ItPiemonteStationCodeEntry

    raw = load_verified_catalogue_json(catalogue, "station_codes.json", label=str(PROVIDER_ID))
    parsed: dict[str, ItPiemonteStationCodeEntry] = {}
    for station_id, item in raw.items():
        if not isinstance(station_id, str) or not station_id or not isinstance(item, dict):
            raise FatalContractError(f"{PROVIDER_ID} station_codes.json invalid entry for {station_id!r}")
        entry_map = cast("Mapping[str, object]", item)
        parsed[station_id] = ItPiemonteStationCodeEntry(
            station_code=_optional_str(entry_map, "station_code", station_id),
            gauge_zero_m=_optional_float(entry_map, "gauge_zero_m", station_id),
            has_datum_shift_note=_require_bool(entry_map, "has_datum_shift_note", station_id),
            weir_backwater_note=_optional_str(entry_map, "weir_backwater_note", station_id),
        )
    return MappingProxyType(parsed)


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import ItPiemonteRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    codes = _load_station_codes(_CATALOGUE_DIR)

    def _bound_parse(payload, cfg, *, known_series=()):
        return _parse(payload, cfg, known_series=known_series, station_codes=codes)

    def _bound_parse_group(payload, pair_payloads, cfg, *, known_series=()):
        return _parse_group(payload, pair_payloads, cfg, known_series=known_series, station_codes=codes)

    class _Stages:
        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ItPiemonteRequestPlanner(station_codes=codes)
        parse = staticmethod(_bound_parse)
        parse_group = staticmethod(_bound_parse_group)

    return _Stages


_METEOIDRO_POLICY = PublisherServicePolicy(
    service_id=SERVICE_METEOIDRO,
    host_origins=("https://utility.arpa.piemonte.it",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason=(
            "ARPA Piemonte publishes no numeric rate limit; polite RivRetrieve operating recommendation "
            "for the MeteoIdro Django REST Framework API."
        ),
    ),
    notes=(
        "ARPA Piemonte publishes no numeric rate limit for MeteoIdro; callers may adjust pacing via "
        "RequestPolicy, ServicePolicyOverride, or RIVRETRIEVE_MAX_IN_FLIGHT."
    ),
)

_RISCHI_NATURALI_POLICY = PublisherServicePolicy(
    service_id=SERVICE_REALTIME,
    host_origins=("https://www.arpa.piemonte.it",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason=(
            "ARPA Piemonte publishes no numeric rate limit; polite RivRetrieve operating recommendation "
            "for static rolling hourly GeoJSON files under rischi_naturali/data/tr/."
        ),
    ),
)

_WEBGIS_FLORA_POLICY = PublisherServicePolicy(
    service_id=SERVICE_FLORA,
    host_origins=("https://webgis.arpa.piemonte.it",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason=(
            "ARPA Piemonte publishes no numeric rate limit; conservative RivRetrieve operating "
            "recommendation for the Geoportale FLORA/RESBA ArcGIS MapServer."
        ),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ITA",),
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_METEOIDRO_POLICY, _RISCHI_NATURALI_POLICY, _WEBGIS_FLORA_POLICY),
)
