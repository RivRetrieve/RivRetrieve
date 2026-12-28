"""Genuine format-v4 synthetic catalogue publication and session-level template caching."""

from __future__ import annotations

import hashlib
import shutil
import threading
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    ArchiveMemberReference,
    CatalogueBuildInputs,
    CodeReference,
    EvidenceReference,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputUse,
    SourceStatement,
    Transformation,
    complete_transformed_fact_universe,
)
from rivretrieve._internal.catalogue_origins import (
    Authored,
    AuthoredValue,
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    NativeColumn,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE
from rivretrieve._internal.catalogues.native import RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
)
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from tests._synthetic.specs import (
    SyntheticCatalogueSpec,
    SyntheticProductSpec,
    SyntheticStationSpec,
)

_DEFAULT_NATIVE_RETRIEVED_AT = RetrievedAt(datetime(2026, 1, 1, tzinfo=UTC))


def _default_spec(provider_id: str, extra_files: Mapping[str, bytes] | None = None) -> SyntheticCatalogueSpec:
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        stations=(SyntheticStationSpec(station_id="S1", station_name="Alpha", extra_metadata={"region_code": "R1"}),),
        products=(SyntheticProductSpec(product_id="discharge_daily_mean"),),
        extra_files=extra_files,
    )


def _infer_metadata_fields(spec: SyntheticCatalogueSpec) -> tuple[StationMetadataField, ...]:
    if spec.metadata_fields is not None:
        return spec.metadata_fields
    fields: list[StationMetadataField] = [
        StationMetadataField("station_label", "String", core_column="station_name"),
    ]
    extra_keys: list[str] = []
    for station in spec.stations:
        for key in station.extra_metadata:
            if key not in extra_keys:
                extra_keys.append(key)
    for key in extra_keys:
        sample = next((s.extra_metadata[key] for s in spec.stations if key in s.extra_metadata), None)
        if isinstance(sample, bool):
            dtype = "Boolean"
        elif isinstance(sample, int):
            dtype = "Int64"
        elif isinstance(sample, float):
            dtype = "Float64"
        else:
            dtype = "String"
        fields.append(StationMetadataField(key, dtype))
    return tuple(fields)


def write_synthetic_v4_catalogue(
    catalogue_dir: Path,
    provider_id: str,
    *,
    spec: SyntheticCatalogueSpec | None = None,
    extra_files: Mapping[str, bytes] | None = None,
) -> Path:
    """Publish a genuine format-v4 packaged catalogue through publish_catalogue_dir."""
    resolved = spec if spec is not None else _default_spec(provider_id, extra_files=extra_files)
    if resolved.provider_id != provider_id:
        raise ValueError(f"Spec provider_id {resolved.provider_id!r} does not match {provider_id!r}")
    merged_extra: dict[str, bytes] = {}
    if resolved.extra_files:
        merged_extra.update(resolved.extra_files)
    if extra_files:
        merged_extra.update(extra_files)

    metadata_fields = _infer_metadata_fields(resolved)
    extra_column_names = [f.source_field for f in metadata_fields if f.source_field != "station_label"]
    native_rows: list[dict[str, object]] = []
    for station in resolved.stations:
        row: dict[str, object] = {
            "station_code": station.station_id,
            "station_label": station.station_name,
            "lat": station.latitude,
            "lon": station.longitude,
        }
        for col in extra_column_names:
            row[col] = station.extra_metadata.get(col)
        native_rows.append(row)
    native_frame = pl.DataFrame(native_rows)
    native = stamp_native_table(native_frame, _DEFAULT_NATIVE_RETRIEVED_AT)
    catalogue_dir.parent.mkdir(parents=True, exist_ok=True)
    native_path = catalogue_dir.parent / f"{provider_id}.native.parquet"
    native.data.write_parquet(native_path)
    native_bytes = native_path.read_bytes()
    native_path.unlink()
    native_sha = hashlib.sha256(native_bytes).hexdigest()

    native_rel = f"maintenance/catalogue/{provider_id}/official/native.parquet"
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64

    resolved_series = resolved.resolved_series()
    pair_entries: dict[tuple[str, str], tuple[str, str | None, object, object]] = {}
    for entry in resolved_series:
        pair_key = (entry.station_id, entry.product_id)
        if pair_key not in pair_entries:
            pair_entries[pair_key] = (
                entry.availability,
                entry.availability_reason,
                entry.published_record_start_date,
                entry.published_record_end_date,
            )

    fact_bindings: list[FactBinding] = [
        FactBinding(
            fact_group="source_stations",
            facts=("source.station.registry",),
            source_id=provider_id,
            acquisition_id="stations_snapshot",
        )
    ]
    fact_universe: list[str] = ["source.station.registry"]
    if resolved.row_availability_locators:
        availability_facts = tuple(
            f"source.station_product:{station_id}:{product_id}.availability" for station_id, product_id in pair_entries
        )
        fact_bindings.append(
            FactBinding(
                fact_group="source_availability",
                facts=availability_facts,
                source_id=provider_id,
                acquisition_id="stations_snapshot",
            )
        )
        fact_universe.extend(availability_facts)

    statements: list[SourceStatement] = []
    terms_facts: list[str] = []
    if resolved.license_text is not None:
        terms_facts.append("source.terms.license")
        statements.append(
            SourceStatement(
                kind="license",
                exact_text=resolved.license_text,
                recording_id="terms_recording",
                fact="source.terms.license",
                verification_status="verified_public_recording",
            )
        )
    if resolved.citation_text is not None:
        terms_facts.append("source.terms.citation")
        statements.append(
            SourceStatement(
                kind="citation",
                exact_text=resolved.citation_text,
                recording_id="terms_recording",
                fact="source.terms.citation",
                verification_status="verified_public_recording",
            )
        )
    evidence_refs: tuple[EvidenceReference, ...] = ()
    recording_ids: tuple[str, ...] = ()
    if statements:
        recording_ids = ("terms_recording",)
        evidence_refs = (
            EvidenceReference(
                evidence_id="terms_evidence",
                description="Synthetic terms recording",
                recording=RecordingReference(
                    recording_id="terms_recording",
                    repository_path=f"maintenance/catalogue/{provider_id}/terms.recording.json",
                    source_url="https://example.test/stations",
                    retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
                    media_type="text/plain",
                    sha256="d" * 64,
                ),
            ),
        )
        fact_bindings.append(
            FactBinding(
                fact_group="source_terms",
                facts=tuple(terms_facts),
                source_id=provider_id,
                acquisition_id="stations_snapshot",
            )
        )
        fact_universe.extend(terms_facts)

    base_prov = AcquisitionProvenance(
        schema_version=2,
        provider_id=provider_id,
        native_table=NativeTableIdentity(
            location_kind="retained",
            repository_path=native_rel,
            revision=rev,
            sha256=native_sha,
            byte_size=len(native_bytes),
        ),
        source_records=(
            {
                "source_id": provider_id,
                "issuer": resolved.name,
                "evidence": evidence_refs,
                "statements": tuple(statements),
                "acquisitions": (
                    AcquisitionRecord(
                        acquisition_id="stations_snapshot",
                        method="http_request",
                        instant_type="retrieval",
                        description="Synthetic station list",
                        requested_from=("https://example.test/stations",),
                        retrieved_at_start=datetime(2026, 1, 1, tzinfo=UTC),
                        recording_ids=recording_ids,
                    ),
                ),
            },
        ),
        fact_bindings=tuple(fact_bindings),
        fact_universe=tuple(fact_universe),
    )
    provenance = complete_transformed_fact_universe(
        base_prov,
        CATALOGUE_FACT_UNIVERSE,
        transformation=Transformation(
            name="synthetic_catalogue_harmonisation",
            external_inputs=(ExternalFactReference(source_id=provider_id, fact="source.station.registry"),),
        ),
    )

    repo = "https://github.com/RivRetrieve/RivRetrieve"
    build_inputs = CatalogueBuildInputs(
        build=CodeReference(
            repository=repo,
            revision=rev,
            repository_path=f"src/rivretrieve/_internal/providers/{provider_id}/generate_catalogue.py",
            symbol="write_catalogue",
        ),
        declarations=(
            CodeReference(
                repository=repo,
                revision=rev,
                repository_path=f"src/rivretrieve/_internal/providers/{provider_id}/origins.py",
                symbol="build_acquisition_provenance",
            ),
            CodeReference(
                repository=repo,
                revision=rev,
                repository_path=f"src/rivretrieve/_internal/providers/{provider_id}/origins.py",
                symbol="STATION_METADATA_FIELDS",
            ),
            CodeReference(
                repository=repo,
                revision=rev,
                repository_path=f"src/rivretrieve/_internal/providers/{provider_id}/generate_catalogue.py",
                symbol="build_catalogue",
            ),
        ),
        inputs=(
            RetainedInputUse(
                reference=ArchiveMemberReference(
                    archive_repository="https://github.com/RivRetrieve/verification-evidence",
                    archive_revision=archive_rev,
                    collection_id=f"{provider_id}-native-v1",
                    manifest_sha256=manifest_sha,
                    artifact_id="official-native",
                    role="derived_input",
                    sha256=native_sha,
                    byte_size=len(native_bytes),
                ),
                usage="native_table",
                facts=("source.station.registry",),
            ),
        ),
    )

    origins = {
        "provider_id": Authored(AuthoredValue(provider_id)),
        "station_id": Field(NativeColumn("station_code")),
        "latitude": Field(NativeColumn("lat")),
        "longitude": Field(NativeColumn("lon")),
        "crs": Documented(DocumentedValue("EPSG:4326"), Evidence("https://example.test/docs")),
    }

    descriptions: list[SourceDescription] = []
    for entry in resolved_series:
        product = resolved.product_by_id(entry.product_id)
        facts = entry.facts if entry.facts is not None else product.physical_facts()
        descriptions.append(
            SourceDescription(
                product_id=entry.product_id,
                station_id=entry.station_id,
                native_coordinate=product.native_coordinate,
                identity=entry.identity(provider_id, product),
                variant=entry.variant,
                facts=(facts,),
            )
        )
    source_descriptions = SourceDescriptions(provider_id=provider_id, descriptions=tuple(descriptions))

    products = pl.DataFrame(
        [
            product_row(provider_id, product.product_id, product.native_coordinate, product.physical_facts())
            for product in resolved.products
        ],
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    )
    stations = pl.DataFrame(
        [
            {
                "provider_id": provider_id,
                "station_id": station.station_id,
                "latitude": station.latitude,
                "longitude": station.longitude,
                "crs": station.crs,
            }
            for station in resolved.stations
        ],
        schema=STATION_CATALOG_SCHEMA.polars_schema,
    )
    station_products = pl.DataFrame(
        [
            {
                "provider_id": provider_id,
                "station_id": station_id,
                "product_id": product_id,
                "availability": availability,
                "availability_reason": availability_reason,
                "published_record_start_date": start_date,
                "published_record_end_date": end_date,
                "last_catalogue_check": resolved.last_catalogue_check,
            }
            for (station_id, product_id), (
                availability,
                availability_reason,
                start_date,
                end_date,
            ) in pair_entries.items()
        ],
        schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema,
    )
    provider_info: dict[str, object] = {
        "provider_id": provider_id,
        "name": resolved.name,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": resolved.bulk_observations,
        "catalogue_version": resolved.catalogue_version,
        "license": resolved.license_text,
        "citation": resolved.citation_text,
    }

    publish_catalogue_dir(
        catalogue_dir,
        provider_info=provider_info,
        products=products,
        stations=stations,
        station_products=station_products,
        provenance=provenance,
        origins=(origins,),
        build_inputs=build_inputs,
        native_table=native,
        metadata_fields=metadata_fields,
        station_metadata_notice=resolved.station_metadata_notice,
        source_descriptions=source_descriptions,
        extra_files=merged_extra or None,
    )
    return catalogue_dir


class CatalogueTemplateCache:
    """Session-scoped worker-local cache of published v4 synthetic catalogues."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._lock = threading.Lock()
        self._templates: dict[str, Path] = {}

    def template_for(self, spec: SyntheticCatalogueSpec) -> Path:
        key = spec.cache_fingerprint()
        cached = self._templates.get(key)
        if cached is not None:
            return cached
        with self._lock:
            cached = self._templates.get(key)
            if cached is not None:
                return cached
            target = self._root / key / "catalogue"
            write_synthetic_v4_catalogue(target, spec.provider_id, spec=spec)
            self._templates[key] = target
            return target

    def materialize(self, spec: SyntheticCatalogueSpec, destination: Path) -> Path:
        """Copy a cached format-v4 catalogue into an isolated per-test directory."""
        source = self.template_for(spec)
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(source, destination)
        return destination
