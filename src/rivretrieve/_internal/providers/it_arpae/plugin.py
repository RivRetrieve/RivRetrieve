"""Italy (Emilia-Romagna) ARPAE-SIMC runtime provider plugin descriptor with lazy stage loading."""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from math import isfinite
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from rivretrieve._internal.catalogues.verified_json import load_verified_catalogue_json
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

if TYPE_CHECKING:
    from .parse import ItArpaeStationCodeEntry

PROVIDER_ID: Final[ProviderId] = ProviderId("it_arpae")
EVE_REST_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.eve_rest"
DATI_SIMC_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.dati_simc"
RT_DATA_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.rt_data"

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _require_non_empty_str(item: Mapping[str, object], key: str, station_id: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value:
        raise FatalContractError(f"{PROVIDER_ID} station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    return value


def _require_exact_int(item: Mapping[str, object], key: str, station_id: str) -> int:
    value = item.get(key)
    if type(value) is not int:
        raise FatalContractError(f"{PROVIDER_ID} station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    return value


def _optional_non_empty_str(item: Mapping[str, object], key: str, station_id: str) -> str | None:
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise FatalContractError(f"{PROVIDER_ID} station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    return value


def _optional_finite_float(item: Mapping[str, object], key: str, station_id: str) -> float | None:
    value = item.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FatalContractError(f"{PROVIDER_ID} station_codes.json {station_id!r} invalid {key!r}: {value!r}")
    result = float(value)
    if not isfinite(result):
        raise FatalContractError(f"{PROVIDER_ID} station_codes.json {station_id!r} non-finite {key!r}: {value!r}")
    return result


@lru_cache(maxsize=2)
def _load_station_codes(catalogue: Path) -> Mapping[str, ItArpaeStationCodeEntry]:
    """Verify and load packaged ``station_codes.json`` against ``croissant.json`` digest."""
    from .parse import ItArpaeStationCodeEntry

    raw = load_verified_catalogue_json(catalogue, "station_codes.json", label=str(PROVIDER_ID))

    parsed: dict[str, ItArpaeStationCodeEntry] = {}
    for station_id, item in raw.items():
        if not isinstance(station_id, str) or not station_id or not isinstance(item, dict):
            raise FatalContractError(f"{PROVIDER_ID} station_codes.json invalid entry for {station_id!r}")
        parsed[station_id] = ItArpaeStationCodeEntry(
            dballe_id=_require_non_empty_str(item, "dballe_id", station_id),
            dballe_network=_require_non_empty_str(item, "dballe_network", station_id),
            lon_e5=_require_exact_int(item, "lon_e5", station_id),
            lat_e5=_require_exact_int(item, "lat_e5", station_id),
            river_gauge_datum_m=_optional_finite_float(item, "river_gauge_datum_m", station_id),
            portata_istantanea_network=_optional_non_empty_str(item, "portata_istantanea_network", station_id),
            water_temperature_dballe_id=_optional_non_empty_str(item, "water_temperature_dballe_id", station_id),
        )
    return MappingProxyType(parsed)


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import ItArpaeRequestPlanner
    from .parse import parse as _parse
    from .parse import parse_group as _parse_group

    codes = _load_station_codes(_CATALOGUE_DIR)

    def _bound_parse(payload, cfg, *, known_series=()):
        return _parse(payload, cfg, known_series=known_series, station_codes=codes)

    def _bound_parse_group(payload, pair_payloads, cfg, *, known_series=()):
        return _parse_group(payload, pair_payloads, cfg, known_series=known_series, station_codes=codes)

    class _Stages:
        """ARPAE-SIMC live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ItArpaeRequestPlanner(station_codes=codes)
        parse = staticmethod(_bound_parse)
        parse_group = staticmethod(_bound_parse_group)

    return _Stages


_EVE_REST_POLICY = PublisherServicePolicy(
    service_id=EVE_REST_SERVICE_ID,
    host_origins=("https://apps.arpae.it",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARPAE OpenData Python-Eve REST endpoints.",
    ),
)

_DATI_SIMC_POLICY = PublisherServicePolicy(
    service_id=DATI_SIMC_SERVICE_ID,
    host_origins=("https://dati-simc.arpae.it",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARPAE-SIMC static open-data feeds.",
    ),
)

_RT_DATA_POLICY = PublisherServicePolicy(
    service_id=RT_DATA_SERVICE_ID,
    host_origins=("https://simc.arpae.it",),
    operations=("observations", "lookup"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason="Conservative RivRetrieve operating recommendation for ARPAE-SIMC Meteozen rt_data endpoints.",
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ITA",),
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_EVE_REST_POLICY, _DATI_SIMC_POLICY, _RT_DATA_POLICY),
)
