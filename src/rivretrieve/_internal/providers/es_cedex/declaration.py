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

_CATALOGUE_DIR = Path(__file__).with_name("catalogue")


def _load_config() -> ProviderConfig:
    from rivretrieve._internal.providers.es_cedex.config import config

    return config


def _download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
    """Adapt the shared bulk request to Spain CEDEX's 10-basin Anuario de Aforos CSV snapshot."""
    from rivretrieve._internal.providers.es_cedex import bulk

    return bulk.download_es_cedex_history(
        request.destination,
        today=request.today,
        probe=request.probe,
        transfer=request.transfer,
        previous_source_vintage=request.previous_source_vintage,
        max_in_flight=request.max_in_flight,
    )


def _compile(request: BulkCompileRequest) -> ValidatedStore:
    """Adapt the shared compile request to Spain CEDEX's 20-artifact compile request."""
    from rivretrieve._internal.providers.es_cedex import bulk

    if request.source_vintage is not None:
        raise ValueError("Spain CEDEX compilation does not support dated source_vintage values")
    return bulk.compile_es_cedex(
        bulk.EsCedexCompileRequest(
            publisher_artifacts=request.publisher_artifacts,
            destination=request.destination,
            built_at=request.built_at,
            compiler_version=request.compiler_version,
            transaction=request.transaction,
            free_space_probe=request.free_space_probe,
        )
    )


_CEDEX_PORTAL_POLICY = PublisherServicePolicy(
    service_id="es_cedex.cedex_portal",
    host_origins=("https://ceh.cedex.es",),
    operations=("bulk_index", "bulk_download", "catalogue_capture"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        stream_read_timeout_seconds=120.0,
        stream_chunk_bytes=262_144,
        reason=(
            "Bounded parallel index discovery and streamed 10-basin CSV download for CEH-CEDEX "
            "Anuario de Aforos (no numeric rate limit published; aviso_legal.htm prohibits massive load)."
        ),
    ),
    tls_ciphers="DEFAULT:AES256-GCM-SHA384",
    notes=(
        "MITECO and CEH-CEDEX publish no numeric request rate limit for ceh.cedex.es/anuarioaforos/; "
        "ceh.cedex.es negotiates static RSA TLSv1.2 (AES256-GCM-SHA384)."
    ),
)

declaration = ProviderDeclaration(
    catalogue=_CATALOGUE_DIR,
    observations=BulkStore(
        config_loader=_load_config,
        download=_download,
        compile=_compile,
    ),
    required_credentials=(),
    service_policies=(_CEDEX_PORTAL_POLICY,),
)
