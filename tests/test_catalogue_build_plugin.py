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


@pytest.mark.parametrize("provider_id", ["lt_lhmt", "dk_vanda", "cl_dga"])
def test_migrated_pilot_catalogue_plugins_validate_against_committed_catalogues(provider_id: str) -> None:
    from rivretrieve._internal.catalogues.descriptor import build_catalogue_descriptor
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from rivretrieve._internal.catalogues.plugin import load_catalogue_plugin
    from rivretrieve._internal.providers.plugin import load_native_plugin
    from tests._provenance import historical_source_provenance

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
