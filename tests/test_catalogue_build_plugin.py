"""Offline catalogue-build plugin contract, declarative extra files, and shared CLI round-trips."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    AuthoredDeclarationInput,
    CodeReference,
    ExternalFactReference,
    FactBinding,
    NativeTableIdentity,
    RetainedInputReceipt,
    RetainedInputReference,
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
    validate_catalogue_origins,
)
from rivretrieve._internal.catalogues.artifact import CATALOGUE_FACT_UNIVERSE, load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.native import RetrievedAt, read_native_table, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
)
from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.source_series import PhysicalFacts, SourceIdentity, known, stable_id


def _build_mock_archive_plugin_fixture(
    tmp_path: Path,
    *,
    provider_id: str = "zz_offline",
    archive_slug: str | None = "zz_archive_alias",
    multi_origin: bool = True,
    extra_packaged_files: tuple[str, ...] = ("custom_lookup.json",),
):
    from rivretrieve._internal.catalogues.plugin import (
        BuiltCatalogue,
        CatalogueBuildPlugin,
        EvidenceScopes,
        PreparedCatalogueInputs,
    )

    slug = archive_slug or provider_id
    evidence_root = tmp_path / "evidence"
    evidence_root.mkdir()
    rev = "1" * 40
    archive_rev = "2" * 40
    manifest_sha = "3" * 64
    repo_url = "https://github.com/RivRetrieve/RivRetrieve"
    archive_url = "https://github.com/RivRetrieve/verification-evidence"

    retrieved_at = RetrievedAt(datetime(2026, 2, 1, tzinfo=UTC))
    native_frame = pl.DataFrame(
        {
            "station_code": ["S1", "S2"],
            "station_label": ["North", "South"],
            "lat": [55.1, 55.2],
            "lon": [10.1, 10.2],
            "partition": ["hydrometrie", "temperature"],
        }
    )
    native = stamp_native_table(native_frame, retrieved_at)
    native_rel = f"maintenance/catalogue/{slug}/official/native.parquet"
    native_path = evidence_root / native_rel
    native_path.parent.mkdir(parents=True, exist_ok=True)
    native.data.write_parquet(native_path)
    native_bytes = native_path.read_bytes()
    native_sha = hashlib.sha256(native_bytes).hexdigest()

    selection_rel = f"maintenance/catalogue/{slug}/official/selection.json"
    selection_path = evidence_root / selection_rel
    selection_doc = {
        "native_table": native_rel,
        "native_revision": rev,
        "checked_on": "2026-02-01",
    }
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    selection_path.write_bytes(selection_bytes)
    selection_sha = hashlib.sha256(selection_bytes).hexdigest()

    meta_decl_rel = f"maintenance/catalogue/{slug}/station_metadata.json"
    meta_decl_path = evidence_root / meta_decl_rel
    meta_decl_bytes = b'{"reviewed": true}\n'
    meta_decl_path.write_bytes(meta_decl_bytes)
    meta_decl_sha = hashlib.sha256(meta_decl_bytes).hexdigest()

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id=f"{slug}-native-v1",
                manifest_sha256=manifest_sha,
                artifact_id="official-native",
                role="derived_input",
                consumer_path=native_rel,
                sha256=native_sha,
                byte_size=len(native_bytes),
            ),
        ),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=selection_sha,
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path=f"declarations/{slug}/catalogue.json",
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=meta_decl_sha,
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path=f"declarations/{slug}/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    origin_map = {
        "provider_id": Authored(AuthoredValue(provider_id)),
        "station_id": Field(NativeColumn("station_code")),
        "latitude": Field(NativeColumn("lat")),
        "longitude": Field(NativeColumn("lon")),
        "crs": Documented(DocumentedValue("EPSG:4326"), Evidence("https://example.test/crs")),
    }
    origins = {"hydrometrie": origin_map, "temperature": dict(origin_map)} if multi_origin else {"stations": origin_map}
    metadata_fields = (StationMetadataField("station_label", "String", core_column="station_name"),)
    plugin_module_path = f"src/rivretrieve/_internal/providers/{provider_id}/catalogue_build.py"

    def _build_prov() -> AcquisitionProvenance:
        base = AcquisitionProvenance(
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
                    "issuer": "Synthetic Offline Agency",
                    "acquisitions": (
                        AcquisitionRecord(
                            acquisition_id="stations_snapshot",
                            method="http_request",
                            instant_type="retrieval",
                            description="Synthetic stations capture",
                            requested_from=("https://example.test/stations",),
                            retrieved_at_start=datetime(2026, 2, 1, tzinfo=UTC),
                        ),
                    ),
                },
            ),
            fact_bindings=(
                FactBinding(
                    fact_group="stations_source",
                    facts=("source.station.registry",),
                    source_id=provider_id,
                    acquisition_id="stations_snapshot",
                ),
            ),
            fact_universe=("source.station.registry",),
        )
        return complete_transformed_fact_universe(
            base,
            CATALOGUE_FACT_UNIVERSE,
            transformation=Transformation(
                name="synthetic_harmonisation",
                external_inputs=(ExternalFactReference(source_id=provider_id, fact="source.station.registry"),),
            ),
        )

    def _prepare(
        root: Path,
        input_receipt: RetainedInputReceipt | None,
        selection: str | None,
        *,
        native_path: Path | None = None,
    ) -> PreparedCatalogueInputs:
        del native_path
        assert input_receipt is not None
        chosen = selection or selection_rel
        doc = json.loads((root / chosen).read_bytes())
        loaded_native = read_native_table(
            root / doc["native_table"],
            expected_sha256=native_sha,
            expected_byte_size=len(native_bytes),
        )
        return PreparedCatalogueInputs(
            native_table=loaded_native,
            native_path=root / doc["native_table"],
            provenance=_build_prov(),
            checked_on=date.fromisoformat(doc["checked_on"]),
            selection=doc,
        )

    def _build(prepared: PreparedCatalogueInputs, declared_origins) -> BuiltCatalogue:
        stations = pl.DataFrame(
            [
                {
                    "provider_id": provider_id,
                    "station_id": row["station_code"],
                    "latitude": row["lat"],
                    "longitude": row["lon"],
                    "crs": "EPSG:4326",
                }
                for row in prepared.native_table.data.iter_rows(named=True)
            ],
            schema=STATION_CATALOG_SCHEMA.polars_schema,
        ).sort("station_id")
        for origin_decls in declared_origins.values():
            issues = validate_catalogue_origins(ProviderId(provider_id), origin_decls, prepared.native_table, stations)
            if issues:
                raise FatalContractError(issues[0].message, issues=issues)
        facts = PhysicalFacts(
            facts_id="unidentified",
            quantity=known("discharge", "https://example.test/docs"),
            frequency=known("P1D", "https://example.test/docs"),
            statistic=known("mean", "https://example.test/docs"),
            temporal_support=known("interval", "https://example.test/docs"),
            time_zone=known("+00:00", "https://example.test/docs"),
            source_unit=known("m3/s", "https://example.test/docs"),
            normalized_unit="m3/s",
        )
        facts = facts.model_copy(update={"facts_id": stable_id(facts.model_dump_json(exclude={"facts_id"}))})
        products = pl.DataFrame(
            [product_row(provider_id, "discharge_daily_mean", "Q", facts)],
            schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
        )
        pairs = pl.DataFrame(
            [
                {
                    "provider_id": provider_id,
                    "station_id": sid,
                    "product_id": "discharge_daily_mean",
                    "availability": "available",
                    "availability_reason": "Mock archive",
                    "published_record_start_date": None,
                    "published_record_end_date": None,
                    "last_catalogue_check": prepared.checked_on or date(2026, 2, 1),
                }
                for sid in stations["station_id"].to_list()
            ],
            schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema,
        )
        descs = SourceDescriptions(
            provider_id=provider_id,
            descriptions=tuple(
                SourceDescription(
                    product_id="discharge_daily_mean",
                    station_id=sid,
                    native_coordinate="Q",
                    identity=SourceIdentity(
                        namespace=f"{provider_id}.q",
                        published_id="Q",
                        origin="mapping",
                        evidence=("https://example.test/docs",),
                    ),
                    facts=(facts,),
                )
                for sid in stations["station_id"].to_list()
            ),
        )
        extra_map = dict.fromkeys(extra_packaged_files, b'{"S1": "code_1", "S2": "code_2"}\n')
        return BuiltCatalogue(
            provider_info={
                "provider_id": provider_id,
                "name": "Synthetic Offline Agency",
                "live_stations": False,
                "live_products": False,
                "live_station_products": False,
                "bulk_observations": "none",
                "catalogue_version": "2026-02-01",
                "license": None,
                "citation": None,
            },
            products=products,
            stations=stations,
            station_products=pairs,
            acquisition_provenance=prepared.provenance,
            source_descriptions=descs,
            extra_files=extra_map,
        )

    plugin = CatalogueBuildPlugin(
        provider_id=provider_id,
        archive_slug=archive_slug,
        origins=origins,
        station_metadata_fields=metadata_fields,
        station_metadata_notice="Synthetic offline metadata notice.",
        extra_packaged_files=extra_packaged_files,
        declaration_locations=(
            (selection_rel, None),
            (meta_decl_rel, None),
            (plugin_module_path, "build_acquisition_provenance"),
            (plugin_module_path, "STATION_METADATA_FIELDS"),
            (plugin_module_path, "build"),
        ),
        private_declarations={
            selection_rel: f"declarations/{slug}/catalogue.json",
            meta_decl_rel: f"declarations/{slug}/station_metadata.json",
        },
        native_acquisition_ids=("stations_snapshot",),
        evidence_scopes=EvidenceScopes(
            certification_scopes=(
                f"maintenance/catalogue/{slug}/official",
                selection_rel,
                meta_decl_rel,
            ),
            native_descriptor_scope=native_rel,
            uses_input_receipt=True,
        ),
        selection_path=selection_rel,
        prepare_inputs=_prepare,
        build=_build,
        native_only=lambda root, rec, sel: _prepare(root, rec, sel).native_table,
        build_code_reference=(plugin_module_path, "publish"),
        builder_declaration=(plugin_module_path, "build"),
        origins_declaration=(plugin_module_path, "build_acquisition_provenance"),
        metadata_fields_declaration=(plugin_module_path, "STATION_METADATA_FIELDS"),
    )
    return plugin, evidence_root, receipt, repo_url


def test_catalogue_build_plugin_validation_and_archive_slug(tmp_path: Path) -> None:
    from dataclasses import replace

    from rivretrieve._internal.catalogues.plugin import has_catalogue_plugin, validate_catalogue_build_plugin

    assert has_catalogue_plugin("../lt_lhmt") is False
    assert has_catalogue_plugin("lt_lhmt/sub") is False

    plugin, _, _, _ = _build_mock_archive_plugin_fixture(tmp_path, archive_slug="legacy_slug")
    validated = validate_catalogue_build_plugin(plugin)
    assert validated.resolved_archive_slug == "legacy_slug"

    default_slug = replace(plugin, archive_slug=None)
    assert validate_catalogue_build_plugin(default_slug).resolved_archive_slug == plugin.provider_id

    with pytest.raises(FatalContractError, match="archive_slug"):
        validate_catalogue_build_plugin(replace(plugin, archive_slug="Bad Slug!"))

    with pytest.raises(FatalContractError, match="origins"):
        validate_catalogue_build_plugin(replace(plugin, origins={}))

    for bad_extra in (("native.parquet",), ("../escape.json",), ("provider.json",), ("notes.txt",)):
        with pytest.raises(FatalContractError, match="extra_packaged_files"):
            validate_catalogue_build_plugin(replace(plugin, extra_packaged_files=bad_extra))


def test_catalogue_build_plugin_end_to_end_cli_build_inputs_and_historical_provenance(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.plugin import select_plugin_build_inputs
    from tests._provenance import historical_source_provenance

    plugin, evidence_root, receipt, _ = _build_mock_archive_plugin_fixture(
        tmp_path,
        provider_id="zz_offline",
        archive_slug="zz_archive_alias",
        multi_origin=True,
        extra_packaged_files=("custom_lookup.json",),
    )

    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    assert adopted.build.repository_path == "src/rivretrieve/_internal/providers/zz_offline/catalogue_build.py"
    assert adopted.build.symbol == "publish"

    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "build-inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    native_out = tmp_path / "native_only_out"
    assert (
        run_catalogue_cli(
            plugin,
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(native_out),
            ],
        )
        == 0
    )
    assert (native_out / "native.parquet").is_file()

    cat_out = tmp_path / "catalogue_out"
    assert (
        run_catalogue_cli(
            plugin,
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ],
        )
        == 0
    )

    assert (cat_out / "custom_lookup.json").is_file()
    descriptor = json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    dist_ids = {item["@id"] for item in descriptor["distribution"]}
    assert "custom_lookup.json" in dist_ids
    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.acquisition_provenance is not None

    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    rebuilt_descriptor = build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    )
    assert rebuilt_descriptor == descriptor

    with pytest.raises(FatalContractError, match="exactly the public"):
        build_catalogue_descriptor(
            artifact.acquisition_provenance,
            tuple(plugin.origins.values()),
            {**all_files, "undeclared.json": b"{}"},
            station_metadata_notice=plugin.station_metadata_notice,
            extra_file_names=plugin.extra_packaged_files,
        )

    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(cat_out / "station_metadata.parquet"),
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
        plugin=plugin,
    )
    assert projected.provider_id == "zz_offline"
    assert projected.build_inputs is None


def test_catalogue_build_plugin_forwards_verify_metadata_hook(tmp_path: Path) -> None:
    from dataclasses import replace

    from rivretrieve._internal.catalogues.cli import run_catalogue_cli
    from rivretrieve._internal.catalogues.plugin import select_plugin_build_inputs, validate_catalogue_build_plugin

    plugin, evidence_root, receipt, _ = _build_mock_archive_plugin_fixture(tmp_path, extra_packaged_files=())
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)

    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "build-inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    seen: list[tuple[str, set[str]]] = []

    def _record_and_pass(built, metadata) -> None:
        seen.append((built.provider_info["provider_id"], set(metadata)))

    ok_plugin = replace(plugin, verify_metadata=_record_and_pass)
    ok_out = tmp_path / "verify_ok_out"
    assert (
        run_catalogue_cli(
            ok_plugin,
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(ok_out),
            ],
        )
        == 0
    )
    assert len(seen) == 1
    assert seen[0][0] == plugin.provider_id
    assert {"physical_facts.parquet", "source_series.parquet", "croissant.json"} <= seen[0][1]
    assert (ok_out / "croissant.json").is_file()

    def _reject(_built, _metadata) -> None:
        raise FatalContractError("metadata verification failed")

    failing_plugin = replace(plugin, verify_metadata=_reject)
    fail_out = tmp_path / "verify_fail_out"
    with pytest.raises(FatalContractError, match="metadata verification failed"):
        run_catalogue_cli(
            failing_plugin,
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(fail_out),
            ],
        )
    assert not fail_out.exists()

    with pytest.raises(FatalContractError, match="verify_metadata"):
        validate_catalogue_build_plugin(replace(plugin, verify_metadata="not-callable"))  # type: ignore[arg-type]


def test_catalogue_build_plugin_writes_standard_compact_provider_json(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli
    from rivretrieve._internal.catalogues.plugin import select_plugin_build_inputs

    plugin, evidence_root, receipt, _ = _build_mock_archive_plugin_fixture(tmp_path, extra_packaged_files=())
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)

    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "build-inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    default_out = tmp_path / "default_out"
    assert (
        run_catalogue_cli(
            plugin,
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(default_out),
            ],
        )
        == 0
    )
    default_bytes = (default_out / "provider.json").read_bytes()
    expected_bytes = (
        json.dumps(json.loads(default_bytes), sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    assert default_bytes == expected_bytes
    descriptor = json.loads((default_out / "croissant.json").read_text(encoding="utf-8"))
    provider_dist = next(item for item in descriptor["distribution"] if item["@id"] == "provider.json")
    assert provider_dist["sha256"] == hashlib.sha256(default_bytes).hexdigest()


def test_selection_capture_supporting_inputs_resolver_validates_selection_and_maps_receipts(tmp_path: Path) -> None:
    from rivretrieve._internal.acquisition_provenance import EvidenceReference, RecordingReference
    from rivretrieve._internal.catalogues.plugin import selection_capture_supporting_inputs_resolver

    evidence_root = tmp_path / "evidence"
    evidence_root.mkdir()
    rev = "1" * 40
    archive_rev = "2" * 40
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    ts = datetime(2026, 2, 1, tzinfo=UTC)

    body_rel = "maintenance/catalogue/zz_cap/official/stations.body"
    receipt_rel = "maintenance/catalogue/zz_cap/official/stations.receipt.json"
    extra_body_rel = "maintenance/catalogue/zz_cap/official/notes.body"
    selection_rel = "maintenance/catalogue/zz_cap/official/selection.json"

    selection_doc = {
        "captures": [
            {"kind": "stations", "body": body_rel, "receipt": receipt_rel},
            {"kind": "notes", "body": extra_body_rel},
        ]
    }
    selection_path = evidence_root / selection_rel
    selection_path.parent.mkdir(parents=True, exist_ok=True)
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    selection_path.write_bytes(selection_bytes)
    selection_sha = hashlib.sha256(selection_bytes).hexdigest()

    provenance = AcquisitionProvenance(
        schema_version=2,
        provider_id="zz_cap",
        source_records=(
            {
                "source_id": "zz_cap",
                "issuer": "Synthetic Agency",
                "acquisitions": (
                    AcquisitionRecord(
                        acquisition_id="stations_cap",
                        method="http_request",
                        instant_type="retrieval",
                        description="Stations capture",
                        requested_from=("https://example.test/stations",),
                        retrieved_at_start=ts,
                        recording_ids=("rec-stations", "rec-notes"),
                    ),
                ),
                "evidence": (
                    EvidenceReference(
                        evidence_id="ev-stations",
                        description="Stations body",
                        recording=RecordingReference(
                            recording_id="rec-stations",
                            repository_path=body_rel,
                            source_url="https://example.test/stations",
                            retrieved_at=ts,
                            media_type="application/json",
                            sha256="a" * 64,
                        ),
                    ),
                    EvidenceReference(
                        evidence_id="ev-notes",
                        description="Notes body",
                        recording=RecordingReference(
                            recording_id="rec-notes",
                            repository_path=extra_body_rel,
                            source_url="https://example.test/notes",
                            retrieved_at=ts,
                            media_type="text/plain",
                            sha256="b" * 64,
                        ),
                    ),
                ),
            },
        ),
        fact_bindings=(
            FactBinding(
                fact_group="stations_source",
                facts=("source.station.registry",),
                source_id="zz_cap",
                acquisition_id="stations_cap",
            ),
        ),
        fact_universe=("source.station.registry",),
    )
    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=(),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=selection_sha,
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/zz_cap/catalogue.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    optional_resolver = selection_capture_supporting_inputs_resolver(selection_rel, require_receipt=False)
    assert optional_resolver(provenance, evidence_root, receipt) == {receipt_rel: ("source.station.registry",)}

    strict_resolver = selection_capture_supporting_inputs_resolver(selection_rel, require_receipt=True)
    with pytest.raises(KeyError, match="receipt"):
        strict_resolver(provenance, evidence_root, receipt)

    empty_decl_receipt = receipt.model_copy(update={"declaration_inputs": ()})
    with pytest.raises(FatalContractError, match="selected declaration"):
        optional_resolver(provenance, evidence_root, empty_decl_receipt)

    selection_path.write_bytes(b'{"captures": []}\n')
    with pytest.raises(FatalContractError, match="differs"):
        optional_resolver(provenance, evidence_root, receipt)


def _migrated_plugin_ids() -> tuple[str, ...]:
    from rivretrieve._internal.providers.plugin import discover_providers

    return tuple(item.provider_id for item in discover_providers() if item.kind == "plugin")


@pytest.mark.parametrize("provider_id", _migrated_plugin_ids())
def test_migrated_catalogue_plugins_validate_against_committed_catalogues(provider_id: str) -> None:
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.plugin import has_catalogue_plugin, load_catalogue_plugin
    from rivretrieve._internal.providers.plugin import load_native_plugin
    from tests._provenance import historical_source_provenance

    assert has_catalogue_plugin(provider_id)
    provider_dir = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers" / provider_id
    assert not (provider_dir / "declaration.py").exists()

    runtime_plugin = load_native_plugin(provider_id)
    cat_plugin = load_catalogue_plugin(provider_id)
    assert cat_plugin.provider_id == provider_id
    assert cat_plugin.resolved_archive_slug == provider_id

    catalogue_dir = runtime_plugin.catalogue
    artifact = load_packaged_catalogue_artifact(catalogue_dir, on_issue="raise")
    assert artifact.acquisition_provenance is not None
    committed_croissant = json.loads((catalogue_dir / "croissant.json").read_text(encoding="utf-8"))
    packaged_files = {
        path.name: path.read_bytes()
        for path in catalogue_dir.iterdir()
        if path.is_file() and path.name != "croissant.json"
    }
    rebuilt_croissant = build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(cat_plugin.origins.values()),
        packaged_files,
        station_metadata_notice=cat_plugin.station_metadata_notice,
        extra_file_names=cat_plugin.extra_packaged_files,
    )
    assert rebuilt_croissant == committed_croissant

    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(catalogue_dir / "station_metadata.parquet"),
        json.loads((catalogue_dir / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == provider_id
    assert projected.build_inputs is None


def test_pilot_lt_lhmt_mock_archive_cli_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.lt_lhmt import catalogue_build as lt_cat_build
    from rivretrieve._internal.providers.lt_lhmt import generate_catalogue as lt_gen
    from rivretrieve._internal.providers.lt_lhmt import origins as lt_origins
    from tests._provenance import historical_source_provenance

    evidence_root = tmp_path / "evidence"
    native_rel = lt_origins.NATIVE_TABLE_REPOSITORY_PATH
    native_path = evidence_root / native_rel
    native_path.parent.mkdir(parents=True, exist_ok=True)
    native_frame = pl.DataFrame(
        {
            "code": ["anyksciu-vms"],
            "name": ["Anykščių VMS"],
            "waterBody": ["Šventoji"],
            "coordinates": [{"latitude": 55.525, "longitude": 25.098}],
            "retrieved_at": [datetime(2026, 8, 1, 18, 31, 8, tzinfo=UTC)],
        }
    )
    native_frame.write_parquet(native_path)
    native_bytes = native_path.read_bytes()
    native_sha = hashlib.sha256(native_bytes).hexdigest()

    meta_decl_rel = "maintenance/catalogue/lt_lhmt/station_metadata.json"
    meta_decl_path = evidence_root / meta_decl_rel
    meta_decl_path.parent.mkdir(parents=True, exist_ok=True)
    meta_decl_bytes = b'{"reviewed": true}\n'
    meta_decl_path.write_bytes(meta_decl_bytes)

    terms_rel = "tests/test_data/lt_lhmt_terms_licence.html"
    terms_path = evidence_root / terms_rel
    terms_path.parent.mkdir(parents=True, exist_ok=True)
    terms_bytes = b"<html>CC BY 4.0</html>"
    terms_path.write_bytes(terms_bytes)

    monkeypatch.setattr(lt_origins, "NATIVE_TABLE_SHA256", native_sha)
    monkeypatch.setattr(lt_origins, "NATIVE_TABLE_BYTE_SIZE", len(native_bytes))
    monkeypatch.setattr(lt_cat_build, "NATIVE_TABLE_SHA256", native_sha)
    monkeypatch.setattr(lt_cat_build, "NATIVE_TABLE_BYTE_SIZE", len(native_bytes))

    real_prov = lt_origins.build_acquisition_provenance()
    statement_texts_by_rec: dict[str, list[str]] = {}
    for source in real_prov.source_records:
        for stmt in source.statements:
            if stmt.recording_id is not None:
                statement_texts_by_rec.setdefault(stmt.recording_id, []).append(stmt.exact_text)

    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    support_refs: list[RetainedInputReference] = []
    seen_paths: set[str] = {native_rel}
    file_shas: dict[str, str] = {}
    for source in real_prov.source_records:
        for ev in source.evidence:
            rpath = ev.recording.repository_path
            target = evidence_root / rpath
            target.parent.mkdir(parents=True, exist_ok=True)
            quotes = statement_texts_by_rec.get(ev.recording.recording_id, [])
            if quotes:
                html_body = "<html><body>" + " ".join(quotes) + "</body></html>"
                target.write_bytes(html_body.encode("utf-8"))
            elif not target.exists():
                target.write_bytes(b"mock-recording-" + rpath.encode("utf-8"))
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            file_shas[rpath] = digest
            if rpath not in seen_paths:
                seen_paths.add(rpath)
                support_refs.append(
                    RetainedInputReference(
                        archive_repository=archive_url,
                        archive_revision=archive_rev,
                        collection_id="lt_lhmt-mock-v1",
                        manifest_sha256=manifest_sha,
                        artifact_id=ev.recording.recording_id,
                        role="response_recording",
                        consumer_path=rpath,
                        sha256=digest,
                        byte_size=target.stat().st_size,
                    )
                )
    for paths in lt_origins.CATALOGUE_SUPPORTING_INPUTS.values():
        for rpath in paths:
            if rpath in seen_paths:
                continue
            seen_paths.add(rpath)
            target = evidence_root / rpath
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                target.write_bytes(b"mock-support-" + rpath.encode("utf-8"))
            support_refs.append(
                RetainedInputReference(
                    archive_repository=archive_url,
                    archive_revision=archive_rev,
                    collection_id="lt_lhmt-mock-v1",
                    manifest_sha256=manifest_sha,
                    artifact_id=Path(rpath).stem,
                    role="response_recording",
                    consumer_path=rpath,
                    sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                    byte_size=target.stat().st_size,
                )
            )

    patched_sources = tuple(
        source.model_copy(
            update={
                "evidence": tuple(
                    ev.model_copy(
                        update={
                            "recording": ev.recording.model_copy(
                                update={"sha256": file_shas[ev.recording.repository_path]}
                            )
                        }
                    )
                    for ev in source.evidence
                )
            }
        )
        for source in real_prov.source_records
    )
    mock_prov = real_prov.model_copy(update={"source_records": patched_sources})
    monkeypatch.setattr(lt_origins, "build_acquisition_provenance", lambda: mock_prov)
    monkeypatch.setattr(lt_cat_build, "build_acquisition_provenance", lambda: mock_prov)

    plugin = load_catalogue_plugin("lt_lhmt")
    prepared = plugin.prepare_inputs(evidence_root, None, None)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="lt_lhmt-native-v1",
                manifest_sha256=manifest_sha,
                artifact_id="native-parquet",
                role="derived_input",
                consumer_path=native_rel,
                sha256=native_sha,
                byte_size=len(native_bytes),
            ),
            *support_refs,
        ),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/lt_lhmt/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    build_inputs_path = tmp_path / "lt_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    out_shared = tmp_path / "lt_out_shared"
    assert (
        catalogue_cli.main(
            [
                "lt_lhmt",
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shared),
            ]
        )
        == 0
    )

    out_shim = tmp_path / "lt_out_shim"
    external_native = tmp_path / "staged_external_native.parquet"
    external_native.write_bytes(native_path.read_bytes())
    native_path.unlink()
    assert (
        lt_gen.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(external_native),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shim),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(out_shared, on_issue="raise")
    assert artifact.stations["station_id"].to_list() == ["anyksciu-vms"]
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in out_shared.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((out_shared / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(out_shared / "station_metadata.parquet"),
        json.loads((out_shared / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "lt_lhmt"


def test_pilot_dk_vanda_mock_archive_cli_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.acquisition_provenance import RecordingReference
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.dk_vanda import generate_catalogue as dk_gen
    from tests._provenance import historical_source_provenance

    evidence_root = tmp_path / "evidence"
    rev = "1" * 40
    archive_rev = "2" * 40
    manifest_sha = "3" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    ts = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)

    stations_payload = [
        {
            "stationId": "21000010",
            "stationUid": "uid-21000010",
            "name": "Gudenå",
            "locationType": "Vandløb",
            "stationOwnerName": "Miljøstyrelsen",
            "operatorName": "DCE",
            "location": {"x": 664540.0, "y": 6147229.0, "srid": "25832"},
            "catchmentAreaKm2": 120.5,
            "measurementPoints": [
                {
                    "number": 1,
                    "examinations": [
                        {"examinationTypeSc": 27, "parameter": "Vandføring", "unit": "l/s"},
                    ],
                }
            ],
        }
    ]
    body_rel = "maintenance/catalogue/dk_vanda/official/stations.json"
    body_path = evidence_root / body_rel
    body_path.parent.mkdir(parents=True, exist_ok=True)
    body_bytes = (json.dumps(stations_payload) + "\n").encode("utf-8")
    body_path.write_bytes(body_bytes)
    body_sha = hashlib.sha256(body_bytes).hexdigest()

    native_table = dk_gen.station_native_table(stations_payload, retrieved_at=RetrievedAt(ts))
    native_rel = "maintenance/catalogue/dk_vanda/official/native.parquet"
    native_path = evidence_root / native_rel
    native_table.data.write_parquet(native_path)
    native_bytes = native_path.read_bytes()
    native_sha = hashlib.sha256(native_bytes).hexdigest()

    terms_rel = "maintenance/catalogue/dk_vanda/official/terms.txt"
    terms_path = evidence_root / terms_rel
    terms_text = "Miljøstyrelsen (Danish Environmental Protection Agency)"
    terms_bytes = (terms_text + "\n").encode("utf-8")
    terms_path.write_bytes(terms_bytes)
    terms_sha = hashlib.sha256(terms_bytes).hexdigest()

    recording = RecordingReference(
        recording_id="rec-stations",
        repository_path=body_rel,
        source_url="https://vandah.miljoeportal.dk/api/stations",
        retrieved_at=ts,
        media_type="application/json",
        sha256=body_sha,
    )
    terms_recording = RecordingReference(
        recording_id="rec-terms",
        repository_path=terms_rel,
        source_url="https://vandah.miljoeportal.dk/terms",
        retrieved_at=ts,
        media_type="text/plain; charset=utf-8",
        sha256=terms_sha,
    )
    selection_rel = "maintenance/catalogue/dk_vanda/official/selection.json"
    selection_doc = {
        "checked_on": "2026-11-09",
        "native_table": native_rel,
        "native_revision": rev,
        "captures": [
            {
                "kind": "stations",
                "body": body_rel,
                "recording": recording.model_dump(mode="json"),
            },
            {
                "kind": "terms",
                "body": terms_rel,
                "recording": terms_recording.model_dump(mode="json"),
            },
        ],
        "publication_acquisitions": [
            {
                "acquisition_id": "dk-vanda-catalogue-stations",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock VandA stations capture",
                "requested_from": ["https://vandah.miljoeportal.dk/api/stations"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["rec-stations"],
            },
            {
                "acquisition_id": "dk-vanda-catalogue-terms",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock VandA terms capture",
                "requested_from": ["https://vandah.miljoeportal.dk/terms"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["rec-terms"],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "vanda_stations",
                "facts": [
                    "source.station.registry",
                    "source.station_product.associations",
                    "source.station.catchment_area_unit",
                    "source.series.fields",
                ],
                "source_id": "dk_vanda",
                "acquisition_id": "dk-vanda-catalogue-stations",
            },
            {
                "fact_group": "vanda_terms",
                "facts": [
                    "source.provider.terms",
                    "source.provider.attribution",
                ],
                "source_id": "dk_vanda",
                "acquisition_id": "dk-vanda-catalogue-terms",
            },
        ],
        "statements": [
            {
                "kind": "citation",
                "exact_text": terms_text,
                "recording_id": "rec-terms",
                "fact": "source.provider.attribution",
                "verification_status": "verified_public_recording",
            }
        ],
    }
    selection_path = evidence_root / selection_rel
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    selection_path.write_bytes(selection_bytes)

    meta_decl_rel = "maintenance/catalogue/dk_vanda/station_metadata.json"
    meta_decl_path = evidence_root / meta_decl_rel
    meta_decl_bytes = b'{"reviewed": true}\n'
    meta_decl_path.write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="dk_vanda-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id="stations-json",
                role="response_recording",
                consumer_path=body_rel,
                sha256=body_sha,
                byte_size=len(body_bytes),
            ),
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="dk_vanda-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id="terms-txt",
                role="response_recording",
                consumer_path=terms_rel,
                sha256=terms_sha,
                byte_size=len(terms_bytes),
            ),
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="dk_vanda-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id="official-native",
                role="derived_input",
                consumer_path=native_rel,
                sha256=native_sha,
                byte_size=len(native_bytes),
            ),
        ),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/dk_vanda/catalogue.json",
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/dk_vanda/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("dk_vanda")
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)

    receipt_path = tmp_path / "dk_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "dk_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    native_out = tmp_path / "dk_native_out"
    assert (
        catalogue_cli.main(
            [
                "dk_vanda",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(native_out),
            ]
        )
        == 0
    )
    assert (native_out / "native.parquet").is_file()

    cat_out = tmp_path / "dk_catalogue_out"
    assert (
        catalogue_cli.main(
            [
                "dk_vanda",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.stations["station_id"].to_list() == ["21000010"]
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(cat_out / "station_metadata.parquet"),
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "dk_vanda"


def test_batch_a_ar_ina_mock_archive_cli_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.ar_ina import catalogue_build as ar_ina_cat_build
    from rivretrieve._internal.providers.ar_ina import generate_catalogue as ar_ina_gen
    from tests._provenance import historical_source_provenance
    from tests.test_ar_ina_catalogue import _estacion, _serie

    evidence_root = tmp_path / "evidence"
    web_dir = evidence_root / "maintenance/catalogue/ar_ina/official/web"
    web_dir.mkdir(parents=True)
    rev = "d" * 40
    archive_rev = "a" * 40
    manifest_sha = "b" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    ts = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)

    gauge = _estacion(29)
    bodies: dict[str, tuple[bytes, str, str, int | None]] = {
        "estaciones": (json.dumps([gauge]).encode(), "application/json", "estaciones", None),
        "a5-variables": (
            json.dumps(
                [
                    {
                        "id": spec.var_id,
                        "var": spec.var_code,
                        "datatype": spec.expected_datatype,
                        "timeSupport": spec.expected_time_support,
                        "def_unit_id": str(spec.expected_unit_id),
                        "SampleMedium": "Surface Water",
                        "GeneralCategory": "Hydrology",
                    }
                    for spec in ar_ina_gen.IN_SCOPE_SERIES_SPECS
                ]
            ).encode(),
            "application/json",
            "reference_table",
            None,
        ),
        "a5-unidades": (
            json.dumps(
                [
                    {"id": 10, "abrev": "m^3/s", "UnitsType": "Flow"},
                    {"id": 11, "abrev": "m", "UnitsType": "Length"},
                ]
            ).encode(),
            "application/json",
            "reference_table",
            None,
        ),
        "a5-procedimientos": (
            json.dumps(
                [
                    {"id": 1, "abrev": "medicion"},
                    {"id": 2, "abrev": "curva"},
                    *({"id": pid, "abrev": f"p{pid}"} for pid in (3, 4, 5, 6, 7, 8, 9)),
                ]
            ).encode(),
            "application/json",
            "reference_table",
            None,
        ),
        "obs-1040": (
            json.dumps(
                [
                    {
                        "series_id": 1040,
                        "timestart": "2024-01-01T03:00:00.000Z",
                        "timeend": "2024-01-02T03:00:00.000Z",
                        "unit_id": None,
                        "valor": 120.5,
                    }
                ]
            ).encode(),
            "application/json",
            "observation_sample",
            40,
        ),
        "portal": (b"<html>projection: 'EPSG:4326' y cero de escala</html>", "text/html", "portal_map", None),
        "openapi": (
            b"components:\n  schemas:\n    Estacion:\n      enum: [Point]\n",
            "text/yaml",
            "openapi_spec",
            None,
        ),
        "terms": ("Licencia Creative Commons Atribución 4.0 Internacional".encode(), "text/html", "terms_html", None),
    }
    for spec in ar_ina_gen.IN_SCOPE_SERIES_SPECS:
        rows = [_serie(1000 + spec.var_id, gauge, var_id=spec.var_id)] if spec.var_id in {39, 40} else []
        bodies[f"var-{spec.var_id}"] = (
            json.dumps({"rows": rows}).encode(),
            "application/json",
            "series_var",
            spec.var_id,
        )

    captures = []
    input_refs: list[RetainedInputReference] = []
    for key, (payload, media_type, kind, var_id) in bodies.items():
        rel_body = f"maintenance/catalogue/ar_ina/official/web/{key}.body"
        rel_receipt = f"maintenance/catalogue/ar_ina/official/web/{key}.receipt.json"
        (evidence_root / rel_body).write_bytes(payload)
        receipt_bytes = json.dumps({"sha256": hashlib.sha256(payload).hexdigest()}).encode()
        (evidence_root / rel_receipt).write_bytes(receipt_bytes)
        body_sha = hashlib.sha256(payload).hexdigest()
        entry: dict[str, object] = {
            "kind": kind,
            "body": rel_body,
            "receipt": rel_receipt,
            "recording": {
                "recording_id": f"rec-{key}",
                "repository_path": rel_body,
                "source_url": f"https://alerta.ina.gob.ar/a5/{key}",
                "retrieved_at": ts.isoformat(),
                "media_type": media_type,
                "sha256": body_sha,
            },
        }
        if var_id is not None:
            entry["var_id"] = var_id
        if kind == "observation_sample":
            entry["series_id"] = 1040
        captures.append(entry)
        for rel_path, raw_bytes, role, suffix in (
            (rel_body, payload, "publisher_original", "body"),
            (rel_receipt, receipt_bytes, "acquisition_receipt", "receipt"),
        ):
            input_refs.append(
                RetainedInputReference(
                    archive_repository=archive_url,
                    archive_revision=archive_rev,
                    collection_id="ar_ina-access",
                    manifest_sha256=manifest_sha,
                    artifact_id=f"{key}-{suffix}",
                    role=role,
                    consumer_path=rel_path,
                    sha256=hashlib.sha256(raw_bytes).hexdigest(),
                    byte_size=len(raw_bytes),
                )
            )

    native, _ = ar_ina_gen.station_native_table_and_associations(
        [gauge],
        {spec.var_id: json.loads(bodies[f"var-{spec.var_id}"][0]) for spec in ar_ina_gen.IN_SCOPE_SERIES_SPECS},
        retrieved_at=RetrievedAt(ts),
    )
    native_rel = "maintenance/catalogue/ar_ina/official/native.parquet"
    write_native_table(native, evidence_root / native_rel)
    native_bytes = (evidence_root / native_rel).read_bytes()
    input_refs.append(
        RetainedInputReference(
            archive_repository=archive_url,
            archive_revision=archive_rev,
            collection_id="ar_ina-native",
            manifest_sha256=manifest_sha,
            artifact_id="native.parquet",
            role="derived_input",
            consumer_path=native_rel,
            sha256=hashlib.sha256(native_bytes).hexdigest(),
            byte_size=len(native_bytes),
        )
    )

    series_rec_ids = [f"rec-var-{spec.var_id}" for spec in ar_ina_gen.IN_SCOPE_SERIES_SPECS]
    other_rec_ids = [
        c["recording"]["recording_id"]
        for c in captures
        if c["recording"]["recording_id"] not in {"rec-terms", *series_rec_ids}
    ]
    selection_doc = {
        "checked_on": "2026-11-06",
        "native_table": native_rel,
        "native_revision": rev,
        "captures": captures,
        "publication_acquisitions": [
            {
                "acquisition_id": "ar-ina-estaciones-snapshot",
                "description": "Mock estaciones campaign",
                "method": "http_campaign",
                "requested_from": ["https://alerta.ina.gob.ar/a5"],
                "instant_type": "retrieval_interval",
                "retrieved_at_start": ts.isoformat(),
                "retrieved_at_end": ts.isoformat(),
                "recording_ids": other_rec_ids,
            },
            {
                "acquisition_id": "ar-ina-series-catalogue",
                "description": "Mock series catalogue campaign",
                "method": "http_campaign",
                "requested_from": ["https://alerta.ina.gob.ar/a5/series"],
                "instant_type": "retrieval_interval",
                "retrieved_at_start": ts.isoformat(),
                "retrieved_at_end": ts.isoformat(),
                "recording_ids": series_rec_ids,
            },
            {
                "acquisition_id": "ar-ina-argentina-gob-terminos",
                "description": "Mock terms capture",
                "method": "http_request",
                "requested_from": ["https://alerta.ina.gob.ar/a5/terms"],
                "instant_type": "retrieval",
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["rec-terms"],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "estaciones_facts",
                "facts": [
                    "source.station.estaciones_registry",
                    "source.station.openapi_estacion_schema",
                    "source.station.documented_crs",
                    "source.product.variables_unidades_procedimientos",
                    "source.product.observation_temporal_semantics",
                    "source.product.series_meaning_witnesses",
                    "source.station.cero_ign_definition",
                ],
                "source_id": "ar_ina",
                "acquisition_id": "ar-ina-estaciones-snapshot",
            },
            {
                "fact_group": "series_facts",
                "facts": [
                    "source.station.series_embedded_estacion",
                    "source.station_product.series_associations",
                ],
                "source_id": "ar_ina",
                "acquisition_id": "ar-ina-series-catalogue",
            },
            {
                "fact_group": "license_fact",
                "facts": ["source.provider.license"],
                "source_id": "ar_ina",
                "acquisition_id": "ar-ina-argentina-gob-terminos",
            },
        ],
        "statements": [
            {
                "kind": "license",
                "exact_text": "Creative Commons Atribución 4.0 Internacional",
                "recording_id": "rec-terms",
                "fact": "source.provider.license",
            }
        ],
    }
    selection_rel = "maintenance/catalogue/ar_ina/official/selection.json"
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    (evidence_root / selection_rel).write_bytes(selection_bytes)
    meta_decl_rel = "maintenance/catalogue/ar_ina/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(input_refs),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/ar_ina/catalogue.json",
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/ar_ina/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("ar_ina")
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    reviewed_support_paths = {item.reference.artifact_id for item in adopted.inputs if item.usage == "reviewed_support"}
    assert "estaciones-receipt" in reviewed_support_paths
    assert "terms-receipt" in reviewed_support_paths

    receipt_path = tmp_path / "ar_ina_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "ar_ina_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    native_out = tmp_path / "ar_ina_native_out"
    assert (
        catalogue_cli.main(
            [
                "ar_ina",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(native_out),
            ]
        )
        == 0
    )
    assert (native_out / "native.parquet").is_file()

    cat_out = tmp_path / "ar_ina_cat_out"
    assert (
        catalogue_cli.main(
            [
                "ar_ina",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.stations["station_id"].to_list() == ["29"]
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(cat_out / "station_metadata.parquet"),
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "ar_ina"

    monkeypatch.setattr(
        ar_ina_cat_build,
        "decode_source_descriptions_parquet",
        lambda *_args, **_kwargs: SourceDescriptions(provider_id="ar_ina", descriptions=()),
    )
    failed_out = tmp_path / "ar_ina_verify_failed_out"
    with pytest.raises(FatalContractError, match="source-description encoding changed"):
        catalogue_cli.main(
            [
                "ar_ina",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(failed_out),
            ]
        )
    assert not failed_out.exists()


def test_batch_a_au_bom_mock_archive_cli_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.acquisition_provenance import RecordingReference
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.au_bom import generate_catalogue as au_bom_gen
    from rivretrieve._internal.providers.au_bom.series import PRODUCT_DEFINITIONS
    from tests._provenance import historical_source_provenance
    from tests.test_au_bom_catalogue import _station_doc

    evidence_root = tmp_path / "evidence"
    official_dir = evidence_root / "maintenance/catalogue/au_bom/official"
    official_dir.mkdir(parents=True)
    rev = "1" * 40
    archive_rev = "2" * 40
    manifest_sha = "3" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    checked_on = date(2026, 11, 2)
    ts = datetime(2026, 11, 2, tzinfo=UTC)

    station_rows = _station_doc(
        [["410730", "Cotter R.", "Cotter River at Gingera", "-35.588", "148.822", "WGS84 (3D)"]]
    )
    captures = []
    input_refs: list[RetainedInputReference] = []

    def _add_capture(kind: str, filename: str, payload: bytes, media_type: str, url: str) -> str:
        rel = f"maintenance/catalogue/au_bom/official/{filename}"
        (evidence_root / rel).write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        rec_id = f"rec-{kind}"
        captures.append(
            {
                "kind": kind,
                "body": rel,
                "recording": RecordingReference(
                    recording_id=rec_id,
                    repository_path=rel,
                    source_url=url,
                    retrieved_at=ts,
                    media_type=media_type,
                    sha256=digest,
                ).model_dump(mode="json"),
            }
        )
        input_refs.append(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="au_bom-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id=kind,
                role="response_recording",
                consumer_path=rel,
                sha256=digest,
                byte_size=len(payload),
            )
        )
        return rec_id

    station_rec_ids = []
    for kind in ("station_list_discharge", "station_list_stage", "station_list_temperature"):
        station_rec_ids.append(
            _add_capture(
                kind,
                f"{kind}.json",
                json.dumps(station_rows).encode("utf-8"),
                "application/json",
                f"https://www.bom.gov.au/waterdata/services?kind={kind}",
            )
        )

    ts_rec_ids = []
    for index, definition in enumerate(PRODUCT_DEFINITIONS):
        rows = [["ts_id", "station_no"], [f"{1573010 + index}", "410730"]] if index == 0 else [["ts_id", "station_no"]]
        ts_rec_ids.append(
            _add_capture(
                definition.timeseries_list_kind,
                f"{definition.timeseries_list_kind}.json",
                json.dumps(rows).encode("utf-8"),
                "application/json",
                f"https://www.bom.gov.au/waterdata/services?kind={definition.timeseries_list_kind}",
            )
        )

    license_text = "Creative Commons Attribution Australia Licence"
    citation_text = "Bureau of Meteorology, Commonwealth of Australia."
    terms_rec_id = _add_capture(
        "terms_html",
        "terms.html",
        f"<html><body>{license_text} {citation_text}</body></html>".encode(),
        "text/html",
        "https://www.bom.gov.au/other/copyright.shtml",
    )

    all_stations, _ = au_bom_gen.station_native_table(
        {
            "station_list_discharge": station_rows,
            "station_list_stage": station_rows,
            "station_list_temperature": station_rows,
        },
        retrieved_at=RetrievedAt(ts),
    )
    native = au_bom_gen.river_gauge_native_table(all_stations, {"410730"})
    native_rel = "maintenance/catalogue/au_bom/official/native.parquet"
    write_native_table(native, evidence_root / native_rel)
    native_bytes = (evidence_root / native_rel).read_bytes()
    input_refs.append(
        RetainedInputReference(
            archive_repository=archive_url,
            archive_revision=archive_rev,
            collection_id="au_bom-native-v1",
            manifest_sha256=manifest_sha,
            artifact_id="native.parquet",
            role="derived_input",
            consumer_path=native_rel,
            sha256=hashlib.sha256(native_bytes).hexdigest(),
            byte_size=len(native_bytes),
        )
    )

    selection_rel = "maintenance/catalogue/au_bom/official/catalogue.json"
    selection_doc = {
        "checked_on": checked_on.isoformat(),
        "native_table": native_rel,
        "native_revision": rev,
        "captures": captures,
        "publication_acquisitions": [
            {
                "acquisition_id": "station_lists",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock BoM station lists",
                "requested_from": ["https://www.bom.gov.au/waterdata/services"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": station_rec_ids,
            },
            {
                "acquisition_id": "timeseries_lists",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock BoM timeseries lists",
                "requested_from": ["https://www.bom.gov.au/waterdata/services"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ts_rec_ids,
            },
            {
                "acquisition_id": "terms_pages",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock BoM copyright page",
                "requested_from": ["https://www.bom.gov.au/other/copyright.shtml"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": [terms_rec_id],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "stations_source",
                "facts": [
                    "source.station.station_list",
                    "source.station.georefsystem_documented",
                ],
                "source_id": "au_bom",
                "acquisition_id": "station_lists",
            },
            {
                "fact_group": "products_source",
                "facts": [
                    "source.product.timeseries_list_units",
                    "source.product.parameter_type_list",
                    "source.station_product.timeseries_list_witnessed",
                ],
                "source_id": "au_bom",
                "acquisition_id": "timeseries_lists",
            },
            {
                "fact_group": "terms_source",
                "facts": [
                    "source.provider.license",
                    "source.provider.citation",
                ],
                "source_id": "au_bom",
                "acquisition_id": "terms_pages",
            },
        ],
        "statements": [
            {
                "kind": "license",
                "exact_text": license_text,
                "recording_id": terms_rec_id,
                "fact": "source.provider.license",
            },
            {
                "kind": "citation",
                "exact_text": citation_text,
                "recording_id": terms_rec_id,
                "fact": "source.provider.citation",
            },
        ],
    }
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    (evidence_root / selection_rel).write_bytes(selection_bytes)
    meta_decl_rel = "maintenance/catalogue/au_bom/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(input_refs),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path=selection_rel,
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/au_bom/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("au_bom")
    assert plugin.native_only is None
    assert plugin.selection_path == selection_rel
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)

    receipt_path = tmp_path / "au_bom_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "au_bom_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    with pytest.raises(FatalContractError, match="does not support --native-only"):
        catalogue_cli.main(
            [
                "au_bom",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(tmp_path / "au_bom_native_rejected"),
            ]
        )

    cat_out = tmp_path / "au_bom_cat_out"
    assert (
        catalogue_cli.main(
            [
                "au_bom",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.stations["station_id"].to_list() == ["410730"]
    facts_frame = pl.read_parquet(cat_out / "physical_facts.parquet")
    assert "discharge_daily_mean_24hr" in facts_frame["facts_id"].to_list()
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(cat_out / "station_metadata.parquet"),
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "au_bom"


def test_batch_a_de_pegelonline_mock_archive_cli_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.de_pegelonline import generate_catalogue as de_pegel_gen
    from tests._provenance import historical_source_provenance
    from tests.test_de_pegelonline_catalogue_publication import SYNTHETIC_PAYLOAD

    assert not hasattr(de_pegel_gen, "write_core_catalogue_files")

    evidence_root = tmp_path / "evidence"
    official_dir = evidence_root / "maintenance/catalogue/de_pegelonline/official"
    official_dir.mkdir(parents=True)
    rev = "d" * 40
    archive_rev = "e" * 40
    manifest_sha = "f" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"

    stations_rel = "maintenance/catalogue/de_pegelonline/official/stations.json"
    stations_bytes = (json.dumps(SYNTHETIC_PAYLOAD) + "\n").encode("utf-8")
    (evidence_root / stations_rel).write_bytes(stations_bytes)

    refreshed_native_path = tmp_path / "refreshed_native.parquet"
    assert (
        de_pegel_gen.main(
            [
                "--fixture",
                str(evidence_root / stations_rel),
                "--native-out",
                str(refreshed_native_path),
                "--retrieved-at",
                de_pegel_gen.ATTESTED_STATIONS_RETRIEVED_AT.isoformat(),
            ]
        )
        == 0
    )
    assert refreshed_native_path.is_file()

    native_rel = "maintenance/catalogue/de_pegelonline/official/native.parquet"
    native = de_pegel_gen.station_native_table(
        SYNTHETIC_PAYLOAD,
        retrieved_at=RetrievedAt(de_pegel_gen.ATTESTED_STATIONS_RETRIEVED_AT),
    )
    write_native_table(native, evidence_root / native_rel)
    native_bytes = (evidence_root / native_rel).read_bytes()
    assert read_native_table(refreshed_native_path).data.equals(native.data)

    terms_rel = "maintenance/catalogue/de_pegelonline/official/terms.html"
    terms_bytes = f"<html><body><p>{de_pegel_gen.ATTESTED_LICENSE_TEXT}</p></body></html>".encode()
    (evidence_root / terms_rel).write_bytes(terms_bytes)

    meta_decl_rel = "maintenance/catalogue/de_pegelonline/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="de_pegelonline-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id="stations-json",
                role="response_recording",
                consumer_path=stations_rel,
                sha256=hashlib.sha256(stations_bytes).hexdigest(),
                byte_size=len(stations_bytes),
            ),
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="de_pegelonline-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id="terms-html",
                role="response_recording",
                consumer_path=terms_rel,
                sha256=hashlib.sha256(terms_bytes).hexdigest(),
                byte_size=len(terms_bytes),
            ),
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="de_pegelonline-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id="native-parquet",
                role="derived_input",
                consumer_path=native_rel,
                sha256=hashlib.sha256(native_bytes).hexdigest(),
                byte_size=len(native_bytes),
            ),
        ),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/de_pegelonline/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("de_pegelonline")
    assert plugin.selection_path is None
    assert plugin.native_only is None
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)

    receipt_path = tmp_path / "de_pegel_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "de_pegel_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    shared_out = tmp_path / "de_pegel_shared_out"
    assert (
        catalogue_cli.main(
            [
                "de_pegelonline",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(shared_out),
            ]
        )
        == 0
    )

    wrapper_out = tmp_path / "de_pegel_wrapper_out"
    assert (
        de_pegel_gen.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(wrapper_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(wrapper_out, on_issue="raise")
    assert artifact.stations.height == 3
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in wrapper_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((wrapper_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(wrapper_out / "station_metadata.parquet"),
        json.loads((wrapper_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "de_pegelonline"


def test_batch_a_es_cedex_mock_archive_cli_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.acquisition_provenance import RecordingReference
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.es_cedex import generate_catalogue as es_cedex_gen
    from rivretrieve._internal.providers.es_cedex.origins import MITECO_CITATION_TEXT, MITECO_TERMS_TEXT
    from tests._provenance import historical_source_provenance
    from tests.test_es_cedex_catalogue import _sample_afliq_csvs, _sample_basin_csvs

    evidence_root = tmp_path / "evidence"
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    ts = datetime(2026, 12, 20, 20, 8, 25, tzinfo=UTC)

    input_refs: list[RetainedInputReference] = []

    def _write_input(rel: str, raw: bytes, role: str, artifact_id: str) -> str:
        target = evidence_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        input_refs.append(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="es_cedex-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id=artifact_id,
                role=role,
                consumer_path=rel,
                sha256=digest,
                byte_size=len(raw),
            )
        )
        return digest

    empty_csvs = {
        "estaf": (
            "indroea;lugar;comentario;serv;suprest;suprcnc;hoja_id;alti;altimax;naa;naam;naai;"
            "num_cuenca;muni_id;xutm;yutm;xutm30;yutm30;long;lat;longwgs84;latwgs84;"
            "observ1;observ2;observ3;observ4;observ5;xetrs89;yetrs89;cod_saih\r\n"
        ).encode("iso-8859-1"),
        "cdr": b"num_cuenca;corriente;tipo_corr_id;cdr1;cdr2;desde;hasta;comentario;longitud;suprcnc;ambito_id\r\n",
        "gr_cuenca": b"gr_cuenca_id;gr_cuenca\r\n",
        "muni": b"muni_id;prov_id;munombre\r\n",
        "prov": b"prov_id;prov_nombre;auton_id\r\n",
    }
    empty_afliq = b"indroea;fecha;altura;caudal\r\n"
    sample_basins = _sample_basin_csvs()
    sample_afliq = _sample_afliq_csvs()

    basin_csv_paths: dict[str, dict[str, str]] = {}
    basin_csv_bytes: dict[str, dict[str, bytes]] = {}
    afliq_paths: dict[str, str] = {}
    afliq_bytes: dict[str, bytes] = {}
    for slug in es_cedex_gen.BASIN_SLUGS:
        tables = sample_basins.get(
            slug,
            {
                **empty_csvs,
                "gr_cuenca": f"gr_cuenca_id;gr_cuenca\r\n1;{slug.upper()}\r\n".encode("iso-8859-1"),
            },
        )
        basin_csv_bytes[slug] = tables
        basin_csv_paths[slug] = {}
        for table_name, raw in tables.items():
            rel = f"maintenance/catalogue/es_cedex/official/basins/{slug}/{table_name}.csv"
            _write_input(rel, raw, "publisher_original", f"{slug}-{table_name}")
            basin_csv_paths[slug][table_name] = rel
        afliq_raw = sample_afliq.get(slug, empty_afliq)
        afliq_bytes[slug] = afliq_raw
        afliq_rel = f"maintenance/catalogue/es_cedex/official/basins/{slug}/afliq.csv"
        _write_input(afliq_rel, afliq_raw, "publisher_original", f"{slug}-afliq")
        afliq_paths[slug] = afliq_rel

    availability, orphans = es_cedex_gen.parse_afliq_availability(
        {slug: evidence_root / rel for slug, rel in afliq_paths.items()},
        {"galicia-costa": {"1510", "5913"}, **{s: set() for s in es_cedex_gen.BASIN_SLUGS if s != "galicia-costa"}},
    )
    assert orphans == ()
    native = es_cedex_gen.station_native_table(basin_csv_bytes, availability, retrieved_at=RetrievedAt(ts))
    native_rel = "maintenance/catalogue/es_cedex/official/native.parquet"
    write_native_table(native, evidence_root / native_rel)
    native_bytes = (evidence_root / native_rel).read_bytes()
    _write_input(native_rel, native_bytes, "derived_input", "native-parquet")

    miteco_body_rel = "maintenance/catalogue/es_cedex/official/access_web/miteco.body"
    miteco_receipt_rel = "maintenance/catalogue/es_cedex/official/access_web/miteco.receipt.json"
    miteco_body = f"<html><body>{MITECO_TERMS_TEXT} {MITECO_CITATION_TEXT}</body></html>".encode()
    miteco_sha = _write_input(miteco_body_rel, miteco_body, "response_recording", "miteco-body")
    _write_input(miteco_receipt_rel, b'{"status": 200}\n', "acquisition_receipt", "miteco-receipt")

    docs_body_rel = "maintenance/catalogue/es_cedex/official/access_web/docs.body"
    docs_body = b"Mock CEDEX table description without a separate receipt entry"
    docs_sha = _write_input(docs_body_rel, docs_body, "response_recording", "docs-body")

    selection_rel = "maintenance/catalogue/es_cedex/official/selection.json"
    selection_doc = {
        "checked_on": "2026-12-20",
        "retrieved_at": ts.isoformat(),
        "native_table": native_rel,
        "native_revision": rev,
        "basin_csvs": basin_csv_paths,
        "afliq_csvs": afliq_paths,
        "captures": [
            {
                "kind": "miteco_terms",
                "body": miteco_body_rel,
                "receipt": miteco_receipt_rel,
                "recording": RecordingReference(
                    recording_id="rec-miteco",
                    repository_path=miteco_body_rel,
                    source_url="https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/anuario-de-aforos.html",
                    retrieved_at=ts,
                    media_type="text/html",
                    sha256=miteco_sha,
                ).model_dump(mode="json"),
            },
            {
                "kind": "cedex_docs",
                "body": docs_body_rel,
                "recording": RecordingReference(
                    recording_id="rec-docs",
                    repository_path=docs_body_rel,
                    source_url="https://ceh.cedex.es/anuarioaforos/AnuarioMemoria_2021_2022.pdf",
                    retrieved_at=ts,
                    media_type="application/pdf",
                    sha256=docs_sha,
                ).model_dump(mode="json"),
            },
        ],
        "publication_acquisitions": [
            {
                "acquisition_id": "es-cedex-catalogue-2026-12-20",
                "method": "http_campaign",
                "instant_type": "retrieval",
                "description": "Mock 10-basin estaf/lookups",
                "requested_from": ["https://ceh.cedex.es/anuarioaforos/demarcaciones.asp"],
                "retrieved_at_start": ts.isoformat(),
            },
            {
                "acquisition_id": "es-cedex-afliq-2026-12-20",
                "method": "http_campaign",
                "instant_type": "retrieval",
                "description": "Mock 10-basin afliq",
                "requested_from": ["https://ceh.cedex.es/anuarioaforos/demarcaciones.asp"],
                "retrieved_at_start": ts.isoformat(),
            },
            {
                "acquisition_id": "es-cedex-docs-2026-12-20",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock MITECO/CEDEX docs",
                "requested_from": [
                    "https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/anuario-de-aforos.html"
                ],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["rec-miteco", "rec-docs"],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "estaf_facts",
                "facts": ["source.station.estaf_and_lookups"],
                "source_id": "es_cedex",
                "acquisition_id": "es-cedex-catalogue-2026-12-20",
            },
            {
                "fact_group": "afliq_facts",
                "facts": [
                    "source.product.afliq_daily_columns",
                    "source.station_product.afliq_membership",
                ],
                "source_id": "es_cedex",
                "acquisition_id": "es-cedex-afliq-2026-12-20",
            },
            {
                "fact_group": "docs_facts",
                "facts": [
                    "source.station.crs_etrs89_utm30",
                    "source.station.metadata_units",
                    "source.provider.terms_miteco_ide",
                    "source.provider.citation_miteco_ide",
                ],
                "source_id": "es_cedex",
                "acquisition_id": "es-cedex-docs-2026-12-20",
            },
        ],
        "statements": [
            {
                "kind": "terms",
                "exact_text": MITECO_TERMS_TEXT,
                "recording_id": "rec-miteco",
                "fact": "source.provider.terms_miteco_ide",
            },
            {
                "kind": "citation",
                "exact_text": MITECO_CITATION_TEXT,
                "recording_id": "rec-miteco",
                "fact": "source.provider.citation_miteco_ide",
            },
        ],
    }
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    (evidence_root / selection_rel).write_bytes(selection_bytes)
    meta_decl_rel = "maintenance/catalogue/es_cedex/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(input_refs),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/es_cedex/catalogue.json",
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/es_cedex/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("es_cedex")
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    reviewed_support_ids = {item.reference.artifact_id for item in adopted.inputs if item.usage == "reviewed_support"}
    assert reviewed_support_ids == {"miteco-receipt"}

    receipt_path = tmp_path / "es_cedex_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "es_cedex_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    native_out = tmp_path / "es_cedex_native_out"
    assert (
        catalogue_cli.main(
            [
                "es_cedex",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(native_out),
            ]
        )
        == 0
    )
    assert (native_out / "native.parquet").is_file()

    cat_out = tmp_path / "es_cedex_cat_out"
    assert (
        catalogue_cli.main(
            [
                "es_cedex",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert sorted(artifact.stations["station_id"].to_list()) == ["1510", "5913"]
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(cat_out / "station_metadata.parquet"),
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "es_cedex"


def test_batch_b_is_imo_mock_archive_cli_roundtrip(tmp_path: Path) -> None:
    import io

    from rivretrieve._internal.acquisition_provenance import RecordingReference
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.is_imo import generate_catalogue as is_imo_gen
    from rivretrieve._internal.providers.is_imo.plugin import load_station_codes
    from tests._provenance import historical_source_provenance
    from tests.test_is_imo_catalogue import CITATION_TEXT, CRS_TEXT, LICENSE_TEXT, _sample_filter_frames

    evidence_root = tmp_path / "evidence"
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    ts = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)

    input_refs: list[RetainedInputReference] = []

    def _write_input(rel: str, raw: bytes, role: str, artifact_id: str) -> str:
        target = evidence_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        input_refs.append(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="is_imo-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id=artifact_id,
                role=role,
                consumer_path=rel,
                sha256=digest,
                byte_size=len(raw),
            )
        )
        return digest

    def _parquet_bytes(frame: pl.DataFrame) -> bytes:
        buf = io.BytesIO()
        frame.write_parquet(buf)
        return buf.getvalue()

    discharge_df, level_df, temperature_df = _sample_filter_frames()
    captures: list[dict[str, object]] = []
    filter_rec_ids: list[str] = []
    for kind, frame, url in (
        ("filter_discharge", discharge_df, "https://vedurstofa.wiskiweb.kisters.cloud/filters/discharge.parquet"),
        ("filter_level", level_df, "https://vedurstofa.wiskiweb.kisters.cloud/filters/level.parquet"),
        ("filter_temperature", temperature_df, "https://vedurstofa.wiskiweb.kisters.cloud/filters/temperature.parquet"),
    ):
        body_rel = f"maintenance/catalogue/is_imo/official/access/{kind}.body"
        receipt_rel = f"maintenance/catalogue/is_imo/official/access/{kind}.receipt.json"
        body_sha = _write_input(body_rel, _parquet_bytes(frame), "response_recording", f"{kind}-body")
        _write_input(receipt_rel, b'{"status": 200}\n', "acquisition_receipt", f"{kind}-receipt")
        rec_id = f"rec-{kind}"
        filter_rec_ids.append(rec_id)
        captures.append(
            {
                "kind": kind,
                "body": body_rel,
                "receipt": receipt_rel,
                "recording": RecordingReference(
                    recording_id=rec_id,
                    repository_path=body_rel,
                    source_url=url,
                    retrieved_at=ts,
                    media_type="application/octet-stream",
                    sha256=body_sha,
                ).model_dump(mode="json"),
            }
        )

    terms_rel = "maintenance/catalogue/is_imo/official/access/terms.body"
    terms_text = "Act No. 45/2018 open data terms"
    terms_bytes = f"<html><body>{LICENSE_TEXT} {CITATION_TEXT} {terms_text} {CRS_TEXT}</body></html>".encode()
    terms_sha = _write_input(terms_rel, terms_bytes, "response_recording", "terms-body")
    captures.append(
        {
            "kind": "config_json",
            "body": terms_rel,
            "recording": RecordingReference(
                recording_id="rec-terms",
                repository_path=terms_rel,
                source_url="https://en.vedur.is/about-imo/mission/license/",
                retrieved_at=ts,
                media_type="text/html",
                sha256=terms_sha,
            ).model_dump(mode="json"),
        }
    )

    native = is_imo_gen.station_native_table(
        discharge_df,
        level_df,
        temperature_df,
        retrieved_at=RetrievedAt(ts),
    )
    native_rel = "maintenance/catalogue/is_imo/official/native.parquet"
    write_native_table(native, evidence_root / native_rel)
    native_bytes = (evidence_root / native_rel).read_bytes()
    _write_input(native_rel, native_bytes, "derived_input", "native-parquet")

    selection_rel = "maintenance/catalogue/is_imo/official/selection.json"
    selection_doc = {
        "checked_on": "2026-12-19",
        "native_table": native_rel,
        "native_revision": rev,
        "captures": captures,
        "publication_acquisitions": [
            {
                "acquisition_id": "is-imo-filter-catalogues-2026-12-19",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock IMO WISKIweb filter tables",
                "requested_from": ["https://vedurstofa.wiskiweb.kisters.cloud/filters/discharge.parquet"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": filter_rec_ids,
            },
            {
                "acquisition_id": "is-imo-terms",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock IMO terms and CRS docs",
                "requested_from": ["https://en.vedur.is/about-imo/mission/license/"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["rec-terms"],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "filters",
                "facts": [
                    "source.station.filter_catalogues",
                    "source.product.wiski_series",
                ],
                "source_id": "is_imo",
                "acquisition_id": "is-imo-filter-catalogues-2026-12-19",
            },
            {
                "fact_group": "terms_and_docs",
                "facts": [
                    "source.station.epsg4326_crs",
                    "source.series.fields",
                    "source.series.temporal_semantics",
                    "source.series.quality_codes",
                    "source.provider.license",
                    "source.provider.citation",
                    "source.provider.terms",
                ],
                "source_id": "is_imo",
                "acquisition_id": "is-imo-terms",
            },
        ],
        "statements": [
            {
                "kind": "license",
                "exact_text": LICENSE_TEXT,
                "recording_id": "rec-terms",
                "fact": "source.provider.license",
            },
            {
                "kind": "citation",
                "exact_text": CITATION_TEXT,
                "recording_id": "rec-terms",
                "fact": "source.provider.citation",
            },
            {
                "kind": "terms",
                "exact_text": terms_text,
                "recording_id": "rec-terms",
                "fact": "source.provider.terms",
            },
        ],
    }
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    (evidence_root / selection_rel).write_bytes(selection_bytes)
    meta_decl_rel = "maintenance/catalogue/is_imo/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(input_refs),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/is_imo/catalogue.json",
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/is_imo/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("is_imo")
    assert plugin.extra_packaged_files == ("station_codes.json",)
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    reviewed_support_ids = {item.reference.artifact_id for item in adopted.inputs if item.usage == "reviewed_support"}
    assert reviewed_support_ids == {"filter_discharge-receipt", "filter_level-receipt", "filter_temperature-receipt"}

    receipt_path = tmp_path / "is_imo_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "is_imo_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    native_out = tmp_path / "is_imo_native_out"
    assert (
        catalogue_cli.main(
            [
                "is_imo",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(native_out),
            ]
        )
        == 0
    )
    assert (native_out / "native.parquet").is_file()

    cat_out = tmp_path / "is_imo_cat_out"
    assert (
        catalogue_cli.main(
            [
                "is_imo",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    assert (cat_out / "station_codes.json").is_file()
    station_codes = load_station_codes(cat_out)
    assert station_codes["V198"] == "vhm198"
    assert station_codes["V669"] == "VHM669"
    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(cat_out / "station_metadata.parquet"),
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "is_imo"


def test_batch_b_fi_syke_mock_archive_cli_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.fi_syke import generate_catalogue as fi_syke_gen
    from tests._provenance import historical_source_provenance

    evidence_root = tmp_path / "evidence"
    web_dir = evidence_root / "maintenance/catalogue/fi_syke/official/web"
    web_dir.mkdir(parents=True)
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"

    paikka_row = {
        "Paikka_Id": 894,
        "Suure_Id": 1,
        "Nro": "1401100",
        "Nimi": "Test Station",
        "KuntaNimi": "Helsinki",
        "VesalNimi": "Vantaanjoki",
        "PaaVesalNimi": "Vantaanjoki",
        "JarviNimi": None,
        "JarviNro": None,
        "Tila_Id": 1,
        "KoordErTmIta": 385000,
        "KoordErTmPohj": 6672000,
        "KoordYkIta": 3385000,
        "KoordYkPohj": 6675000,
        "KoordLat": "6010",
        "KoordLong": "2455",
    }
    license_text = "Syke CC-BY-4.0 license"
    citation_text = "Source: Syke"
    bodies: dict[str, bytes] = {
        "paikka-page-01": json.dumps({"value": [paikka_row]}).encode("utf-8"),
        **{f"paikka-page-{index:02d}": json.dumps({"value": []}).encode("utf-8") for index in range(2, 7)},
        "syke-terms": f"{license_text}\n{citation_text}".encode(),
    }
    retrieved_at = RetrievedAt(datetime(2026, 11, 7, 11, 54, 2, tzinfo=UTC))
    base_native, _ = fi_syke_gen.station_native_table([paikka_row], retrieved_at=retrieved_at)
    native_rel = "maintenance/catalogue/fi_syke/official/native.parquet"
    write_native_table(base_native, evidence_root / native_rel)
    native_bytes = (evidence_root / native_rel).read_bytes()

    captures: list[dict[str, object]] = []
    recording_ids: list[str] = []
    members: list[tuple[str, bytes, str, str]] = [(native_rel, native_bytes, "derived_input", "native")]
    for kind, raw in bodies.items():
        rel = f"maintenance/catalogue/fi_syke/official/web/{kind}.body"
        (evidence_root / rel).write_bytes(raw)
        rec_id = f"rec-{kind}"
        recording_ids.append(rec_id)
        members.append((rel, raw, "publisher_original", kind))
        captures.append(
            {
                "kind": kind,
                "body": rel,
                "recording": {
                    "recording_id": rec_id,
                    "repository_path": rel,
                    "source_url": f"https://rajapinnat.ymparisto.fi/{kind}",
                    "retrieved_at": "2026-11-07T11:54:02+00:00",
                    "media_type": "text/plain; charset=utf-8" if kind == "syke-terms" else "application/json",
                    "sha256": hashlib.sha256(raw).hexdigest(),
                },
            }
        )

    selection_rel = "maintenance/catalogue/fi_syke/official/catalogue.json"
    selection_doc = {
        "checked_on": "2026-11-07",
        "native_table": native_rel,
        "native_revision": rev,
        "captures": captures,
        "publication_acquisitions": [
            {
                "acquisition_id": "paikka_site_list",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock Syke Paikka pages",
                "requested_from": ["https://rajapinnat.ymparisto.fi/paikka-page-01"],
                "retrieved_at_start": "2026-11-07T11:54:02+00:00",
                "recording_ids": [rec_id for rec_id in recording_ids if rec_id != "rec-syke-terms"],
            },
            {
                "acquisition_id": "syke_terms_page",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock Syke terms page",
                "requested_from": ["https://rajapinnat.ymparisto.fi/syke-terms"],
                "retrieved_at_start": "2026-11-07T11:54:02+00:00",
                "recording_ids": ["rec-syke-terms"],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "station_and_product_facts",
                "facts": [
                    "source.station.paikka_site_list",
                    "source.station.ertm_coordinates",
                    "source.product.suure_catalogue",
                    "source.product.taulukuvaus_description",
                    "source.station_product.paikka_suure_witnessed",
                ],
                "source_id": "fi_syke",
                "acquisition_id": "paikka_site_list",
            },
            {
                "fact_group": "terms_facts",
                "facts": [
                    "source.provider.license",
                    "source.provider.citation",
                ],
                "source_id": "fi_syke",
                "acquisition_id": "syke_terms_page",
            },
        ],
        "statements": [
            {
                "kind": "license",
                "exact_text": license_text,
                "recording_id": "rec-syke-terms",
                "fact": "source.provider.license",
            },
            {
                "kind": "citation",
                "exact_text": citation_text,
                "recording_id": "rec-syke-terms",
                "fact": "source.provider.citation",
            },
        ],
    }
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    (evidence_root / selection_rel).write_bytes(selection_bytes)
    meta_decl_rel = "maintenance/catalogue/fi_syke/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="fi_syke-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id=art_id,
                role=role,
                consumer_path=rel,
                sha256=hashlib.sha256(raw).hexdigest(),
                byte_size=len(raw),
            )
            for rel, raw, role, art_id in members
        ),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path=selection_rel,
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/fi_syke/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("fi_syke")
    assert plugin.native_only is None
    assert plugin.selection_path == selection_rel
    assert plugin.source_describer is fi_syke_gen.describe_catalogue
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)

    receipt_path = tmp_path / "fi_syke_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "fi_syke_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    with pytest.raises(FatalContractError, match="does not support --native-only"):
        catalogue_cli.main(
            [
                "fi_syke",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(tmp_path / "fi_syke_native_rejected"),
            ]
        )

    cat_out = tmp_path / "fi_syke_cat_out"
    assert (
        catalogue_cli.main(
            [
                "fi_syke",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.stations["station_id"].to_list() == ["894"]
    assert artifact.source_descriptions is not None
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(cat_out / "station_metadata.parquet"),
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "fi_syke"


def test_batch_b_se_smhi_mock_archive_cli_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.acquisition_provenance import RecordingReference
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.se_smhi import generate_catalogue as se_smhi_gen
    from rivretrieve._internal.providers.se_smhi.origins import VERIFIED_LICENSE
    from tests._provenance import historical_source_provenance
    from tests.test_se_smhi_catalogue import _SAMPLE_EMPTY_CSV, _SAMPLE_NONEMPTY_CSV, _synthetic_param_payloads

    evidence_root = tmp_path / "evidence"
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    ts = datetime(2026, 12, 21, 12, 12, 29, tzinfo=UTC)

    input_refs: list[RetainedInputReference] = []

    def _write_input(rel: str, raw: bytes, role: str, artifact_id: str) -> str:
        target = evidence_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        input_refs.append(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="se_smhi-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id=artifact_id,
                role=role,
                consumer_path=rel,
                sha256=digest,
                byte_size=len(raw),
            )
        )
        return digest

    payloads = _synthetic_param_payloads()
    captures: list[dict[str, object]] = []
    param_rec_ids: list[str] = []
    for pid, payload in payloads.items():
        body_rel = f"maintenance/catalogue/se_smhi/official/access_v1/param_{pid}.body"
        receipt_rel = f"maintenance/catalogue/se_smhi/official/access_v1/param_{pid}.receipt.json"
        body_sha = _write_input(
            body_rel, (json.dumps(payload) + "\n").encode("utf-8"), "response_recording", f"param-{pid}-body"
        )
        _write_input(receipt_rel, b'{"status": 200}\n', "acquisition_receipt", f"param-{pid}-receipt")
        rec_id = f"se-smhi-param-{pid}-stations"
        param_rec_ids.append(rec_id)
        captures.append(
            {
                "kind": f"param_{pid}_stations",
                "body": body_rel,
                "receipt": receipt_rel,
                "recording": RecordingReference(
                    recording_id=rec_id,
                    repository_path=body_rel,
                    source_url=f"https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/{pid}.json",
                    retrieved_at=ts,
                    media_type="application/json",
                    sha256=body_sha,
                ).model_dump(mode="json"),
            }
        )

    villkor_rel = "maintenance/catalogue/se_smhi/official/access_v1/villkor.body"
    villkor_sha = _write_input(
        villkor_rel, f"<html><body>{VERIFIED_LICENSE}</body></html>".encode(), "response_recording", "villkor-body"
    )
    captures.append(
        {
            "kind": "terms_villkor",
            "body": villkor_rel,
            "recording": RecordingReference(
                recording_id="se-smhi-terms-villkor",
                repository_path=villkor_rel,
                source_url="https://www.smhi.se/data/om-smhis-data/villkor-for-anvandning",
                retrieved_at=ts,
                media_type="text/html",
                sha256=villkor_sha,
            ).model_dump(mode="json"),
        }
    )

    datapolicy_rel = "maintenance/catalogue/se_smhi/official/access_v1/datapolicy.body"
    datapolicy_sha = _write_input(
        datapolicy_rel, b"<html><body>SMHI datapolicy</body></html>", "response_recording", "datapolicy-body"
    )
    captures.append(
        {
            "kind": "terms_datapolicy",
            "body": datapolicy_rel,
            "recording": RecordingReference(
                recording_id="se-smhi-terms-datapolicy",
                repository_path=datapolicy_rel,
                source_url="https://www.smhi.se/data/om-smhis-data/smhis-datapolicy",
                retrieved_at=ts,
                media_type="text/html",
                sha256=datapolicy_sha,
            ).model_dump(mode="json"),
        }
    )

    witness_nonempty_rel = "maintenance/catalogue/se_smhi/official/witnesses/p1_2357.body"
    witness_nonempty_receipt = "maintenance/catalogue/se_smhi/official/witnesses/p1_2357.receipt.json"
    _write_input(witness_nonempty_rel, _SAMPLE_NONEMPTY_CSV, "response_recording", "witness-p1-2357-body")
    _write_input(witness_nonempty_receipt, b'{"status": 200}\n', "acquisition_receipt", "witness-p1-2357-receipt")

    witness_empty_rel = "maintenance/catalogue/se_smhi/official/witnesses/p2_90038.body"
    _write_input(witness_empty_rel, _SAMPLE_EMPTY_CSV, "response_recording", "witness-p2-90038-body")

    native = se_smhi_gen.station_native_table(
        payloads,
        witnessed_nonempty={("2357", "1")},
        witnessed_empty={("90038", "2")},
        retrieved_at=RetrievedAt(ts),
    )
    native_rel = "maintenance/catalogue/se_smhi/official/native.parquet"
    write_native_table(native, evidence_root / native_rel)
    native_bytes = (evidence_root / native_rel).read_bytes()
    _write_input(native_rel, native_bytes, "derived_input", "native-parquet")

    selection_rel = "maintenance/catalogue/se_smhi/official/selection.json"
    selection_doc = {
        "checked_on": "2026-12-21",
        "native_table": native_rel,
        "native_revision": rev,
        "captures": captures,
        "observation_witnesses": [
            {
                "station_id": "2357",
                "parameter_id": "1",
                "body": witness_nonempty_rel,
                "receipt": witness_nonempty_receipt,
            },
            {
                "station_id": "90038",
                "parameter_id": "2",
                "body": witness_empty_rel,
            },
        ],
        "publication_acquisitions": [
            {
                "acquisition_id": "se-smhi-parameter-listings-2026-12-21",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock SMHI parameter listings",
                "requested_from": ["https://opendata-download-hydroobs.smhi.se/api/version/1.0/parameter/1.json"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": param_rec_ids,
            },
            {
                "acquisition_id": "se-smhi-terms-villkor",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock SMHI terms",
                "requested_from": ["https://www.smhi.se/data/om-smhis-data/villkor-for-anvandning"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["se-smhi-terms-villkor"],
            },
            {
                "acquisition_id": "se-smhi-terms-datapolicy",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock SMHI datapolicy",
                "requested_from": ["https://www.smhi.se/data/om-smhis-data/smhis-datapolicy"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["se-smhi-terms-datapolicy"],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "parameter_listings",
                "facts": [
                    "source.station.parameter_listings",
                    "source.station.crs_epsg4326",
                    "source.station.catchment_size_unit_and_sentinels",
                    "source.station.schema_and_docs",
                    "source.series.iso_metadata",
                    "source.series.hydroobs_docs",
                    "source.series.multistation_witnesses",
                    "source.product.parameter_listings",
                    "source.station_product.parameter_listings",
                    "source.station_product.observation_witnesses",
                ],
                "source_id": "se_smhi",
                "acquisition_id": "se-smhi-parameter-listings-2026-12-21",
            },
            {
                "fact_group": "terms_villkor",
                "facts": ["source.provider.license", "source.provider.terms"],
                "source_id": "se_smhi",
                "acquisition_id": "se-smhi-terms-villkor",
            },
            {
                "fact_group": "terms_datapolicy",
                "facts": ["source.provider.datapolicy"],
                "source_id": "se_smhi",
                "acquisition_id": "se-smhi-terms-datapolicy",
            },
        ],
        "statements": [
            {
                "kind": "license",
                "exact_text": VERIFIED_LICENSE,
                "verification_status": "verified_public_recording",
                "recording_id": "se-smhi-terms-villkor",
                "fact": "source.provider.license",
            }
        ],
    }
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    (evidence_root / selection_rel).write_bytes(selection_bytes)
    meta_decl_rel = "maintenance/catalogue/se_smhi/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(input_refs),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/se_smhi/catalogue.json",
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/se_smhi/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("se_smhi")
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    reviewed_support_ids = {item.reference.artifact_id for item in adopted.inputs if item.usage == "reviewed_support"}
    assert {
        "param-1-receipt",
        "param-2-receipt",
        "param-10-receipt",
        "param-4-receipt",
        "witness-p1-2357-body",
        "witness-p2-90038-body",
    } == reviewed_support_ids

    receipt_path = tmp_path / "se_smhi_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "se_smhi_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    native_out = tmp_path / "se_smhi_native_out"
    assert (
        catalogue_cli.main(
            [
                "se_smhi",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(native_out),
            ]
        )
        == 0
    )
    assert (native_out / "native.parquet").is_file()

    cat_out = tmp_path / "se_smhi_cat_out"
    assert (
        catalogue_cli.main(
            [
                "se_smhi",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.station_products.filter(
        (pl.col("station_id") == "2357") & (pl.col("product_id") == "discharge_daily")
    )["availability"].to_list() == ["available"]
    assert artifact.station_products.filter(
        (pl.col("station_id") == "90038") & (pl.col("product_id") == "discharge_15min")
    )["availability"].to_list() == ["unknown"]
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(cat_out / "station_metadata.parquet"),
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "se_smhi"


def test_batch_b_lv_lvgmc_mock_archive_cli_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.lv_lvgmc import generate_catalogue as lv_gen
    from tests._provenance import historical_source_provenance

    evidence_root = tmp_path / "evidence"
    official = evidence_root / "maintenance/catalogue/lv_lvgmc/official"
    official.mkdir(parents=True)
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"

    stations_csv = (
        "\ufeffSTATION_ID,NAME,BEGIN_DATE,END_DATE,LATITUDE,LONGITUDE,GAUSS1,GAUSS2,GEOGR1,GEOGR2,ELEVATION\n"
        "HD073548,Bramberģe,2000,3999,56,23, , ,23.5681,56.5836,1.26\n"
    ).encode()
    params_csv = (
        "\ufeffABBREVIATION,EN_DESCRIPTION,LV_DESCRIPTION,SCALE,LOWER_LIMIT,UPPER_LIMIT,MEASUREMENT_UNIT\n"
        "LIMEN,Water level,Līmenis,1,-300,2000,cm\n"
        "WTEMD,Water temp,Temp,0.1,0,32,°C\n"
    ).encode()
    package_json = json.dumps({"result": {"license_id": lv_gen.ATTESTED_LICENSE_TEXT}}).encode("utf-8")
    assoc_json = json.dumps(
        {"success": True, "result": {"records": [{"STATION_ID": "HD073548", "ABBREVIATION": "LIMEN"}]}}
    ).encode("utf-8")

    (official / "hidro_stacijas.csv").write_bytes(stations_csv)
    (official / "hidro_parametri.csv").write_bytes(params_csv)
    (official / "package_show.json").write_bytes(package_json)
    (official / "archive_associations.json").write_bytes(assoc_json)

    derived_native_path = tmp_path / "lv_derived_native.parquet"
    assert (
        lv_gen.main(
            [
                "--native-out",
                str(derived_native_path),
                "--stations-csv",
                str(official / "hidro_stacijas.csv"),
                "--parameters-csv",
                str(official / "hidro_parametri.csv"),
                "--associations-json",
                str(official / "archive_associations.json"),
                "--retrieved-at",
                lv_gen.ATTESTED_STATIONS_RETRIEVED_AT.isoformat(),
            ]
        )
        == 0
    )
    assert derived_native_path.is_file()

    native = lv_gen.station_native_table(
        stations_csv,
        assoc_json,
        retrieved_at=RetrievedAt(lv_gen.ATTESTED_STATIONS_RETRIEVED_AT),
    )
    write_native_table(native, official / "native.parquet")
    assert read_native_table(derived_native_path).data.equals(native.data)

    meta_decl_rel = "maintenance/catalogue/lv_lvgmc/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    members = (
        ("maintenance/catalogue/lv_lvgmc/official/native.parquet", "derived_input", "native"),
        ("maintenance/catalogue/lv_lvgmc/official/hidro_stacijas.csv", "publisher_original", "stations"),
        ("maintenance/catalogue/lv_lvgmc/official/hidro_parametri.csv", "publisher_original", "params"),
        ("maintenance/catalogue/lv_lvgmc/official/package_show.json", "publisher_original", "package"),
        ("maintenance/catalogue/lv_lvgmc/official/archive_associations.json", "response_recording", "assoc"),
    )
    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="lv_lvgmc-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id=art_id,
                role=role,
                consumer_path=rel,
                sha256=hashlib.sha256((evidence_root / rel).read_bytes()).hexdigest(),
                byte_size=(evidence_root / rel).stat().st_size,
            )
            for rel, role, art_id in members
        ),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/lv_lvgmc/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("lv_lvgmc")
    assert plugin.selection_path is None
    assert plugin.native_only is None
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)

    receipt_path = tmp_path / "lv_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "lv_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    shared_out = tmp_path / "lv_shared_out"
    assert (
        catalogue_cli.main(
            [
                "lv_lvgmc",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(shared_out),
            ]
        )
        == 0
    )

    wrapper_out = tmp_path / "lv_wrapper_out"
    assert (
        lv_gen.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(wrapper_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(wrapper_out, on_issue="raise")
    assert artifact.stations["station_id"].to_list() == ["HD073548"]
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in wrapper_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((wrapper_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(wrapper_out / "station_metadata.parquet"),
        json.loads((wrapper_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "lv_lvgmc"


def test_batch_b_nl_rws_mock_archive_cli_roundtrip(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.nl_rws import generate_catalogue as nl_gen
    from tests._provenance import historical_source_provenance
    from tests.test_nl_rws_generate_catalogue import _write_retained_fixture

    evidence_root = tmp_path / "evidence"
    base_receipt = _write_retained_fixture(evidence_root)
    meta_decl_rel = "maintenance/catalogue/nl_rws/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    receipt = base_receipt.model_copy(
        update={
            "declaration_inputs": (
                AuthoredDeclarationInput(
                    consumer_path=meta_decl_rel,
                    sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                    byte_size=len(meta_decl_bytes),
                    declaration=CodeReference(
                        repository=archive_url,
                        revision=base_receipt.archive_code_revision,
                        repository_path="declarations/nl_rws/station_metadata.json",
                        symbol=None,
                    ),
                ),
            )
        }
    )

    plugin = load_catalogue_plugin("nl_rws")
    assert plugin.selection_path is None
    assert plugin.native_only is None
    assert plugin.source_describer is nl_gen.describe_catalogue
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    assert [item for item in adopted.inputs if item.usage == "reviewed_support"] == []

    receipt_path = tmp_path / "nl_rws_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "nl_rws_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    cat_out = tmp_path / "nl_rws_cat_out"
    assert (
        catalogue_cli.main(
            [
                "nl_rws",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.source_descriptions is not None
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(cat_out / "station_metadata.parquet"),
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "nl_rws"


def _stage_early_native_mock_archive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    provider_id: str,
    native_frame: pl.DataFrame,
    origins_module,
    cat_build_module,
    extra_support_contents: dict[str, bytes] | None = None,
) -> tuple[Path, Path, Path, Path]:
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from tests._synthetic.archive import RetainedArchiveBuilder

    evidence_root = tmp_path / f"{provider_id}_evidence"
    builder = RetainedArchiveBuilder(evidence_root, provider_id)
    native_staged = builder.write_native_table(origins_module.NATIVE_TABLE_REPOSITORY_PATH, native_frame)
    meta_staged = builder.write_station_metadata_declaration()

    monkeypatch.setattr(origins_module, "NATIVE_TABLE_SHA256", native_staged.sha256)
    monkeypatch.setattr(origins_module, "NATIVE_TABLE_BYTE_SIZE", native_staged.byte_size)
    monkeypatch.setattr(cat_build_module, "NATIVE_TABLE_SHA256", native_staged.sha256)
    monkeypatch.setattr(cat_build_module, "NATIVE_TABLE_BYTE_SIZE", native_staged.byte_size)

    supporting_paths = [path for paths in origins_module.CATALOGUE_SUPPORTING_INPUTS.values() for path in paths]
    mock_prov = builder.stage_provenance_recordings(
        origins_module.build_acquisition_provenance(),
        supporting_input_paths=supporting_paths,
        overrides=extra_support_contents,
    )
    monkeypatch.setattr(origins_module, "build_acquisition_provenance", lambda *args, **kwargs: mock_prov)
    monkeypatch.setattr(cat_build_module, "build_acquisition_provenance", lambda *args, **kwargs: mock_prov)

    plugin = load_catalogue_plugin(provider_id)
    prepared = plugin.prepare_inputs(evidence_root, None, None)
    receipt = builder.build_receipt()
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    build_inputs_path = tmp_path / f"{provider_id}_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")
    return evidence_root, native_staged.path, build_inputs_path, meta_staged.path


def _assert_published_early_native_catalogue(provider_id: str, out_dir: Path, expected_station_ids: list[str]) -> None:
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin
    from tests._provenance import historical_source_provenance

    plugin = load_catalogue_plugin(provider_id)
    artifact = load_packaged_catalogue_artifact(out_dir, on_issue="raise")
    assert sorted(artifact.stations["station_id"].to_list()) == expected_station_ids
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in out_dir.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((out_dir / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(out_dir / "station_metadata.parquet"),
        json.loads((out_dir / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == provider_id


def test_ca_eccc_mock_archive_cli_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.providers.ca_eccc import catalogue_build as ca_cat_build
    from rivretrieve._internal.providers.ca_eccc import generate_catalogue as ca_gen
    from rivretrieve._internal.providers.ca_eccc import origins as ca_origins

    assert not hasattr(ca_gen, "DAILY_MEAN_URL")
    native_frame = stamp_native_table(
        pl.DataFrame(
            [
                {
                    "id": "01AD002",
                    "STATION_NAME": "SAINT JOHN RIVER AT FORT KENT",
                    "IDENTIFIER": "01AD002",
                    "STATION_NUMBER": "01AD002",
                    "PROV_TERR_STATE_LOC": "NB",
                    "STATUS_EN": "Active",
                    "STATUS_FR": "Actif",
                    "CONTRIBUTOR_EN": "Water Survey of Canada",
                    "CONTRIBUTOR_FR": "Relevés hydrologiques du Canada",
                    "VERTICAL_DATUM": "CGVD2013",
                    "REAL_TIME": 1,
                    "RHBN": 1,
                    "DRAINAGE_AREA_GROSS": 14700.0,
                    "DRAINAGE_AREA_EFFECT": 14200.0,
                    "geometry.type": "Point",
                    "geometry.coordinates[0]": -68.5958,
                    "geometry.coordinates[1]": 47.2581,
                }
            ],
            schema=ca_gen.NATIVE_SOURCE_SCHEMA,
        ),
        RetrievedAt(datetime(2026, 8, 2, 1, 9, 10, tzinfo=UTC)),
    ).data
    evidence_root, native_path, build_inputs_path, _ = _stage_early_native_mock_archive(
        tmp_path,
        monkeypatch,
        provider_id="ca_eccc",
        native_frame=native_frame,
        origins_module=ca_origins,
        cat_build_module=ca_cat_build,
    )
    monkeypatch.setattr(ca_gen, "build_acquisition_provenance", ca_origins.build_acquisition_provenance)

    out_shared = tmp_path / "ca_eccc_shared"
    assert (
        catalogue_cli.main(
            [
                "ca_eccc",
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shared),
            ]
        )
        == 0
    )
    _assert_published_early_native_catalogue("ca_eccc", out_shared, ["01AD002"])

    out_shim = tmp_path / "ca_eccc_shim"
    assert (
        ca_gen.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shim),
            ]
        )
        == 0
    )
    _assert_published_early_native_catalogue("ca_eccc", out_shim, ["01AD002"])


def test_cz_chmi_mock_archive_cli_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.providers.cz_chmi import catalogue_build as cz_cat_build
    from rivretrieve._internal.providers.cz_chmi import generate_catalogue as cz_gen
    from rivretrieve._internal.providers.cz_chmi import origins as cz_origins

    row: dict[str, object] = {
        "objID": "0-203-1-000400",
        "DBC": "000400",
        "STATION_NAME": "Praha",
        "STREAM_NAME": "Vltava",
        "GEOGR1": 50.08,
        "GEOGR2": 14.41,
        "SPA_TYP": "A",
        "SPAH_DS": "cm",
        "SPAH_UNIT": "cm",
        "DRYH": 50.0,
        "SPA1H": 100.0,
        "SPA2H": 200.0,
        "SPA3H": 300.0,
        "SPA4H": 400.0,
        "SPAQ_DS": "m3/s",
        "SPAQ_UNIT": "m3/s",
        "DRYQ": 10.0,
        "SPA1Q": 100.0,
        "SPA2Q": 200.0,
        "SPA3Q": 300.0,
        "SPA4Q": 400.0,
        "PLO_STA": 26730.0,
        "HLGP4": "1-06-03-001",
    }
    native_frame = stamp_native_table(
        pl.DataFrame([row], infer_schema_length=None)
        .select(cz_gen.SOURCE_COLUMNS)
        .with_columns(pl.col(col).cast(pl.Float64) for col in cz_gen.NUMERIC_COLUMNS),
        RetrievedAt(datetime(2026, 8, 2, 0, 14, 31, tzinfo=UTC)),
    ).data
    evidence_root, native_path, build_inputs_path, _ = _stage_early_native_mock_archive(
        tmp_path,
        monkeypatch,
        provider_id="cz_chmi",
        native_frame=native_frame,
        origins_module=cz_origins,
        cat_build_module=cz_cat_build,
    )
    monkeypatch.setattr(cz_gen, "build_acquisition_provenance", cz_origins.build_acquisition_provenance)

    out_shared = tmp_path / "cz_chmi_shared"
    assert (
        catalogue_cli.main(
            [
                "cz_chmi",
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shared),
            ]
        )
        == 0
    )
    _assert_published_early_native_catalogue("cz_chmi", out_shared, ["0-203-1-000400"])

    out_shim = tmp_path / "cz_chmi_shim"
    assert (
        cz_gen.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shim),
            ]
        )
        == 0
    )
    _assert_published_early_native_catalogue("cz_chmi", out_shim, ["0-203-1-000400"])


def test_no_nve_mock_archive_cli_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.providers.no_nve import catalogue_build as no_cat_build
    from rivretrieve._internal.providers.no_nve import generate_catalogue as no_gen
    from rivretrieve._internal.providers.no_nve import origins as no_origins

    station_row: dict[str, object] = {}
    for field_name in no_gen.STATION_FIELDS:
        if field_name in no_gen._STATION_NULLABLE_STRINGS:
            station_row[field_name] = None
        elif field_name in no_gen._STATION_REQUIRED_INTEGERS or field_name in no_gen._STATION_NULLABLE_INTEGERS:
            station_row[field_name] = 0
        elif field_name in no_gen._STATION_REQUIRED_NUMBERS or field_name in no_gen._STATION_NULLABLE_NUMBERS:
            station_row[field_name] = 0.0
        else:
            station_row[field_name] = None
    station_row.update(
        {
            "stationId": "2.11.0",
            "stationName": "Narsjø",
            "riverName": "Nøra",
            "latitude": 62.36,
            "longitude": 11.49,
            "masl": 737,
            "drainageBasinArea": 119.5,
            "drainageBasinAreaNorway": 119.5,
            "lakeName": "Narsjøen",
            "reservoirName": "Narsjø",
            "stationStatusName": "Aktiv",
            "stationTypeName": "Forvaltningsstasjon",
            "owner": "NVE",
            "councilNumber": "3430",
            "councilName": "Os",
            "countyName": "Innlandet",
            "regineNo": "002.Z",
            "hierarchy": "Glomma",
            "reservoirNo": "1",
            "catchmentRegTypeName": "Uregulert",
            "seriesList": [
                {
                    "parameterName": "Vannføring",
                    "parameter": 1001,
                    "versionNo": 1,
                    "unit": "m³/s",
                    "serieFrom": "1950-01-01T00:00:00Z",
                    "serieTo": "2026-09-04T00:00:00Z",
                    "resolutionList": [
                        {
                            "resTime": 1440,
                            "method": "Mean",
                            "timeOffset": 0,
                            "dataFromTime": "1950-01-01T11:00:00Z",
                            "dataToTime": "2026-09-04T11:00:00Z",
                        }
                    ],
                }
            ],
            "retrieved_at": datetime(2026, 9, 4, 18, 59, 57, tzinfo=UTC),
        }
    )
    native_frame = (
        pl.from_dicts([station_row], infer_schema_length=None, strict=True)
        .select(*no_gen.STATION_FIELDS, "retrieved_at")
        .with_columns(
            pl.col("retrieved_at").cast(pl.Datetime("us", "UTC")),
            *(
                pl.col(f.source_field).cast({"String": pl.String, "Float64": pl.Float64, "Int64": pl.Int64}[f.dtype])
                for f in no_origins.STATION_METADATA_FIELDS
            ),
        )
    )
    evidence_root, native_path, build_inputs_path, _ = _stage_early_native_mock_archive(
        tmp_path,
        monkeypatch,
        provider_id="no_nve",
        native_frame=native_frame,
        origins_module=no_origins,
        cat_build_module=no_cat_build,
    )

    out_shared = tmp_path / "no_nve_shared"
    assert (
        catalogue_cli.main(
            [
                "no_nve",
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shared),
            ]
        )
        == 0
    )
    _assert_published_early_native_catalogue("no_nve", out_shared, ["2.11.0"])
    source_series = pl.read_parquet(out_shared / "source_series.parquet")
    assert source_series.height == 1
    assert source_series["product_id"].to_list() == ["discharge_daily_mean"]

    with pytest.raises(SystemExit) as exc_info:
        no_gen.main(
            [
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(tmp_path / "no_nve_no_root"),
            ]
        )
    assert exc_info.value.code == 2

    out_shim = tmp_path / "no_nve_shim"
    assert (
        no_gen.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shim),
            ]
        )
        == 0
    )
    _assert_published_early_native_catalogue("no_nve", out_shim, ["2.11.0"])


def test_pl_imgw_mock_archive_cli_roundtrip_and_workbook_enforcement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import openpyxl

    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin
    from rivretrieve._internal.providers.pl_imgw import catalogue_build as pl_cat_build
    from rivretrieve._internal.providers.pl_imgw import generate_catalogue as pl_gen
    from rivretrieve._internal.providers.pl_imgw import origins as pl_origins

    workbook_bytes_path = tmp_path / "mock_grdc.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "List1"
    ws.append(["Station code", pl_origins.GAUGE_ZERO_HEADER, pl_origins.VERTICAL_REFERENCE_HEADER])
    ws.append(["150190010", 123.5, "EVRF2007"])
    wb.save(workbook_bytes_path)
    wb.close()
    workbook_bytes = workbook_bytes_path.read_bytes()
    monkeypatch.setattr(pl_origins, "WORKBOOK_BYTE_SIZE", len(workbook_bytes))
    monkeypatch.setattr(pl_origins, "WORKBOOK_SHA256", hashlib.sha256(workbook_bytes).hexdigest())

    native_frame = stamp_native_table(
        pl.DataFrame(
            [
                {
                    "gauge_id": "150190010",
                    "gauge_name": "KRAKOW",
                    "river": "WISLA",
                    "area": 7924.0,
                    "gauge_altitude": "123.5",
                    "latitude": 50.05,
                    "longitude": 19.93,
                }
            ],
            schema=pl_gen.NATIVE_SOURCE_SCHEMA,
        ),
        RetrievedAt(datetime(2025, 10, 10, 18, 46, 34, tzinfo=UTC)),
    ).data
    evidence_root, native_path, build_inputs_path, _ = _stage_early_native_mock_archive(
        tmp_path,
        monkeypatch,
        provider_id="pl_imgw",
        native_frame=native_frame,
        origins_module=pl_origins,
        cat_build_module=pl_cat_build,
        extra_support_contents={pl_origins.WORKBOOK_CONSUMER_PATH: workbook_bytes},
    )

    out_shared = tmp_path / "pl_imgw_shared"
    assert (
        catalogue_cli.main(
            [
                "pl_imgw",
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shared),
            ]
        )
        == 0
    )
    _assert_published_early_native_catalogue("pl_imgw", out_shared, ["150190010"])
    station_meta = pl.read_parquet(out_shared / "station_metadata.parquet")
    assert station_meta["elevation_datum"].to_list() == ["EVRF2007"]

    workbook_path = evidence_root / pl_origins.WORKBOOK_CONSUMER_PATH
    workbook_path.unlink()
    plugin = load_catalogue_plugin("pl_imgw")
    prepared_without_workbook = plugin.prepare_inputs(evidence_root, None, None)
    assert "elevations" not in prepared_without_workbook.extra
    with pytest.raises(FatalContractError, match="workbook"):
        catalogue_cli.main(
            [
                "pl_imgw",
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(tmp_path / "pl_imgw_missing_wb"),
            ]
        )

    workbook_path.write_bytes(workbook_bytes)
    terms_path = evidence_root / "tests/test_data/pl_imgw_terms_regulations.html"
    terms_path.write_bytes(b"<html>tampered terms</html>")
    with pytest.raises(FatalContractError):
        catalogue_cli.main(
            [
                "pl_imgw",
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(tmp_path / "pl_imgw_bad_terms"),
            ]
        )


def test_uk_nrfa_mock_archive_cli_roundtrip_writes_standard_provider_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.providers.uk_nrfa import catalogue_build as uk_cat_build
    from rivretrieve._internal.providers.uk_nrfa import generate_catalogue as uk_gen
    from rivretrieve._internal.providers.uk_nrfa import origins as uk_origins

    native_frame = uk_gen.prepare_native_table(
        {
            "data": [
                {
                    "id": 39001,
                    "name": "Thames at Kingston",
                    "river": "Thames",
                    "location": "Kingston",
                    "lat-long": {"latitude": 51.415, "longitude": -0.308},
                    "catchment-area": 9948.0,
                    "station-level": 4.7,
                    "measuring-authority-id": "EA",
                    "measuring-authority-station-id": "39001",
                    "hydrometric-area": 39,
                    "opened": "1883-01-01",
                    "closed": None,
                    "station-type": "Ultrasonic",
                    "factors-affecting-runoff": "R",
                    "benchmark": False,
                    "nhmp": True,
                    "feh-pooling": True,
                    "feh-qmed": True,
                    "live-data": True,
                    "data-summary": {"data-types": [{"data-type": "gdf"}]},
                }
            ]
        },
        {"station-ids": [39001]},
        retrieved_at=RetrievedAt(datetime(2026, 12, 21, 18, 50, 1, tzinfo=UTC)),
    ).data.with_columns(pl.col("closed").cast(pl.String))
    evidence_root, native_path, build_inputs_path, _ = _stage_early_native_mock_archive(
        tmp_path,
        monkeypatch,
        provider_id="uk_nrfa",
        native_frame=native_frame,
        origins_module=uk_origins,
        cat_build_module=uk_cat_build,
    )

    out_shared = tmp_path / "uk_nrfa_shared"
    assert (
        catalogue_cli.main(
            [
                "uk_nrfa",
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shared),
            ]
        )
        == 0
    )
    _assert_published_early_native_catalogue("uk_nrfa", out_shared, ["39001"])
    provider_json_bytes = (out_shared / "provider.json").read_bytes()
    expected_bytes = (
        json.dumps(json.loads(provider_json_bytes), sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    assert provider_json_bytes == expected_bytes

    out_shim = tmp_path / "uk_nrfa_shim"
    assert (
        uk_gen.main(
            [
                "--evidence-root",
                str(evidence_root),
                "--native",
                str(native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(out_shim),
            ]
        )
        == 0
    )
    assert (out_shim / "provider.json").read_bytes() == provider_json_bytes
    _assert_published_early_native_catalogue("uk_nrfa", out_shim, ["39001"])


def test_ar_snih_plugin_mock_archive_cli_round_trip(tmp_path: Path) -> None:
    from rivretrieve._internal.acquisition_provenance import RecordingReference
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.ar_snih import generate_catalogue as ar_snih_gen
    from rivretrieve._internal.providers.ar_snih.plugin import _load_station_routing
    from tests._provenance import historical_source_provenance

    evidence_root = tmp_path / "evidence"
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    ts = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)

    input_refs: list[RetainedInputReference] = []

    def _write_input(rel: str, raw: bytes, role: str, artifact_id: str) -> str:
        target = evidence_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        input_refs.append(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="ar_snih-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id=artifact_id,
                role=role,
                consumer_path=rel,
                sha256=digest,
                byte_size=len(raw),
            )
        )
        return digest

    est_bytes = json.dumps(
        {
            "d": [
                {
                    "Codigo": 10604,
                    "Red": 1,
                    "Provincia": 6,
                    "Sistema": 1,
                    "Cuenca": 10,
                    "Descripcion": "Estación Mock",
                    "Rio": "Río Mock",
                    "Area": 1250.5,
                    "Cota": 42.0,
                    "Subcuenca": "",
                    "AfluenteDe": "",
                    "Departamento": "Mock Dept",
                    "Poblado": "Mock Town",
                    "Lugar": "Puente Mock",
                    "MesHidrologico": 9,
                    "Tipo": "H",
                    "Transmision": "T",
                    "Alta": "/Date(946684800000)/",
                    "Baja": ar_snih_gen.ACTIVE_BAJA_SENTINEL,
                    "Latitud": 34.5,
                    "Longitud": 58.5,
                    "CeroEscala": 1.2,
                    "SistemaCota": 1,
                }
            ]
        }
    ).encode("utf-8")
    redes_bytes = json.dumps({"d": [{"Codigo": 1, "Descripcion": "Red Hidrológica Nacional"}]}).encode("utf-8")
    sistemas_bytes = json.dumps({"d": [{"Codigo": 1, "Descripcion": "Sistema del Plata"}]}).encode("utf-8")
    cuencas_bytes = json.dumps({"d": [{"Codigo": 10, "Nombre": "Cuenca Mock"}]}).encode("utf-8")
    filtros_js_bytes = b'var listaProvincias = [{Codigo: 6, Nombre: "Buenos Aires"}];'
    asoc_bytes = json.dumps({"d": [{"Estacion": 10604, "Codigo": 1}, {"Estacion": 10604, "Codigo": 2}]}).encode("utf-8")
    codigos_bytes = json.dumps(
        {
            "d": [
                {"Codigo": spec.codigo, "Unidad": spec.source_unit}
                for spec in ar_snih_gen.PRODUCT_SPECS
                if spec.route == "historical"
            ]
        }
    ).encode("utf-8")
    terms_text = "Mock SNIH terms text"
    citation_text = "Mock SNIH citation text"
    terms_bytes = f"<html><body>{terms_text} {citation_text}</body></html>".encode()

    captures_raw = [
        (
            "leer_estaciones",
            "estaciones.json",
            est_bytes,
            "application/json",
            "https://snih.hidricosargentina.gob.ar/est",
        ),
        (
            "leer_lista_redes",
            "redes.json",
            redes_bytes,
            "application/json",
            "https://snih.hidricosargentina.gob.ar/red",
        ),
        (
            "leer_lista_sistemas",
            "sistemas.json",
            sistemas_bytes,
            "application/json",
            "https://snih.hidricosargentina.gob.ar/sis",
        ),
        (
            "leer_lista_cuencas",
            "cuencas.json",
            cuencas_bytes,
            "application/json",
            "https://snih.hidricosargentina.gob.ar/cue",
        ),
        (
            "filtros_js",
            "filtros.js",
            filtros_js_bytes,
            "application/javascript",
            "https://snih.hidricosargentina.gob.ar/Script/Filtros.js",
        ),
        (
            "leer_lista_asociaciones",
            "asoc.json",
            asoc_bytes,
            "application/json",
            "https://snih.hidricosargentina.gob.ar/asoc",
        ),
        (
            "codigos_medicion",
            "codigos.json",
            codigos_bytes,
            "application/json",
            "https://snih.hidricosargentina.gob.ar/cod",
        ),
        ("terms", "terms.html", terms_bytes, "text/html", "https://snih.hidricosargentina.gob.ar/Terminos.aspx"),
    ]
    selection_captures = []
    for kind, fname, raw, media_type, url in captures_raw:
        rel = f"maintenance/catalogue/ar_snih/official/inputs/{fname}"
        sha = _write_input(rel, raw, "publisher_original", f"art-{kind}")
        selection_captures.append(
            {
                "kind": kind,
                "body": rel,
                "recording": RecordingReference(
                    recording_id=f"rec-{kind}",
                    repository_path=rel,
                    source_url=url,
                    retrieved_at=ts,
                    media_type=media_type,
                    sha256=sha,
                ).model_dump(mode="json"),
            }
        )

    native = ar_snih_gen.station_native_table(
        est_bytes,
        redes_bytes,
        sistemas_bytes,
        cuencas_bytes,
        filtros_js_bytes,
        asoc_bytes,
        retrieved_at=RetrievedAt(ts),
    )
    native_rel = "maintenance/catalogue/ar_snih/official/native.parquet"
    write_native_table(native, evidence_root / native_rel)
    _write_input(native_rel, (evidence_root / native_rel).read_bytes(), "derived_input", "native-parquet")

    acq_specs = [
        ("ar-snih-leer-estaciones", ["rec-leer_estaciones"], ["source.station.leer_estaciones"]),
        ("ar-snih-leer-lista-redes", ["rec-leer_lista_redes"], ["source.station.leer_lista_redes"]),
        ("ar-snih-leer-lista-sistemas", ["rec-leer_lista_sistemas"], ["source.station.leer_lista_sistemas"]),
        ("ar-snih-leer-lista-cuencas", ["rec-leer_lista_cuencas"], ["source.station.leer_lista_cuencas"]),
        ("ar-snih-crs-js", ["rec-filtros_js"], ["source.station.filtros_js_provincias", "source.station.crs_epsg4326"]),
        (
            "ar-snih-leer-lista-asociaciones",
            ["rec-leer_lista_asociaciones"],
            ["source.station.leer_lista_asociaciones", "source.station_product.associations"],
        ),
        (
            "ar-snih-codigos-and-docs",
            ["rec-codigos_medicion", "rec-terms"],
            [
                "source.product.codigos_medicion",
                "source.product.temporal_semantics",
                "source.product.stage_gauge_zero",
                "source.product.muestradatos_js",
                "source.station.area_and_elevation_units",
                "source.provider.terms",
                "source.provider.attribution",
            ],
        ),
    ]
    selection_rel = "maintenance/catalogue/ar_snih/official/selection.json"
    selection_doc = {
        "checked_on": "2026-12-18",
        "native_table": native_rel,
        "native_revision": rev,
        "captures": selection_captures,
        "publication_acquisitions": [
            {
                "acquisition_id": acq_id,
                "method": "http_request",
                "instant_type": "retrieval",
                "description": f"Mock {acq_id}",
                "requested_from": [
                    "https://snih.hidricosargentina.gob.ar/Terminos.aspx"
                    if "rec-terms" in rec_ids
                    else "https://snih.hidricosargentina.gob.ar/"
                ],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": rec_ids,
            }
            for acq_id, rec_ids, _ in acq_specs
        ],
        "source_bindings": [
            {
                "fact_group": acq_id,
                "facts": facts,
                "source_id": "ar_snih",
                "acquisition_id": acq_id,
            }
            for acq_id, _, facts in acq_specs
        ],
        "statements": [
            {"kind": "terms", "exact_text": terms_text, "recording_id": "rec-terms", "fact": "source.provider.terms"},
            {
                "kind": "citation",
                "exact_text": citation_text,
                "recording_id": "rec-terms",
                "fact": "source.provider.attribution",
            },
        ],
    }
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    (evidence_root / selection_rel).write_bytes(selection_bytes)
    meta_decl_rel = "maintenance/catalogue/ar_snih/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(input_refs),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/ar_snih/catalogue.json",
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/ar_snih/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("ar_snih")
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)

    receipt_path = tmp_path / "ar_snih_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "ar_snih_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    native_out = tmp_path / "ar_snih_native_out"
    assert (
        catalogue_cli.main(
            [
                "ar_snih",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(native_out),
            ]
        )
        == 0
    )
    assert (native_out / "native.parquet").is_file()

    cat_out = tmp_path / "ar_snih_cat_out"
    assert (
        catalogue_cli.main(
            [
                "ar_snih",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    assert (cat_out / "station_codes.json").read_bytes() == ar_snih_gen.build_station_routing_json(native)
    routing = _load_station_routing(cat_out)
    assert routing["10604"].red_id == 1
    assert routing["10604"].mes_hidrologico == 9

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.stations["station_id"].to_list() == ["10604"]
    assert artifact.acquisition_provenance is not None
    meta_df = pl.read_parquet(cat_out / "station_metadata.parquet")
    assert "source_scopes" not in meta_df.columns
    assert meta_df["station_name"].to_list() == ["Estación Mock"]
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        meta_df,
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "ar_snih"


def test_pe_senamhi_plugin_mock_archive_cli_round_trip(tmp_path: Path) -> None:
    from rivretrieve._internal.acquisition_provenance import RecordingReference
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.pe_senamhi import generate_catalogue as pe_gen
    from rivretrieve._internal.providers.pe_senamhi.station_metadata import enrich_station_metadata
    from tests._provenance import historical_source_provenance

    evidence_root = tmp_path / "evidence"
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    ts = datetime(2026, 11, 10, 12, 0, 0, tzinfo=UTC)

    input_refs: list[RetainedInputReference] = []

    def _write_input(rel: str, raw: bytes, role: str, artifact_id: str) -> str:
        target = evidence_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        input_refs.append(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="pe_senamhi-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id=artifact_id,
                role=role,
                consumer_path=rel,
                sha256=digest,
                byte_size=len(raw),
            )
        )
        return digest

    station_row = {
        "stationId": "214901",
        "legacyStationId": "000101",
        "typeId": "H",
        "typeDescription": "Hidrológica",
        "name": "Chosica",
        "categoryId": "05",
        "categoryDescription": "Hidrológica",
        "categoryAbbreviation": "HLG",
        "conditionId": "A",
        "subTypeId": "1",
        "subTypeDescription": "Automática",
        "classId": "C",
        "receptionTypeDescription": "GPRS",
        "provinceId": "1501",
        "departmentId": "15",
        "districtId": "150118",
        "zonalDirectionId": "04",
        "longitude": "-76.70",
        "latitude": "-11.94",
        "receptionTypeId": 1,
        "longitudeDegrees": -76,
        "longitudeMinutes": 42,
        "longitudeSeconds": 0.0,
        "latitudeDegrees": -11,
        "latitudeMinutes": 56,
        "latitudeSeconds": 24.0,
        "altitude": 850.0,
    }
    reg_h = {"status": True, "data": [station_row]}
    reg_m = {"status": True, "data": []}
    reg_a = {"status": True, "data": [station_row]}
    detail = {
        "status": True,
        "data": {
            "code": "214901",
            "waterBody": "Río Rímac",
            "waterBodyType": "Río",
            "levelType": "Nivel",
            "automaticCode": "A214901",
            "conventionalCode": None,
        },
    }
    hydrogram = {
        "status": True,
        "data": {
            "station": {"code": "214901"},
            "type": "DAILY",
            "variable": "FLOW",
            "unit": "m3/s",
            "daily": [],
            "hourly": [],
        },
    }
    terms_text = "Mock SENAMHI attribution text"
    terms_bytes = terms_text.encode("utf-8")

    captures_raw = [
        (
            "registry_h",
            "reg_h.json",
            json.dumps(reg_h).encode(),
            "application/json",
            "https://senamhi.example/reg_h",
            {},
        ),
        (
            "registry_m",
            "reg_m.json",
            json.dumps(reg_m).encode(),
            "application/json",
            "https://senamhi.example/reg_m",
            {},
        ),
        (
            "registry_actives",
            "reg_a.json",
            json.dumps(reg_a).encode(),
            "application/json",
            "https://senamhi.example/reg_a",
            {},
        ),
        (
            "phisis_detail",
            "detail.json",
            json.dumps(detail).encode(),
            "application/json",
            "https://senamhi.example/detail",
            {},
        ),
        (
            "hydrogram",
            "hydrogram.json",
            json.dumps(hydrogram).encode(),
            "application/json",
            "https://senamhi.example/hydrogram",
            {"station": "214901", "resolution": "DAILY", "variable": "FLOW"},
        ),
        ("terms", "terms.txt", terms_bytes, "text/plain", "https://senamhi.example/terms", {}),
    ]
    selection_captures = []
    for kind, fname, raw, media_type, url, extra_fields in captures_raw:
        body_rel = f"maintenance/catalogue/pe_senamhi/official/inputs/{fname}"
        receipt_rel = f"maintenance/catalogue/pe_senamhi/official/inputs/{fname}.receipt.json"
        sha = _write_input(body_rel, raw, "publisher_original", f"art-{kind}")
        _write_input(receipt_rel, b'{"status": 200}\n', "acquisition_receipt", f"rcpt-{kind}")
        selection_captures.append(
            {
                "kind": kind,
                "body": body_rel,
                "receipt": receipt_rel,
                "recording": RecordingReference(
                    recording_id=f"rec-{kind}",
                    repository_path=body_rel,
                    source_url=url,
                    retrieved_at=ts,
                    media_type=media_type,
                    sha256=sha,
                ).model_dump(mode="json"),
                **extra_fields,
            }
        )

    native = enrich_station_metadata(
        pe_gen.station_native_table(reg_h, reg_m, reg_a, retrieved_at=RetrievedAt(ts)),
        [detail],
    )
    native_rel = "maintenance/catalogue/pe_senamhi/official/native.parquet"
    write_native_table(native, evidence_root / native_rel)
    _write_input(native_rel, (evidence_root / native_rel).read_bytes(), "derived_input", "native-parquet")

    acq_specs = [
        (
            "dynamic-registry-acq",
            ["rec-registry_h", "rec-registry_m", "rec-registry_actives"],
            ["source.station.registry", "source.station.altitude_unit"],
        ),
        ("phisis-detail-acq", ["rec-phisis_detail"], ["source.station.phisis_detail"]),
        (
            "hydrogram-acq",
            ["rec-hydrogram"],
            [
                "source.station_product.associations",
                "source.station_product.inventory_support",
                "source.series.frequency",
                "source.series.fields",
            ],
        ),
        ("terms-acq", ["rec-terms"], ["source.provider.terms", "source.provider.attribution"]),
    ]
    selection_rel = "maintenance/catalogue/pe_senamhi/official/selection.json"
    selection_doc = {
        "checked_on": "2026-11-10",
        "native_table": native_rel,
        "native_revision": rev,
        "captures": selection_captures,
        "publication_acquisitions": [
            {
                "acquisition_id": acq_id,
                "method": "http_request",
                "instant_type": "retrieval",
                "description": f"Mock {acq_id}",
                "requested_from": [
                    "https://senamhi.example/terms" if "rec-terms" in rec_ids else "https://senamhi.example/"
                ],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": rec_ids,
            }
            for acq_id, rec_ids, _ in acq_specs
        ],
        "source_bindings": [
            {
                "fact_group": acq_id,
                "facts": facts,
                "source_id": "pe_senamhi",
                "acquisition_id": acq_id,
            }
            for acq_id, _, facts in acq_specs
        ],
        "statements": [
            {
                "kind": "citation",
                "exact_text": terms_text,
                "recording_id": "rec-terms",
                "fact": "source.provider.attribution",
            }
        ],
    }
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    (evidence_root / selection_rel).write_bytes(selection_bytes)
    meta_decl_rel = "maintenance/catalogue/pe_senamhi/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(input_refs),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/pe_senamhi/catalogue.json",
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/pe_senamhi/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("pe_senamhi")
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    assert plugin.resolve_native_acquisition_ids(prepared.provenance) == ("dynamic-registry-acq",)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    reviewed_support_ids = {item.reference.artifact_id for item in adopted.inputs if item.usage == "reviewed_support"}
    assert reviewed_support_ids == {
        "rcpt-registry_h",
        "rcpt-registry_m",
        "rcpt-registry_actives",
        "rcpt-phisis_detail",
        "rcpt-hydrogram",
        "rcpt-terms",
    }

    receipt_path = tmp_path / "pe_senamhi_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "pe_senamhi_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    native_out = tmp_path / "pe_senamhi_native_out"
    assert (
        catalogue_cli.main(
            [
                "pe_senamhi",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(native_out),
            ]
        )
        == 0
    )
    assert (native_out / "native.parquet").is_file()

    cat_out = tmp_path / "pe_senamhi_cat_out"
    assert (
        catalogue_cli.main(
            [
                "pe_senamhi",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.stations["station_id"].to_list() == ["214901"]
    assert artifact.acquisition_provenance is not None
    meta_df = pl.read_parquet(cat_out / "station_metadata.parquet")
    assert meta_df["station_name"].to_list() == ["Chosica"]
    assert meta_df["water_body_name"].to_list() == ["Río Rímac"]
    assert meta_df["source_scopes"].to_list() == [["phisis_detail", "station_registry"]]
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        meta_df,
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "pe_senamhi"


def test_ch_foen_plugin_mock_archive_cli_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rivretrieve._internal.acquisition_provenance import RecordingReference
    from rivretrieve._internal.catalogues import cli as catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, select_plugin_build_inputs
    from rivretrieve._internal.providers.ch_foen import generate_catalogue as ch_gen
    from rivretrieve._internal.providers.ch_foen import origins as ch_origins
    from tests._provenance import historical_source_provenance

    evidence_root = tmp_path / "evidence"
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
    archive_url = "https://github.com/RivRetrieve/verification-evidence"
    ts = datetime(2026, 10, 4, 10, 21, 35, tzinfo=UTC)

    input_refs: list[RetainedInputReference] = []

    def _write_input(rel: str, raw: bytes, role: str, artifact_id: str) -> str:
        target = evidence_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        input_refs.append(
            RetainedInputReference(
                archive_repository=archive_url,
                archive_revision=archive_rev,
                collection_id="ch_foen-official-v1",
                manifest_sha256=manifest_sha,
                artifact_id=artifact_id,
                role=role,
                consumer_path=rel,
                sha256=digest,
                byte_size=len(raw),
            )
        )
        return digest

    def _gql(route: str, rows: list[dict[str, object]]) -> bytes:
        return json.dumps({"data": {"water": {"observations": {route: rows}}}}).encode("utf-8")

    stations_payload = {
        "data": {
            "water": {
                "observations": {
                    "stations": [
                        {
                            "no": "2018",
                            "name": "Basel, Rheinhalle",
                            "siteName": "Basel",
                            "riverName": "Rhein",
                            "catchmentName": "Rhein",
                            "status": "Aufgebaut",
                            "adminName": "BS",
                            "adminLevel": "Kanton",
                            "coverageFrom": "1974-01-01T00:00:00Z",
                            "coverageTo": "2026-10-04T00:00:00Z",
                            "localX": 2611900.0,
                            "localY": 1267500.0,
                            "latitude": 47.56,
                            "longitude": 7.61,
                            "elevation": 244.0,
                        }
                    ]
                }
            }
        }
    }
    stations_bytes = json.dumps(stations_payload).encode("utf-8")
    archive_bytes = _gql(
        "data_1day_mean",
        [
            {
                "station": {"no": "2018", "id": "emb-2018"},
                "parameterName": "Q",
                "tsName": "Q.daily",
                "unitName": "m3/s",
                "unitSymbol": "m³/s",
                "value": None,
            }
        ],
    )
    recent_bytes = _gql("data_live", [{"stationNo": "2018", "parameterName": "Q", "value": None}])
    live_page_bytes = (
        b'<h1>Station <small>2018</small></h1><table class="sensors-table"><thead><tr>'
        b'<th><div>Discharge</div><div class="opacity-75">m\xc2\xb3/s</div></th></tr></thead></table>'
    )
    terms_text = "Mock FOEN licence."
    terms_bytes = terms_text.encode("utf-8")

    def _capture_entry(name: str, body: bytes, url: str, media_type: str = "application/json") -> dict[str, object]:
        body_rel = f"maintenance/catalogue/ch_foen/official/inputs/{name}.body"
        receipt_rel = f"maintenance/catalogue/ch_foen/official/inputs/{name}.receipt.json"
        sha = _write_input(body_rel, body, "publisher_original", f"art-{name}")
        _write_input(receipt_rel, b'{"status": 200}\n', "acquisition_receipt", f"rcpt-{name}")
        return {
            "body": body_rel,
            "receipt": receipt_rel,
            "recording": RecordingReference(
                recording_id=f"rec-{name}",
                repository_path=body_rel,
                source_url=url,
                retrieved_at=ts,
                media_type=media_type,
                sha256=sha,
            ).model_dump(mode="json"),
        }

    cap_stations = _capture_entry("stations", stations_bytes, "https://api.bafu.example/stations")
    cap_archive = _capture_entry("archive", archive_bytes, "https://api.bafu.example/archive")
    cap_live_page = _capture_entry(
        "live_page",
        live_page_bytes,
        "https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations/2018",
        "text/html",
    )
    cap_recent = _capture_entry("recent", recent_bytes, "https://api.bafu.example/live")
    cap_terms = _capture_entry("terms", terms_bytes, "https://data.bafu.admin.ch/terms", "text/plain")

    native = ch_gen.station_native_table(stations_payload, retrieved_at=RetrievedAt(ts))
    native_rel = "maintenance/catalogue/ch_foen/official/native.parquet"
    write_native_table(native, evidence_root / native_rel)
    _write_input(native_rel, (evidence_root / native_rel).read_bytes(), "derived_input", "native-parquet")

    def _terminal_receipt(
        url: str,
        body: bytes,
        *,
        received_at: datetime,
        content_type: str = "text/html; charset=utf-8",
        document: dict[str, object] | None = None,
    ) -> bytes:
        payload: dict[str, object] = {
            "fresh_acquisition": True,
            "stopped": "terminal_response",
            "hops": [
                {
                    "hop": 0,
                    "status": 200,
                    "requested_url": url,
                    "executed_url": url,
                    "sha256": hashlib.sha256(body).hexdigest(),
                    "byte_size": len(body),
                    "headers": {"Content-Type": content_type},
                    "body_received_at": received_at.isoformat(),
                }
            ],
        }
        if document is not None:
            payload["document"] = document
        return (json.dumps(payload) + "\n").encode("utf-8")

    dir_body = (
        b'<table><tr class="station-row" data-key="2018" data-name="Basel, Rheinhalle" '
        b'data-hydro-body="Rhein"><td><a href="/en/seen-und-fluesse/stations/2018">Basel</a></td></tr></table>'
    )
    dir_body_rel = "maintenance/catalogue/station_metadata/sources/ch_foen/foen-station-directory/body"
    dir_rcpt_rel = "maintenance/catalogue/station_metadata/sources/ch_foen/foen-station-directory/receipt.json"
    dir_sha = _write_input(dir_body_rel, dir_body, "publisher_original", "foen-dir-body")
    _write_input(
        dir_rcpt_rel,
        _terminal_receipt(
            ch_origins.STATION_DIRECTORY_REFERENCE.source_url,
            dir_body,
            received_at=ch_origins.STATION_DIRECTORY_REFERENCE.retrieved_at,
            content_type=ch_origins.STATION_DIRECTORY_REFERENCE.media_type,
        ),
        "acquisition_receipt",
        "foen-dir-rcpt",
    )

    q_body = b"<html><body>LN02 metres above sea level</body></html>"
    q_body_rel = "maintenance/catalogue/station_metadata/sources/ch_foen/foen-questions/body"
    q_rcpt_rel = "maintenance/catalogue/station_metadata/sources/ch_foen/foen-questions/receipt.json"
    q_sha = _write_input(q_body_rel, q_body, "publisher_original", "foen-questions-body")
    _write_input(q_rcpt_rel, b'{"status": 200}\n', "acquisition_receipt", "foen-questions-rcpt")

    bulk_body = b"PK\x05\x06" + b"\x00" * 18
    bulk_body_rel = "maintenance/catalogue/station_metadata/sources/ch_foen/foen-station-bulk/body"
    bulk_rcpt_rel = "maintenance/catalogue/station_metadata/sources/ch_foen/foen-station-bulk/receipt.json"
    bulk_sha = _write_input(bulk_body_rel, bulk_body, "publisher_original", "foen-bulk-body")
    _write_input(bulk_rcpt_rel, b'{"status": 200}\n', "acquisition_receipt", "foen-bulk-rcpt")

    page_url = "https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations/2018"
    page_body = (
        b"<h1>Basel <small>2018</small></h1><h2>Station information</h2><dl>"
        b"<dt>Station altitude</dt><dd>244 m a.s.l.</dd>"
        b"<dt>Catchment size</dt><dd>35897 km2</dd>"
        b"<dt>Mean catchment altitude</dt><dd>1046 m a.s.l.</dd>"
        b"<dt>Glacial area</dt><dd>1.2 %</dd></dl>"
    )
    page_doc: dict[str, object] = {
        "id": "station-2018",
        "provider": "ch_foen",
        "station_id": "2018",
        "url": page_url,
    }
    page_body_rel = f"{ch_origins.STATION_PAGE_ROOT}/station-2018/body"
    page_rcpt_rel = f"{ch_origins.STATION_PAGE_ROOT}/station-2018/receipt.json"
    _write_input(page_body_rel, page_body, "publisher_original", "foen-page-2018-body")
    _write_input(
        page_rcpt_rel,
        _terminal_receipt(page_url, page_body, received_at=ts, document=page_doc),
        "acquisition_receipt",
        "foen-page-2018-rcpt",
    )

    docs_manifest_bytes = json.dumps([page_doc]).encode("utf-8")
    docs_manifest_rel = f"{ch_origins.STATION_PAGE_ROOT}/documents.json"
    docs_manifest_sha = _write_input(docs_manifest_rel, docs_manifest_bytes, "derived_input", "foen-pages-manifest")
    acq_run_rel = f"{ch_origins.STATION_PAGE_ROOT}/acquisition-run.json"
    _write_input(
        acq_run_rel,
        json.dumps({"manifest_sha256": docs_manifest_sha}).encode("utf-8"),
        "acquisition_receipt",
        "foen-pages-run",
    )

    monkeypatch.setattr(
        ch_origins,
        "STATION_DIRECTORY_REFERENCE",
        ch_origins.STATION_DIRECTORY_REFERENCE.model_copy(update={"sha256": dir_sha}),
    )
    monkeypatch.setattr(
        ch_origins,
        "STATION_DATUM_REFERENCE",
        ch_origins.STATION_DATUM_REFERENCE.model_copy(update={"sha256": q_sha}),
    )
    monkeypatch.setattr(
        ch_origins,
        "STATION_TERMS_REFERENCE",
        ch_origins.STATION_TERMS_REFERENCE.model_copy(update={"sha256": bulk_sha}),
    )
    monkeypatch.setattr(ch_origins, "STATION_PAGE_MANIFEST_SHA256", docs_manifest_sha)

    selection_rel = "maintenance/catalogue/ch_foen/official/selection.json"
    selection_doc = {
        "checked_on": "2026-10-04",
        "native_table": native_rel,
        "native_revision": rev,
        "captures": [
            {**cap_stations, "kind": "stations", "outcome": "rows"},
            {**cap_archive, "kind": "archive", "outcome": "rows", "routes": ["data_1day_mean"]},
            {**cap_live_page, "kind": "page", "outcome": "station_page"},
        ],
        "prior_live": cap_recent,
        "prior_support": [cap_terms],
        "publication_acquisitions": [
            {
                "acquisition_id": "foen-stations-snap",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock FOEN stations",
                "requested_from": ["https://api.bafu.example/stations"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["rec-stations"],
            },
            {
                "acquisition_id": "foen-archive-snap",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock FOEN archive and live",
                "requested_from": ["https://api.bafu.example/archive"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["rec-archive", "rec-live_page", "rec-recent"],
            },
            {
                "acquisition_id": "foen-terms-snap",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Mock FOEN terms",
                "requested_from": ["https://data.bafu.admin.ch/terms"],
                "retrieved_at_start": ts.isoformat(),
                "recording_ids": ["rec-terms"],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "foen_stations",
                "facts": ["source.station.native_identity", "source.station.native_geometry"],
                "source_id": "ch_foen",
                "acquisition_id": "foen-stations-snap",
            },
            {
                "fact_group": "foen_archive",
                "facts": [
                    "source.station_product.source_associations",
                    "source.product.native_physics",
                    "source.product.temporal_meaning",
                ],
                "source_id": "ch_foen",
                "acquisition_id": "foen-archive-snap",
            },
            {
                "fact_group": "foen_terms",
                "facts": [
                    "source.station.documented_crs",
                    "source.station.foen_api_elevation_unit",
                    "source.provider.license",
                ],
                "source_id": "ch_foen",
                "acquisition_id": "foen-terms-snap",
            },
        ],
        "statements": [
            {
                "kind": "license",
                "exact_text": terms_text,
                "recording_id": "rec-terms",
                "fact": "source.provider.license",
            }
        ],
    }
    selection_bytes = (json.dumps(selection_doc) + "\n").encode("utf-8")
    (evidence_root / selection_rel).write_bytes(selection_bytes)
    meta_decl_rel = "maintenance/catalogue/ch_foen/station_metadata.json"
    meta_decl_bytes = b'{"reviewed": true}\n'
    (evidence_root / meta_decl_rel).write_bytes(meta_decl_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision=rev,
        declaration_revision=rev,
        archive_code_revision=archive_rev,
        inputs=tuple(input_refs),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                sha256=hashlib.sha256(selection_bytes).hexdigest(),
                byte_size=len(selection_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/ch_foen/official_catalogue.json",
                    symbol=None,
                ),
            ),
            AuthoredDeclarationInput(
                consumer_path=meta_decl_rel,
                sha256=hashlib.sha256(meta_decl_bytes).hexdigest(),
                byte_size=len(meta_decl_bytes),
                declaration=CodeReference(
                    repository=archive_url,
                    revision=archive_rev,
                    repository_path="declarations/ch_foen/station_metadata.json",
                    symbol=None,
                ),
            ),
        ),
        support_inputs=(),
    )

    plugin = load_catalogue_plugin("ch_foen")
    assert plugin.native_only is None
    assert plugin.private_declarations[selection_rel] == "declarations/ch_foen/official_catalogue.json"

    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    assert plugin.resolve_native_acquisition_ids(prepared.provenance) == ("foen-stations-snap",)
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)
    reviewed_support_ids = {item.reference.artifact_id for item in adopted.inputs if item.usage == "reviewed_support"}
    assert {
        "foen-page-2018-rcpt",
        "foen-pages-manifest",
        "foen-pages-run",
        "foen-dir-rcpt",
        "foen-questions-rcpt",
        "foen-bulk-rcpt",
        "rcpt-stations",
        "rcpt-archive",
        "rcpt-live_page",
        "rcpt-recent",
        "rcpt-terms",
    } <= reviewed_support_ids

    receipt_path = tmp_path / "ch_foen_receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "ch_foen_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    with pytest.raises(FatalContractError, match="native-only"):
        catalogue_cli.main(
            [
                "ch_foen",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native-only",
                "--out",
                str(tmp_path / "ch_foen_native_out"),
            ]
        )

    cat_out = tmp_path / "ch_foen_cat_out"
    assert (
        catalogue_cli.main(
            [
                "ch_foen",
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(cat_out),
            ]
        )
        == 0
    )

    artifact = load_packaged_catalogue_artifact(cat_out, on_issue="raise")
    assert artifact.stations["station_id"].to_list() == ["2018"]
    assert artifact.acquisition_provenance is not None
    meta_df = pl.read_parquet(cat_out / "station_metadata.parquet")
    assert meta_df["drainage_area_km2"].to_list() == [pytest.approx(35897.0)]
    assert meta_df["elevation_m"].to_list() == [pytest.approx(244.0)]
    assert meta_df["elevation_datum"].to_list() == ["LN02"]
    assert meta_df["source_scopes"].to_list() == [["station_api", "station_directory", "station_page"]]
    all_files = {p.name: p.read_bytes() for p in cat_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(plugin.origins.values()),
        all_files,
        station_metadata_notice=plugin.station_metadata_notice,
        extra_file_names=plugin.extra_packaged_files,
    ) == json.loads((cat_out / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        meta_df,
        json.loads((cat_out / "metadata_fields.json").read_bytes()),
    )
    assert projected.provider_id == "ch_foen"


def test_catalogue_build_plugin_wave5_hooks_validation_and_execution(tmp_path: Path) -> None:
    from dataclasses import replace

    from rivretrieve._internal.acquisition_provenance import RetainedSupportReference
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.plugin import (
        EvidenceScopes,
        GoverningSupportSpec,
        select_plugin_build_inputs,
        validate_catalogue_build_plugin,
    )

    plugin, evidence_root, receipt, _ = _build_mock_archive_plugin_fixture(
        tmp_path,
        provider_id="zz_hooks",
        archive_slug="zz_hooks",
        multi_origin=False,
        extra_packaged_files=(),
    )

    with pytest.raises(FatalContractError, match="verify_build_inputs"):
        validate_catalogue_build_plugin(replace(plugin, verify_build_inputs="not-callable"))  # type: ignore[arg-type]
    with pytest.raises(FatalContractError, match="governing_support_resolver"):
        validate_catalogue_build_plugin(
            replace(plugin, governing_support_resolver="not-callable")  # type: ignore[arg-type]
        )
    with pytest.raises(FatalContractError, match="adapter_scopes"):
        validate_catalogue_build_plugin(
            replace(
                plugin,
                evidence_scopes=EvidenceScopes(
                    certification_scopes=plugin.evidence_scopes.certification_scopes,
                    native_descriptor_scope=plugin.evidence_scopes.native_descriptor_scope,
                    uses_input_receipt=True,
                    adapter_scopes=("",),
                ),
            )
        )
    with pytest.raises(FatalContractError, match="recording_scopes"):
        validate_catalogue_build_plugin(
            replace(
                plugin,
                evidence_scopes=EvidenceScopes(
                    certification_scopes=plugin.evidence_scopes.certification_scopes,
                    native_descriptor_scope=plugin.evidence_scopes.native_descriptor_scope,
                    uses_input_receipt=True,
                    recording_scopes=("",),
                ),
            )
        )

    support_ref = RetainedSupportReference(
        archive_repository="https://github.com/RivRetrieve/verification-evidence",
        archive_revision=receipt.archive_code_revision or "2" * 40,
        collection_id="zz-hooks-support-v1",
        manifest_sha256="4" * 64,
        artifact_id="support-snapshot",
        role="derived_input",
        sha256="5" * 64,
        byte_size=128,
        provider_id="zz_hooks",
        verifier_path="verification/zz_hooks/body.bin",
        verification_kind="full_positive",
    )
    receipt_with_support = receipt.model_copy(update={"support_inputs": (support_ref,)})

    def _resolve_support(_provenance, _root):
        return GoverningSupportSpec(
            family="zz_hooks",
            locations={"stations_snapshot": ("verification/zz_hooks/body.bin",)},
            verifier_location=("verification/zz_hooks/verify.py", "main"),
        )

    base_build = plugin.build
    build_calls: list[str] = []

    def _custom_provider_bytes_build(prepared, declared_origins):
        build_calls.append("build")
        return base_build(prepared, declared_origins)

    verified_inputs: list[int] = []

    def _verify_fail(_prepared, _build_inputs) -> None:
        raise FatalContractError("build inputs rejected before build")

    def _verify_ok(_prepared, build_inputs) -> None:
        verified_inputs.append(len(build_inputs.support))

    hooked = replace(
        plugin,
        governing_support_resolver=_resolve_support,
        build=_custom_provider_bytes_build,
        verify_build_inputs=_verify_ok,
    )
    prepared = hooked.prepare_inputs(evidence_root, receipt_with_support, None)
    adopted = select_plugin_build_inputs(hooked, prepared.provenance, receipt_with_support, evidence_root)
    assert len(adopted.support) == 1
    assert adopted.support[0].verification_kind == "full_positive"
    assert adopted.support[0].verifier.repository_path == "verification/zz_hooks/verify.py"
    assert adopted.support[0].verifier.symbol == "main"
    assert adopted.support[0].facts == ("source.station.registry",)
    assert "verifier_path" not in adopted.model_dump_json()

    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(receipt_with_support.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "build-inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    rejected_out = tmp_path / "rejected_out"
    with pytest.raises(FatalContractError, match="build inputs rejected before build"):
        run_catalogue_cli(
            replace(hooked, verify_build_inputs=_verify_fail),
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(rejected_out),
            ],
        )
    assert build_calls == []
    assert not rejected_out.exists()

    ok_out = tmp_path / "ok_out"
    assert (
        run_catalogue_cli(
            hooked,
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(ok_out),
            ],
        )
        == 0
    )
    assert verified_inputs == [1]
    assert build_calls == ["build"]
    provider_bytes = (ok_out / "provider.json").read_bytes()
    assert b": " not in provider_bytes
    artifact = load_packaged_catalogue_artifact(ok_out, on_issue="raise")
    assert artifact.acquisition_provenance is not None
    all_files = {p.name: p.read_bytes() for p in ok_out.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(hooked.origins.values()),
        all_files,
        station_metadata_notice=hooked.station_metadata_notice,
        extra_file_names=hooked.extra_packaged_files,
    ) == json.loads((ok_out / "croissant.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "shape",
    [
        "ba_fhmzbih_claims",
        "br_ana_describer",
        "fr_hubeau_partitioned",
        "fr_hydroportail_provider_bytes",
        "th_thaiwater_empty_metadata",
    ],
)
def test_wave5_mock_archive_cli_round_trips_cover_bespoke_and_france_shapes(tmp_path: Path, shape: str) -> None:
    from dataclasses import replace

    from rivretrieve._internal.acquisition_provenance import RetainedSupportReference
    from rivretrieve._internal.catalogues.cli import run_catalogue_cli
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.plugin import (
        EvidenceScopes,
        GoverningSupportSpec,
        select_plugin_build_inputs,
    )
    from rivretrieve._internal.catalogues.schemas import CATALOGUE_SERIES_CLAIMS_SCHEMA
    from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
    from tests._provenance import historical_source_provenance

    pid = f"zz_{shape}"
    is_partitioned = shape == "fr_hubeau_partitioned"
    plugin, evidence_root, receipt, _ = _build_mock_archive_plugin_fixture(
        tmp_path,
        provider_id=pid,
        archive_slug=pid,
        multi_origin=is_partitioned,
        extra_packaged_files=(),
    )
    base_prepare = plugin.prepare_inputs
    base_build = plugin.build
    uses_receipt = is_partitioned
    support_ref = RetainedSupportReference(
        archive_repository="https://github.com/RivRetrieve/verification-evidence",
        archive_revision=receipt.archive_code_revision or "2" * 40,
        collection_id=f"{pid}-support",
        manifest_sha256="6" * 64,
        artifact_id="support-member",
        role="derived_input",
        sha256="7" * 64,
        byte_size=64,
        provider_id=pid,
        verifier_path=f"verification/{pid}/support.body",
        verification_kind="full_positive",
    )
    if shape != "br_ana_describer":
        receipt = receipt.model_copy(update={"support_inputs": (support_ref,)})

    def _prepare(root, input_receipt, selection, *, native_path=None):
        effective_receipt = input_receipt if input_receipt is not None else receipt
        prepared = base_prepare(root, effective_receipt, selection, native_path=native_path)
        if native_path is not None:
            return replace(prepared, native_path=native_path)
        return prepared

    def _support_resolver(_prov, _root):
        return GoverningSupportSpec(
            family=pid,
            locations={"stations_snapshot": (f"verification/{pid}/support.body",)},
            verifier_location=(f"verification/{pid}/verify.py", "main"),
        )

    describer_calls: list[str] = []
    verify_calls: list[int] = []
    built_descs_holder: list[SourceDescriptions] = []

    def _build(prepared, declared_origins):
        built = base_build(prepared, declared_origins)
        built_descs_holder.append(built.source_descriptions)
        if shape == "ba_fhmzbih_claims":
            claims = pl.DataFrame(
                [
                    {
                        "provider_id": pid,
                        "station_id": "S1",
                        "product_id": "discharge_daily_mean",
                        "namespace": f"{pid}.layer",
                        "published_id": "101",
                        "description": "Synthetic layer claim",
                        "native_coordinates": [{"name": "param", "value": "Q"}],
                        "evidence": [f"catalogue:{pid}:source.station.registry"],
                    }
                ],
                schema=CATALOGUE_SERIES_CLAIMS_SCHEMA.polars_schema,
            )
            return replace(built, catalogue_claims=claims)
        if shape == "br_ana_describer":
            return replace(built, source_descriptions=None)
        if shape == "fr_hydroportail_provider_bytes":
            meta, field_cat = build_station_metadata_v4(
                pid,
                prepared.native_table,
                built.stations,
                plugin.origins["stations"]["station_id"],
                plugin.station_metadata_fields,
            )
            return replace(
                built,
                station_metadata=meta,
                metadata_field_catalog=field_cat,
            )
        return built

    def _source_describer(artifact):
        describer_calls.append(artifact.provider_info["provider_id"])
        return built_descs_holder[-1]

    scopes = EvidenceScopes(
        certification_scopes=plugin.evidence_scopes.certification_scopes,
        native_descriptor_scope=plugin.evidence_scopes.native_descriptor_scope,
        uses_input_receipt=uses_receipt,
        adapter_scopes=(() if uses_receipt else (plugin.evidence_scopes.native_descriptor_scope,)),
        recording_scopes=(
            (f"maintenance/catalogue/{pid}/official",)
            if shape in {"br_ana_describer", "fr_hydroportail_provider_bytes"}
            else ()
        ),
    )

    meta_impl = (
        (f"src/rivretrieve/_internal/providers/{pid}/station_metadata.py", "project_station_metadata")
        if shape == "fr_hydroportail_provider_bytes"
        else None
    )
    shaped = replace(
        plugin,
        declaration_locations=(
            (*plugin.declaration_locations, meta_impl) if meta_impl is not None else plugin.declaration_locations
        ),
        evidence_scopes=scopes,
        selection_path=plugin.selection_path if uses_receipt else None,
        prepare_inputs=_prepare,
        build=_build,
        station_metadata_fields=() if shape == "th_thaiwater_empty_metadata" else plugin.station_metadata_fields,
        station_metadata_notice=None if shape == "th_thaiwater_empty_metadata" else plugin.station_metadata_notice,
        station_metadata_fields_resolver=(
            (lambda _prov: plugin.station_metadata_fields) if shape == "fr_hubeau_partitioned" else None
        ),
        supporting_inputs_resolver=((lambda _prov, _root, _rec: {}) if shape == "fr_hubeau_partitioned" else None),
        verify_build_inputs=(
            (lambda _prep, bi: verify_calls.append(len(bi.inputs))) if shape == "fr_hubeau_partitioned" else None
        ),
        metadata_implementation=meta_impl,
        source_describer=_source_describer if shape == "br_ana_describer" else None,
        governing_support_resolver=None if shape == "br_ana_describer" else _support_resolver,
    )

    prepared = shaped.prepare_inputs(evidence_root, receipt if uses_receipt else None, None)
    adopted = select_plugin_build_inputs(shaped, prepared.provenance, receipt, evidence_root)
    if shape != "br_ana_describer":
        assert len(adopted.support) == 1
    else:
        assert adopted.support == ()

    build_inputs_path = tmp_path / f"{shape}_build_inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")
    out_dir = tmp_path / f"{shape}_out"
    argv = [
        "--evidence-root",
        str(evidence_root),
        "--build-inputs",
        str(build_inputs_path),
        "--out",
        str(out_dir),
    ]
    if uses_receipt:
        receipt_path = tmp_path / f"{shape}_receipt.json"
        receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
        argv.extend(("--input-receipt", str(receipt_path)))
    else:
        argv.extend(("--native", str(prepared.native_path)))

    assert run_catalogue_cli(shaped, argv) == 0
    artifact = load_packaged_catalogue_artifact(out_dir, on_issue="raise")
    assert artifact.acquisition_provenance is not None

    if shape == "ba_fhmzbih_claims":
        assert artifact.catalogue_claims.height == 1
    elif shape == "br_ana_describer":
        assert describer_calls == [pid]
    elif shape == "fr_hubeau_partitioned":
        assert len(verify_calls) == 1
    elif shape == "fr_hydroportail_provider_bytes":
        assert (out_dir / "provider.json").read_bytes() == (
            json.dumps(artifact.provider_info, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
        ).encode("utf-8")
    elif shape == "th_thaiwater_empty_metadata":
        meta_frame = pl.read_parquet(out_dir / "station_metadata.parquet")
        assert meta_frame.height == 2
        assert meta_frame["station_name"].null_count() == 2
        assert json.loads((out_dir / "metadata_fields.json").read_bytes()) == []

    all_files = {p.name: p.read_bytes() for p in out_dir.iterdir() if p.is_file() and p.name != "croissant.json"}
    assert build_catalogue_descriptor(
        artifact.acquisition_provenance,
        tuple(shaped.origins.values()),
        all_files,
        station_metadata_notice=shaped.station_metadata_notice,
        extra_file_names=shaped.extra_packaged_files,
    ) == json.loads((out_dir / "croissant.json").read_text(encoding="utf-8"))
    projected = historical_source_provenance(
        reconstruct_provenance(artifact.acquisition_provenance),
        pl.read_parquet(out_dir / "station_metadata.parquet"),
        json.loads((out_dir / "metadata_fields.json").read_bytes()),
        plugin=shaped,
    )
    assert projected.provider_id == pid
    assert projected.build_inputs is None


def test_wave5_real_plugin_governing_support_and_describer_hooks(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin
    from rivretrieve._internal.providers.plugin import load_native_plugin

    br_plugin = load_catalogue_plugin("br_ana")
    assert br_plugin.source_describer is not None
    br_artifact = load_packaged_catalogue_artifact(load_native_plugin("br_ana").catalogue, on_issue="raise")
    br_described = br_plugin.source_describer(br_artifact)
    assert br_described.provider_id == "br_ana"
    assert br_artifact.source_descriptions is not None
    assert [(d.product_id, d.native_coordinate, d.variant, d.identity) for d in br_described.descriptions] == [
        (d.product_id, d.native_coordinate, d.variant, d.identity) for d in br_artifact.source_descriptions.descriptions
    ]

    for pid, expected_family, expected_count, expected_verifier in (
        ("fr_hubeau", "fr_hubeau", 20231, ("verification/fr_hubeau/verify_governing_evidence.py", "main")),
        ("fr_hydroportail", "fr_hubeau", 2129, ("verification/fr_hubeau/verify_governing_evidence.py", "main")),
    ):
        cat_plugin = load_catalogue_plugin(pid)
        assert cat_plugin.governing_support_resolver is not None
        artifact = load_packaged_catalogue_artifact(load_native_plugin(pid).catalogue, on_issue="raise")
        assert artifact.acquisition_provenance is not None
        spec = cat_plugin.governing_support_resolver(reconstruct_provenance(artifact.acquisition_provenance), tmp_path)
        assert spec is not None
        assert spec.family == expected_family
        assert spec.verifier_location == expected_verifier
        assert len(spec.locations) == expected_count

    ba_ledger = tmp_path / "maintenance/catalogue/ba_fhmzbih/inventory/baseline_workbook_access.json"
    ba_ledger.parent.mkdir(parents=True)
    ba_ledger.write_text(
        json.dumps({"pairs": [{"station_no": "4024", "product_id": "discharge_reported", "response_file": "a.xlsx"}]}),
        encoding="utf-8",
    )
    ba_plugin = load_catalogue_plugin("ba_fhmzbih")
    assert ba_plugin.governing_support_resolver is not None
    ba_artifact = load_packaged_catalogue_artifact(load_native_plugin("ba_fhmzbih").catalogue, on_issue="raise")
    assert ba_artifact.acquisition_provenance is not None
    ba_spec = ba_plugin.governing_support_resolver(reconstruct_provenance(ba_artifact.acquisition_provenance), tmp_path)
    assert ba_spec is not None
    assert ba_spec.family == "ba_fhmzbih"
    assert ba_spec.verifier_location == ("verification/ba_fhmzbih/verify_evidence.py", "main")
    assert dict(ba_spec.locations) == {"workbook:4024:discharge_reported": ("a.xlsx",)}

    th_ledger = tmp_path / "maintenance/catalogue/th_thaiwater/inventory/governing_station_product_evidence.csv"
    th_ledger.parent.mkdir(parents=True)
    th_ledger.write_text(
        "request_id,evidence_body,evidence_receipt\nreq-1,bodies/1.body,receipts/1.json\n",
        encoding="utf-8",
    )
    th_plugin = load_catalogue_plugin("th_thaiwater")
    assert th_plugin.governing_support_resolver is not None
    th_artifact = load_packaged_catalogue_artifact(load_native_plugin("th_thaiwater").catalogue, on_issue="raise")
    assert th_artifact.acquisition_provenance is not None
    th_spec = th_plugin.governing_support_resolver(reconstruct_provenance(th_artifact.acquisition_provenance), tmp_path)
    assert th_spec is not None
    assert th_spec.family == "th_thaiwater"
    assert th_spec.verifier_location == ("verification/th_thaiwater/verify_governing_evidence.py", "main")
    assert dict(th_spec.locations) == {"req-1": ("bodies/1.body", "receipts/1.json")}


def test_catalogue_build_plugin_convention_defaults_and_overrides(tmp_path: Path) -> None:
    from dataclasses import replace
    from types import MappingProxyType

    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin, validate_catalogue_build_plugin
    from rivretrieve._internal.provider_discovery import discover_provider_ids

    plugin, _, _, _ = _build_mock_archive_plugin_fixture(tmp_path, extra_packaged_files=())
    defaulted = replace(
        plugin,
        private_declarations=MappingProxyType({}),
        build_code_reference=None,
        builder_declaration=None,
        origins_declaration=None,
        metadata_fields_declaration=None,
        declaration_locations=(
            (f"maintenance/catalogue/{plugin.provider_id}/station_metadata.json", None),
            *plugin.declaration_locations,
        ),
    )
    pid = defaulted.provider_id
    assert defaulted.resolved_private_declarations == {
        f"maintenance/catalogue/{pid}/station_metadata.json": f"declarations/{pid}/station_metadata.json"
    }
    assert defaulted.resolved_build_code_reference == (
        f"src/rivretrieve/_internal/providers/{pid}/catalogue_build.py",
        "CATALOGUE_PLUGIN",
    )
    assert defaulted.resolved_builder_declaration == (
        f"src/rivretrieve/_internal/providers/{pid}/generate_catalogue.py",
        "build_catalogue",
    )
    assert defaulted.resolved_origins_declaration == (
        f"src/rivretrieve/_internal/providers/{pid}/origins.py",
        "build_acquisition_provenance",
    )
    assert defaulted.resolved_metadata_fields_declaration == (
        f"src/rivretrieve/_internal/providers/{pid}/origins.py",
        "STATION_METADATA_FIELDS",
    )

    without_private = replace(defaulted, declaration_locations=())
    assert without_private.resolved_private_declarations == {}

    overridden = replace(
        defaulted,
        private_declarations={"custom/in.json": "declarations/custom/out.json"},
        build_code_reference=("src/custom/build.py", "CUSTOM_PLUGIN"),
        builder_declaration=("src/custom/gen.py", "custom_build"),
        origins_declaration=("src/custom/origins.py", "custom_origins"),
        metadata_fields_declaration=("src/custom/meta.py", "CUSTOM_FIELDS"),
    )
    assert overridden.resolved_private_declarations == {
        f"maintenance/catalogue/{pid}/station_metadata.json": f"declarations/{pid}/station_metadata.json",
        "custom/in.json": "declarations/custom/out.json",
    }
    assert overridden.resolved_build_code_reference == ("src/custom/build.py", "CUSTOM_PLUGIN")
    assert overridden.resolved_builder_declaration == ("src/custom/gen.py", "custom_build")
    assert overridden.resolved_origins_declaration == ("src/custom/origins.py", "custom_origins")
    assert overridden.resolved_metadata_fields_declaration == ("src/custom/meta.py", "CUSTOM_FIELDS")

    with pytest.raises(FatalContractError, match="project_native_for_origins"):
        validate_catalogue_build_plugin(replace(plugin, project_native_for_origins="not-callable"))  # type: ignore[arg-type]

    for builtin_id in discover_provider_ids():
        loaded = load_catalogue_plugin(builtin_id)
        assert loaded.resolved_build_code_reference == (
            f"src/rivretrieve/_internal/providers/{builtin_id}/catalogue_build.py",
            "CATALOGUE_PLUGIN",
        )
        assert (
            loaded.resolved_private_declarations[f"maintenance/catalogue/{builtin_id}/station_metadata.json"]
            == f"declarations/{builtin_id}/station_metadata.json"
        )

    br_plugin = load_catalogue_plugin("br_ana")
    assert br_plugin.project_native_for_origins is not None


def test_cli_unconditionally_verifies_native_digest_even_for_same_path(tmp_path: Path) -> None:
    from dataclasses import replace

    from rivretrieve._internal.catalogues.cli import run_catalogue_cli
    from rivretrieve._internal.catalogues.plugin import select_plugin_build_inputs

    plugin, evidence_root, receipt, _ = _build_mock_archive_plugin_fixture(tmp_path, extra_packaged_files=())
    prepared = plugin.prepare_inputs(evidence_root, receipt, None)
    assert prepared.native_path is not None
    adopted = select_plugin_build_inputs(plugin, prepared.provenance, receipt, evidence_root)

    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")
    build_inputs_path = tmp_path / "build-inputs.json"
    build_inputs_path.write_text(adopted.model_dump_json(), encoding="utf-8")

    tampered = prepared.native_path.read_bytes()
    tampered_bytes = bytearray(tampered)
    tampered_bytes[-1] ^= 0xFF
    prepared.native_path.write_bytes(bytes(tampered_bytes))

    same_path_plugin = replace(
        plugin,
        prepare_inputs=lambda root, rec, sel, *, native_path=None: prepared,
    )
    with pytest.raises(FatalContractError, match="digest mismatch"):
        run_catalogue_cli(
            same_path_plugin,
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt_path),
                "--native",
                str(prepared.native_path),
                "--build-inputs",
                str(build_inputs_path),
                "--out",
                str(tmp_path / "out_tampered"),
            ],
        )


def test_selection_document_supporting_inputs_resolver_validates_and_delegates(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues.plugin import (
        load_verified_selection_declaration,
        selection_document_supporting_inputs_resolver,
    )
    from tests._synthetic.archive import RetainedArchiveBuilder

    plugin, evidence_root, base_receipt, _ = _build_mock_archive_plugin_fixture(tmp_path, extra_packaged_files=())
    selection_rel = "maintenance/catalogue/zz_sel/official/selection.json"
    builder = RetainedArchiveBuilder(evidence_root, "zz_sel")
    builder.write_declaration(
        selection_rel,
        json.dumps({"capture_root": "captures/v1", "items": ["a", "b"]}).encode("utf-8"),
        archive_repository_path="declarations/zz_sel/selection.json",
    )
    receipt = builder.build_receipt()
    prepared = plugin.prepare_inputs(evidence_root, base_receipt, None)

    parsed = load_verified_selection_declaration(
        prepared.provenance,
        evidence_root,
        receipt,
        selection_rel,
        required_fields={"capture_root": str, "items": list},
    )
    assert parsed == {"capture_root": "captures/v1", "items": ["a", "b"]}

    resolver = selection_document_supporting_inputs_resolver(
        selection_rel,
        lambda prov, doc: {f"{doc['capture_root']}/extra.json": ["source.extra"]},
        required_fields={"capture_root": str},
    )
    assert resolver(prepared.provenance, evidence_root, receipt) == {
        "captures/v1/extra.json": ["source.extra"],
    }

    with pytest.raises(FatalContractError, match="absent_field"):
        load_verified_selection_declaration(
            prepared.provenance,
            evidence_root,
            receipt,
            selection_rel,
            required_fields={"absent_field": str},
        )

    with pytest.raises(FatalContractError, match="requires selected declaration"):
        load_verified_selection_declaration(
            prepared.provenance,
            evidence_root,
            receipt,
            "maintenance/catalogue/zz_sel/missing.json",
        )

    (evidence_root / selection_rel).write_text('{"capture_root": "tampered"}\n', encoding="utf-8")
    with pytest.raises(FatalContractError):
        load_verified_selection_declaration(prepared.provenance, evidence_root, receipt, selection_rel)


def test_retained_archive_builder_handles_slashed_ids_support_and_native_only(tmp_path: Path) -> None:
    from tests._synthetic.archive import RetainedArchiveBuilder, sanitize_artifact_id

    assert sanitize_artifact_id("dir/sub/recording_01") == "dir-sub-recording_01"
    assert sanitize_artifact_id("///") == "artifact"

    base_dir = tmp_path / "base"
    base_dir.mkdir()
    plugin, base_root, base_receipt, _ = _build_mock_archive_plugin_fixture(base_dir, extra_packaged_files=())
    prepared = plugin.prepare_inputs(base_root, base_receipt, None)

    staged_root = tmp_path / "staged"
    builder = RetainedArchiveBuilder(staged_root, plugin.provider_id)
    builder.write_native_table("maintenance/catalogue/zz_synth/native.parquet", prepared.native_table)
    builder.write_input("captures/a/b.json", b'{"ok":true}\n', artifact_id="a/b/rec")
    builder.write_station_metadata_declaration()
    support_ref = builder.add_support_reference(verifier_path="verification/zz_synth/body.bin")
    receipt = builder.build_receipt()

    assert any(item.artifact_id == "a-b-rec" for item in receipt.inputs)
    assert receipt.support_inputs == (support_ref,)
    assert len(receipt.declaration_inputs) == 1

    from dataclasses import replace

    native_out = builder.stage_native_only_handoff(
        replace(plugin, native_only=lambda root, rec, sel: prepared.native_table),
        tmp_path / "native_only_out",
        receipt_path=tmp_path / "handoff_receipt.json",
    )
    assert native_out.is_file()
    assert pl.read_parquet(native_out).height == prepared.native_table.data.height
