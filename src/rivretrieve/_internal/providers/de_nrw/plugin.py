"""Germany (North Rhine-Westphalia) LANUK OpenGeodata (``de_nrw``) runtime provider plugin descriptor."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Final

from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import (
    BulkCompileRequest,
    BulkDownloadRequest,
    BulkStore,
    DownloadedBulkArtifact,
)
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

if TYPE_CHECKING:
    from rivretrieve._internal.engine import ProviderConfig
    from rivretrieve._internal.store import ValidatedStore

PROVIDER_ID: Final[ProviderId] = ProviderId("de_nrw")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.opengeodata_nrw"


def _load_config() -> ProviderConfig:
    from .config import config

    return config


def _download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
    """Adapt the shared bulk request to LANUK NRW's ``hydro/{q,w}/`` catchment-decade archive."""
    from . import bulk

    return bulk.download_de_nrw_history(
        request.destination,
        today=request.today,
        probe=request.probe,
        transfer=request.transfer,
        previous_source_vintage=request.previous_source_vintage,
        max_in_flight=request.max_in_flight,
    )


def _compile(request: BulkCompileRequest) -> ValidatedStore:
    """Adapt the shared compile request to LANUK NRW's two-pass decade-bounded compiler."""
    from . import bulk

    if request.source_vintage is not None:
        raise ValueError("Germany NRW compilation does not support dated source_vintage values")
    return bulk.compile_de_nrw(
        bulk.DeNrwCompileRequest(
            publisher_artifacts=request.publisher_artifacts,
            destination=request.destination,
            built_at=request.built_at,
            compiler_version=request.compiler_version,
            transaction=request.transaction,
            free_space_probe=request.free_space_probe,
            require_complete_catchments=True,
        )
    )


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
    observations=BulkStore(
        config_loader=_load_config,
        download=_download,
        compile=_compile,
    ),
    required_credentials=(),
    service_policies=(_OPENGEODATA_POLICY,),
)
