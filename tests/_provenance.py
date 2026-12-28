"""Test provenance inspection : CatalogueEvidence → OrderedLegacyProvenance.

Legacy reconstruction is explicit and test-only. Packaged corruption tests edit
v3 relations directly; they never use a legacy projection to exercise the reader.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import polars as pl
import polars.testing as pl_testing

from rivretrieve._internal.acquisition_provenance import AcquisitionProvenance
from rivretrieve._internal.catalogues.artifact import (
    ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS,
    load_packaged_catalogue_artifact,
)
from rivretrieve._internal.catalogues.evidence import CatalogueEvidence
from tests._catalogue_inputs import Fingerprint, _detach_evidence, _fingerprint

EVIDENCE_FILES = (
    "provenance_facts.parquet",
    "provenance_acquisitions.parquet",
    "provenance_bindings.parquet",
    "provenance_binding_facts.parquet",
    "provenance_external_inputs.parquet",
)
_CANONICAL_PROVIDERS_ROOT = (Path(__file__).resolve().parents[1] / "src/rivretrieve/_internal/providers").resolve()
_CANONICAL_CATALOGUE_DIRS = frozenset(
    (_CANONICAL_PROVIDERS_ROOT / provider / "catalogue").resolve()
    for provider in ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS
)
_CANONICAL_LEGACY_CACHE: dict[Path, tuple[Fingerprint, CatalogueEvidence, AcquisitionProvenance, bytes]] = {}


def legacy_provenance(evidence: CatalogueEvidence) -> AcquisitionProvenance:
    """Reconstruct the complete ordered v2 build value for semantic assertions."""
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance

    return reconstruct_provenance(evidence)


def _cached_canonical_entry(directory: Path) -> tuple[CatalogueEvidence, AcquisitionProvenance, bytes] | None:
    resolved_dir = directory.absolute()
    if resolved_dir not in _CANONICAL_CATALOGUE_DIRS:
        return None
    fp = _fingerprint(resolved_dir)
    if fp is None:
        return None
    cached = _CANONICAL_LEGACY_CACHE.get(resolved_dir)
    if cached is not None and cached[0] == fp:
        return cached[1], cached[2], cached[3]
    evidence = load_packaged_catalogue_artifact(resolved_dir, on_issue="raise").acquisition_provenance
    assert evidence is not None
    reconstructed = legacy_provenance(evidence)
    json_bytes = reconstructed.model_dump_json().encode("utf-8")
    if _fingerprint(resolved_dir) == fp:
        _CANONICAL_LEGACY_CACHE[resolved_dir] = (fp, evidence, reconstructed, json_bytes)
    return evidence, reconstructed, json_bytes


def canonical_legacy_provenance(provider: str) -> AcquisitionProvenance:
    """Return frozen reconstructed v2 provenance for an unchanged canonical provider catalogue."""
    directory = _CANONICAL_PROVIDERS_ROOT / provider / "catalogue"
    entry = _cached_canonical_entry(directory)
    if entry is not None:
        return entry[1]
    evidence = load_packaged_catalogue_artifact(directory, on_issue="raise").acquisition_provenance
    assert evidence is not None
    return legacy_provenance(evidence)


def canonical_normalized_evidence(provider: str) -> CatalogueEvidence:
    """Return detached normalized v3 evidence for an unchanged canonical provider catalogue."""
    directory = _CANONICAL_PROVIDERS_ROOT / provider / "catalogue"
    entry = _cached_canonical_entry(directory)
    if entry is not None:
        return _detach_evidence(entry[0])
    evidence = load_packaged_catalogue_artifact(directory, on_issue="raise").acquisition_provenance
    assert evidence is not None
    return _detach_evidence(evidence)


def legacy_document(path: Path) -> dict[str, Any]:
    """Read genuine packaged evidence, then explicitly reconstruct its v2 value."""
    if not path.is_symlink() and path.name == "provenance.json":
        entry = _cached_canonical_entry(path.parent)
        if entry is not None:
            return json.loads(entry[2])
    evidence = load_packaged_catalogue_artifact(path.parent, on_issue="raise").acquisition_provenance
    assert evidence is not None
    return legacy_provenance(evidence).model_dump(mode="json")


def assert_evidence_equal(actual: CatalogueEvidence, expected: CatalogueEvidence) -> None:
    """Compare header and all ordered relations with Polars value assertions."""
    assert actual.header == expected.header
    for name in ("facts", "acquisitions", "bindings", "binding_facts", "external_inputs"):
        pl_testing.assert_frame_equal(getattr(actual, name), getattr(expected, name), check_exact=True)


def sync_format_provenance_sha256(directory: Path) -> None:
    """Refresh format.json's provenance_sha256 after intentional test edits to provenance.json."""
    format_path = directory / "format.json"
    provenance_path = directory / "provenance.json"
    if not format_path.exists() or not provenance_path.exists():
        return
    format_doc = json.loads(format_path.read_text())
    if "provenance_sha256" in format_doc:
        format_doc["provenance_sha256"] = hashlib.sha256(provenance_path.read_bytes()).hexdigest()
        format_path.write_text(json.dumps(format_doc))


def write_evidence_table(directory: Path, filename: str, frame: pl.DataFrame) -> None:
    """Write one deliberately mutated v3 table and refresh its byte identity.

    This permits real-reader semantic-corruption tests to pass the digest gate,
    without reconstructing a legacy model or validating the malformed relations.
    """
    assert filename in EVIDENCE_FILES
    path = directory / filename
    frame.write_parquet(path, compression="zstd")
    body = path.read_bytes()
    header_path = directory / "provenance.json"
    header = json.loads(header_path.read_text())
    assert header["schema_version"] == 3
    identity = header["files"][filename]
    identity.update(sha256=hashlib.sha256(body).hexdigest(), byte_count=len(body), row_count=frame.height)
    header_path.write_text(json.dumps(header))
    sync_format_provenance_sha256(directory)


def remove_binding_fact(directory: Path, name: str) -> None:
    """Remove an exact fact membership, retaining contiguous remaining positions."""
    facts = pl.read_parquet(directory / "provenance_facts.parquet")
    fact_id = facts.filter(pl.col("name") == name)["fact_id"].item()
    memberships = pl.read_parquet(directory / "provenance_binding_facts.parquet")
    memberships = memberships.filter(pl.col("fact_id") != fact_id).with_columns(
        (pl.col("position").rank("ordinal").over("binding_id") - 1).cast(pl.UInt32).alias("position")
    )
    write_evidence_table(directory, "provenance_binding_facts.parquet", memberships)


def remove_external_inputs(directory: Path, groups: tuple[str, ...]) -> None:
    """Remove exact bindings' input edges, leaving other acquisition chains intact."""
    bindings = pl.read_parquet(directory / "provenance_bindings.parquet")
    ids = bindings.filter(pl.col("fact_group").is_in(groups))["binding_id"]
    assert len(ids) == len(groups)
    inputs = pl.read_parquet(directory / "provenance_external_inputs.parquet")
    write_evidence_table(
        directory, "provenance_external_inputs.parquet", inputs.filter(~pl.col("binding_id").is_in(ids.implode()))
    )


_CACHED_USGS_BASELINE: tuple[AcquisitionProvenance, pl.DataFrame, list[dict[str, Any]]] | None = None


def registered_usgs_baseline():
    """Read the public v4 USGS baseline graph, one gauge's wide metadata row, and field catalog."""
    global _CACHED_USGS_BASELINE
    if _CACHED_USGS_BASELINE is None:
        from rivretrieve._internal.source_annotations import parse_polars_dtype
        from rivretrieve._internal.station_metadata import CORE_METADATA_STORAGE_SCHEMA, SOURCE_SCOPES_COLUMN

        document = json.loads((Path(__file__).parent / "fixtures/usgs_registered_baseline.json").read_text())
        provenance = AcquisitionProvenance.model_validate(document["provenance"])
        field_catalog = document["metadata_fields"]
        schema: dict[str, pl.DataType] = dict(CORE_METADATA_STORAGE_SCHEMA)
        for entry in field_catalog:
            if not entry["in_extra"]:
                continue
            col = entry["column"]
            if col not in schema:
                schema[col] = (
                    pl.List(pl.String) if col == SOURCE_SCOPES_COLUMN else parse_polars_dtype(entry["dtype"])[1]
                )
        _CACHED_USGS_BASELINE = (
            provenance,
            pl.DataFrame(document["metadata"], schema=schema),
            field_catalog,
        )
    provenance, metadata, field_catalog = _CACHED_USGS_BASELINE
    return provenance, metadata.clone(), [dict(entry) for entry in field_catalog]


def historical_source_provenance(provenance, metadata, field_catalog, *, declaration_locations=None, plugin=None):
    """Validate publication-only additions before projecting an immutable old oracle.

    Source acquisitions, native identity, original facts and their ordering remain
    untouched. This test-only projection is not suitable for current publication.
    The function is self-contained so the installed-wheel proof can reuse it.
    """
    from importlib import import_module

    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionProvenance,
        CodeReference,
        ExternalFactReference,
        FactBinding,
        Transformation,
    )
    from rivretrieve._internal.catalogues.plugin import try_load_catalogue_plugin
    from rivretrieve._internal.catalogues.station_metadata import (
        metadata_field_support_fact,
        validate_station_metadata_fields,
    )
    from rivretrieve._internal.station_metadata import validate_v4_metadata_table

    if not isinstance(provenance, AcquisitionProvenance):
        provenance = AcquisitionProvenance.model_validate(provenance)
    build = provenance.build_inputs
    if build is None:
        return provenance
    provider = provenance.provider_id
    resolved_plugin = plugin if plugin is not None else try_load_catalogue_plugin(provider)
    origins = (
        None if resolved_plugin is not None else import_module(f"rivretrieve._internal.providers.{provider}.origins")
    )
    if resolved_plugin is not None:
        private_declarations = dict(resolved_plugin.private_declarations)
    else:
        private_declarations = {
            f"maintenance/catalogue/{provider}/station_metadata.json": f"declarations/{provider}/station_metadata.json",
            "maintenance/catalogue/au_bom/official/catalogue.json": "maintenance/catalogue/au_bom/official/catalogue.json",
            "maintenance/catalogue/usgs_nwis/retention.json": "declarations/usgs_nwis/retention.json",
            "maintenance/catalogue/ar_ina/official/selection.json": "declarations/ar_ina/catalogue.json",
            "maintenance/catalogue/ar_snih/official/selection.json": "declarations/ar_snih/catalogue.json",
            "maintenance/catalogue/at_ehyd/official/selection.json": "declarations/at_ehyd/catalogue.json",
            "maintenance/catalogue/be_wal/official/selection.json": "declarations/be_wal/catalogue.json",
            "maintenance/catalogue/bg_nimh/official/selection.json": "declarations/bg_nimh/catalogue.json",
            "maintenance/catalogue/ch_foen/official/selection.json": "declarations/ch_foen/official_catalogue.json",
            "maintenance/catalogue/co_ideam/official/selection.json": "declarations/co_ideam/catalogue.json",
            "maintenance/catalogue/de_bayern/official/selection.json": "declarations/de_bayern/catalogue.json",
            "maintenance/catalogue/de_rlp/official/selection.json": "declarations/de_rlp/catalogue.json",
            "maintenance/catalogue/ee_est/official/selection.json": "declarations/ee_est/catalogue.json",
            "maintenance/catalogue/es_aca/official/selection.json": "declarations/es_aca/catalogue.json",
            "maintenance/catalogue/es_cedex/official/selection.json": "declarations/es_cedex/catalogue.json",
            "maintenance/catalogue/ie_opw/official/selection.json": "declarations/ie_opw/catalogue.json",
            "maintenance/catalogue/il_iwa/official/selection.json": "declarations/il_iwa/catalogue.json",
            "maintenance/catalogue/is_imo/official/selection.json": "declarations/is_imo/catalogue.json",
            "maintenance/catalogue/it_arpae/official/selection.json": "declarations/it_arpae/catalogue.json",
            "maintenance/catalogue/it_bolzano/official/selection.json": "declarations/it_bolzano/catalogue.json",
            "maintenance/catalogue/it_piemonte/official/selection.json": "declarations/it_piemonte/catalogue.json",
            "maintenance/catalogue/it_sir/official/selection.json": "declarations/it_sir/catalogue.json",
            "maintenance/catalogue/pe_senamhi/official/selection.json": "declarations/pe_senamhi/catalogue.json",
            "maintenance/catalogue/se_smhi/official/selection.json": "declarations/se_smhi/catalogue.json",
            "maintenance/catalogue/si_arso/official/selection.json": "declarations/si_arso/catalogue.json",
            "maintenance/catalogue/uk_ea/official/selection.json": "declarations/uk_ea/catalogue.json",
            "maintenance/catalogue/usgs_nwis/selected-acquisitions.json": "declarations/usgs_nwis/selected-acquisitions.json",
            "maintenance/catalogue/usgs_nwis/retained-series.json": "declarations/usgs_nwis/retained-series.json",
            "maintenance/catalogue/ba_fhmzbih/inventory/baseline_workbook_access.json": "declarations/ba_fhmzbih/baseline_workbook_access.json",
            "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz": "declarations/fr_hubeau/governing_evidence.json.xz",
            "maintenance/catalogue/fr_hubeau/inventory/native_capture.json": "declarations/fr_hubeau/native_capture.json",
            "maintenance/catalogue/de_niwis/official/selection.json": "declarations/de_niwis/catalogue.json",
            "maintenance/catalogue/th_thaiwater/inventory/governing_station_product_evidence.csv": "declarations/th_thaiwater/governing_station_product_evidence.csv",
            "maintenance/catalogue/fi_syke/official/catalogue.json": "maintenance/catalogue/fi_syke/official/catalogue.json",
        }
    if field_catalog is None:
        private_declarations["maintenance/catalogue/station_metadata/review.json"] = (
            "declarations/station_metadata/review.json"
        )
    if declaration_locations is None:
        declaration_locations = (
            resolved_plugin.declaration_locations
            if resolved_plugin is not None
            else origins.CATALOGUE_BUILD_DECLARATIONS
        )
    expected_declarations = tuple(
        (
            "https://github.com/RivRetrieve/verification-evidence"
            if path in private_declarations
            else build.build.repository,
            private_declarations.get(path, path),
            symbol,
        )
        for path, symbol in declaration_locations
    )
    assert tuple((item.repository, item.repository_path, item.symbol) for item in build.declarations) == (
        expected_declarations
    )
    for declaration in build.declarations:
        if declaration.repository == "https://github.com/RivRetrieve/verification-evidence":
            assert declaration.symbol is None
            assert {item.reference.archive_revision for item in build.inputs} == {declaration.revision}
    expected_build_path, expected_build_symbol = (
        resolved_plugin.build_code_reference
        if resolved_plugin is not None and resolved_plugin.build_code_reference is not None
        else (f"src/rivretrieve/_internal/providers/{provider}/generate_catalogue.py", "write_catalogue")
    )
    assert build.build.repository_path == expected_build_path
    assert build.build.symbol == expected_build_symbol
    declarations = {(item.repository_path, item.symbol): item for item in build.declarations}
    (catalogue_declaration,) = tuple(
        item
        for item in build.declarations
        if (
            (item.repository_path, item.symbol) == resolved_plugin.builder_declaration
            if resolved_plugin is not None and resolved_plugin.builder_declaration is not None
            else item.symbol in {"build_catalogue", "build_modern_catalogue"}
        )
    )
    (origins_declaration,) = tuple(
        item
        for item in build.declarations
        if (
            (item.repository_path, item.symbol) == resolved_plugin.origins_declaration
            if resolved_plugin is not None and resolved_plugin.origins_declaration is not None
            else item.symbol in {"build_acquisition_provenance", "build_modern_acquisition_provenance"}
        )
    )
    (native_use,) = tuple(item for item in build.inputs if item.usage == "native_table")
    assert provenance.native_table is not None
    assert native_use.reference.sha256 == provenance.native_table.sha256
    assert native_use.reference.byte_size == provenance.native_table.byte_size
    direct_sources = {
        fact: binding.source_id
        for binding in provenance.fact_bindings
        if binding.transformation is None
        for fact in binding.facts
    }
    direct_bindings = {
        fact: binding
        for binding in provenance.fact_bindings
        if binding.transformation is None
        for fact in binding.facts
    }
    acquisitions = {
        (source.source_id, acquisition.acquisition_id): acquisition
        for source in provenance.source_records
        for acquisition in source.acquisitions
    }
    adopted = {fact for item in build.inputs for fact in item.facts}

    def inputs_for(field, *, datum=False):
        facts = tuple(
            dict.fromkeys(
                (*(field.source_facts or native_use.facts), *(field.datum_support if datum else field.support_facts))
            )
        )
        for fact in facts:
            assert fact in adopted
            binding = direct_bindings[fact]
            acquisition = acquisitions[(binding.source_id, binding.acquisition_id)]
            assert acquisition.method != "runtime_http_request" and acquisition.instant_type != "runtime"
        return tuple(ExternalFactReference(source_id=direct_sources[fact], fact=fact) for fact in facts)

    assert set(metadata["provider_id"]) == {provider}
    if resolved_plugin is not None:
        fields = resolved_plugin.resolve_station_metadata_fields(provenance)
    else:
        fields = origins.STATION_METADATA_FIELDS
        if provider == "fr_hubeau":
            recording_ids = tuple(
                entry.recording.recording_id
                for source in provenance.source_records
                if source.source_id == "fr_hubeau"
                for entry in source.evidence
                if entry.recording.repository_path.startswith(origins.SITE_METADATA_ROOT + "/")
            )
            fields = origins.station_metadata_fields(recording_ids)
        elif provider == "usgs_nwis":
            fields = origins.selected_station_metadata_fields(provenance)
    if field_catalog is None:
        role_by_core = {
            "station_name": "station_name",
            "water_body_name": "water_body_name",
            "drainage_area_km2": "drainage_area",
            "elevation_m": "elevation",
        }
        fields_by_fact = {
            f"metadata.{role_by_core.get(field.core_column or '', 'drainage_area')}.{field.source_field}": field
            for field in fields
        }
        value_facts = tuple(metadata["support_fact"].drop_nulls().unique(maintain_order=True))
        datum_facts = tuple(metadata["datum_support_fact"].drop_nulls().unique(maintain_order=True))
    else:
        validate_v4_metadata_table(provider, metadata, field_catalog)
        validate_station_metadata_fields(provider, metadata, field_catalog, fields, allow_source_scopes=True)
        fields_by_fact = {
            metadata_field_support_fact(field.source_field, field.source_scope): field for field in fields
        }
        value_facts = tuple(
            dict.fromkeys(
                entry["support_fact"]
                for entry in field_catalog
                if entry.get("support_fact") is not None and entry.get("core_column") != "elevation_datum"
            )
        )
        datum_facts = tuple(
            dict.fromkeys(
                entry["datum_support_fact"] for entry in field_catalog if entry.get("datum_support_fact") is not None
            )
        )
    assert set(value_facts) == set(fields_by_fact)
    assert set(datum_facts) == {f"{fact}.datum" for fact, field in fields_by_fact.items() if field.datum_support}
    metadata_facts = (*value_facts, *datum_facts)
    metadata_fact_set = set(metadata_facts)
    datum_fact_set = set(datum_facts)
    transform_impls = (
        dict(resolved_plugin.transformation_implementations)
        if resolved_plugin is not None
        else dict(getattr(origins, "TRANSFORMATION_IMPLEMENTATIONS", {}))
    )
    if resolved_plugin is None and provider == "usgs_nwis":
        for role in origins.SELECTED_SOURCE_ROLES:
            transform_impls[f"selected_{role}"] = (
                "src/rivretrieve/_internal/providers/usgs_nwis/origins.py",
                "build_modern_acquisition_provenance",
            )
    default_impl = (catalogue_declaration.repository_path, catalogue_declaration.symbol)
    custom_metadata_impls = {
        "ar_snih": ("src/rivretrieve/_internal/providers/ar_snih/station_metadata.py", "project_station_metadata"),
        "at_ehyd": ("src/rivretrieve/_internal/providers/at_ehyd/station_metadata.py", "project_station_metadata"),
        "ch_foen": (
            "src/rivretrieve/_internal/providers/ch_foen/station_metadata.py",
            "project_official_station_metadata",
        ),
        "fr_hubeau": ("src/rivretrieve/_internal/providers/fr_hubeau/station_metadata.py", "project_station_metadata"),
        "fr_hydroportail": (
            "src/rivretrieve/_internal/providers/fr_hydroportail/station_metadata.py",
            "project_station_metadata",
        ),
        "it_bolzano": (
            "src/rivretrieve/_internal/providers/it_bolzano/station_metadata.py",
            "project_station_metadata",
        ),
        "it_piemonte": (
            "src/rivretrieve/_internal/providers/it_piemonte/station_metadata.py",
            "project_station_metadata",
        ),
        "pe_senamhi": (
            "src/rivretrieve/_internal/providers/pe_senamhi/station_metadata.py",
            "project_station_metadata",
        ),
        "pl_imgw": ("src/rivretrieve/_internal/providers/pl_imgw/station_metadata.py", "build_station_metadata"),
        "si_arso": ("src/rivretrieve/_internal/providers/si_arso/station_metadata.py", "project_station_metadata"),
        "usgs_nwis": (
            "src/rivretrieve/_internal/providers/usgs_nwis/station_metadata.py",
            "project_station_metadata" if field_catalog is None else "project_modern_station_metadata",
        ),
    }
    metadata_fields_decl_key = (
        resolved_plugin.metadata_fields_declaration
        if resolved_plugin is not None and resolved_plugin.metadata_fields_declaration is not None
        else (f"src/rivretrieve/_internal/providers/{provider}/origins.py", "STATION_METADATA_FIELDS")
    )
    code_ref_cache: dict[tuple[str, str | None], CodeReference] = {}
    expected_metadata = []
    for binding in provenance.fact_bindings:
        transform = binding.transformation
        if transform is None:
            continue
        if binding.fact_group in metadata_fact_set:
            assert binding.facts == (binding.fact_group,)
            is_datum = binding.fact_group in datum_fact_set
            field = fields_by_fact[binding.fact_group.removesuffix(".datum") if is_datum else binding.fact_group]
            assert transform.name == ("associate_elevation_datum" if is_datum else "project_station_metadata")
            assert transform.kind == "derived_value" and transform.marker_value is None
            assert transform.external_inputs == inputs_for(field, datum=is_datum)
            expected_location = (
                resolved_plugin.metadata_implementation
                if resolved_plugin is not None and resolved_plugin.metadata_implementation is not None
                else (
                    ("src/rivretrieve/_internal/catalogues/station_metadata.py", "build_station_metadata_v4")
                    if resolved_plugin is not None
                    else custom_metadata_impls.get(
                        provider,
                        ("src/rivretrieve/_internal/catalogues/station_metadata.py", "build_station_metadata_v4"),
                    )
                )
            )
            expected_declaration = declarations[metadata_fields_decl_key]
            expected_metadata.append(binding.fact_group)
        else:
            if metadata_fact_set:
                assert metadata_fact_set.isdisjoint(binding.facts)
                assert not any(reference.fact in metadata_fact_set for reference in transform.external_inputs)
            expected_location = transform_impls.get(binding.fact_group, default_impl)
            expected_declaration = (
                catalogue_declaration if transform.kind == "authored_constant" else origins_declaration
            )
        assert transform.declaration == expected_declaration
        if transform.kind == "authored_constant":
            expected_exec = None
        else:
            expected_exec = code_ref_cache.get(expected_location)
            if expected_exec is None:
                expected_exec = CodeReference(
                    repository=build.build.repository,
                    revision=build.build.revision,
                    repository_path=expected_location[0],
                    symbol=expected_location[1],
                )
                code_ref_cache[expected_location] = expected_exec
        assert transform.executable == expected_exec
    assert tuple(expected_metadata) == metadata_facts
    kept_universe = provenance.fact_universe
    kept_bindings = provenance.fact_bindings
    if metadata_facts:
        count = len(metadata_facts)
        assert kept_universe[-count:] == metadata_facts
        assert tuple(binding.fact_group for binding in kept_bindings[-count:]) == metadata_facts
        kept_universe = kept_universe[:-count]
        kept_bindings = kept_bindings[:-count]
    assert not any(fact.startswith("metadata.") for fact in kept_universe)
    stripped_transforms: dict[int, Transformation] = {}
    projected_bindings = []
    for binding in kept_bindings:
        transform = binding.transformation
        if transform is None or (transform.executable is None and transform.declaration is None):
            projected_bindings.append(binding)
        else:
            tid = id(transform)
            stripped = stripped_transforms.get(tid)
            if stripped is None:
                stripped = Transformation(
                    name=transform.name,
                    kind=transform.kind,
                    marker_value=transform.marker_value,
                    external_inputs=transform.external_inputs,
                )
                stripped_transforms[tid] = stripped
            projected_bindings.append(
                FactBinding.model_construct(
                    _fields_set={"fact_group", "facts", "transformation"},
                    fact_group=binding.fact_group,
                    facts=binding.facts,
                    source_id=binding.source_id,
                    acquisition_id=binding.acquisition_id,
                    transformation=stripped,
                )
            )
    projected = AcquisitionProvenance(
        schema_version=provenance.schema_version,
        provider_id=provenance.provider_id,
        native_table=provenance.native_table,
        build_inputs=None,
        source_records=provenance.source_records,
        fact_universe=kept_universe,
        fact_bindings=tuple(projected_bindings),
        withheld_facts=provenance.withheld_facts,
    )
    assert projected.source_records == provenance.source_records
    assert projected.native_table == provenance.native_table
    assert projected.withheld_facts == provenance.withheld_facts
    return projected


def historical_recording_locations(document, evidence):
    """Restore only the old path presentation for pinned historical graph oracles.

    The current graph keeps historical paths as properties, not download URLs.
    Validate every restored value against its unchanged recording identity.
    """
    paths = {
        f"recording/{source_index}/{recording_index}": entry.recording.repository_path
        for source_index, source in enumerate(evidence.header.source_records)
        for recording_index, entry in enumerate(source.evidence)
    }
    for node in document["@graph"]:
        if not node["@id"].startswith("recording/"):
            continue
        path = paths[node["@id"]]
        assert "contentUrl" not in node
        assert node.pop("additionalProperty") == {
            "@type": "sc:PropertyValue",
            "name": "historical_repository_path",
            "value": path,
        }
        node["contentUrl"] = path
    return document


BOUNDED_EVIDENCE_EXTRACTION_LIMIT = 5


def extract_evidence_relation(dataset, relation, schema, *, limit=None):
    """Extract a full or leading-slice provenance relation from an mlcroissant Dataset.

    Self-contained so the installed-wheel proof can inject it via inspect.getsource.
    """
    from itertools import islice

    import polars as pl
    import pyarrow as pa

    prefix = f"provenance_{relation}"
    columns = {col: [] for col in schema}
    col_specs = [
        (columns[col].append, f"{prefix}/{col}", dtype == pl.String, isinstance(dtype, pl.List))
        for col, dtype in schema.items()
    ]
    expected_len = len(col_specs)
    records = dataset.records(prefix)
    if limit is not None:
        records = islice(records, limit)
    for row in records:
        assert len(row) == expected_len
        for append_fn, full_key, is_str, is_list in col_specs:
            val = row[full_key]
            if val is None:
                append_fn(None)
            elif is_str:
                append_fn(val.decode() if isinstance(val, bytes) else val)
            elif is_list:
                seq = val.tolist() if hasattr(val, "tolist") else val
                append_fn([item.decode() if isinstance(item, bytes) else item for item in seq])
            else:
                append_fn(val)
    pa_str_list = pa.list_(pa.string())
    return pl.DataFrame(
        [
            pl.from_arrow(pa.array(columns[col], type=pa_str_list)).rename(col)
            if isinstance(dtype, pl.List)
            else pl.Series(col, columns[col], dtype=dtype)
            for col, dtype in schema.items()
        ]
    )
