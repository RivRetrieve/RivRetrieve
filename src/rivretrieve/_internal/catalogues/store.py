"""Lazy per-provider columnar catalogue storage and scan access."""

from __future__ import annotations

import json
import threading
from hashlib import sha256
from pathlib import Path
from typing import Protocol

import polars as pl
from pydantic import ValidationError

from rivretrieve._internal.catalogues.artifact import (
    CorruptCatalogArtifactError,
    PackagedCatalogArtifact,
    _artifact_source_series_tables,
    _ensure_artifact_path,
    _provider_info_to_df,
    _read_provider_json,
    _validate_format,
    load_packaged_catalogue_artifact,
)
from rivretrieve._internal.catalogues.evidence import EVIDENCE_FILENAMES, EvidenceHeader
from rivretrieve._internal.catalogues.evidence_encoding import encode_catalogue_evidence, parse_catalogue_evidence
from rivretrieve._internal.catalogues.schemas import (
    CATALOGUE_SERIES_CLAIMS_SCHEMA,
    CATALOGUE_SOURCE_SERIES_SCHEMA,
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    validate_catalogue,
)
from rivretrieve._internal.catalogues.source_series import (
    SourceDescriptions,
    physical_facts_from_frame,
    source_descriptions_to_frames,
)
from rivretrieve._internal.frequency import canonicalize_frequency
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import OnIssue, ProviderId
from rivretrieve._internal.results import CatalogProvenance, CatalogResult
from rivretrieve._internal.source_series import PhysicalFacts


class CatalogueStore(Protocol):
    """Per-provider columnar catalogue interface for lazy discovery and reads."""

    provider_id: str

    @property
    def catalogue_path(self) -> Path | None: ...

    def provider_info(self) -> dict[str, object]: ...

    def provenance_sha256(self) -> str | None: ...

    def read_product_ids(self) -> list[str]: ...

    def read_products(
        self,
        *,
        observed_property: str | None = None,
        frequency: str | None = None,
        statistic: str | None = None,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]: ...

    def read_stations(self, *, on_issue: OnIssue = "warn") -> CatalogResult[pl.DataFrame]: ...

    def read_station_products(
        self,
        stations: list[str] | tuple[str, ...] | None = None,
        *,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]: ...

    def read_physical_facts(self) -> tuple[pl.DataFrame, dict[str, PhysicalFacts]]: ...

    def scan_source_series(self) -> pl.LazyFrame: ...

    def scan_stations(self) -> pl.LazyFrame: ...

    def scan_station_products(self) -> pl.LazyFrame: ...

    def scan_series_claims(self) -> pl.LazyFrame: ...

    def scan_station_metadata(self) -> pl.LazyFrame | None: ...

    def load_full_artifact(self) -> PackagedCatalogArtifact: ...

    def read_descriptor(self) -> dict[str, object]: ...

    def packaged_provenance_files(self) -> dict[str, bytes] | None: ...


def _catalog_provenance(
    provider_id: str,
    catalogue_version: object,
    provenance_sha256: str | None,
) -> CatalogProvenance:
    from rivretrieve import __version__

    return CatalogProvenance(
        source="packaged",
        provider_id=ProviderId(provider_id),
        rivretrieve_version=__version__,
        catalogue_version=catalogue_version if isinstance(catalogue_version, str) else None,
        artifact_id=None,
        artifact_path=None,
        artifact_hash=None,
        generated_at=None,
        retrieved_at=None,
        endpoints=(),
        query=None,
        response_version=None,
        catalogue_provenance_sha256=provenance_sha256,
    )


def _ensure_product_filter_value(name: str, value: object) -> None:
    if value is not None and not isinstance(value, str):
        raise FatalContractError(f"Product filter {name} must be a string or None")


def _filter_products_frame(
    data: pl.DataFrame,
    *,
    observed_property: str | None,
    frequency: str | None,
    statistic: str | None,
    on_issue: OnIssue,
) -> tuple[pl.DataFrame, tuple]:
    _ensure_product_filter_value("observed_property", observed_property)
    _ensure_product_filter_value("frequency", frequency)
    _ensure_product_filter_value("statistic", statistic)
    if frequency is not None and frequency != "unknown":
        frequency = canonicalize_frequency(frequency)
    for column_name, value in (
        ("observed_property", observed_property),
        ("frequency", frequency),
        ("statistic", statistic),
    ):
        if value is not None:
            data = data.filter(pl.col(column_name) == value)
    issues = validate_catalogue(data, PRODUCT_CATALOG_SCHEMA, on_issue=on_issue)
    return data, tuple(issues)


class DiskCatalogueStore:
    """Lazy on-disk v3 Parquet catalogue store for one packaged provider."""

    def __init__(self, provider_id: str, catalogue_path: Path) -> None:
        self.provider_id = provider_id
        self._path = Path(catalogue_path)
        self._lock = threading.RLock()
        self._format_doc: dict[str, object] | None = None
        self._provider_info_cache: dict[str, object] | None = None
        self._physical_facts_cache: tuple[pl.DataFrame, dict[str, PhysicalFacts]] | None = None
        self._full_artifact_cache: PackagedCatalogArtifact | None = None

    @property
    def catalogue_path(self) -> Path | None:
        return self._path

    def _validate_format_once(self) -> dict[str, object]:
        cached = self._format_doc
        if cached is not None:
            return cached
        with self._lock:
            if self._format_doc is None:
                _ensure_artifact_path(self._path)
                self._format_doc = _validate_format(self._path, self.provider_id)
            return self._format_doc

    def provider_info(self) -> dict[str, object]:
        cached = self._provider_info_cache
        if cached is not None:
            return dict(cached)
        with self._lock:
            if self._provider_info_cache is None:
                raw = _read_provider_json(self._path / "provider.json")
                df = _provider_info_to_df(raw)
                if df.height != 1:
                    raise CorruptCatalogArtifactError("Provider info must contain exactly one row")
                validate_catalogue(df, PROVIDER_INFO_CATALOG_SCHEMA, on_issue="raise")
                row = df.row(0, named=True)
                if row["provider_id"] != self.provider_id:
                    raise CorruptCatalogArtifactError(
                        f"provider.json provider_id {row['provider_id']!r} does not match {self.provider_id!r}"
                    )
                self._provider_info_cache = row
            return dict(self._provider_info_cache)

    def provenance_sha256(self) -> str | None:
        fmt = self._validate_format_once()
        value = fmt.get("provenance_sha256")
        return value if isinstance(value, str) else None

    def read_product_ids(self) -> list[str]:
        """Read ONLY products.parquet so rr.products() opens zero extra files."""
        if not self._path.exists():
            raise CorruptCatalogArtifactError(f"Packaged catalogue directory does not exist: {self._path}")
        if not self._path.is_dir():
            raise CorruptCatalogArtifactError(f"Packaged catalogue path is not a directory: {self._path}")
        products_path = self._path / "products.parquet"
        if products_path.is_symlink():
            raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {products_path}")
        if not products_path.is_file():
            raise CorruptCatalogArtifactError("Packaged catalogue artifact is missing required file: products.parquet")
        try:
            df = pl.read_parquet(products_path, low_memory=True)
        except pl.exceptions.PolarsError as exc:
            raise CorruptCatalogArtifactError(f"Unable to read parquet catalogue file: {products_path}") from exc
        validate_catalogue(df, PRODUCT_CATALOG_SCHEMA, on_issue="raise")
        return df["product_id"].to_list()

    def read_products(
        self,
        *,
        observed_property: str | None = None,
        frequency: str | None = None,
        statistic: str | None = None,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        products_path = self._path / "products.parquet"
        if products_path.is_symlink():
            raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {products_path}")
        if not products_path.is_file():
            raise CorruptCatalogArtifactError("Packaged catalogue artifact is missing required file: products.parquet")
        try:
            data = pl.read_parquet(products_path, low_memory=True)
        except (pl.exceptions.PolarsError, OSError) as exc:
            raise CorruptCatalogArtifactError(f"Unable to read parquet catalogue file: {products_path}") from exc
        data, issues = _filter_products_frame(
            data,
            observed_property=observed_property,
            frequency=frequency,
            statistic=statistic,
            on_issue=on_issue,
        )
        info = self.provider_info()
        return CatalogResult(
            data=data,
            provenance=_catalog_provenance(self.provider_id, info.get("catalogue_version"), self.provenance_sha256()),
            issues=issues,
        )

    def read_stations(self, *, on_issue: OnIssue = "warn") -> CatalogResult[pl.DataFrame]:
        data = self.scan_stations().collect(engine="streaming")
        issues = validate_catalogue(data, STATION_CATALOG_SCHEMA, on_issue=on_issue)
        info = self.provider_info()
        return CatalogResult(
            data=data,
            provenance=_catalog_provenance(self.provider_id, info.get("catalogue_version"), self.provenance_sha256()),
            issues=tuple(issues),
        )

    def read_station_products(
        self,
        stations: list[str] | tuple[str, ...] | None = None,
        *,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        lf = self.scan_station_products()
        if stations:
            lf = lf.filter(pl.col("station_id").is_in(list(stations)))
        data = lf.collect(engine="streaming")
        issues = validate_catalogue(data, STATION_PRODUCT_CATALOG_SCHEMA, on_issue=on_issue)
        info = self.provider_info()
        return CatalogResult(
            data=data,
            provenance=_catalog_provenance(self.provider_id, info.get("catalogue_version"), self.provenance_sha256()),
            issues=tuple(issues),
        )

    def read_physical_facts(self) -> tuple[pl.DataFrame, dict[str, PhysicalFacts]]:
        cached = self._physical_facts_cache
        if cached is not None:
            return cached
        with self._lock:
            if self._physical_facts_cache is None:
                self._validate_format_once()
                facts_path = self._path / "physical_facts.parquet"
                if facts_path.is_symlink():
                    raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {facts_path}")
                if not facts_path.is_file():
                    raise CorruptCatalogArtifactError(
                        "Catalogue format requires physical_facts.parquet; rebuild catalogue"
                    )
                try:
                    frame = pl.read_parquet(facts_path, low_memory=True)
                    facts_map = physical_facts_from_frame(frame)
                except (
                    pl.exceptions.PolarsError,
                    OSError,
                    ValueError,
                    TypeError,
                    ValidationError,
                    FatalContractError,
                ) as exc:
                    raise CorruptCatalogArtifactError(f"Unable to read physical_facts.parquet: {facts_path}") from exc
                self._physical_facts_cache = (frame, facts_map)
            return self._physical_facts_cache

    def _scan_validated_parquet(self, filename: str, expected_schema: pl.Schema) -> pl.LazyFrame:
        self._validate_format_once()
        path = self._path / filename
        if path.is_symlink():
            raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {path}")
        if not path.is_file():
            raise CorruptCatalogArtifactError(f"Catalogue format requires {filename}; rebuild catalogue")
        try:
            lf = pl.scan_parquet(path, low_memory=True)
            actual = lf.collect_schema()
        except pl.exceptions.PolarsError as exc:
            raise CorruptCatalogArtifactError(f"Unable to read {filename}: {path}") from exc
        if actual != expected_schema:
            raise CorruptCatalogArtifactError(f"{filename} has invalid schema")
        return lf

    def scan_source_series(self) -> pl.LazyFrame:
        return self._scan_validated_parquet("source_series.parquet", CATALOGUE_SOURCE_SERIES_SCHEMA.polars_schema)

    def scan_stations(self) -> pl.LazyFrame:
        return self._scan_validated_parquet("stations.parquet", STATION_CATALOG_SCHEMA.polars_schema)

    def scan_station_products(self) -> pl.LazyFrame:
        self._validate_format_once()
        path = self._path / "station_products.parquet"
        if path.is_symlink():
            raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {path}")
        if not path.is_file():
            raise CorruptCatalogArtifactError("Catalogue format requires station_products.parquet; rebuild catalogue")
        try:
            lf = pl.scan_parquet(path, low_memory=True)
            actual = lf.collect_schema()
        except (pl.exceptions.PolarsError, OSError) as exc:
            raise CorruptCatalogArtifactError(f"Unable to read station_products.parquet: {path}") from exc
        expected = STATION_PRODUCT_CATALOG_SCHEMA.polars_schema
        if actual != expected:
            if actual == pl.Schema({**expected, "availability": pl.Utf8}):
                return lf.with_columns(pl.col("availability").cast(AvailabilityDtype))
            raise CorruptCatalogArtifactError("station_products.parquet has invalid schema")
        return lf

    def scan_series_claims(self) -> pl.LazyFrame:
        return self._scan_validated_parquet("series_claims.parquet", CATALOGUE_SERIES_CLAIMS_SCHEMA.polars_schema)

    def scan_station_metadata(self) -> pl.LazyFrame | None:
        meta_path = self._path / "station_metadata.parquet"
        if meta_path.is_symlink():
            raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {meta_path}")
        if not meta_path.is_file():
            return None
        return pl.scan_parquet(meta_path, low_memory=True)

    def load_full_artifact(self) -> PackagedCatalogArtifact:
        cached = self._full_artifact_cache
        if cached is not None:
            return cached
        with self._lock:
            if self._full_artifact_cache is None:
                self._full_artifact_cache = load_packaged_catalogue_artifact(self._path, on_issue="raise")
            return self._full_artifact_cache

    def read_descriptor(self) -> dict[str, object]:
        descriptor_path = self._path / "croissant.json"
        if descriptor_path.is_symlink():
            raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {descriptor_path}")
        document = json.loads(descriptor_path.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise FatalContractError(f"Catalogue descriptor for {self.provider_id} must be a JSON object")
        return document

    def packaged_provenance_files(self) -> dict[str, bytes] | None:
        prov_json = self._path / "provenance.json"
        if prov_json.is_symlink():
            raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {prov_json}")
        if not prov_json.is_file():
            return None
        files: dict[str, bytes] = {}
        try:
            files["provenance.json"] = prov_json.read_bytes()
            for filename in EVIDENCE_FILENAMES.values():
                table_path = self._path / filename
                if table_path.is_symlink():
                    raise CorruptCatalogArtifactError(f"Catalogue files cannot be symlinks: {table_path}")
                if not table_path.is_file():
                    raise CorruptCatalogArtifactError(f"Packaged provenance is missing required file: {filename}")
                files[filename] = table_path.read_bytes()
            header = EvidenceHeader.model_validate_json(files["provenance.json"])
            if header.provider_id != self.provider_id:
                raise CorruptCatalogArtifactError(
                    f"Packaged provenance header provider_id {header.provider_id!r} does not match {self.provider_id!r}"
                )
            table_bytes = {name: payload for name, payload in files.items() if name != "provenance.json"}
            parse_catalogue_evidence(header, table_bytes)
        except CorruptCatalogArtifactError:
            raise
        except (ValidationError, FatalContractError, ValueError, TypeError, OSError, pl.exceptions.PolarsError) as exc:
            raise CorruptCatalogArtifactError(
                f"Packaged provenance validation failed for {self.provider_id!r}: {exc}"
            ) from exc
        return files


class MemoryCatalogueStore:
    """In-memory catalogue store wrapping a synthetic or preloaded PackagedCatalogArtifact."""

    def __init__(self, artifact: PackagedCatalogArtifact) -> None:
        self._artifact = artifact
        self.provider_id = str(artifact.provider_info["provider_id"])
        self._frames_lock = threading.RLock()
        self._facts_cache: tuple[pl.DataFrame, dict[str, PhysicalFacts]] | None = None
        self._series_frame_cache: pl.DataFrame | None = None

    @property
    def catalogue_path(self) -> Path | None:
        return self._artifact.catalogue_dir

    def provider_info(self) -> dict[str, object]:
        return dict(self._artifact.provider_info)

    def provenance_sha256(self) -> str | None:
        if self._artifact.provenance_sha256 is not None:
            return self._artifact.provenance_sha256
        if self._artifact.acquisition_provenance is not None:
            return sha256((self._artifact.acquisition_provenance.header.model_dump_json() + "\n").encode()).hexdigest()
        return None

    def read_product_ids(self) -> list[str]:
        if self._artifact.products.is_empty():
            return []
        return self._artifact.products["product_id"].to_list()

    def read_products(
        self,
        *,
        observed_property: str | None = None,
        frequency: str | None = None,
        statistic: str | None = None,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        data, issues = _filter_products_frame(
            self._artifact.products,
            observed_property=observed_property,
            frequency=frequency,
            statistic=statistic,
            on_issue=on_issue,
        )
        return CatalogResult(
            data=data,
            provenance=_catalog_provenance(
                self.provider_id, self._artifact.provider_info.get("catalogue_version"), self.provenance_sha256()
            ),
            issues=issues,
        )

    def read_stations(self, *, on_issue: OnIssue = "warn") -> CatalogResult[pl.DataFrame]:
        data = self._artifact.stations
        issues = validate_catalogue(data, STATION_CATALOG_SCHEMA, on_issue=on_issue)
        return CatalogResult(
            data=data,
            provenance=_catalog_provenance(
                self.provider_id, self._artifact.provider_info.get("catalogue_version"), self.provenance_sha256()
            ),
            issues=tuple(issues),
        )

    def read_station_products(
        self,
        stations: list[str] | tuple[str, ...] | None = None,
        *,
        on_issue: OnIssue = "warn",
    ) -> CatalogResult[pl.DataFrame]:
        data = self._artifact.station_products
        if stations:
            data = data.filter(pl.col("station_id").is_in(list(stations)))
        issues = validate_catalogue(data, STATION_PRODUCT_CATALOG_SCHEMA, on_issue=on_issue)
        return CatalogResult(
            data=data,
            provenance=_catalog_provenance(
                self.provider_id, self._artifact.provider_info.get("catalogue_version"), self.provenance_sha256()
            ),
            issues=tuple(issues),
        )

    def _ensure_source_frames(self) -> tuple[pl.DataFrame, dict[str, PhysicalFacts], pl.DataFrame]:
        if self._facts_cache is not None and self._series_frame_cache is not None:
            return self._facts_cache[0], self._facts_cache[1], self._series_frame_cache
        with self._frames_lock:
            if self._facts_cache is None or self._series_frame_cache is None:
                tables = _artifact_source_series_tables(self._artifact)
                inst_dict = object.__getattribute__(self._artifact, "__dict__")
                if tables is not None and inst_dict.get("source_descriptions") is None:
                    facts_df, series_df, facts_map = tables
                else:
                    descs = self._artifact.source_descriptions
                    if descs is None:
                        descs = SourceDescriptions(provider_id=self.provider_id, descriptions=())
                    facts_df, series_df = source_descriptions_to_frames(descs)
                    facts_map = {facts.facts_id: facts for desc in descs.descriptions for facts in desc.facts}
                self._facts_cache = (facts_df, facts_map)
                self._series_frame_cache = series_df
            return self._facts_cache[0], self._facts_cache[1], self._series_frame_cache

    def read_physical_facts(self) -> tuple[pl.DataFrame, dict[str, PhysicalFacts]]:
        facts_df, facts_map, _ = self._ensure_source_frames()
        return facts_df, facts_map

    def scan_source_series(self) -> pl.LazyFrame:
        _, _, series_df = self._ensure_source_frames()
        return series_df.lazy()

    def scan_stations(self) -> pl.LazyFrame:
        return self._artifact.stations.lazy()

    def scan_station_products(self) -> pl.LazyFrame:
        return self._artifact.station_products.lazy()

    def scan_series_claims(self) -> pl.LazyFrame:
        claims = self._artifact.catalogue_claims
        if claims is None:
            return pl.DataFrame(schema=CATALOGUE_SERIES_CLAIMS_SCHEMA.polars_schema).lazy()
        return claims.lazy()

    def scan_station_metadata(self) -> pl.LazyFrame | None:
        return None

    def load_full_artifact(self) -> PackagedCatalogArtifact:
        return self._artifact

    def read_descriptor(self) -> dict[str, object]:
        if self._artifact.catalogue_dir is not None:
            return DiskCatalogueStore(self.provider_id, self._artifact.catalogue_dir).read_descriptor()
        raise FatalContractError(f"Catalogue descriptor for {self.provider_id} is unavailable in memory-only store")

    def packaged_provenance_files(self) -> dict[str, bytes] | None:
        if self._artifact.catalogue_dir is not None:
            return DiskCatalogueStore(self.provider_id, self._artifact.catalogue_dir).packaged_provenance_files()
        if self._artifact.acquisition_provenance is None:
            return None
        return encode_catalogue_evidence(self._artifact.acquisition_provenance)
