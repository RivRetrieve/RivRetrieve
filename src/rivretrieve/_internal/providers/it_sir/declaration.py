"""Provider declaration for Italy (Tuscany) Regione Toscana SIR (``it_sir``).

Combines the packaged Format v4 station catalogue with lazily loaded live
observation retrieval stages for ``archivio/download.php``.
"""

from __future__ import annotations

from pathlib import Path

from rivretrieve._internal.providers.registration import LiveStages, ProviderDeclaration
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _load_stages() -> type:
    from rivretrieve._internal.providers.it_sir.config import (
        config as _config,
    )
    from rivretrieve._internal.providers.it_sir.config import (
        window_declarations as _window_declarations,
    )
    from rivretrieve._internal.providers.it_sir.fetch import ItSirRequestPlanner
    from rivretrieve._internal.providers.it_sir.parse import parse as _parse

    class _Stages:
        """Regione Toscana SIR live observation stages consumed by the shared engine."""

        observation_source = "live"
        config = _config()
        window_declarations = _window_declarations()
        request_planner = ItSirRequestPlanner()
        parse = staticmethod(_parse)

    return _Stages


_SIR_PORTAL_POLICY = PublisherServicePolicy(
    service_id="it_sir.portal",
    host_origins=("https://www.sir.toscana.it",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.25,
        max_in_flight=1,
        reason=(
            "Conservative RivRetrieve operating recommendation for Regione Toscana SIR portal "
            "and archive endpoints (no publisher numeric rate limit stated on sir.toscana.it/licenze)."
        ),
    ),
    notes=(
        "Regione Toscana SIR publishes no numeric rate limit for www.sir.toscana.it archive downloads; "
        "callers can adjust pacing via RequestPolicy, ServicePolicyOverride, or RIVRETRIEVE_MAX_IN_FLIGHT."
    ),
)

_SIR_GEOSERVER_POLICY = PublisherServicePolicy(
    service_id="it_sir.geoserver",
    host_origins=("https://geo.sir.toscana.it",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.25,
        max_in_flight=1,
        reason="Conservative RivRetrieve operating recommendation for Regione Toscana SIR GeoServer WFS.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=LiveStages(stages_loader=_load_stages),
    required_credentials=(),
    service_policies=(_SIR_PORTAL_POLICY, _SIR_GEOSERVER_POLICY),
)
