"""Chile DGA runtime provider plugin descriptor."""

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

PROVIDER_ID: Final[ProviderId] = ProviderId("cl_dga")
SERVICE_ID: Final[str] = f"{PROVIDER_ID}.mop_bulk"


def _load_config() -> ProviderConfig:
    from .config import config

    return config


def _download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
    """Adapt the shared bulk request to Chile DGA's undated pair of historical archives."""
    from . import bulk

    return bulk.download_dga_history(
        request.destination,
        today=request.today,
        probe=request.probe,
        transfer=request.transfer,
        previous_source_vintage=request.previous_source_vintage,
        max_in_flight=request.max_in_flight,
    )


def _compile(request: BulkCompileRequest) -> ValidatedStore:
    """Adapt the shared compile request to Chile DGA's compile request."""
    from . import bulk

    if request.source_vintage is not None:
        raise ValueError("Chile DGA compilation does not support dated source_vintage values")
    return bulk.compile_cl_dga(
        bulk.ClDgaCompileRequest(
            publisher_artifacts=request.publisher_artifacts,
            destination=request.destination,
            built_at=request.built_at,
            compiler_version=request.compiler_version,
            transaction=request.transaction,
            free_space_probe=request.free_space_probe,
        )
    )


_DGA_BULK_POLICY = PublisherServicePolicy(
    service_id=SERVICE_ID,
    host_origins=("https://mapas2.mop.gob.cl",),
    operations=("bulk_download",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        stream_read_timeout_seconds=120.0,
        stream_chunk_bytes=262_144,
        reason="Bounded parallel streaming transfer for Chile DGA daily and monthly ZIP archives.",
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("CHL",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=BulkStore(
        config_loader=_load_config,
        download=_download,
        compile=_compile,
    ),
    required_credentials=(),
    service_policies=(_DGA_BULK_POLICY,),
)
