"""Poland IMGW runtime provider plugin descriptor."""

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

PROVIDER_ID: Final[ProviderId] = ProviderId("pl_imgw")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.danepubliczne"


def _load_config() -> ProviderConfig:
    from .config import config

    return config


def _download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
    """Adapt the shared bulk request to the publisher's multi-artifact history."""
    from . import bulk

    downloaded = bulk.download_imgw_history(
        request.destination,
        today=request.today,
        transfer=request.transfer,
        max_in_flight=request.max_in_flight,
    )
    return tuple(DownloadedBulkArtifact(item.path, item.url, item.source_vintage) for item in downloaded)


def _compile(request: BulkCompileRequest) -> ValidatedStore:
    """Adapt the shared compile request to the publisher's request type."""
    from . import bulk

    vintage = request.source_vintage
    if vintage is None:
        raise ValueError("IMGW compilation requires publisher-dated source_vintage values")
    return bulk.compile_imgw(
        bulk.ImgwCompileRequest(
            publisher_artifact=request.publisher_artifact,
            destination=request.destination,
            publisher_url=request.publisher_url,
            source_vintage=vintage,
            publisher_artifacts=request.publisher_artifacts,
            built_at=request.built_at,
            compiler_version=request.compiler_version,
            transaction=request.transaction,
            free_space_probe=request.free_space_probe,
        )
    )


_IMGW_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://danepubliczne.imgw.pl",),
    operations=("bulk_index", "bulk_download"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.1,
        max_in_flight=4,
        stream_read_timeout_seconds=120.0,
        stream_chunk_bytes=65_536,
        reason="Bounded parallel index discovery and streamed archive download for IMGW Apache directory.",
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("POL",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=BulkStore(
        config_loader=_load_config,
        download=_download,
        compile=_compile,
    ),
    required_credentials=(),
    service_policies=(_IMGW_POLICY,),
)
