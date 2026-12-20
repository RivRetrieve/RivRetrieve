"""catalogue metadata : AcquisitionProvenance × OriginDeclarations × CatalogueFiles → MetadataFiles (pure)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
    from rivretrieve._internal.engine import ProviderConfig
    from rivretrieve._internal.provider_series import SeriesMapping

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    CodeReference,
    ExternalFactReference,
    FactBinding,
    Transformation,
)
from rivretrieve._internal.catalogue_origins import Field, OriginDeclarations
from rivretrieve._internal.catalogues._metadata_v3_shim import (
    LEGACY_FORMAT_VERSION,
    SOURCE_METADATA_SCHEMA,
    MetadataField,
    build_station_metadata,
    metadata_support_fact,
    source_metadata_frame,
    validate_metadata_fields,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FORMAT_VERSION
from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
from rivretrieve._internal.catalogues.evidence import CatalogueEvidence, normalize_provenance
from rivretrieve._internal.catalogues.evidence_encoding import encode_catalogue_evidence, reconstruct_provenance
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.schemas import CATALOGUE_SERIES_CLAIMS_SCHEMA
from rivretrieve._internal.catalogues.source_series import SourceDescriptions, encode_source_descriptions_parquet
from rivretrieve._internal.catalogues.station_metadata import (
    StationMetadataField,
    build_station_metadata_v4,
    metadata_field_support_fact,
    validate_station_metadata_fields,
)
from rivretrieve._internal.catalogues.terms import verified_catalogue_terms
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.publication_identity import publication_identity_fields
from rivretrieve._internal.station_metadata import (
    METADATA_FIELD_CATALOG_FILENAME,
    SOURCE_SCOPES_COLUMN,
    validate_v4_metadata_table,
)


def _is_legacy_v3_publication(
    metadata_fields: tuple[StationMetadataField | MetadataField, ...],
    station_metadata: pl.DataFrame | None,
) -> bool:
    if any(isinstance(item, MetadataField) for item in metadata_fields):
        return True
    if any(isinstance(item, StationMetadataField) for item in metadata_fields):
        return False
    return station_metadata is not None and station_metadata.schema == SOURCE_METADATA_SCHEMA


def build_catalogue_metadata(
    provenance: AcquisitionProvenance | CatalogueEvidence,
    origins: Sequence[OriginDeclarations],
    files: Mapping[str, bytes],
    *,
    build_inputs: CatalogueBuildInputs | None = None,
    native_table: NativeTable | None = None,
    metadata_fields: tuple[StationMetadataField | MetadataField, ...] | None = None,
    station_metadata: pl.DataFrame | None = None,
    metadata_field_catalog: Sequence[Mapping[str, Any]] | None = None,
    metadata_implementation: tuple[str, str] | None = None,
    station_metadata_notice: str | None = None,
    transformation_implementations: Mapping[str, tuple[str, str]] | None = None,
    source_descriptions: SourceDescriptions | None = None,
    source_config: ProviderConfig | None = None,
    source_describer: Callable[[PackagedCatalogArtifact], SourceDescriptions] | None = None,
    source_mappings: Mapping[str, SeriesMapping] | None = None,
    catalogue_claims: pl.DataFrame | None = None,
    extra_files: Mapping[str, bytes] | None = None,
) -> dict[str, bytes]:
    """Encode catalogue evidence, metadata and the descriptor from explicit inputs."""
    if build_inputs is None or native_table is None:
        raise FatalContractError("Catalogue publication requires explicit build_inputs and native_table")
    if metadata_fields is None:
        raise FatalContractError("Catalogue publication requires explicit metadata_fields")
    if not origins or not isinstance(station_origin := origins[0].get("station_id"), Field):
        raise FatalContractError("Metadata publication requires an explicit native station identity field")
    if any(origin.get("station_id") != station_origin for origin in origins):
        raise FatalContractError("Metadata publication requires consistent station identity declarations")
    stations = pl.read_parquet(BytesIO(files["stations.parquet"]))
    station_products = pl.read_parquet(BytesIO(files["station_products.parquet"]))
    provider_id = (
        provenance.provider_id if isinstance(provenance, AcquisitionProvenance) else provenance.header.provider_id
    )
    use_v3 = _is_legacy_v3_publication(metadata_fields, station_metadata)
    field_catalog_bytes: bytes | None = None
    if use_v3:
        legacy_fields = cast("tuple[MetadataField, ...]", metadata_fields)
        if any(not isinstance(item, MetadataField) for item in metadata_fields):
            raise FatalContractError("Cannot mix v3 MetadataField and v4 StationMetadataField declarations")
        if metadata_field_catalog is not None:
            raise FatalContractError("Legacy v3 station metadata does not accept metadata_field_catalog")
        if station_metadata is None:
            if metadata_implementation is not None:
                raise FatalContractError("A metadata implementation requires an explicit station metadata projection")
            native_uses = tuple(item for item in build_inputs.inputs if item.usage == "native_table")
            native_fact_set = set(native_uses[0].facts) if len(native_uses) == 1 else set()
            for field in legacy_fields:
                if any(
                    name not in native_table.data.columns
                    for name in (field.source_field, field.datum_field)
                    if name is not None
                ):
                    raise FatalContractError(
                        "Metadata fields outside the native table require an explicit station metadata projection"
                    )
                if field.source_facts and not set(field.source_facts) <= native_fact_set:
                    raise FatalContractError(
                        "Alternate metadata sources require an explicit station metadata projection"
                    )
            station_metadata = build_station_metadata(
                provider_id, native_table, stations, station_origin, legacy_fields
            )
        else:
            if metadata_implementation is None:
                raise FatalContractError(
                    "An explicit station metadata projection requires its implementation declaration"
                )
            validated = source_metadata_frame(stations.select("provider_id", "station_id"), station_metadata)
            if validated.height != station_metadata.height:
                raise FatalContractError("Station metadata contains identities outside the canonical catalogue")
            station_metadata = validated
        validate_metadata_fields(station_metadata, legacy_fields)
        for field in legacy_fields:
            if not field.source_facts and any(
                name not in native_table.data.columns
                for name in (field.source_field, field.datum_field)
                if name is not None
            ):
                raise FatalContractError(
                    "Metadata fields outside the historical native table require explicit source facts"
                )
        if metadata_implementation is not None:
            _validate_native_metadata_projection(
                provider_id, native_table, stations, station_origin, legacy_fields, station_metadata
            )
        bound = _bind_catalogue_build_inputs(
            provenance,
            build_inputs,
            station_metadata,
            metadata_fields=legacy_fields,
            metadata_implementation=metadata_implementation,
            transformation_implementations=transformation_implementations,
        )
        format_version = LEGACY_FORMAT_VERSION
    else:
        v4_fields = cast("tuple[StationMetadataField, ...]", metadata_fields)
        if any(not isinstance(item, StationMetadataField) for item in metadata_fields):
            raise FatalContractError("Cannot mix v3 MetadataField and v4 StationMetadataField declarations")
        if station_metadata is None:
            if metadata_implementation is not None:
                raise FatalContractError("A metadata implementation requires an explicit station metadata projection")
            if metadata_field_catalog is not None:
                raise FatalContractError("A metadata field catalog requires an explicit station metadata projection")
            native_uses = tuple(item for item in build_inputs.inputs if item.usage == "native_table")
            native_fact_set = set(native_uses[0].facts) if len(native_uses) == 1 else set()
            for field in v4_fields:
                if any(
                    name not in native_table.data.columns
                    for name in (field.source_field, field.datum_field)
                    if name is not None
                ):
                    raise FatalContractError(
                        "Metadata fields outside the native table require an explicit station metadata projection"
                    )
                if field.source_facts and not set(field.source_facts) <= native_fact_set:
                    raise FatalContractError(
                        "Alternate metadata sources require an explicit station metadata projection"
                    )
            station_metadata, built_catalog = build_station_metadata_v4(
                provider_id, native_table, stations, station_origin, v4_fields
            )
            field_catalog: Sequence[Mapping[str, Any]] = built_catalog
        else:
            if metadata_implementation is None:
                raise FatalContractError(
                    "An explicit station metadata projection requires its implementation declaration"
                )
            if metadata_field_catalog is None:
                raise FatalContractError("An explicit v4 station metadata projection requires metadata_field_catalog")
            station_metadata = validate_v4_metadata_table(
                provider_id,
                station_metadata,
                metadata_field_catalog,
                expected_stations=stations.select("provider_id", "station_id"),
            )
            if station_metadata.height != stations.select("provider_id", "station_id").unique().height:
                raise FatalContractError("Station metadata contains identities outside the canonical catalogue")
            field_catalog = metadata_field_catalog
        validate_station_metadata_fields(
            provider_id, station_metadata, field_catalog, v4_fields, allow_source_scopes=True
        )
        for field in v4_fields:
            if not field.source_facts and any(
                name not in native_table.data.columns
                for name in (field.source_field, field.datum_field)
                if name is not None
            ):
                raise FatalContractError(
                    "Metadata fields outside the historical native table require explicit source facts"
                )
        if metadata_implementation is not None:
            _validate_native_metadata_projection_v4(
                provider_id, native_table, stations, station_origin, v4_fields, station_metadata, field_catalog
            )
        bound = _bind_catalogue_build_inputs_v4(
            provenance,
            build_inputs,
            field_catalog,
            metadata_fields=v4_fields,
            metadata_implementation=metadata_implementation,
            transformation_implementations=transformation_implementations,
        )
        field_catalog_bytes = (
            json.dumps(list(field_catalog), ensure_ascii=False, separators=(",", ":")) + "\n"
        ).encode("utf-8")
        format_version = CATALOGUE_FORMAT_VERSION
    evidence = normalize_provenance(
        bound,
        stations=stations,
        station_products=station_products,
        row_locator_requirements=(
            provenance.header.row_locator_requirements if isinstance(provenance, CatalogueEvidence) else ()
        ),
    )
    raw_provider_info = json.loads(files["provider.json"])
    verified_terms = verified_catalogue_terms(evidence)
    if (raw_provider_info.get("license"), raw_provider_info.get("citation")) != (
        verified_terms.get("license"),
        verified_terms.get("citation"),
    ):
        raise FatalContractError(
            f"provider.json terms do not match verified_catalogue_terms for {evidence.header.provider_id}"
        )
    metadata = encode_catalogue_evidence(evidence)
    buffer = BytesIO()
    station_metadata.write_parquet(buffer, compression="zstd", statistics=True)
    metadata["station_metadata.parquet"] = buffer.getvalue()
    if field_catalog_bytes is not None:
        metadata[METADATA_FIELD_CATALOG_FILENAME] = field_catalog_bytes
    if source_descriptions is None:
        from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components
        from rivretrieve._internal.catalogues.source_descriptions import (
            build_source_descriptions,
            content_identified_descriptions,
        )

        artifact = packaged_catalogue_artifact_from_components(
            raw_provider_info,
            pl.read_parquet(BytesIO(files["products.parquet"])),
            pl.read_parquet(BytesIO(files["stations.parquet"])),
            pl.read_parquet(BytesIO(files["station_products.parquet"])),
            acquisition_provenance=evidence,
            withheld_rows_already_applied=True,
        )
        if source_describer is not None:
            source_descriptions = content_identified_descriptions(source_describer(artifact))
        else:
            if artifact.products.height and source_config is None:
                raise ValueError("Catalogue publication requires explicit source_config or source_describer")
            source_descriptions = build_source_descriptions(artifact, source_config, mappings=source_mappings)
    if source_descriptions.provider_id != evidence.header.provider_id:
        raise ValueError("Source descriptions provider does not match catalogue evidence")
    physical_facts_bytes, source_series_bytes = encode_source_descriptions_parquet(source_descriptions)
    metadata["physical_facts.parquet"] = physical_facts_bytes
    metadata["source_series.parquet"] = source_series_bytes
    format_identity: dict[str, object] = {
        "catalogue_format_version": format_version,
        "provenance_sha256": sha256(metadata["provenance.json"]).hexdigest(),
    }
    format_identity.update(publication_identity_fields((evidence.header.provider_id,)))
    metadata["format.json"] = (json.dumps(format_identity, separators=(",", ":")) + "\n").encode()
    claims = (
        catalogue_claims
        if catalogue_claims is not None
        else pl.DataFrame(schema=CATALOGUE_SERIES_CLAIMS_SCHEMA.polars_schema)
    )
    buffer = BytesIO()
    claims.write_parquet(buffer, compression="zstd", statistics=True)
    metadata["series_claims.parquet"] = buffer.getvalue()
    descriptor_files = {**files, **metadata}
    if extra_files:
        reserved = set(descriptor_files) | {"croissant.json"}
        collision = sorted(set(extra_files) & reserved)
        if collision:
            raise FatalContractError(f"Extra catalogue files collide with reserved files: {', '.join(collision)}")
        descriptor_files.update(extra_files)
    descriptor = build_catalogue_descriptor(
        evidence, origins, descriptor_files, station_metadata_notice=station_metadata_notice
    )
    metadata["croissant.json"] = (json.dumps(descriptor, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    return metadata


def publish_catalogue_dir(
    out_dir: Path,
    *,
    provider_info: Mapping[str, object],
    products: pl.DataFrame,
    stations: pl.DataFrame,
    station_products: pl.DataFrame,
    provenance: AcquisitionProvenance | CatalogueEvidence,
    origins: Sequence[OriginDeclarations],
    build_inputs: CatalogueBuildInputs | None,
    native_table: NativeTable | None,
    metadata_fields: tuple[StationMetadataField | MetadataField, ...] | None,
    station_metadata: pl.DataFrame | None = None,
    metadata_field_catalog: Sequence[Mapping[str, Any]] | None = None,
    metadata_implementation: tuple[str, str] | None = None,
    station_metadata_notice: str | None = None,
    transformation_implementations: Mapping[str, tuple[str, str]] | None = None,
    source_descriptions: SourceDescriptions | None = None,
    source_config: ProviderConfig | None = None,
    source_describer: Callable[[PackagedCatalogArtifact], SourceDescriptions] | None = None,
    source_mappings: Mapping[str, SeriesMapping] | None = None,
    catalogue_claims: pl.DataFrame | None = None,
    extra_files: Mapping[str, bytes] | None = None,
    provider_json_bytes: bytes | None = None,
    products_parquet_statistics: bool = True,
    verify_metadata: Callable[[Mapping[str, bytes]], None] | None = None,
) -> dict[str, bytes]:
    """Serialize core catalogue tables, build metadata, and write all files to ``out_dir``."""
    products_buf = BytesIO()
    products.write_parquet(products_buf, statistics=products_parquet_statistics)
    stations_buf = BytesIO()
    stations.write_parquet(stations_buf)
    pairs_buf = BytesIO()
    station_products.write_parquet(pairs_buf)
    files: dict[str, bytes] = {
        "provider.json": (
            provider_json_bytes
            if provider_json_bytes is not None
            else (json.dumps(provider_info, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        ),
        "products.parquet": products_buf.getvalue(),
        "stations.parquet": stations_buf.getvalue(),
        "station_products.parquet": pairs_buf.getvalue(),
    }
    metadata = build_catalogue_metadata(
        provenance,
        origins,
        files,
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=metadata_fields,
        station_metadata=station_metadata,
        metadata_field_catalog=metadata_field_catalog,
        metadata_implementation=metadata_implementation,
        station_metadata_notice=station_metadata_notice,
        transformation_implementations=transformation_implementations,
        source_descriptions=source_descriptions,
        source_config=source_config,
        source_describer=source_describer,
        source_mappings=source_mappings,
        catalogue_claims=catalogue_claims,
        extra_files=extra_files,
    )
    if verify_metadata is not None:
        verify_metadata(metadata)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, content in {**files, **metadata, **(extra_files or {})}.items():
        (out_dir / name).write_bytes(content)
    return metadata


def _validate_native_metadata_projection(
    provider_id: str,
    native_table: NativeTable,
    stations: pl.DataFrame,
    station_origin: Field,
    fields: tuple[MetadataField, ...],
    metadata: pl.DataFrame,
) -> None:
    """Check historical-native support only where a declared field is exposed."""
    for field in fields:
        if field.source_facts:
            continue
        exposed = metadata.filter(
            (pl.col("state") != "no_metadata")
            & (pl.col("attribute_role") == field.attribute_role)
            & pl.col("source_scope").eq_missing(field.source_scope)
            & (pl.col("source_field") == field.source_field)
        )
        if exposed.is_empty():
            continue
        selected_stations = stations.join(exposed.select("station_id"), on="station_id", how="semi")
        projected = build_station_metadata(provider_id, native_table, selected_stations, station_origin, (field,))
        expected = {
            row["station_id"]: row for row in projected.filter(pl.col("state") != "no_metadata").iter_rows(named=True)
        }
        for row in exposed.iter_rows(named=True):
            native_row = expected[row["station_id"]]
            # Compare JSON scalars, not incidental whitespace or escape spelling.
            encoded = row.pop("source_value")
            native_encoded = native_row.pop("source_value")
            value = json.loads(encoded) if encoded is not None else None
            native_value = json.loads(native_encoded) if native_encoded is not None else None
            if row != native_row or type(value) is not type(native_value) or value != native_value:
                raise FatalContractError("Station metadata conflicts with its historical native projection")


def _validate_native_metadata_projection_v4(
    provider_id: str,
    native_table: NativeTable,
    stations: pl.DataFrame,
    station_origin: Field,
    fields: tuple[StationMetadataField, ...],
    metadata: pl.DataFrame,
    field_catalog: Sequence[Mapping[str, Any]],
) -> None:
    by_key = {
        (entry["source_scope"], entry["source_field"]): entry
        for entry in field_catalog
        if entry["source_field"] != SOURCE_SCOPES_COLUMN
    }
    for field in fields:
        if field.source_facts:
            continue
        projected, projected_catalog = build_station_metadata_v4(
            provider_id, native_table, stations, station_origin, (field,)
        )
        entry = by_key.get((field.source_scope, field.source_field))
        if entry is None:
            continue
        if entry["in_extra"]:
            expected_col = projected_catalog[0]["column"]
            actual_series = metadata[entry["column"]]
            expected_series = (
                projected[expected_col]
                if projected_catalog[0]["in_extra"]
                else projected[cast("str", field.core_column)]
            )
            if not actual_series.eq_missing(expected_series).all():
                raise FatalContractError("Station metadata conflicts with its historical native projection")
        elif (
            field.core_column is not None
            and not metadata[field.core_column].eq_missing(projected[field.core_column]).all()
        ):
            raise FatalContractError("Station metadata conflicts with its historical native projection")
        if field.datum_field is not None:
            datum_entry = by_key.get((field.source_scope, field.datum_field))
            datum_proj_entry = next(
                item
                for item in projected_catalog
                if item["source_field"] == field.datum_field and item["source_scope"] == field.source_scope
            )
            if datum_entry is not None:
                actual_datum = (
                    metadata[datum_entry["column"]] if datum_entry["in_extra"] else metadata["elevation_datum"]
                )
                expected_datum = (
                    projected[datum_proj_entry["column"]]
                    if datum_proj_entry["in_extra"]
                    else projected["elevation_datum"]
                )
                if not actual_datum.eq_missing(expected_datum).all():
                    raise FatalContractError("Station metadata datum conflicts with its historical native projection")


def _bind_catalogue_build_inputs_v4(
    provenance: AcquisitionProvenance | CatalogueEvidence,
    build_inputs: CatalogueBuildInputs,
    field_catalog: Sequence[Mapping[str, Any]],
    *,
    metadata_fields: tuple[StationMetadataField, ...] = (),
    metadata_implementation: tuple[str, str] | None = None,
    transformation_implementations: Mapping[str, tuple[str, str]] | None = None,
) -> AcquisitionProvenance:
    original = reconstruct_provenance(provenance) if isinstance(provenance, CatalogueEvidence) else provenance
    build_inputs = CatalogueBuildInputs.model_validate(build_inputs.model_dump(mode="python"))
    native_uses = tuple(item for item in build_inputs.inputs if item.usage == "native_table")
    if len(native_uses) != 1:
        raise FatalContractError("Catalogue publication requires one explicitly adopted native table")
    native = original.native_table
    reference = native_uses[0].reference
    if (
        native is None
        or reference.sha256 != native.sha256
        or (native.byte_size is not None and reference.byte_size != native.byte_size)
    ):
        raise FatalContractError("Adopted native input must match the historical native byte identity")
    declarations = tuple(
        reference
        for reference in build_inputs.declarations
        if reference.repository == build_inputs.build.repository
        and reference.symbol in {"build_acquisition_provenance", "build_modern_acquisition_provenance"}
    )
    if len(declarations) != 1:
        raise FatalContractError("Catalogue publication requires one exact origins declaration reference")
    payload = original.model_dump(mode="python")
    payload["build_inputs"] = build_inputs
    prior_metadata = {fact for fact in original.fact_universe if fact.startswith("metadata.")}
    bindings = []
    for binding in payload["fact_bindings"]:
        outputs = set(binding["facts"])
        if outputs & prior_metadata:
            if not outputs <= prior_metadata:
                raise FatalContractError("Metadata projection cannot share a binding with other catalogue facts")
            continue
        transformation = binding.get("transformation")
        if transformation is not None and any(
            reference["fact"] in prior_metadata for reference in transformation["external_inputs"]
        ):
            raise FatalContractError("Metadata projection has a nonmetadata dependent transformation")
        bindings.append(binding)
    if any(set(group.facts) & prior_metadata for group in original.withheld_facts):
        raise FatalContractError("Only bound metadata leaf projections can be replaced")
    payload["fact_universe"] = tuple(fact for fact in original.fact_universe if fact not in prior_metadata)
    payload["fact_bindings"] = bindings
    implementations = transformation_implementations or {}
    executable_groups = {
        binding["fact_group"]
        for binding in bindings
        if binding.get("transformation") is not None
        and binding["transformation"].get("kind", "derived_value") != "authored_constant"
    }
    if not set(implementations) <= executable_groups:
        raise FatalContractError("Implementation responsibility must name an existing executable transformation group")
    declared_code = {
        (reference.repository_path, reference.symbol): reference
        for reference in build_inputs.declarations
        if reference.repository == build_inputs.build.repository
    }
    metadata_producer = None if metadata_implementation is None else declared_code.get(metadata_implementation)
    if metadata_implementation is not None and metadata_producer is None:
        raise FatalContractError("Metadata projection requires its exact implementation declaration reference")
    catalogue_builders = tuple(
        reference
        for reference in build_inputs.declarations
        if reference.repository == build_inputs.build.repository
        and reference.repository_path
        == f"src/rivretrieve/_internal/providers/{original.provider_id}/generate_catalogue.py"
        and reference.symbol in {"build_catalogue", "build_modern_catalogue"}
    )
    if len(catalogue_builders) != 1:
        raise FatalContractError("Catalogue publication requires one exact catalogue builder declaration")
    catalogue_builder = catalogue_builders[0]
    canonical_legacy = {
        "canonical.provider_id",
        "canonical.product_identity",
        "canonical.product_unit",
        "canonical.product_period",
        "canonical.station_identity",
        "canonical.station_location",
        "canonical.station.crs",
    }
    for binding in bindings:
        if not (transformation := binding.get("transformation")):
            continue
        facts = binding["facts"]
        if binding["fact_group"] in implementations:
            implementation_key = implementations[binding["fact_group"]]
        elif all(
            fact in canonical_legacy
            or fact.startswith(
                ("provider.", "product.", "station.", "station_product.", "station:", "station_product:")
            )
            for fact in facts
        ):
            implementation_key = (catalogue_builder.repository_path, catalogue_builder.symbol)
        else:
            raise FatalContractError("Transformation outputs have no declared implementation responsibility")
        implementation = declared_code.get(implementation_key)
        if implementation is None:
            raise FatalContractError("Transformation requires its exact implementation declaration reference")
        if transformation.get("kind", "derived_value") == "authored_constant":
            transformation["executable"] = None
            transformation["declaration"] = implementation
        else:
            transformation["executable"] = CodeReference(
                repository=implementation.repository,
                revision=build_inputs.build.revision,
                repository_path=implementation.repository_path,
                symbol=implementation.symbol,
            )
            transformation["declaration"] = declarations[0]
    supported_entries = [
        entry
        for entry in field_catalog
        if entry["support_fact"] is not None and entry["core_column"] != "elevation_datum"
    ]
    if supported_entries:
        mapping_declarations = tuple(
            reference
            for reference in build_inputs.declarations
            if reference.repository == build_inputs.build.repository
            and reference.repository_path == f"src/rivretrieve/_internal/providers/{original.provider_id}/origins.py"
            and reference.symbol == "STATION_METADATA_FIELDS"
        )
        if len(mapping_declarations) != 1:
            raise FatalContractError("Metadata publication requires the exact field-mapping declaration reference")
        direct = {
            fact: binding
            for binding in original.fact_bindings
            if binding.transformation is None
            for fact in binding.facts
        }
        acquisitions = {
            (source.source_id, acquisition.acquisition_id): acquisition
            for source in original.source_records
            for acquisition in source.acquisitions
        }
        support: list[ExternalFactReference] = []
        for fact in native_uses[0].facts:
            binding = direct.get(fact)
            if binding is None or binding.source_id is None or binding.acquisition_id is None:
                raise FatalContractError("Metadata native support must resolve a direct source/native fact")
            acquisition = acquisitions[(binding.source_id, binding.acquisition_id)]
            if acquisition.method == "runtime_http_request" or acquisition.instant_type == "runtime":
                raise FatalContractError("Metadata native support cannot use a runtime acquisition")
            support.append(ExternalFactReference(source_id=binding.source_id, fact=fact))
        executable = CodeReference(
            repository=build_inputs.build.repository,
            revision=build_inputs.build.revision,
            repository_path=_METADATA_MODULE if metadata_producer is None else metadata_producer.repository_path,
            symbol="build_station_metadata_v4" if metadata_producer is None else metadata_producer.symbol,
        )
        declared_fields = {(field.source_scope, field.source_field): field for field in metadata_fields}
        adopted_facts = {fact for item in build_inputs.inputs for fact in item.facts}

        def supported_inputs(
            extra_facts: tuple[str, ...], source_facts: tuple[str, ...] = ()
        ) -> tuple[ExternalFactReference, ...]:
            references = [] if source_facts else list(support)
            for support_fact in (*source_facts, *extra_facts):
                binding = direct.get(support_fact)
                if (
                    binding is None
                    or binding.source_id is None
                    or binding.acquisition_id is None
                    or support_fact not in adopted_facts
                ):
                    raise FatalContractError("Metadata support must resolve an adopted direct source fact")
                acquisition = acquisitions[(binding.source_id, binding.acquisition_id)]
                if acquisition.method == "runtime_http_request" or acquisition.instant_type == "runtime":
                    raise FatalContractError("Metadata support cannot use a runtime acquisition")
                reference = ExternalFactReference(source_id=binding.source_id, fact=support_fact)
                if reference not in references:
                    references.append(reference)
            return tuple(references)

        facts = list(payload["fact_universe"])
        for entry in supported_entries:
            scope = entry["source_scope"]
            field_name = entry["source_field"]
            fact = entry["support_fact"]
            declaration = declared_fields.get((scope, field_name))
            if declaration is None or fact != metadata_field_support_fact(field_name, scope) or fact in facts:
                raise FatalContractError("Metadata support facts must be exact, unique projection outputs")
            facts.append(fact)
            bindings.append(
                FactBinding(
                    fact_group=fact,
                    facts=(fact,),
                    source_id=None,
                    acquisition_id=None,
                    transformation=Transformation(
                        name="project_station_metadata",
                        external_inputs=supported_inputs(declaration.support_facts, declaration.source_facts),
                        executable=executable,
                        declaration=mapping_declarations[0],
                    ),
                ).model_dump(mode="python")
            )
        for entry in supported_entries:
            datum_fact = entry["datum_support_fact"]
            if datum_fact is None:
                continue
            scope = entry["source_scope"]
            field_name = entry["source_field"]
            declaration = declared_fields.get((scope, field_name))
            if (
                declaration is None
                or not declaration.datum_support
                or datum_fact != f"{metadata_field_support_fact(field_name, scope)}.datum"
                or datum_fact in facts
            ):
                raise FatalContractError("Metadata datum association requires its exact field declaration")
            facts.append(datum_fact)
            bindings.append(
                FactBinding(
                    fact_group=datum_fact,
                    facts=(datum_fact,),
                    source_id=None,
                    acquisition_id=None,
                    transformation=Transformation(
                        name="associate_elevation_datum",
                        external_inputs=supported_inputs(declaration.datum_support, declaration.source_facts),
                        executable=executable,
                        declaration=mapping_declarations[0],
                    ),
                ).model_dump(mode="python")
            )
        payload["fact_universe"] = facts
    return AcquisitionProvenance.model_validate(payload)


_METADATA_MODULE = "src/rivretrieve/_internal/catalogues/station_metadata.py"


def _bind_catalogue_build_inputs(
    provenance: AcquisitionProvenance | CatalogueEvidence,
    build_inputs: CatalogueBuildInputs,
    metadata: pl.DataFrame,
    *,
    metadata_fields: tuple[MetadataField, ...] = (),
    metadata_implementation: tuple[str, str] | None = None,
    transformation_implementations: Mapping[str, tuple[str, str]] | None = None,
) -> AcquisitionProvenance:
    """Bind each transformation to its implementation and authored declaration.

    Catalogue conversion, observation operations and metadata projection retain
    separate implementation references. Authored constants have no executable
    reference. Non-catalogue operations require an explicit fact-group mapping.
    Runtime references identify implementations, not build-time runs.
    Historical source acquisitions, native identities and times remain unchanged.
    """
    original = reconstruct_provenance(provenance) if isinstance(provenance, CatalogueEvidence) else provenance
    build_inputs = CatalogueBuildInputs.model_validate(build_inputs.model_dump(mode="python"))
    native_uses = tuple(item for item in build_inputs.inputs if item.usage == "native_table")
    if len(native_uses) != 1:
        raise FatalContractError("Catalogue publication requires one explicitly adopted native table")
    native = original.native_table
    reference = native_uses[0].reference
    if (
        native is None
        or reference.sha256 != native.sha256
        or (native.byte_size is not None and reference.byte_size != native.byte_size)
    ):
        raise FatalContractError("Adopted native input must match the historical native byte identity")
    declarations = tuple(
        reference
        for reference in build_inputs.declarations
        if reference.repository == build_inputs.build.repository
        and reference.symbol in {"build_acquisition_provenance", "build_modern_acquisition_provenance"}
    )
    if len(declarations) != 1:
        raise FatalContractError("Catalogue publication requires one exact origins declaration reference")
    payload = original.model_dump(mode="python")
    payload["build_inputs"] = build_inputs
    # Metadata is a replaceable leaf projection. Never remove acquired facts or
    # a projection that another catalogue transformation depends on.
    prior_metadata = {fact for fact in original.fact_universe if fact.startswith("metadata.")}
    bindings = []
    for binding in payload["fact_bindings"]:
        outputs = set(binding["facts"])
        if outputs & prior_metadata:
            if not outputs <= prior_metadata:
                raise FatalContractError("Metadata projection cannot share a binding with other catalogue facts")
            continue
        transformation = binding.get("transformation")
        if transformation is not None and any(
            reference["fact"] in prior_metadata for reference in transformation["external_inputs"]
        ):
            raise FatalContractError("Metadata projection has a nonmetadata dependent transformation")
        bindings.append(binding)
    if any(set(group.facts) & prior_metadata for group in original.withheld_facts):
        raise FatalContractError("Only bound metadata leaf projections can be replaced")
    payload["fact_universe"] = tuple(fact for fact in original.fact_universe if fact not in prior_metadata)
    payload["fact_bindings"] = bindings
    implementations = transformation_implementations or {}
    executable_groups = {
        binding["fact_group"]
        for binding in bindings
        if binding.get("transformation") is not None
        and binding["transformation"].get("kind", "derived_value") != "authored_constant"
    }
    if not set(implementations) <= executable_groups:
        raise FatalContractError("Implementation responsibility must name an existing executable transformation group")
    declared_code = {
        (reference.repository_path, reference.symbol): reference
        for reference in build_inputs.declarations
        if reference.repository == build_inputs.build.repository
    }
    metadata_producer = None if metadata_implementation is None else declared_code.get(metadata_implementation)
    if metadata_implementation is not None and metadata_producer is None:
        raise FatalContractError("Metadata projection requires its exact implementation declaration reference")
    catalogue_builders = tuple(
        reference
        for reference in build_inputs.declarations
        if reference.repository == build_inputs.build.repository
        and reference.repository_path
        == f"src/rivretrieve/_internal/providers/{original.provider_id}/generate_catalogue.py"
        and reference.symbol in {"build_catalogue", "build_modern_catalogue"}
    )
    if len(catalogue_builders) != 1:
        raise FatalContractError("Catalogue publication requires one exact catalogue builder declaration")
    catalogue_builder = catalogue_builders[0]
    canonical_legacy = {
        "canonical.provider_id",
        "canonical.product_identity",
        "canonical.product_unit",
        "canonical.product_period",
        "canonical.station_identity",
        "canonical.station_location",
        "canonical.station.crs",
    }
    for binding in bindings:
        if not (transformation := binding.get("transformation")):
            continue
        facts = binding["facts"]
        if binding["fact_group"] in implementations:
            implementation_key = implementations[binding["fact_group"]]
        elif all(
            fact in canonical_legacy
            or fact.startswith(
                ("provider.", "product.", "station.", "station_product.", "station:", "station_product:")
            )
            for fact in facts
        ):
            implementation_key = (catalogue_builder.repository_path, catalogue_builder.symbol)
        else:
            raise FatalContractError("Transformation outputs have no declared implementation responsibility")
        implementation = declared_code.get(implementation_key)
        if implementation is None:
            raise FatalContractError("Transformation requires its exact implementation declaration reference")
        if transformation.get("kind", "derived_value") == "authored_constant":
            transformation["executable"] = None
            transformation["declaration"] = implementation
        else:
            transformation["executable"] = CodeReference(
                repository=implementation.repository,
                revision=build_inputs.build.revision,
                repository_path=implementation.repository_path,
                symbol=implementation.symbol,
            )
            transformation["declaration"] = declarations[0]
    supported = (
        metadata.filter(pl.col("support_fact").is_not_null())
        .select("attribute_role", "source_scope", "source_field", "support_fact")
        .unique(maintain_order=True)
    )
    if supported.height:
        mapping_declarations = tuple(
            reference
            for reference in build_inputs.declarations
            if reference.repository == build_inputs.build.repository
            and reference.repository_path == f"src/rivretrieve/_internal/providers/{original.provider_id}/origins.py"
            and reference.symbol == "STATION_METADATA_FIELDS"
        )
        if len(mapping_declarations) != 1:
            raise FatalContractError("Metadata publication requires the exact field-mapping declaration reference")
        direct = {
            fact: binding
            for binding in original.fact_bindings
            if binding.transformation is None
            for fact in binding.facts
        }
        acquisitions = {
            (source.source_id, acquisition.acquisition_id): acquisition
            for source in original.source_records
            for acquisition in source.acquisitions
        }
        support: list[ExternalFactReference] = []
        for fact in native_uses[0].facts:
            binding = direct.get(fact)
            if binding is None or binding.source_id is None or binding.acquisition_id is None:
                raise FatalContractError("Metadata native support must resolve a direct source/native fact")
            acquisition = acquisitions[(binding.source_id, binding.acquisition_id)]
            if acquisition.method == "runtime_http_request" or acquisition.instant_type == "runtime":
                raise FatalContractError("Metadata native support cannot use a runtime acquisition")
            support.append(ExternalFactReference(source_id=binding.source_id, fact=fact))
        executable = CodeReference(
            repository=build_inputs.build.repository,
            revision=build_inputs.build.revision,
            repository_path=_METADATA_MODULE if metadata_producer is None else metadata_producer.repository_path,
            symbol="build_station_metadata" if metadata_producer is None else metadata_producer.symbol,
        )
        declared_fields = {
            (field.attribute_role, field.source_scope, field.source_field): field for field in metadata_fields
        }
        adopted_facts = {fact for item in build_inputs.inputs for fact in item.facts}

        def supported_inputs(
            extra_facts: tuple[str, ...], source_facts: tuple[str, ...] = ()
        ) -> tuple[ExternalFactReference, ...]:
            references = [] if source_facts else list(support)
            for support_fact in (*source_facts, *extra_facts):
                binding = direct.get(support_fact)
                if (
                    binding is None
                    or binding.source_id is None
                    or binding.acquisition_id is None
                    or support_fact not in adopted_facts
                ):
                    raise FatalContractError("Metadata support must resolve an adopted direct source fact")
                acquisition = acquisitions[(binding.source_id, binding.acquisition_id)]
                if acquisition.method == "runtime_http_request" or acquisition.instant_type == "runtime":
                    raise FatalContractError("Metadata support cannot use a runtime acquisition")
                reference = ExternalFactReference(source_id=binding.source_id, fact=support_fact)
                if reference not in references:
                    references.append(reference)
            return tuple(references)

        facts = list(payload["fact_universe"])
        for role, scope, field, fact in supported.iter_rows():
            declaration = declared_fields.get((role, scope, field))
            if field is None or fact != metadata_support_fact(role, field, scope) or fact in facts:
                raise FatalContractError("Metadata support facts must be exact, unique projection outputs")
            facts.append(fact)
            bindings.append(
                FactBinding(
                    fact_group=fact,
                    facts=(fact,),
                    source_id=None,
                    acquisition_id=None,
                    transformation=Transformation(
                        name="project_station_metadata",
                        external_inputs=supported_inputs(
                            declaration.support_facts if declaration is not None else (),
                            declaration.source_facts if declaration is not None else (),
                        ),
                        executable=executable,
                        declaration=mapping_declarations[0],
                    ),
                ).model_dump(mode="python")
            )
        datum_rows = (
            metadata.filter(pl.col("datum_support_fact").is_not_null())
            .select("source_scope", "source_field", "source_datum_field", "datum_support_fact")
            .unique(maintain_order=True)
        )
        for scope, field_name, datum_field, fact in datum_rows.iter_rows():
            field = declared_fields.get(("elevation", scope, field_name))
            if (
                field is None
                or not field.datum_support
                or field.datum_field != datum_field
                or fact != f"{metadata_support_fact('elevation', field_name, scope)}.datum"
                or fact in facts
            ):
                raise FatalContractError("Metadata datum association requires its exact field declaration")
            facts.append(fact)
            bindings.append(
                FactBinding(
                    fact_group=fact,
                    facts=(fact,),
                    source_id=None,
                    acquisition_id=None,
                    transformation=Transformation(
                        name="associate_elevation_datum",
                        external_inputs=supported_inputs(field.datum_support, field.source_facts),
                        executable=executable,
                        declaration=mapping_declarations[0],
                    ),
                ).model_dump(mode="python")
            )
        payload["fact_universe"] = facts
    return AcquisitionProvenance.model_validate(payload)
