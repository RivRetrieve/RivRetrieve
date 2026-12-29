"""Offline maintainer / catalogue-build plugin descriptor, loader, and publication helpers."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from importlib import import_module
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import polars as pl

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    RetainedInputReceipt,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations
from rivretrieve._internal.catalogues.artifact import REQUIRED_ARTIFACT_FILES
from rivretrieve._internal.catalogues.evidence import EVIDENCE_FILENAMES
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.station_metadata import METADATA_FIELD_CATALOG_FILENAME

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
    from rivretrieve._internal.engine import ProviderConfig
    from rivretrieve._internal.provider_series import SeriesMapping

_PROVIDER_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_ARCHIVE_SLUG_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
_EXTRA_JSON_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.json$")
_RESERVED_CATALOGUE_FILES = frozenset(
    {
        *REQUIRED_ARTIFACT_FILES,
        *EVIDENCE_FILENAMES.values(),
        "provenance.json",
        "format.json",
        "physical_facts.parquet",
        "source_series.parquet",
        "series_claims.parquet",
        "station_metadata.parquet",
        METADATA_FIELD_CATALOG_FILENAME,
        "croissant.json",
        "native.parquet",
    }
)

CATALOGUE_BUILD_MARKER = "catalogue_build.py"


@dataclass(frozen=True, slots=True)
class PreparedCatalogueInputs:
    """Offline inputs prepared from retained evidence for one build or certification run."""

    native_table: NativeTable
    native_path: Path
    provenance: AcquisitionProvenance
    checked_on: date | None = None
    associations: pl.DataFrame | None = None
    station_metadata: pl.DataFrame | None = None
    metadata_field_catalog: Sequence[Mapping[str, Any]] | None = None
    selection: Mapping[str, Any] | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class GoverningSupportSpec:
    """Reviewed governing-evidence locator bundle returned by governing_support_resolver."""

    family: str
    locations: Mapping[str, Sequence[str]]
    verifier_location: tuple[str, str]


@dataclass(frozen=True, slots=True)
class BuiltCatalogue:
    """Canonical catalogue tables and metadata produced by one offline build."""

    provider_info: dict[str, object]
    products: pl.DataFrame
    stations: pl.DataFrame
    station_products: pl.DataFrame
    acquisition_provenance: AcquisitionProvenance
    source_descriptions: SourceDescriptions | None = None
    station_metadata: pl.DataFrame | None = None
    metadata_field_catalog: Sequence[Mapping[str, Any]] | None = None
    catalogue_claims: pl.DataFrame | None = None
    extra_files: Mapping[str, bytes] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EvidenceScopes:
    """Consumer scopes required for retained-evidence certification and native checks."""

    certification_scopes: tuple[str, ...]
    native_descriptor_scope: str
    uses_input_receipt: bool = True
    full_verification: tuple[str, ...] = ()
    adapter_scopes: tuple[str, ...] = ()
    recording_scopes: tuple[str, ...] = ()


class PrepareInputs(Protocol):
    """Prepare offline inputs from retained evidence for a build or certification run."""

    def __call__(
        self,
        evidence_root: Path,
        input_receipt: RetainedInputReceipt | None,
        selection_path: str | None,
        *,
        native_path: Path | None = None,
    ) -> PreparedCatalogueInputs: ...


@dataclass(frozen=True, slots=True)
class CatalogueBuildPlugin:
    """Strictly offline maintainer descriptor exported as CATALOGUE_PLUGIN by each migrated provider."""

    provider_id: str
    origins: Mapping[str, OriginDeclarations]
    station_metadata_fields: tuple[StationMetadataField, ...]
    declaration_locations: tuple[tuple[str, str | None], ...]
    prepare_inputs: PrepareInputs
    build: Callable[[PreparedCatalogueInputs, Mapping[str, OriginDeclarations]], BuiltCatalogue]
    evidence_scopes: EvidenceScopes
    archive_slug: str | None = None
    station_metadata_notice: str | None = None
    extra_packaged_files: tuple[str, ...] = ()
    private_declarations: Mapping[str, str] = field(default_factory=dict)
    native_acquisition_ids: tuple[str, ...] = ()
    native_acquisition_ids_resolver: Callable[[AcquisitionProvenance], tuple[str, ...]] | None = None
    supporting_inputs: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    supporting_inputs_resolver: (
        Callable[[AcquisitionProvenance, Path, RetainedInputReceipt], Mapping[str, Sequence[str]]] | None
    ) = None
    station_metadata_fields_resolver: Callable[[AcquisitionProvenance], tuple[StationMetadataField, ...]] | None = None
    metadata_implementation: tuple[str, str] | None = None
    transformation_implementations: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    source_config_loader: Callable[[], ProviderConfig] | None = None
    source_mappings_loader: Callable[[], Mapping[str, SeriesMapping]] | None = None
    source_describer: Callable[[PackagedCatalogArtifact], SourceDescriptions] | None = None
    selection_path: str | None = None
    native_only: Callable[[Path, RetainedInputReceipt, str | None], NativeTable] | None = None
    build_code_reference: tuple[str, str] | None = None
    builder_declaration: tuple[str, str] | None = None
    origins_declaration: tuple[str, str] | None = None
    metadata_fields_declaration: tuple[str, str] | None = None
    verify_inputs_for_publish: Callable[[PreparedCatalogueInputs, Path], None] | None = None
    verify_build_inputs: Callable[[PreparedCatalogueInputs, CatalogueBuildInputs], None] | None = None
    governing_support_resolver: Callable[[AcquisitionProvenance, Path], GoverningSupportSpec | None] | None = None
    verify_metadata: Callable[[BuiltCatalogue, Mapping[str, bytes]], None] | None = None
    project_native_for_origins: Callable[[NativeTable], NativeTable] | None = None

    @property
    def resolved_archive_slug(self) -> str:
        return self.archive_slug if self.archive_slug is not None else self.provider_id

    @property
    def resolved_private_declarations(self) -> dict[str, str]:
        default_key = f"maintenance/catalogue/{self.provider_id}/station_metadata.json"
        declared_paths = {path for path, _ in self.declaration_locations}
        merged: dict[str, str] = {}
        if default_key in declared_paths:
            merged[default_key] = f"declarations/{self.provider_id}/station_metadata.json"
        merged.update(self.private_declarations)
        return merged

    @property
    def resolved_build_code_reference(self) -> tuple[str, str]:
        if self.build_code_reference is not None:
            return self.build_code_reference
        return (f"src/rivretrieve/_internal/providers/{self.provider_id}/catalogue_build.py", "CATALOGUE_PLUGIN")

    @property
    def resolved_builder_declaration(self) -> tuple[str, str]:
        if self.builder_declaration is not None:
            return self.builder_declaration
        return (f"src/rivretrieve/_internal/providers/{self.provider_id}/generate_catalogue.py", "build_catalogue")

    @property
    def resolved_origins_declaration(self) -> tuple[str, str]:
        if self.origins_declaration is not None:
            return self.origins_declaration
        return (f"src/rivretrieve/_internal/providers/{self.provider_id}/origins.py", "build_acquisition_provenance")

    @property
    def resolved_metadata_fields_declaration(self) -> tuple[str, str]:
        if self.metadata_fields_declaration is not None:
            return self.metadata_fields_declaration
        return (f"src/rivretrieve/_internal/providers/{self.provider_id}/origins.py", "STATION_METADATA_FIELDS")

    def resolve_station_metadata_fields(self, provenance: AcquisitionProvenance) -> tuple[StationMetadataField, ...]:
        if self.station_metadata_fields_resolver is not None:
            return self.station_metadata_fields_resolver(provenance)
        return self.station_metadata_fields

    def resolve_native_acquisition_ids(self, provenance: AcquisitionProvenance) -> tuple[str, ...]:
        if self.native_acquisition_ids_resolver is not None:
            return self.native_acquisition_ids_resolver(provenance)
        return self.native_acquisition_ids


def validate_catalogue_build_plugin(
    value: object,
    *,
    expected_provider_id: str | None = None,
) -> CatalogueBuildPlugin:
    """Validate one offline CatalogueBuildPlugin descriptor."""
    if not isinstance(value, CatalogueBuildPlugin):
        raise FatalContractError(f"Malformed CatalogueBuildPlugin declaration: {value!r}")
    if not isinstance(value.provider_id, str) or _PROVIDER_ID_RE.fullmatch(value.provider_id) is None:
        raise FatalContractError(f"Catalogue build plugin has invalid provider_id: {value.provider_id!r}")
    if expected_provider_id is not None and value.provider_id != expected_provider_id:
        raise FatalContractError(
            f"Provider directory id {expected_provider_id} does not match catalogue plugin provider_id {value.provider_id}"
        )
    if value.archive_slug is not None and (
        not isinstance(value.archive_slug, str) or _ARCHIVE_SLUG_RE.fullmatch(value.archive_slug) is None
    ):
        raise FatalContractError(f"Provider {value.provider_id} has invalid archive_slug: {value.archive_slug!r}")
    if (
        not isinstance(value.origins, Mapping)
        or not value.origins
        or any(
            not isinstance(key, str) or not key.strip() or not isinstance(decls, Mapping) or not decls
            for key, decls in value.origins.items()
        )
    ):
        raise FatalContractError(f"Provider {value.provider_id} has malformed origins declaration")
    if not isinstance(value.station_metadata_fields, tuple) or any(
        not isinstance(item, StationMetadataField) for item in value.station_metadata_fields
    ):
        raise FatalContractError(f"Provider {value.provider_id} has malformed station_metadata_fields")
    if not isinstance(value.extra_packaged_files, tuple) or len(value.extra_packaged_files) != len(
        set(value.extra_packaged_files)
    ):
        raise FatalContractError(f"Provider {value.provider_id} has malformed extra_packaged_files")
    for filename in value.extra_packaged_files:
        if (
            not isinstance(filename, str)
            or _EXTRA_JSON_FILENAME_RE.fullmatch(filename) is None
            or filename in _RESERVED_CATALOGUE_FILES
        ):
            raise FatalContractError(
                f"Provider {value.provider_id} declares invalid extra_packaged_files entry: {filename!r}"
            )
    if not callable(value.prepare_inputs) or not callable(value.build):
        raise FatalContractError(
            f"Provider {value.provider_id} catalogue plugin requires callable prepare_inputs and build"
        )
    if not isinstance(value.evidence_scopes, EvidenceScopes):
        raise FatalContractError(f"Provider {value.provider_id} requires an EvidenceScopes declaration")
    if not isinstance(value.evidence_scopes.adapter_scopes, tuple) or any(
        not isinstance(scope, str) or not scope.strip() for scope in value.evidence_scopes.adapter_scopes
    ):
        raise FatalContractError(f"Provider {value.provider_id} has malformed evidence_scopes.adapter_scopes")
    if not isinstance(value.evidence_scopes.recording_scopes, tuple) or any(
        not isinstance(scope, str) or not scope.strip() for scope in value.evidence_scopes.recording_scopes
    ):
        raise FatalContractError(f"Provider {value.provider_id} has malformed evidence_scopes.recording_scopes")
    if value.governing_support_resolver is not None and not callable(value.governing_support_resolver):
        raise FatalContractError(f"Provider {value.provider_id} governing_support_resolver hook must be callable")
    if value.verify_build_inputs is not None and not callable(value.verify_build_inputs):
        raise FatalContractError(f"Provider {value.provider_id} verify_build_inputs hook must be callable")
    if value.verify_metadata is not None and not callable(value.verify_metadata):
        raise FatalContractError(f"Provider {value.provider_id} verify_metadata hook must be callable")
    if value.project_native_for_origins is not None and not callable(value.project_native_for_origins):
        raise FatalContractError(f"Provider {value.provider_id} project_native_for_origins hook must be callable")
    return value


def has_catalogue_plugin(provider_id: str) -> bool:
    """Return True when a provider package ships an offline catalogue_build.py marker."""
    if not isinstance(provider_id, str) or _PROVIDER_ID_RE.fullmatch(provider_id) is None:
        return False
    entry = files("rivretrieve._internal.providers").joinpath(provider_id)
    return entry.is_dir() and entry.joinpath(CATALOGUE_BUILD_MARKER).is_file()


def load_catalogue_plugin(provider_id: str) -> CatalogueBuildPlugin:
    """Import and validate one provider's offline CATALOGUE_PLUGIN."""
    try:
        raw_value = import_module(f"rivretrieve._internal.providers.{provider_id}.catalogue_build").CATALOGUE_PLUGIN
    except (ImportError, AttributeError) as exc:
        raise FatalContractError(f"Cannot load catalogue_build plugin for provider {provider_id}") from exc
    return validate_catalogue_build_plugin(raw_value, expected_provider_id=provider_id)


def load_verified_selection_declaration(
    provenance: AcquisitionProvenance,
    evidence_root: Path,
    receipt: RetainedInputReceipt,
    selection_path: str,
    *,
    required_fields: Mapping[str, type] | None = None,
) -> dict[str, Any]:
    """Verify and parse one selected JSON declaration from a retained-input receipt."""
    from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

    declaration = next(
        (item for item in receipt.declaration_inputs if item.consumer_path == selection_path),
        None,
    )
    if declaration is None:
        raise FatalContractError(
            f"{provenance.provider_id} build support requires selected declaration {selection_path!r}"
        )
    verify_retained_input_files(
        receipt.model_copy(update={"inputs": (), "declaration_inputs": (declaration,), "support_inputs": ()}),
        evidence_root,
    )
    selection = json.loads((evidence_root / selection_path).read_bytes())
    expected_fields = {"captures": list} if required_fields is None else required_fields
    if not isinstance(selection, dict) or any(
        not isinstance(selection.get(field_name), field_type) for field_name, field_type in expected_fields.items()
    ):
        fields_desc = ", ".join(expected_fields)
        raise FatalContractError(
            f"{provenance.provider_id} selection declaration must be a JSON object with valid fields: {fields_desc}"
        )
    return selection


def selection_document_supporting_inputs_resolver(
    selection_path: str,
    resolver: Callable[[AcquisitionProvenance, dict[str, Any]], Mapping[str, Sequence[str]]],
    *,
    required_fields: Mapping[str, type] | None = None,
) -> Callable[[AcquisitionProvenance, Path, RetainedInputReceipt], Mapping[str, Sequence[str]]]:
    """Build a supporting_inputs_resolver that verifies and loads a selection declaration before delegating."""

    def _resolve(
        provenance: AcquisitionProvenance,
        evidence_root: Path,
        receipt: RetainedInputReceipt,
    ) -> Mapping[str, Sequence[str]]:
        selection = load_verified_selection_declaration(
            provenance,
            evidence_root,
            receipt,
            selection_path,
            required_fields=required_fields,
        )
        return resolver(provenance, selection)

    return _resolve


def selection_capture_supporting_inputs_resolver(
    selection_path: str,
    *,
    require_receipt: bool = True,
) -> Callable[[AcquisitionProvenance, Path, RetainedInputReceipt], Mapping[str, Sequence[str]]]:
    """Build a supporting_inputs_resolver backed by capture receipts in a selected declaration."""

    def _resolve(provenance: AcquisitionProvenance, selection: Mapping[str, Any]) -> Mapping[str, Sequence[str]]:
        from rivretrieve._internal.catalogues.inputs import selected_supporting_inputs_from_captures

        return selected_supporting_inputs_from_captures(
            provenance,
            selection["captures"],
            require_receipt=require_receipt,
        )

    return selection_document_supporting_inputs_resolver(selection_path, _resolve)


def select_plugin_build_inputs(
    plugin: CatalogueBuildPlugin,
    provenance: AcquisitionProvenance,
    receipt: RetainedInputReceipt,
    evidence_root: Path,
) -> CatalogueBuildInputs:
    """Resolve explicit adopted CatalogueBuildInputs for one CatalogueBuildPlugin."""
    from rivretrieve._internal.catalogues.inputs import (
        select_catalogue_build_inputs,
        select_catalogue_support,
        verify_recording_envelopes,
        verify_retained_input_files,
    )

    validated = validate_catalogue_build_plugin(plugin)
    supporting_inputs: dict[str, list[str]] = {}
    for fact, paths in validated.supporting_inputs.items():
        if fact in provenance.fact_universe:
            for path in paths:
                supporting_inputs.setdefault(path, []).append(fact)
    if validated.supporting_inputs_resolver is not None:
        resolved_extra = validated.supporting_inputs_resolver(provenance, evidence_root, receipt)
        for path, facts in resolved_extra.items():
            supporting_inputs.setdefault(path, []).extend(facts)

    result = select_catalogue_build_inputs(
        provenance,
        receipt,
        validated.resolve_native_acquisition_ids(provenance),
        validated.declaration_locations,
        recording_artifact_sha256=verify_recording_envelopes(provenance, receipt, evidence_root),
        supporting_inputs=supporting_inputs,
        build_code_reference=validated.resolved_build_code_reference,
    )
    consumed_paths = set(supporting_inputs)
    if provenance.native_table is not None:
        consumed_paths.add(provenance.native_table.repository_path)
    consumed_paths.update(
        item.recording.repository_path for source in provenance.source_records for item in source.evidence
    )
    adopted = receipt.model_copy(
        update={"inputs": tuple(item for item in receipt.inputs if item.consumer_path in consumed_paths)}
    )
    verify_retained_input_files(adopted, evidence_root)
    if validated.governing_support_resolver is not None:
        support_spec = validated.governing_support_resolver(provenance, evidence_root)
        if support_spec is not None and support_spec.locations:
            support = select_catalogue_support(
                provenance,
                receipt,
                family=support_spec.family,
                locations=support_spec.locations,
                verifier_location=support_spec.verifier_location,
            )
            result = type(result).model_validate({**result.model_dump(mode="python"), "support": support})
    return result


def publish_catalogue_plugin(
    plugin: CatalogueBuildPlugin,
    built: BuiltCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
) -> dict[str, bytes]:
    """Publish one BuiltCatalogue through the shared evidence-aware publication pipeline."""
    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir

    validated = validate_catalogue_build_plugin(plugin)
    expected_extra = set(validated.extra_packaged_files)
    actual_extra = set(built.extra_files)
    if actual_extra != expected_extra:
        raise FatalContractError(
            f"Provider {validated.provider_id} extra_files {sorted(actual_extra)!r} "
            f"do not match declared extra_packaged_files {sorted(expected_extra)!r}"
        )
    metadata_fields = validated.resolve_station_metadata_fields(built.acquisition_provenance)
    verifier = validated.verify_metadata
    verify_metadata = (lambda metadata: verifier(built, metadata)) if verifier is not None else None
    return publish_catalogue_dir(
        Path(out_dir),
        provider_info=built.provider_info,
        products=built.products,
        stations=built.stations,
        station_products=built.station_products,
        provenance=built.acquisition_provenance,
        origins=tuple(validated.origins.values()),
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=metadata_fields,
        station_metadata=built.station_metadata,
        metadata_field_catalog=built.metadata_field_catalog,
        metadata_implementation=validated.metadata_implementation if built.station_metadata is not None else None,
        station_metadata_notice=validated.station_metadata_notice,
        transformation_implementations=validated.transformation_implementations or None,
        source_descriptions=built.source_descriptions,
        source_config=validated.source_config_loader() if validated.source_config_loader is not None else None,
        source_mappings=validated.source_mappings_loader() if validated.source_mappings_loader is not None else None,
        source_describer=validated.source_describer,
        catalogue_claims=built.catalogue_claims,
        extra_files=built.extra_files or None,
        extra_file_names=validated.extra_packaged_files,
        builder_declaration=validated.resolved_builder_declaration,
        origins_declaration=validated.resolved_origins_declaration,
        metadata_fields_declaration=validated.resolved_metadata_fields_declaration,
        verify_metadata=verify_metadata,
    )
