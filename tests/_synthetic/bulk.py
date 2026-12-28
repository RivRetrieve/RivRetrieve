"""Synthetic BulkStore builder, real compile_store wrapper, and session store caching."""

from __future__ import annotations

import hashlib
import shutil
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl

from rivretrieve._internal.engine import (
    CacheConfig,
    ObservationStoreConfig,
    ProviderConfig,
    ZoneValue,
)
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.plugin import ProviderPlugin
from rivretrieve._internal.providers.registration import (
    BulkCompile,
    BulkCompileRequest,
    BulkDownload,
    BulkDownloadRequest,
    BulkStore,
    DownloadedBulkArtifact,
)
from rivretrieve._internal.request_policy import PublisherServicePolicy
from rivretrieve._internal.source_series import SourceSeries, stable_id
from rivretrieve._internal.store import (
    ENGINE_COLUMN_TYPES,
    ArtifactChecksum,
    Disposition,
    NativeStoreRows,
    PublisherArtifact,
    SourceColumn,
    SourceColumnDisposition,
    StoreCompileRequest,
    StoreRoot,
    ValidatedStore,
    ValueState,
    compile_store,
)
from tests._synthetic.live import default_service_policy
from tests._synthetic.specs import SyntheticCatalogueSpec


@dataclass(frozen=True, slots=True)
class SyntheticBulkRow:
    """One native observation row compiled into a real synthetic bulk store."""

    station_id: str
    product_id: str
    time: datetime
    value: float | None
    time_zone: str = "+00:00"
    value_state: ValueState = ValueState.PUBLISHED_VALUE
    published_id: str | None = None
    variant: str | None = None


def build_bulk_config(
    spec: SyntheticCatalogueSpec,
    *,
    zone: str = "+00:00",
    format_version: int = 1,
    required_free_bytes: int = 1024,
) -> ProviderConfig:
    """Build a ProviderConfig carrying an ObservationStoreConfig for synthetic BulkStore tests."""
    return ProviderConfig(
        zone=ZoneValue(zone),
        products={ProductId(p.product_id): p.product_config() for p in spec.products},
        cache=CacheConfig(
            store=ObservationStoreConfig(
                format_version=format_version,
                required_free_bytes=required_free_bytes,
            )
        ),
    )


def compile_synthetic_store(
    destination: StoreRoot,
    spec: SyntheticCatalogueSpec,
    rows: Sequence[SyntheticBulkRow],
    *,
    publisher_url: str = "https://example.test/archive.bin",
    publisher_bytes: bytes = b"synthetic-publisher-archive",
    source_vintage: date | None = date(2026, 1, 1),
    built_at: datetime = datetime(2026, 1, 15, 12, 0, tzinfo=UTC),
    compiler_version: str = "0.1.0",
) -> ValidatedStore:
    """Compile synthetic rows into a real validated store via compile_store."""
    provider_id = spec.provider_id
    series_by_key: dict[tuple[str, str, str | None], SourceSeries] = {}
    for entry in spec.resolved_series():
        product_spec = spec.product_by_id(entry.product_id)
        ss = entry.source_series(provider_id, product_spec)
        series_by_key[(entry.station_id, entry.product_id, entry.published_id)] = ss
        series_by_key.setdefault((entry.station_id, entry.product_id, None), ss)

    records: list[dict[str, object]] = []
    used_series: dict[str, SourceSeries] = {}
    for row in rows:
        product_spec = spec.product_by_id(row.product_id)
        ss = series_by_key[(row.station_id, row.product_id, row.published_id)]
        used_series[ss.series_id] = ss
        facts_id = ss.facts[0].facts_id
        records.append(
            {
                "product": row.product_id,
                "station_id": row.station_id,
                "time": row.time,
                "time_zone": row.time_zone,
                "value": row.value,
                "value_state": row.value_state.value,
                "series_id": ss.series_id,
                "facts_id": facts_id,
                "source_unit": product_spec.source_unit,
                "raw_value": row.value,
            }
        )

    for entry in spec.resolved_series():
        product_spec = spec.product_by_id(entry.product_id)
        ss = entry.source_series(provider_id, product_spec)
        used_series.setdefault(ss.series_id, ss)

    schema = {**ENGINE_COLUMN_TYPES, "raw_value": pl.Float64()}
    frame = pl.DataFrame(records, schema=schema) if records else pl.DataFrame(schema=schema)
    digest = hashlib.sha256(publisher_bytes).hexdigest()
    return compile_store(
        StoreCompileRequest(
            destination=destination,
            provider_id=ProviderId(provider_id),
            compiler_version=compiler_version,
            built_at=built_at,
            source_vintage=source_vintage,
            publisher_artifact=PublisherArtifact(
                url=publisher_url,
                sha256=ArtifactChecksum(f"sha256:{digest}"),
            ),
            source_columns=(SourceColumn("raw_value", "float64"),),
            source_column_dispositions=(SourceColumnDisposition("raw_value", Disposition.RETAINED, None, None),),
            series=tuple(used_series.values()),
        ),
        NativeStoreRows(frame),
    )


def build_bulk_plugin(
    spec: SyntheticCatalogueSpec,
    catalogue_dir: Path,
    *,
    rows: Sequence[SyntheticBulkRow] = (),
    config: ProviderConfig | None = None,
    download: BulkDownload | None = None,
    compile: BulkCompile | None = None,
    archive_url: str = "https://example.test/archive.bin",
    archive_bytes: bytes = b"synthetic-publisher-archive",
    source_vintage: date | None = date(2026, 1, 1),
    service_id: str | None = None,
    service_policies: tuple[PublisherServicePolicy, ...] | None = None,
    required_free_bytes: int = 1024,
) -> ProviderPlugin:
    """Construct a ProviderPlugin wired with a synthetic BulkStore."""
    resolved_service_id = service_id or f"{spec.provider_id}.bulk"
    resolved_config = config if config is not None else build_bulk_config(spec, required_free_bytes=required_free_bytes)

    def _default_download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
        request.destination.write_bytes(archive_bytes)
        return (DownloadedBulkArtifact(request.destination, archive_url, source_vintage),)

    def _default_compile(request: BulkCompileRequest) -> ValidatedStore:
        artifact = request.publisher_artifacts[0]
        raw = artifact.path.read_bytes()
        return compile_synthetic_store(
            request.destination,
            spec,
            rows,
            publisher_url=artifact.url,
            publisher_bytes=raw,
            source_vintage=artifact.source_vintage,
            built_at=request.built_at,
            compiler_version=request.compiler_version,
        )

    policies = (
        service_policies
        if service_policies is not None
        else (default_service_policy(resolved_service_id, operations=("bulk_download",)),)
    )
    return ProviderPlugin(
        provider_id=spec.provider_id,
        countries=spec.countries,
        catalogue=catalogue_dir,
        observations=BulkStore(
            config_loader=lambda: resolved_config,
            download=download if download is not None else _default_download,
            compile=compile if compile is not None else _default_compile,
        ),
        service_policies=policies,
    )


class BulkStoreTemplateCache:
    """Session-scoped worker-local cache of pre-compiled synthetic bulk stores."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._lock = threading.Lock()
        self._templates: dict[str, Path] = {}

    def _key(
        self,
        spec: SyntheticCatalogueSpec,
        rows: Sequence[SyntheticBulkRow],
        source_vintage: date | None,
        publisher_url: str,
        publisher_bytes: bytes,
    ) -> str:
        row_parts = tuple(
            (
                r.station_id,
                r.product_id,
                r.time.isoformat(),
                repr(r.value),
                r.time_zone,
                r.value_state.value,
                r.published_id,
                r.variant,
            )
            for r in rows
        )
        return stable_id(
            spec.cache_fingerprint(),
            repr(row_parts),
            source_vintage.isoformat() if source_vintage is not None else "none",
            publisher_url,
            hashlib.sha256(publisher_bytes).hexdigest(),
        )

    def materialize(
        self,
        spec: SyntheticCatalogueSpec,
        rows: Sequence[SyntheticBulkRow],
        destination: Path,
        *,
        source_vintage: date | None = date(2026, 1, 1),
        publisher_url: str = "https://example.test/archive.bin",
        publisher_bytes: bytes = b"synthetic-publisher-archive",
    ) -> StoreRoot:
        """Copy a cached compiled store into an isolated per-test store directory."""
        key = self._key(spec, rows, source_vintage, publisher_url, publisher_bytes)
        template = self._templates.get(key)
        if template is None:
            with self._lock:
                template = self._templates.get(key)
                if template is None:
                    template_dir = self._root / key / "store"
                    template_dir.parent.mkdir(parents=True, exist_ok=True)
                    compile_synthetic_store(
                        StoreRoot(template_dir),
                        spec,
                        rows,
                        publisher_url=publisher_url,
                        publisher_bytes=publisher_bytes,
                        source_vintage=source_vintage,
                    )
                    self._templates[key] = template_dir
                    template = template_dir
        if destination.exists():
            shutil.rmtree(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(template, destination)
        return StoreRoot(destination)
