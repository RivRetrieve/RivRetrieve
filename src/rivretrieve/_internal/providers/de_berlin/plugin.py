"""Germany (Berlin) Wasserportal Berlin (``de_berlin``) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import CatalogueOnly
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

PROVIDER_ID: Final[ProviderId] = ProviderId("de_berlin")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.wasserportal_berlin"

_WASSERPORTAL_POLICY: Final[PublisherServicePolicy] = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://wasserportal.berlin.de",),
    operations=("observations", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=1.0,
        max_in_flight=1,
        reason=(
            "Conservative serial pacing for Wasserportal Berlin PHP endpoints "
            "(no numeric rate limit published; robots.txt returns HTTP 404)."
        ),
    ),
    notes=(
        "Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU) publishes no "
        "numeric request-rate limit on wasserportal.berlin.de (robots.txt returns HTTP 404)."
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("DEU",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=CatalogueOnly(),
    required_credentials=(),
    service_policies=(_WASSERPORTAL_POLICY,),
)
