"""South Africa (Inkomati-Usuthu) IUCMA Water DSS runtime provider plugin with lazy stage loading."""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Final

from rivretrieve._internal.catalogues.verified_json import load_verified_catalogue_json
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("za_iucma")
WATERDSS_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.waterdss"

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_VALID_PRODUCTS = frozenset({"discharge_12min_dws", "discharge_12min_zednet", "discharge_daily_merged"})


@lru_cache(maxsize=2)
def _load_series_uuids(catalogue: Path) -> Mapping[tuple[str, str], str]:
    """Verify and load packaged ``station_codes.json`` against ``croissant.json`` digest."""
    raw = load_verified_catalogue_json(catalogue, "station_codes.json", label=str(PROVIDER_ID))

    parsed: dict[tuple[str, str], str] = {}
    for station_id, product_map in raw.items():
        if not isinstance(station_id, str) or not station_id or not isinstance(product_map, dict):
            raise FatalContractError(f"{PROVIDER_ID} station_codes.json invalid entry for {station_id!r}")
        for product_id, uuid_value in product_map.items():
            if product_id not in _VALID_PRODUCTS:
                raise FatalContractError(
                    f"{PROVIDER_ID} station_codes.json unexpected product {product_id!r} for {station_id!r}"
                )
            if not isinstance(uuid_value, str) or _UUID_RE.fullmatch(uuid_value.lower()) is None:
                raise FatalContractError(
                    f"{PROVIDER_ID} station_codes.json invalid UUID {uuid_value!r} for {station_id!r}/{product_id!r}"
                )
            parsed[(station_id, product_id)] = uuid_value.lower()
    return MappingProxyType(parsed)


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import ZaIucmaRequestPlanner
    from .parse import parse as _parse

    series_uuids = _load_series_uuids(_CATALOGUE_DIR)

    def _bound_parse(payload, cfg):
        return _parse(payload, cfg, series_uuids=series_uuids)

    class _Stages:
        """IUCMA Water DSS live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ZaIucmaRequestPlanner(series_uuids=series_uuids)
        parse = staticmethod(_bound_parse)

    return _Stages


_WATERDSS_POLICY = PublisherServicePolicy(
    service_id=WATERDSS_SERVICE_ID,
    host_origins=("https://riverops.iucma.co.za",),
    operations=("observations",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason=(
            "Conservative RivRetrieve operating recommendation for IUCMA Water DSS "
            "(riverops.iucma.co.za) stateless JSON endpoints; 90-day 12-minute payloads "
            "are ~7 MB uncompressed."
        ),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ZAF",),
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_WATERDSS_POLICY,),
)
