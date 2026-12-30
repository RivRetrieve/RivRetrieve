"""Italy (Umbria) Regione Umbria Servizio Idrografico (``it_umbria``) runtime provider plugin descriptor."""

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

PROVIDER_ID: Final[ProviderId] = ProviderId("it_umbria")
IT_UMBRIA_SERVICE_ID: Final[str] = f"{PROVIDER_ID}.ckan_bulk"
IT_UMBRIA_ALLOWED_HOST: Final[str] = "dati.regione.umbria.it"


def _load_config() -> ProviderConfig:
    from .config import config

    return config


def _download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
    """Adapt the shared bulk request to Regione Umbria's CKAN daily storico ZIP discovery and download."""
    from . import bulk

    return bulk.download_it_umbria_history(
        request.destination,
        today=request.today,
        probe=request.probe,
        transfer=request.transfer,
        previous_source_vintage=request.previous_source_vintage,
        max_in_flight=request.max_in_flight,
    )


def _compile(request: BulkCompileRequest) -> ValidatedStore:
    """Adapt the shared compile request to Regione Umbria's two-ZIP streaming bulk compiler."""
    from . import bulk

    if request.source_vintage is not None:
        raise ValueError("Regione Umbria compilation does not support dated source_vintage values")
    return bulk.compile_it_umbria(
        bulk.ItUmbriaCompileRequest(
            publisher_artifacts=request.publisher_artifacts,
            destination=request.destination,
            built_at=request.built_at,
            compiler_version=request.compiler_version,
            transaction=request.transaction,
            free_space_probe=request.free_space_probe,
        )
    )


IT_UMBRIA_BULK_POLICY: Final[PublisherServicePolicy] = PublisherServicePolicy(
    service_id=IT_UMBRIA_SERVICE_ID,
    host_origins=(f"https://{IT_UMBRIA_ALLOWED_HOST}",),
    operations=("bulk_index", "bulk_download"),
    recommendations=OperatingRecommendation(
        minimum_interval_seconds=0.5,
        max_in_flight=2,
        stream_read_timeout_seconds=120.0,
        stream_chunk_bytes=262_144,
        reason=(
            "Polite bounded parallel CKAN package discovery and streamed daily storico ZIP download "
            "for Regione Umbria Servizio Idrografico (no numeric rate limit published)."
        ),
    ),
)

PLUGIN: Final[ProviderPlugin] = ProviderPlugin(
    provider_id=str(PROVIDER_ID),
    countries=("ITA",),
    catalogue=Path(__file__).with_name("catalogue"),
    observations=BulkStore(
        config_loader=_load_config,
        download=_download,
        compile=_compile,
    ),
    required_credentials=(),
    service_policies=(IT_UMBRIA_BULK_POLICY,),
)
