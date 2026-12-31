"""Germany (North Rhine-Westphalia) LANUK OpenGeodata (``de_nrw``) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import CatalogueOnly
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("de_nrw")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.opengeodata_nrw"

_OPENGEODATA_POLICY: Final[PublisherServicePolicy] = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://www.opengeodata.nrw.de",),
    operations=("bulk_index", "bulk_download", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        stream_read_timeout_seconds=120.0,
        stream_chunk_bytes=262_144,
        reason=(
            "Bounded parallel index discovery and streamed archive download for OpenGeodata.NRW "
            "static hydro ZIP archives (no numeric rate limit published; empty robots.txt)."
        ),
    ),
    notes=(
        "LANUK NRW and IT.NRW publish no numeric request-rate limit on opengeodata.nrw.de "
        "(robots.txt returns HTTP 200 with 0 bytes)."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("DEU",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_OPENGEODATA_POLICY,),
)
