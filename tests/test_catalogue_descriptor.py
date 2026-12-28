from __future__ import annotations

import importlib
import json
import socket
from hashlib import sha256
from itertools import islice
from pathlib import Path
from urllib.parse import quote

import mlcroissant as mlc
import polars as pl
import polars.testing as pl_testing
import pytest
from rdflib import RDF, Graph, Literal, Namespace, URIRef

from rivretrieve._internal.acquisition_provenance import AcquisitionProvenance
from rivretrieve._internal.catalogues.artifact import REQUIRED_ARTIFACT_FILES
from rivretrieve._internal.catalogues.descriptor import ABSENCE_NAMESPACE, PROFILE_URI, build_catalogue_descriptor
from rivretrieve._internal.catalogues.evidence import (
    EVIDENCE_FILENAMES,
    EVIDENCE_SCHEMAS,
    EvidenceHeader,
    normalize_provenance,
)
from rivretrieve._internal.catalogues.evidence_encoding import encode_catalogue_evidence, parse_catalogue_evidence
from rivretrieve._internal.catalogues.evidence_graph import FactSelection, resolve_evidence
from rivretrieve._internal.catalogues.plugin import try_load_catalogue_plugin
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from tests._catalogue_inputs import Fingerprint, _detach_evidence, _fingerprint
from tests._provenance import BOUNDED_EVIDENCE_EXTRACTION_LIMIT, extract_evidence_relation

ROOT = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers"
SC = Namespace("https://schema.org/")
BASE = "https://example.org/catalogue/"
_INPUTS_CACHE: dict[Path, tuple[Fingerprint, object, tuple, dict[str, bytes]]] = {}


def _path(provider: str) -> Path:
    return ROOT / provider / "catalogue"


def _descriptor(provider: str) -> dict:
    return json.loads((_path(provider) / "croissant.json").read_bytes())


def _extra_packaged_files(provider: str) -> tuple[str, ...]:
    plugin = try_load_catalogue_plugin(provider)
    if plugin is not None:
        return plugin.extra_packaged_files
    if provider == "usgs_nwis":
        return ("monitoring_locations.json",)
    if provider in {"ar_snih", "de_bayern", "ee_est", "is_imo", "it_arpae", "it_piemonte"}:
        return ("station_codes.json",)
    return ()


def _inputs(provider: str):
    directory = _path(provider).absolute()
    provider_extra = _extra_packaged_files(provider)
    extra_files = ("station_metadata.parquet", "metadata_fields.json", *provider_extra)
    fp = _fingerprint(directory, extra_files=extra_files)
    cached = _INPUTS_CACHE.get(directory)
    if fp is not None and cached is not None and cached[0] == fp:
        return _detach_evidence(cached[1]), cached[2], dict(cached[3])
    payload = (directory / "provenance.json").read_bytes()
    canonical = {name: (directory / name).read_bytes() for name in REQUIRED_ARTIFACT_FILES}
    if json.loads(payload)["schema_version"] == 2:
        legacy = AcquisitionProvenance.model_validate_json(payload)
        provenance = normalize_provenance(
            legacy,
            stations=pl.read_parquet(directory / "stations.parquet"),
            station_products=pl.read_parquet(directory / "station_products.parquet"),
        )
        evidence_files = encode_catalogue_evidence(provenance)
    else:
        evidence_files = {
            "provenance.json": payload,
            **{name: (directory / name).read_bytes() for name in EVIDENCE_FILENAMES.values()},
        }
        provenance = parse_catalogue_evidence(
            EvidenceHeader.model_validate_json(payload),
            {name: evidence_files[name] for name in EVIDENCE_FILENAMES.values()},
        )
    plugin = try_load_catalogue_plugin(provider)
    if plugin is not None:
        origins = tuple(plugin.origins.values())
    else:
        module = importlib.import_module(f"rivretrieve._internal.providers.{provider}.origins")
        origins = (
            (module.HYDROMETRY_STATION_CATALOGUE_ORIGINS, module.TEMPERATURE_STATION_CATALOGUE_ORIGINS)
            if provider == "fr_hubeau"
            else (module.MODERN_STATION_CATALOGUE_ORIGINS,)
            if provider == "usgs_nwis"
            else (module.STATION_CATALOGUE_ORIGINS,)
        )
    files = {
        **canonical,
        **evidence_files,
        **{
            name: (directory / name).read_bytes()
            for name in ("format.json", "physical_facts.parquet", "source_series.parquet", "series_claims.parquet")
        },
    }
    if provenance.header.build_inputs is not None:
        files["station_metadata.parquet"] = (directory / "station_metadata.parquet").read_bytes()
        files["metadata_fields.json"] = (directory / "metadata_fields.json").read_bytes()
    for extra_name in provider_extra:
        files[extra_name] = (directory / extra_name).read_bytes()
    if fp is not None and _fingerprint(directory, extra_files=extra_files) == fp:
        _INPUTS_CACHE[directory] = (fp, provenance, origins, files)
        return _detach_evidence(provenance), origins, dict(files)
    return provenance, origins, files


def _station_metadata_notice(provider: str) -> str | None:
    plugin = try_load_catalogue_plugin(provider)
    if plugin is not None:
        return plugin.station_metadata_notice
    module = importlib.import_module(f"rivretrieve._internal.providers.{provider}.origins")
    return getattr(module, "STATION_METADATA_NOTICE", None)


def _record_sets(value: object) -> list[dict]:
    assert isinstance(value, list)
    records: list[dict] = []
    for record in value:
        assert isinstance(record, dict)
        records.append(record)
    return records


def _field(descriptor: dict, identity: str) -> dict:
    return next(field for record in descriptor["recordSet"] for field in record["field"] if field["@id"] == identity)


def _graph(provider: str) -> Graph:
    return Graph().parse(data=json.dumps(_descriptor(provider)), format="json-ld", publicID=BASE)


def _deny_network(*args, **kwargs):
    raise AssertionError("Catalogue description attempted network access")


@pytest.mark.parametrize("provider", tuple(BUILTIN_PROVIDER_IDS))
def test_every_committed_descriptor_passes_reference_validator_without_network(provider: str, monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _deny_network)
    dataset = mlc.Dataset(_path(provider) / "croissant.json")
    assert {record.id for record in dataset.metadata.record_sets} == {
        "provider",
        "products",
        "stations",
        "station_products",
        "station_metadata",
        *(f"provenance_{relation}" for relation in EVIDENCE_SCHEMAS),
    }
    assert _descriptor(provider)["schemaVersion"] == PROFILE_URI
    descriptor = _descriptor(provider)
    for distribution in descriptor["distribution"]:
        assert distribution["sha256"] == sha256((_path(provider) / distribution["contentUrl"]).read_bytes()).hexdigest()
    for record in descriptor["recordSet"]:
        for field in record["field"]:
            assert "source" in field
            if record["@id"] in {"provider", "products", "stations", "station_products"}:
                assert "subjectOf" in field or "rr:absence" in field
        if record["@id"] == "station_metadata":
            expected_columns = pl.read_parquet(_path(provider) / "station_metadata.parquet").columns
            assert [field["@id"] for field in record["field"]] == [
                f"station_metadata/{quote(column, safe='/:._-~')}" for column in expected_columns
            ]
            for field, column in zip(record["field"], expected_columns, strict=True):
                assert field["source"] == {
                    "fileObject": {"@id": "station_metadata.parquet"},
                    "extract": {"column": column},
                }
            assert record.get("description") == _station_metadata_notice(provider)


@pytest.mark.parametrize("provider", tuple(BUILTIN_PROVIDER_IDS))
def test_jsonld_uses_only_standard_properties_and_preserves_absence_literals(provider: str):
    graph = _graph(provider)
    for predicate in set(graph.predicates()):
        assert str(predicate).startswith(
            (str(SC), "http://mlcommons.org/croissant/", str(RDF), "http://purl.org/dc/terms/")
        ) or predicate == URIRef(ABSENCE_NAMESPACE + "absence")
    descriptor = _descriptor(provider)
    for record in descriptor["recordSet"]:
        for node in [record, *record["field"]]:
            if "rr:absence" in node:
                values = list(graph.objects(URIRef(BASE + node["@id"]), URIRef(ABSENCE_NAMESPACE + "absence")))
                assert len(values) == 1 and isinstance(values[0], Literal) and values[0].datatype == RDF.JSON
                assert json.loads(str(values[0])) == node["rr:absence"]


def test_poland_historical_derivation_retains_both_issuers_and_separate_corroboration():
    evidence, _, _ = _inputs("pl_imgw")
    graph = Graph().parse(
        data=json.dumps(resolve_evidence(evidence, FactSelection(names=("station.latitude", "station.station_id")))),
        format="json-ld",
        publicID=BASE,
    )
    for column in ("latitude", "station_id"):
        field = next(graph.subjects(SC.identifier, Literal("station." + column)))
        lineage = next(graph.objects(field, SC.isBasedOn))
        inputs = set(graph.transitive_objects(lineage, SC.isBasedOn))
        recovered = next(
            subject
            for subject in graph.subjects(
                SC.sha256, Literal("8c4cdd675c2811cd3b91a5889cbcd4273830c2fa4ee90ad6142c69ba7a198f49")
            )
        )
        workbook = next(
            subject
            for subject in graph.subjects(
                SC.sha256, Literal("dfab6ea7de80fb1570f4a8dded8743ed7c7dcb4eb67fe75e2c0e02e9b964b7bf")
            )
        )
        assert recovered in inputs
        assert workbook not in inputs
        assert not list(graph.objects(workbook, SC.contentUrl))
        assert "not established as the historical acquisition" in str(next(graph.objects(workbook, SC.description)))
        assert list(graph.subjects(SC.citation, workbook))
        assert not list(graph.objects(recovered, SC.license))
        assert not list(graph.objects(recovered, SC.citation))
        if column == "station_id":
            names = {
                str(name)
                for material in inputs
                for creator in graph.objects(material, SC.creator)
                for name in graph.objects(creator, SC.name)
            }
            assert "Global Runoff Data Centre" in names
            assert "Institute of Meteorology and Water Management – National Research Institute" in names


def test_field_absences_distinguish_documented_silence_and_missing_acquisition():
    from rivretrieve._internal.catalogue_origins import NotPublished
    from rivretrieve._internal.providers.no_nve.origins import STATION_CATALOGUE_ORIGINS

    assert isinstance(STATION_CATALOGUE_ORIGINS["crs"], NotPublished)
    norwegian = _field(_descriptor("no_nve"), "stations/crs")
    polish = _field(_descriptor("pl_imgw"), "stations/crs")
    assert norwegian["rr:absence"] == {
        "kind": "not_published",
        "evidence": str(STATION_CATALOGUE_ORIGINS["crs"].evidence),
    }
    assert polish["rr:absence"] == {"kind": "withheld", "reason": "no_acquisition_record_established"}
    assert (
        norwegian["source"]
        == polish["source"]
        == {"fileObject": {"@id": "stations.parquet"}, "extract": {"column": "crs"}}
    )


@pytest.mark.parametrize("provider", ("ba_fhmzbih", "fr_hubeau", "th_thaiwater"))
@pytest.mark.parametrize("record_set", ("stations", "station_products"))
def test_evidenced_baseline_record_sets_do_not_report_withheld_rows(provider: str, record_set: str):
    record = next(record for record in _descriptor(provider)["recordSet"] if record["@id"] == record_set)
    assert "rr:absence" not in record


@pytest.mark.derived(
    "src/rivretrieve/_internal/providers/br_ana/catalogue/native.parquet",
    "tests/test_data/br_ana_inventory/capture.json",
)
@pytest.mark.recorded("tests/test_data/br_ana_terms_licence.html")
@pytest.mark.recorded("tests/test_data/br_ana_inventory")
def test_reference_loader_reads_empty_tables_and_null_fields(
    retained_evidence_root: Path, monkeypatch, tmp_path, catalogue_build_inputs
):
    # Inventory-only projection remains a valid empty-table fixture, even though
    # the shipped Brazil catalogue now includes evidenced adopted telemetry.
    from rivretrieve._internal.catalogues.native import read_native_table
    from rivretrieve._internal.providers.br_ana.capture import read_capture_record
    from rivretrieve._internal.providers.br_ana.generate_catalogue import build_catalogue, write_catalogue
    from rivretrieve._internal.providers.br_ana.origins import STATION_CATALOGUE_ORIGINS, build_acquisition_provenance

    monkeypatch.setattr(socket.socket, "connect", _deny_network)
    repository = retained_evidence_root
    capture = read_capture_record(repository / "tests/test_data/br_ana_inventory/capture.json")
    native = read_native_table(repository / capture.native_table.repository_path)
    inventory = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        build_acquisition_provenance(capture),
    )
    write_catalogue(
        inventory, tmp_path, build_inputs=catalogue_build_inputs(inventory.acquisition_provenance), native_table=native
    )
    brazil = mlc.Dataset(tmp_path / "croissant.json")
    for record in ("products", "station_products"):
        assert list(brazil.records(record)) == []
    provider = list(brazil.records("provider"))
    assert provider[0]["provider/catalogue_version"] is not None
    assert len(list(islice(brazil.records("stations"), 1))) == 1
    poland = mlc.Dataset(_path("pl_imgw") / "croissant.json")
    rows = list(islice(poland.records("station_products"), 3))
    extracted = pl.DataFrame(
        [
            {
                key.partition("/")[2]: value.decode()
                if isinstance(value, bytes)
                else value.date()
                if hasattr(value, "date")
                else value
                for key, value in row.items()
            }
            for row in rows
        ]
    )
    expected = pl.read_parquet(_path("pl_imgw") / "station_products.parquet").head(3)
    extracted = extracted.cast(expected.schema)
    pl_testing.assert_frame_equal(extracted, expected)


def test_brazil_preserves_attested_identity_and_exposes_documented_adopted_products():
    descriptor = _descriptor("br_ana")
    provenance, _, _ = _inputs("br_ana")
    assert descriptor["license"] == provenance.header.source_records[0].statements[0].exact_text
    assert {"version", "datePublished", "isBasedOn"} <= set(descriptor)
    assert provenance.header.native_table is not None
    records = {record["@id"]: record for record in descriptor["recordSet"]}
    assert "rr:absence" not in records["stations"]
    for name in ("products", "station_products"):
        assert "rr:absence" not in records[name]
    documentation = provenance.acquisitions.filter(pl.col("acquisition_id") == "adopted_telemetry_manual")
    assert documentation["material_sha256"].to_list() == [
        "89e2929cb436241b4aae2bbb04c4077edd55379886f39c9a32eb7fec0c8faba3"
    ]


def test_generator_rejects_missing_origins_and_unattributed_canonical_column():
    provenance, origins, files = _inputs("pl_imgw")
    with pytest.raises(FatalContractError, match="requires station origins"):
        build_catalogue_descriptor(provenance, (), files)
    damaged = dict(origins[0])
    del damaged["latitude"]
    with pytest.raises(FatalContractError, match="Station column has no origin"):
        build_catalogue_descriptor(provenance, (damaged,), files)
    damaged_evidence = provenance.model_copy(
        update={
            "binding_facts": provenance.binding_facts.join(
                provenance.facts.filter(pl.col("name") == "station.latitude").select("fact_id"),
                on="fact_id",
                how="anti",
            )
        }
    )
    with pytest.raises(FatalContractError, match="Canonical column has no lineage or withheld fact"):
        build_catalogue_descriptor(damaged_evidence, origins, files)


def test_retained_native_descriptor_uses_archive_identity_without_a_public_blob_url():
    evidence, origins, files = _inputs("ch_foen")
    native = evidence.header.native_table.model_copy(update={"location_kind": "retained"})
    header = evidence.header.model_copy(update={"native_table": native})
    files = {**files, "provenance.json": header.model_dump_json().encode()}
    descriptor = build_catalogue_descriptor(evidence.model_copy(update={"header": header}), origins, files)
    material = descriptor["isBasedOn"]
    assert "contentUrl" not in material
    assert "committed" not in material["name"].lower()
    assert material["sha256"] == native.sha256
    assert material["contentSize"] == f"{native.byte_size} B"
    properties = {item["name"]: item["value"] for item in material["additionalProperty"]}
    assert properties["collection_id"] == next(
        item.reference.collection_id for item in evidence.header.build_inputs.inputs if item.usage == "native_table"
    )
    assert properties["artifact_id"] == "official-native"


def test_retained_native_descriptor_is_stable_across_archive_execution_revisions():
    evidence, origins, files = _inputs("ch_foen")
    native = evidence.header.native_table.model_copy(update={"location_kind": "retained"})
    header = evidence.header.model_copy(update={"native_table": native})

    def describe(value):
        supplied = {**files, "provenance.json": value.model_dump_json().encode()}
        return build_catalogue_descriptor(evidence.model_copy(update={"header": value}), origins, supplied)["isBasedOn"]

    build = header.build_inputs
    updated = build.model_copy(
        update={
            "inputs": tuple(
                item.model_copy(update={"reference": item.reference.model_copy(update={"archive_revision": "9" * 40})})
                for item in build.inputs
            )
        }
    )
    current = header.model_copy(update={"build_inputs": updated})
    assert describe(header) == describe(current)
    assert {item.reference.archive_revision for item in current.build_inputs.inputs} == {"9" * 40}
    assert current.build_inputs != header.build_inputs


def test_committed_native_descriptor_keeps_its_repository_url():
    evidence, origins, files = _inputs("pl_imgw")
    native = evidence.header.native_table
    assert native.location_kind == "committed"
    material = build_catalogue_descriptor(evidence, origins, files)["isBasedOn"]
    assert material["contentUrl"] == (
        f"https://github.com/RivRetrieve/RivRetrieve/blob/{native.revision}/{native.repository_path}"
    )
    assert material == _descriptor("pl_imgw")["isBasedOn"]


def test_native_identity_defaults_to_committed_without_changing_legacy_serialization():
    from rivretrieve._internal.acquisition_provenance import NativeTableIdentity

    value = {"repository_path": "inputs/native.parquet", "revision": "a" * 40, "sha256": "b" * 64, "byte_size": 12}
    native = NativeTableIdentity.model_validate(value)
    assert native.location_kind == "committed"
    assert "location_kind" not in native.model_dump()
    retained = NativeTableIdentity.model_validate({**value, "location_kind": "retained"})
    assert retained.model_dump()["location_kind"] == "retained"


def test_generator_rejects_native_byte_identity_without_size():
    evidence, origins, files = _inputs("pl_imgw")
    assert evidence.header.native_table is not None
    header = evidence.header.model_copy(
        update={"native_table": evidence.header.native_table.model_copy(update={"byte_size": None})}
    )
    with pytest.raises(FatalContractError, match="Native table byte size"):
        build_catalogue_descriptor(evidence.model_copy(update={"header": header}), origins, files)


def test_verbatim_source_terms_remain_separate_and_uninterpreted():
    descriptor = _descriptor("usgs_nwis")
    provenance, _, _ = _inputs("usgs_nwis")
    for kind in ("license", "citation"):
        assert descriptor[kind] == next(
            statement.exact_text
            for statement in provenance.header.source_records[0].statements
            if statement.kind == kind
        )
    canadian, _, _ = _inputs("ca_eccc")
    for source in canadian.header.source_records:
        for statement in source.statements:
            if statement.kind in {"license", "citation"}:
                assert _descriptor("ca_eccc")[statement.kind] == statement.exact_text
    for provider in ("pl_imgw", "fr_hydroportail", "th_thaiwater"):
        assert "license" not in _descriptor(provider) and "citation" not in _descriptor(provider)
    assert _descriptor("ch_foen")["license"] == "Freie Nutzung. Quellenangabe ist Pflicht."
    hubeau = _descriptor("fr_hubeau")
    hubeau_provenance, _, _ = _inputs("fr_hubeau")
    for statement in hubeau_provenance.header.source_records[0].statements:
        if statement.kind in {"license", "citation"}:
            assert hubeau[statement.kind] == statement.exact_text
    bosnia = _descriptor("ba_fhmzbih")
    provenance, _, _ = _inputs("ba_fhmzbih")
    assert bosnia["subjectOf"]["url"] == "provenance.json"
    source = provenance.header.source_records[0]
    assert any(statement.kind == "terms" and statement.exact_text for statement in source.statements)


_LEGACY_NATIVE_DESCRIPTOR_SCOPES = {
    "ar_ina": "maintenance/catalogue/ar_ina/official",
    "ar_snih": "maintenance/catalogue/ar_snih/official/native.parquet",
    "at_ehyd": "maintenance/catalogue/at_ehyd/official",
    "au_bom": "maintenance/catalogue/au_bom/official",
    "be_wal": "maintenance/catalogue/be_wal/official/native.parquet",
    "bg_nimh": "maintenance/catalogue/bg_nimh/official/native.parquet",
    "it_bolzano": "maintenance/catalogue/it_bolzano/official/native.parquet",
    "usgs_nwis": "maintenance/catalogue/usgs_nwis",
    "ch_foen": "maintenance/catalogue/ch_foen/official/native.parquet",
    "co_ideam": "maintenance/catalogue/co_ideam/official/native.parquet",
    "de_bayern": "maintenance/catalogue/de_bayern/official/native.parquet",
    "de_niwis": "maintenance/catalogue/de_niwis/official/native.parquet",
    "de_pegelonline": "maintenance/catalogue/de_pegelonline/official/native.parquet",
    "de_rlp": "maintenance/catalogue/de_rlp/official/native.parquet",
    "ee_est": "maintenance/catalogue/ee_est/official/native.parquet",
    "es_aca": "maintenance/catalogue/es_aca/official/native.parquet",
    "es_cedex": "maintenance/catalogue/es_cedex/official/native.parquet",
    "fi_syke": "maintenance/catalogue/fi_syke/official",
    "ie_opw": "maintenance/catalogue/ie_opw/official/native.parquet",
    "il_iwa": "maintenance/catalogue/il_iwa/official/native.parquet",
    "is_imo": "maintenance/catalogue/is_imo/official/native.parquet",
    "it_arpae": "maintenance/catalogue/it_arpae/official/native.parquet",
    "it_piemonte": "maintenance/catalogue/it_piemonte/official/native.parquet",
    "it_sir": "maintenance/catalogue/it_sir/official/native.parquet",
    "lv_lvgmc": "maintenance/catalogue/lv_lvgmc/official/native.parquet",
    "nl_rws": "maintenance/catalogue/nl_rws/official/native.parquet",
    "pe_senamhi": "maintenance/catalogue/pe_senamhi/official",
    "se_smhi": "maintenance/catalogue/se_smhi/official/native.parquet",
    "si_arso": "maintenance/catalogue/si_arso/official/native.parquet",
    "uk_ea": "maintenance/catalogue/uk_ea/official/native.parquet",
}


def _native_descriptor_scope(provider: str) -> str:
    plugin = try_load_catalogue_plugin(provider)
    if plugin is not None:
        return plugin.evidence_scopes.native_descriptor_scope
    return _LEGACY_NATIVE_DESCRIPTOR_SCOPES.get(
        provider,
        f"src/rivretrieve/_internal/providers/{provider}/catalogue/native.parquet",
    )


@pytest.mark.parametrize(
    "provider",
    [
        pytest.param(provider, marks=pytest.mark.derived(_native_descriptor_scope(provider)))
        for provider in BUILTIN_PROVIDER_IDS
    ],
)
def test_native_material_identity_matches_committed_provenance_and_bytes(retained_evidence_root: Path, provider: str):
    descriptor = _descriptor(provider)
    provenance, _, _ = _inputs(provider)
    native = provenance.header.native_table
    assert all(item["contentUrl"] != "native.parquet" for item in descriptor["distribution"])
    assert "private://" not in json.dumps(descriptor)
    if native is None:
        assert "isBasedOn" not in descriptor
        return
    native_path = retained_evidence_root / native.repository_path
    material = descriptor["isBasedOn"]
    assert material["sha256"] == native.sha256 == sha256(native_path.read_bytes()).hexdigest()
    assert material["contentSize"] == f"{native.byte_size} B" == f"{native_path.stat().st_size} B"
    if native.location_kind == "retained":
        assert "contentUrl" not in material
        properties = {item["name"]: item["value"] for item in material["additionalProperty"]}
        adopted = next(item for item in provenance.header.build_inputs.inputs if item.usage == "native_table")
        assert properties == {
            "archive_repository": adopted.reference.archive_repository,
            "collection_id": adopted.reference.collection_id,
            "manifest_sha256": adopted.reference.manifest_sha256,
            "artifact_id": adopted.reference.artifact_id,
            "role": adopted.reference.role,
            "usage": "native_table",
        }
    else:
        assert material["contentUrl"] == (
            f"https://github.com/RivRetrieve/RivRetrieve/blob/{native.revision}/{native.repository_path}"
        )


def test_retained_catalogue_tests_select_bound_consumer_scopes():
    from tests.test_coverage_map import test_usgs_station_inventory_preserves_selected_source_scope
    from tests.test_station_metadata_areas import test_projection_preserves_every_native_scalar

    # The maintained archive binds these exact consumer paths, not arbitrary descendants.
    scopes = {
        "usgs_nwis": "maintenance/catalogue/usgs_nwis",
        "ch_foen": "maintenance/catalogue/ch_foen/official/native.parquet",
        "cl_dga": "maintenance/catalogue/cl_dga/official/native.parquet",
        "co_ideam": "maintenance/catalogue/co_ideam/official/native.parquet",
    }
    for test, providers in (
        (test_native_material_identity_matches_committed_provenance_and_bytes, scopes),
        (
            test_projection_preserves_every_native_scalar,
            {
                "usgs_nwis": scopes["usgs_nwis"],
                "cl_dga": scopes["cl_dga"],
                "co_ideam": scopes["co_ideam"],
            },
        ),
    ):
        cases = next(mark.args[1] for mark in test.pytestmark if mark.name == "parametrize")
        for case in cases:
            if case.values[0] in providers:
                assert [mark.args for mark in case.marks if mark.name == "derived"] == [(providers[case.values[0]],)]
    assert [
        mark.args
        for mark in test_usgs_station_inventory_preserves_selected_source_scope.pytestmark
        if mark.name == "derived"
    ] == [(scopes["usgs_nwis"],)]


def test_reference_loader_extracts_actual_columns_from_all_four_record_sets(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _deny_network)
    dataset = mlc.Dataset(_path("usgs_nwis") / "croissant.json")
    provider = next(iter(dataset.records("provider")))
    expected_provider = json.loads((_path("usgs_nwis") / "provider.json").read_text())
    assert {
        key.partition("/")[2]: value.decode() if isinstance(value, bytes) else value for key, value in provider.items()
    } == expected_provider
    for name in ("products", "stations", "station_products"):
        row = next(iter(dataset.records(name)))
        expected = pl.read_parquet(_path("usgs_nwis") / f"{name}.parquet").head(1)
        actual = pl.DataFrame(
            [
                {
                    key.partition("/")[2]: value.decode()
                    if isinstance(value, bytes)
                    else value.date()
                    if hasattr(value, "date")
                    else value
                    for key, value in row.items()
                }
            ]
        ).cast(expected.schema)
        pl_testing.assert_frame_equal(actual, expected)


def test_generator_rejects_mixed_withheld_and_established_origins():
    from rivretrieve._internal.catalogue_origins import Documented, DocumentedValue, Evidence

    provenance, origins, files = _inputs("pl_imgw")
    second = {**origins[0], "crs": Documented(DocumentedValue("EPSG:4326"), Evidence("https://example.org/evidence"))}
    with pytest.raises(FatalContractError, match="mixes established and withheld"):
        build_catalogue_descriptor(provenance, (*origins, second), files)


@pytest.mark.parametrize("provider", BUILTIN_PROVIDER_IDS)
def test_descriptor_preserves_exact_bounded_contents(provider: str):
    evidence, origins, files = _inputs(provider)
    descriptor = build_catalogue_descriptor(
        evidence,
        origins,
        files,
        station_metadata_notice=_station_metadata_notice(provider),
        extra_file_names=_extra_packaged_files(provider),
    )
    assert descriptor == _descriptor(provider)
    serialized = json.dumps(descriptor)
    assert len(serialized.encode()) <= 262_144
    assert "lineage/" not in serialized and "acquisition/" not in serialized


def test_extract_evidence_relation_bounds_iteration_and_handles_empty_relations():
    class _ArrayLike:
        def __init__(self, values: list[bytes]) -> None:
            self._values = values

        def tolist(self) -> list[bytes]:
            return list(self._values)

    class _BoundedStubDataset:
        def records(self, prefix: str):
            assert prefix == "provenance_acquisitions"
            for idx in range(BOUNDED_EVIDENCE_EXTRACTION_LIMIT):
                yield {
                    "provenance_acquisitions/acquisition_key": idx,
                    "provenance_acquisitions/source_ordinal": 0,
                    "provenance_acquisitions/acquisition_ordinal": idx,
                    "provenance_acquisitions/acquisition_id": f"acq_{idx}".encode(),
                    "provenance_acquisitions/method": b"http_get",
                    "provenance_acquisitions/instant_type": b"point",
                    "provenance_acquisitions/description_id": 0,
                    "provenance_acquisitions/requested_from": _ArrayLike([f"https://example.org/{idx}".encode()])
                    if idx % 2 == 0
                    else [],
                    "provenance_acquisitions/retrieved_at_start": b"2026-01-01T00:00:00Z" if idx == 0 else None,
                    "provenance_acquisitions/retrieved_at_end": None,
                    "provenance_acquisitions/recording_ids": [f"rec_{idx}".encode()],
                    "provenance_acquisitions/material_filename": None,
                    "provenance_acquisitions/material_sha256": None,
                    "provenance_acquisitions/material_byte_count": idx * 10 if idx % 2 == 0 else None,
                }
            raise AssertionError("Iterator advanced past bounded limit")

    class _EmptyStubDataset:
        def records(self, prefix: str):
            return iter(())

    actual = extract_evidence_relation(
        _BoundedStubDataset(),
        "acquisitions",
        EVIDENCE_SCHEMAS["acquisitions"],
        limit=BOUNDED_EVIDENCE_EXTRACTION_LIMIT,
    )
    expected = pl.DataFrame(
        {
            "acquisition_key": list(range(BOUNDED_EVIDENCE_EXTRACTION_LIMIT)),
            "source_ordinal": [0] * BOUNDED_EVIDENCE_EXTRACTION_LIMIT,
            "acquisition_ordinal": list(range(BOUNDED_EVIDENCE_EXTRACTION_LIMIT)),
            "acquisition_id": [f"acq_{idx}" for idx in range(BOUNDED_EVIDENCE_EXTRACTION_LIMIT)],
            "method": ["http_get"] * BOUNDED_EVIDENCE_EXTRACTION_LIMIT,
            "instant_type": ["point"] * BOUNDED_EVIDENCE_EXTRACTION_LIMIT,
            "description_id": [0] * BOUNDED_EVIDENCE_EXTRACTION_LIMIT,
            "requested_from": [
                [f"https://example.org/{idx}"] if idx % 2 == 0 else []
                for idx in range(BOUNDED_EVIDENCE_EXTRACTION_LIMIT)
            ],
            "retrieved_at_start": [
                "2026-01-01T00:00:00Z" if idx == 0 else None for idx in range(BOUNDED_EVIDENCE_EXTRACTION_LIMIT)
            ],
            "retrieved_at_end": [None] * BOUNDED_EVIDENCE_EXTRACTION_LIMIT,
            "recording_ids": [[f"rec_{idx}"] for idx in range(BOUNDED_EVIDENCE_EXTRACTION_LIMIT)],
            "material_filename": [None] * BOUNDED_EVIDENCE_EXTRACTION_LIMIT,
            "material_sha256": [None] * BOUNDED_EVIDENCE_EXTRACTION_LIMIT,
            "material_byte_count": [
                idx * 10 if idx % 2 == 0 else None for idx in range(BOUNDED_EVIDENCE_EXTRACTION_LIMIT)
            ],
        },
        schema=EVIDENCE_SCHEMAS["acquisitions"],
    )
    pl_testing.assert_frame_equal(actual, expected)

    for relation in ("acquisitions", "external_inputs"):
        schema = EVIDENCE_SCHEMAS[relation]
        empty_expected = pl.DataFrame(schema=schema)
        for limit in (BOUNDED_EVIDENCE_EXTRACTION_LIMIT, None):
            empty_actual = extract_evidence_relation(_EmptyStubDataset(), relation, schema, limit=limit)
            pl_testing.assert_frame_equal(empty_actual, empty_expected)


@pytest.mark.parametrize("provider", ("ba_fhmzbih", "pl_imgw"))
def test_reference_loader_extracts_all_five_evidence_relations(provider, monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _deny_network)
    dataset = mlc.Dataset(_path(provider) / "croissant.json")
    for relation, schema in EVIDENCE_SCHEMAS.items():
        actual = extract_evidence_relation(dataset, relation, schema)
        expected = pl.read_parquet(_path(provider) / EVIDENCE_FILENAMES[relation])
        pl_testing.assert_frame_equal(actual, expected)


@pytest.mark.parametrize("provider", ("br_ana", "fr_hubeau", "fr_hydroportail", "th_thaiwater"))
def test_reference_loader_extracts_bounded_evidence_relations(provider, monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _deny_network)
    dataset = mlc.Dataset(_path(provider) / "croissant.json")
    for relation, schema in EVIDENCE_SCHEMAS.items():
        actual = extract_evidence_relation(dataset, relation, schema, limit=BOUNDED_EVIDENCE_EXTRACTION_LIMIT)
        expected = pl.read_parquet(_path(provider) / EVIDENCE_FILENAMES[relation]).head(
            BOUNDED_EVIDENCE_EXTRACTION_LIMIT
        )
        pl_testing.assert_frame_equal(actual, expected)


def test_descriptor_rejects_unexpected_file_authority():
    evidence, origins, files = _inputs("pl_imgw")
    for name in ("native.parquet", "../private.parquet", "https://example.org/input"):
        with pytest.raises(FatalContractError, match="exactly the public"):
            build_catalogue_descriptor(evidence, origins, {**files, name: b"unexpected"})


def test_evidence_recordsets_declare_exact_keys_and_physical_foreign_keys():
    evidence, origins, files = _inputs("pl_imgw")
    descriptor = build_catalogue_descriptor(
        evidence, origins, files, station_metadata_notice=_station_metadata_notice("pl_imgw")
    )
    records = {record["@id"]: record for record in _record_sets(descriptor["recordSet"])}
    targets = {"fact_id": "facts", "binding_id": "bindings", "acquisition_key": "acquisitions"}
    keys = {
        "facts": ("fact_id",),
        "acquisitions": ("acquisition_key",),
        "bindings": ("binding_id",),
        "binding_facts": ("binding_id", "position"),
        "external_inputs": ("binding_id", "position"),
    }
    for relation, schema in EVIDENCE_SCHEMAS.items():
        record = records[f"provenance_{relation}"]
        assert record["key"] == [{"@id": f"provenance_{relation}/{column}"} for column in keys[relation]]
        assert [field["@id"].partition("/")[2] for field in record["field"]] == list(schema)
        for field in record["field"]:
            column = field["@id"].partition("/")[2]
            if column in targets and targets[column] != relation:
                assert field["references"] == {
                    "fileObject": {"@id": EVIDENCE_FILENAMES[targets[column]]},
                    "extract": {"column": column},
                }
            if isinstance(schema[column], pl.List):
                assert field["isArray"] is True and field["arrayShape"] == "-1"


def test_descriptor_rejects_header_and_relation_byte_disagreement():
    evidence, origins, files = _inputs("pl_imgw")
    filename = EVIDENCE_FILENAMES["facts"]
    with pytest.raises(FatalContractError, match="evidence file identity"):
        build_catalogue_descriptor(evidence, origins, {**files, filename: files[filename] + b"changed"})
    header = json.loads(files["provenance.json"])
    header["provider_id"] = "other"
    with pytest.raises(FatalContractError, match="evidence header"):
        build_catalogue_descriptor(evidence, origins, {**files, "provenance.json": json.dumps(header).encode()})


@pytest.mark.parametrize("provider", tuple(BUILTIN_PROVIDER_IDS))
def test_record_keys_expand_to_croissant_vocabulary(provider: str):
    evidence, origins, files = _inputs(provider)
    descriptor = build_catalogue_descriptor(
        evidence, origins, files, station_metadata_notice=_station_metadata_notice(provider)
    )
    graph = Graph().parse(data=json.dumps(descriptor), format="json-ld", publicID=BASE)
    croissant = Namespace("http://mlcommons.org/croissant/")
    assert not list(graph.triples((None, SC.key, None)))
    for record in _record_sets(descriptor["recordSet"]):
        if "key" in record:
            assert list(graph.objects(URIRef(BASE + record["@id"]), croissant.key))


@pytest.mark.parametrize("name", ["provenance.json", "croissant.json"])
def test_build_identity_comparison_preserves_source_content(name: str) -> None:
    from tests._catalogue import catalogue_content_without_build_identity

    document = json.loads((_path("cz_chmi") / name).read_bytes())
    expected = catalogue_content_without_build_identity(name, json.dumps(document).encode())
    if name == "provenance.json":
        document["build_inputs"] = {"test": "different selected revision"}
        document["transformations"][0]["executable"] = {"test": "different code revision"}
        document["transformations"][0]["declaration"] = {"test": "different declaration revision"}
    else:
        provenance = next(item for item in document["distribution"] if item["@id"] == "provenance.json")
        provenance.update(sha256="different build header digest", contentSize="different header size")
    assert catalogue_content_without_build_identity(name, json.dumps(document).encode()) == expected

    if name == "provenance.json":
        document["native_table"]["sha256"] = "changed native identity"
    else:
        document["distribution"][0]["sha256"] = "changed provider facts"
    assert catalogue_content_without_build_identity(name, json.dumps(document).encode()) != expected
