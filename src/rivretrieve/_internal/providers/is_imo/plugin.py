"""Iceland IMO WISKI Web X runtime provider plugin descriptor."""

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
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("is_imo")
WISKIWEB_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.wiskiweb"

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def load_station_codes(catalogue_dir: Path | None = None) -> Mapping[str, str]:
    """Verify and load packaged ``station_codes.json`` (``station_id -> site_no``) against ``croissant.json``."""
    target = _CATALOGUE_DIR if catalogue_dir is None else catalogue_dir
    raw = load_verified_catalogue_json(target, "station_codes.json", label=str(PROVIDER_ID))
    result: dict[str, str] = {}
    for station_id, site_no in raw.items():
        if (
            not isinstance(station_id, str)
            or not station_id
            or not station_id.isascii()
            or station_id.strip() != station_id
            or any(ch in "/?#" or ch.isspace() for ch in station_id)
        ):
            raise FatalContractError(f"{PROVIDER_ID} station_codes.json invalid station_id: {station_id!r}")
        if (
            not isinstance(site_no, str)
            or not site_no
            or not site_no.isascii()
            or site_no.strip() != site_no
            or any(ch in "/?#" or ch.isspace() for ch in site_no)
        ):
            raise FatalContractError(
                f"{PROVIDER_ID} station_codes.json invalid site_no for {station_id!r}: {site_no!r}"
            )
        result[station_id] = site_no
    return MappingProxyType(result)


def _load_stages() -> type:
    from .config import config as _config
    from .config import window_declarations as _window_declarations
    from .fetch import IsImoRequestPlanner
    from .parse import parse as _parse

    class _Stages:
        """Iceland IMO WISKI Web X live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = IsImoRequestPlanner(station_codes=load_station_codes(_CATALOGUE_DIR))
        parse = staticmethod(_parse)

    return _Stages


_WISKIWEB_POLICY = PublisherServicePolicy(
    service_id=WISKIWEB_SERVICE_ID,
    host_origins=("https://vedurstofa.wiskiweb.kisters.cloud",),
    operations=("observations", "lookup", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        reason=(
            "Polite RivRetrieve operating recommendation for IMO WISKI Web X static CloudFront "
            "Zarr chunk and filter-Parquet requests."
        ),
    ),
    notes=(
        "IMO publishes no numeric rate limit for vedurstofa.wiskiweb.kisters.cloud; "
        "0.25 s interval with max_in_flight=2 matches sibling WISKI providers while keeping "
        "multi-chunk Zarr fetches responsive and gentle."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ISL",),
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    optional_credentials=(),
    service_policies=(_WISKIWEB_POLICY,),
)

__all__ = ["PLUGIN", "PROVIDER_ID", "WISKIWEB_SERVICE_ID", "load_station_codes"]
