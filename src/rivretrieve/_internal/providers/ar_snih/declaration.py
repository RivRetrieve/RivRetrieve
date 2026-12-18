"""Argentina SSRH SNIH (``ar_snih``) provider declaration combining packaged catalogue and lazy live stages."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, cast

from rivretrieve._internal.catalogues.verified_json import load_verified_catalogue_json
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

if TYPE_CHECKING:
    from rivretrieve._internal.providers.ar_snih.fetch import StationRouting

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_station_routing(catalogue: Path) -> Mapping[str, StationRouting]:
    from rivretrieve._internal.providers.ar_snih.fetch import StationRouting

    decoded = load_verified_catalogue_json(catalogue, "station_routing.json", label="ar_snih")
    routing: dict[str, StationRouting] = {}
    for station_id, entry in decoded.items():
        if not isinstance(station_id, str) or not station_id or station_id.strip() != station_id:
            raise FatalContractError(f"ar_snih station_routing.json invalid station_id: {station_id!r}")
        if not isinstance(entry, dict):
            raise FatalContractError(f"ar_snih station_routing.json entry for {station_id!r} must be an object")
        entry_map = cast("dict[str, object]", entry)
        red_id = entry_map.get("red_id")
        red_name = entry_map.get("red_name")
        mes = entry_map.get("mes_hidrologico")
        if type(red_id) is not int or not isinstance(red_name, str) or type(mes) is not int:
            raise FatalContractError(f"ar_snih station_routing.json malformed entry for {station_id!r}")
        routing[station_id] = StationRouting(red_id=red_id, red_name=red_name, mes_hidrologico=mes)
    return MappingProxyType(routing)


def _load_stages() -> type:
    from rivretrieve._internal.providers.ar_snih.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.ar_snih.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.ar_snih.fetch import ArSnihRequestPlanner
    from rivretrieve._internal.providers.ar_snih.parse import parse as _parse

    class _Stages:
        """Argentina SNIH live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ArSnihRequestPlanner(station_routing=_load_station_routing(_CATALOGUE_DIR))
        parse = staticmethod(_parse)

    return _Stages


_SNIH_PORTAL_POLICY = PublisherServicePolicy(
    service_id="ar_snih.portal",
    host_origins=("https://snih.hidricosargentina.gob.ar",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        reason=(
            "SNIH publishes no numeric rate limit; conservative RivRetrieve operating recommendation for "
            "SNIH ASP.NET JSON POST endpoints (callers can adjust pacing via RequestPolicy, "
            "ServicePolicyOverride, or RIVRETRIEVE_MAX_IN_FLIGHT)."
        ),
    ),
    notes=(
        "SNIH publishes no numeric rate limit for its portal endpoints; callers can adjust pacing via "
        "RequestPolicy, ServicePolicyOverride, or RIVRETRIEVE_MAX_IN_FLIGHT."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_SNIH_PORTAL_POLICY,),
)
