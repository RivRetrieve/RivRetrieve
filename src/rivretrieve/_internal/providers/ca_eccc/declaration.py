"""provider declaration : PackagedCatalogue × BulkStore → DeclaredProvider."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from rivretrieve._internal.providers.registration import (
    BulkCompileRequest,
    BulkDownloadRequest,
    BulkStore,
    DownloadedBulkArtifact,
    ProviderDeclaration,
)
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

if TYPE_CHECKING:
    from rivretrieve._internal.engine import ProviderConfig
    from rivretrieve._internal.store import ValidatedStore


def _load_config() -> ProviderConfig:
    from rivretrieve._internal.providers.ca_eccc.config import config

    return config


def _download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
    """Adapt the shared bulk request to the publisher's download vocabulary."""
    from rivretrieve._internal.providers.ca_eccc import bulk

    downloaded = bulk.download_hydat(
        request.destination,
        today=request.today,
        probe=request.probe,
        transfer=request.transfer,
        previous_source_vintage=request.previous_source_vintage,
        max_in_flight=request.max_in_flight,
    )
    return (DownloadedBulkArtifact(downloaded.path, downloaded.url, downloaded.source_vintage),)


def _compile(request: BulkCompileRequest) -> ValidatedStore:
    """Adapt the shared compile request to the publisher's request type."""
    from rivretrieve._internal.providers.ca_eccc import bulk

    if len(request.publisher_artifacts) != 1:
        raise ValueError("HYDAT compilation requires exactly one publisher artifact")
    vintage = request.publisher_artifacts[0].source_vintage
    if vintage is None:
        raise ValueError("HYDAT compilation requires a publisher-dated source_vintage")
    return bulk.compile_hydat(
        bulk.HydatCompileRequest(
            publisher_artifact=request.publisher_artifacts[0].path,
            destination=request.destination,
            publisher_url=request.publisher_artifacts[0].url,
            source_vintage=vintage,
            built_at=request.built_at,
            compiler_version=request.compiler_version,
            transaction=request.transaction,
            free_space_probe=request.free_space_probe,
        )
    )


_HYDAT_POLICY = PublisherServicePolicy(
    service_id="ca_eccc.hydat",
    host_origins=("https://collaboration.cmc.ec.gc.ca",),
    operations=("bulk_probe", "bulk_download"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.1,
        max_in_flight=4,
        stream_read_timeout_seconds=120.0,
        stream_chunk_bytes=262_144,
        reason="Bounded concurrency for dated HYDAT release HEAD probes and streamed ZIP transfer.",
    ),
)

_MSC_GEOMET_POLICY = PublisherServicePolicy(
    service_id="ca_eccc.msc_geomet",
    host_origins=("https://api.weather.gc.ca",),
    operations=("catalogue_capture",),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.25,
        max_in_flight=2,
        page_size=1000,
        reason="Conservative operating recommendation for MSC GeoMet station catalogue paging.",
    ),
)

declaration = ProviderDeclaration(
    catalogue=Path(__file__).with_name("catalogue"),
    observations=BulkStore(
        config_loader=_load_config,
        download=_download,
        compile=_compile,
    ),
    required_credentials=(),
    service_policies=(_HYDAT_POLICY, _MSC_GEOMET_POLICY),
)
