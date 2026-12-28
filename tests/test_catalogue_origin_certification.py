"""catalogue origin certification : EnrolledProvider × CommittedNative × Origins × Receipts → CertifiedBuilds."""

from __future__ import annotations

import hashlib
import importlib
import json
import lzma
import os
import re
import socket
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from pathlib import Path
from types import ModuleType
from urllib.parse import urlparse

import polars as pl
import polars.testing as pl_testing
import pytest
import requests
from pydantic import TypeAdapter

from rivretrieve._internal import discovery, transport
from rivretrieve._internal.catalogue_origins import (
    ORIGIN_GATE_ENROLLED_PROVIDERS,
    Authored,
    AuthoredValue,
    CatalogueOrigin,
    ConstantCrsConversion,
    ConversionName,
    Documented,
    DocumentedValue,
    Evidence,
    Field,
    FieldConversion,
    FloatConversion,
    IdentityConversion,
    MappedCrsConversion,
    NativeColumn,
    NotPublished,
    NullableFloatConversion,
    PyprojCrsConversion,
    StructMemberConversion,
    Withheld,
)
from rivretrieve._internal.catalogues.cli import run_catalogue_cli
from rivretrieve._internal.catalogues.native import (
    PYPROJ_COORDINATE_ABS_TOL,
    NativeTable,
    RetrievedAt,
    read_native_table,
)
from rivretrieve._internal.catalogues.plugin import try_load_catalogue_plugin
from rivretrieve._internal.catalogues.schemas import STATION_CATALOG_SCHEMA, StationCatalog
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.providers.cl_dga.origins import ChileUnsignedDmsConversion
from rivretrieve._internal.providers.fr_hubeau.generate_catalogue import decode_availability
from rivretrieve._internal.providers.fr_hubeau.origins import HydrometryCoordinateConversion
from rivretrieve._internal.providers.it_sir.origins import SirMixedCoordinateConversion, SirMixedCrsConversion
from rivretrieve._internal.providers.th_thaiwater.generate_catalogue import GraphAvailabilityEvidence

ROOT = Path(__file__).parents[1]
THAI_AVAILABILITY_EVIDENCE_PATH = Path(
    "maintenance/catalogue/th_thaiwater/inventory/governing_station_product_evidence.csv"
)
RECEIPTS_PATH = Path("tests/test_data/catalogue_origin_evidence_receipts.json")
SCHEMA_COLUMNS = tuple(column.name for column in STATION_CATALOG_SCHEMA.columns)


@dataclass(frozen=True, slots=True)
class DeclarationCase:
    identity: str
    declarations: Mapping[str, CatalogueOrigin]
    native_partition: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderAdapter:
    provider_id: ProviderId
    native_path: Path
    generator: ModuleType
    main: Callable[[list[str] | None], int]
    build: Callable[[NativeTable, Mapping[str, object]], object]
    cases: tuple[DeclarationCase, ...]

    def origins_argument(
        self, replacement: Mapping[str, Mapping[str, CatalogueOrigin]] | None = None
    ) -> Mapping[str, object]:
        maps: dict[str, Mapping[str, CatalogueOrigin]] = {case.identity: dict(case.declarations) for case in self.cases}
        if replacement is not None:
            maps.update(replacement)
        if len(self.cases) > 1 or "stations" not in maps:
            return maps
        return maps["stations"]


def _module(provider: str, leaf: str) -> ModuleType:
    return importlib.import_module(f"rivretrieve._internal.providers.{provider}.{leaf}")


def _adapter(
    retained_evidence_root: Path, provider: str, cases: tuple[DeclarationCase, ...], *, input_receipt=None
) -> ProviderAdapter:
    plugin = try_load_catalogue_plugin(provider)
    if plugin is not None:
        prepared = plugin.prepare_inputs(retained_evidence_root, input_receipt, None)
        nested_origins = len(plugin.origins) > 1 or "stations" not in plugin.origins

        def plugin_build(native: NativeTable, origins: Mapping[str, object]) -> object:
            origin_maps = origins if nested_origins else {next(iter(plugin.origins)): origins}
            return plugin.build(replace(prepared, native_table=native), origin_maps)

        return ProviderAdapter(
            provider_id=ProviderId(provider),
            native_path=prepared.native_path,
            generator=_module(provider, "generate_catalogue"),
            main=partial(run_catalogue_cli, plugin),
            build=plugin_build,
            cases=cases,
        )
    generator = _module(provider, "generate_catalogue")
    native_path = retained_evidence_root / "src/rivretrieve/_internal/providers" / provider / "catalogue/native.parquet"
    if provider == "usgs_nwis":
        handoff = retained_evidence_root / "maintenance/catalogue/usgs_nwis"
        native_path = handoff / "modern-native.parquet"
        features, _ = generator.read_modern_metadata(handoff / "modern-metadata")
        locations, _ = generator.read_monitoring_locations(handoff / "monitoring-locations/locations.json")
        from rivretrieve._internal.providers.usgs_nwis.retention import load_historical_features, read_retention

        retention = read_retention(handoff / "retention.json")
        historical = load_historical_features(retention, retained_evidence_root)
        from rivretrieve._internal.catalogues.inputs import verify_retained_input_files

        baseline_path = "maintenance/catalogue/usgs_nwis/baseline-monitoring-locations.json"
        if input_receipt is None or baseline_path not in {item.consumer_path for item in input_receipt.inputs}:
            raise FatalContractError("USGS baseline identity requires a selected retained input")
        verify_retained_input_files(input_receipt, retained_evidence_root)
        baseline_locations = json.loads((retained_evidence_root / baseline_path).read_text())

        def build(native, origins):
            generated = generator.build_modern_catalogue(
                features,
                locations,
                baseline_locations=baseline_locations,
                retrieved_at=RetrievedAt(native.data["retrieved_at"].max()),
                historical_features=historical,
                retained_series_ids=retention.historical_series_ids,
                retained_locations=retention.retained_station_ids,
                origins=origins,
            )
            pl_testing.assert_frame_equal(generated.source_native, native.data)
            return generated
    else:
        build = generator.build_catalogue
    if provider in {
        "ar_ina",
        "at_ehyd",
        "be_wal",
        "ch_foen",
        "co_ideam",
        "ee_est",
        "ie_opw",
        "it_arpae",
        "it_piemonte",
        "pe_senamhi",
        "si_arso",
    }:
        sources = generator.read_catalogue_sources(
            retained_evidence_root,
            selection_path=f"maintenance/catalogue/{provider}/official/selection.json",
            input_receipt=input_receipt,
        )
        native_path = retained_evidence_root / f"maintenance/catalogue/{provider}/official/native.parquet"
        extra = {"station_metadata": sources.station_metadata} if provider == "ch_foen" else {}
        build = partial(
            build,
            associations=sources.associations,
            checked_on=sources.checked_on,
            provenance=sources.provenance,
            **extra,
        )
    if provider in {
        "ar_snih",
        "bg_nimh",
        "de_bayern",
        "de_niwis",
        "de_rlp",
        "es_aca",
        "es_cedex",
        "il_iwa",
        "is_imo",
        "it_bolzano",
        "it_sir",
        "se_smhi",
        "uk_ea",
    }:
        sources = generator.read_catalogue_sources(
            retained_evidence_root,
            selection_path=f"maintenance/catalogue/{provider}/official/selection.json",
            input_receipt=input_receipt,
        )
        native_path = retained_evidence_root / f"maintenance/catalogue/{provider}/official/native.parquet"
        build = partial(
            build,
            checked_on=sources.checked_on,
            provenance=sources.provenance,
        )
    if provider in {"au_bom", "fi_syke"}:
        sources = generator.read_catalogue_sources(retained_evidence_root, input_receipt=input_receipt)
        native_path = retained_evidence_root / f"maintenance/catalogue/{provider}/official/native.parquet"
        build = partial(
            build, associations=sources.associations, checked_on=sources.checked_on, provenance=sources.provenance
        )
    if provider in {"de_pegelonline", "lv_lvgmc"}:
        sources = generator.read_catalogue_sources(retained_evidence_root, input_receipt=input_receipt)
        native_path = retained_evidence_root / f"maintenance/catalogue/{provider}/official/native.parquet"
        build = partial(build, acquisition_provenance=sources.provenance)
    if provider == "nl_rws":
        sources = generator.read_catalogue_sources(retained_evidence_root, input_receipt=input_receipt)
        native_path = retained_evidence_root / "maintenance/catalogue/nl_rws/official/native.parquet"
        build = partial(
            build, associations=sources.associations, checked_on=sources.checked_on, provenance=sources.provenance
        )
    if provider == "br_ana":
        from rivretrieve._internal.providers.br_ana.capture import parse_adopted_telemetry_evidence, read_capture_record
        from rivretrieve._internal.providers.br_ana.origins import (
            build_acquisition_provenance,
            with_observation_products,
        )
        from rivretrieve._internal.recordings import read_recording

        capture = read_capture_record(retained_evidence_root / "tests/test_data/br_ana_inventory/capture.json")
        data = retained_evidence_root / "tests/recordings/br_ana"
        recorded_path = data / "telemetry_15400000_2024-01-04_DIAS_30.recording.json"
        telemetry = parse_adopted_telemetry_evidence(
            (data / "manual-page11-acquisition.json").read_bytes(),
            (data / "manual-page11-derived.txt").read_bytes(),
            read_recording(recorded_path),
            str(recorded_path.relative_to(retained_evidence_root)),
        )
        provenance = with_observation_products(
            build_acquisition_provenance(capture),
            capture,
            generator.project_stations(read_native_table(native_path)).data,
            telemetry,
        )
        build = partial(build, provenance=provenance, telemetry=telemetry)
    if provider == "fr_hubeau":
        ledger = retained_evidence_root / "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz"
        availability = decode_availability(lzma.decompress(ledger.read_bytes()))
        from rivretrieve._internal.providers.fr_hubeau.generate_catalogue import NativeInventoryCapture

        capture = NativeInventoryCapture.model_validate_json(
            (retained_evidence_root / "maintenance/catalogue/fr_hubeau/inventory/native_capture.json").read_bytes()
        )
        build = partial(build, availability=availability, native_capture=capture)
    if provider == "fr_hydroportail":
        from rivretrieve._internal.acquisition_provenance import (
            EvidenceReference,
            NativeTableIdentity,
            RecordingReference,
        )

        evidence = retained_evidence_root / "maintenance/catalogue/fr_hydroportail/evidence"
        receipt = json.loads((evidence / "national-tests.receipt.json").read_bytes())
        documents = []
        for name, description in (
            ("about", "HydroPortail publication and PHyC platform"),
            ("legal", "HydroPortail public access and operator; reuse licence not established"),
            ("chunk-8529.fdb00780.js", "Module 71324 emits station x/y directly as GeoJSON longitude/latitude"),
        ):
            record = json.loads((evidence / f"{name}.receipt.json").read_bytes())
            documents.append(
                EvidenceReference(
                    evidence_id=name,
                    description=description,
                    recording=RecordingReference(
                        recording_id=name,
                        repository_path=(evidence / f"{name}.body").relative_to(retained_evidence_root).as_posix(),
                        source_url=record["url"],
                        retrieved_at=datetime.fromisoformat(record["retrieved_at"]),
                        media_type=record["content_type"],
                        sha256=record["sha256"],
                    ),
                )
            )
        material = native_path.read_bytes()
        identity = NativeTableIdentity(
            repository_path=native_path.relative_to(retained_evidence_root).as_posix(),
            revision="eb2b4fcb3a38875329225b7dbe5f949216c01599",
            sha256=hashlib.sha256(material).hexdigest(),
            byte_size=len(material),
        )
        historical = decode_availability(
            lzma.decompress(
                (
                    retained_evidence_root / "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz"
                ).read_bytes()
            )
        )
        build = partial(
            build,
            historical=historical,
            receipt=receipt,
            documents=tuple(documents),
            native_identity=identity,
            native_bytes=material,
        )
    if provider == "th_thaiwater":
        build = partial(
            build,
            availability_evidence=GraphAvailabilityEvidence(
                (retained_evidence_root / THAI_AVAILABILITY_EVIDENCE_PATH).read_bytes()
            ),
        )
    if provider == "ba_fhmzbih":
        workbook_access = TypeAdapter(generator.WorkbookAccessLedger).validate_json(
            (
                retained_evidence_root / "maintenance/catalogue/ba_fhmzbih/inventory/baseline_workbook_access.json"
            ).read_bytes()
        )
        build = partial(build, workbook_access=workbook_access)
    return ProviderAdapter(
        provider_id=ProviderId(provider),
        native_path=native_path,
        generator=generator,
        main=generator.main,
        build=build,
        cases=cases,
    )


@pytest.mark.parametrize(
    "provider",
    [
        "ar_ina",
        "ar_snih",
        "at_ehyd",
        "be_wal",
        "bg_nimh",
        "ch_foen",
        "co_ideam",
        "de_bayern",
        "de_niwis",
        "de_rlp",
        "ee_est",
        "es_aca",
        "es_cedex",
        "ie_opw",
        "il_iwa",
        "is_imo",
        "it_arpae",
        "it_bolzano",
        "it_piemonte",
        "it_sir",
        "pe_senamhi",
        "se_smhi",
        "si_arso",
        "uk_ea",
    ],
)
def test_selected_source_adapter_passes_explicit_source_selection(monkeypatch, tmp_path, provider):
    from types import SimpleNamespace

    def read_sources(evidence_root, *, selection_path, input_receipt):
        assert evidence_root == tmp_path
        assert selection_path == f"maintenance/catalogue/{provider}/official/selection.json"
        assert input_receipt is receipt
        return SimpleNamespace(
            associations=(),
            checked_on=None,
            provenance=None,
            station_metadata=None,
            metadata_field_catalog=None,
        )

    receipt = object()
    generator = SimpleNamespace(
        read_catalogue_sources=read_sources, build_catalogue=lambda *args, **kwargs: None, main=lambda argv: 0
    )
    monkeypatch.setattr(__import__(__name__, fromlist=["_module"]), "_module", lambda *args: generator)
    adapter = _adapter(tmp_path, provider, (), input_receipt=receipt)
    assert adapter.native_path == tmp_path / f"maintenance/catalogue/{provider}/official/native.parquet"


def test_usgs_adapter_builds_modern_sources_with_explicit_origins(monkeypatch, tmp_path):
    from datetime import UTC
    from types import SimpleNamespace

    handoff = tmp_path / "maintenance/catalogue/usgs_nwis"
    handoff.mkdir(parents=True)
    (handoff / "retention.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "historical_sources": [
                    {
                        "consumer_directory": "maintenance/catalogue/usgs_nwis/retained-metadata",
                        "series_ids": ["retained-metadata"],
                    },
                    {
                        "consumer_directory": "maintenance/catalogue/usgs_nwis/retained-metadata-october",
                        "series_ids": ["retained-metadata-october"],
                    },
                ],
                "retained_station_ids": ["USGS-001"],
            }
        )
    )
    baseline = {"001": "USGS-001"}
    baseline_path = handoff / "baseline-monitoring-locations.json"
    baseline_path.write_text(json.dumps(baseline))
    receipt = SimpleNamespace(
        inputs=[
            SimpleNamespace(
                consumer_path="maintenance/catalogue/usgs_nwis/baseline-monitoring-locations.json",
                sha256=hashlib.sha256(baseline_path.read_bytes()).hexdigest(),
                byte_size=baseline_path.stat().st_size,
            )
        ],
        declaration_inputs=[],
    )
    native = NativeTable(pl.DataFrame({"retrieved_at": [datetime(2026, 1, 1, tzinfo=UTC)]}))
    reads = []
    seen = {}

    def read(path):
        reads.append(path)
        return [{"id": path.name}], []

    def build(features, locations, **kwargs):
        seen.update(features=features, locations=locations, **kwargs)
        return SimpleNamespace(source_native=native.data)

    generator = SimpleNamespace(
        read_modern_metadata=read,
        read_monitoring_locations=lambda path: ([{"id": "USGS-001"}], []),
        build_modern_catalogue=build,
        main=lambda argv: 0,
    )
    monkeypatch.setattr(__import__(__name__, fromlist=["_module"]), "_module", lambda *args: generator)
    from rivretrieve._internal.providers.usgs_nwis import generate_catalogue as usgs_generator

    monkeypatch.setattr(usgs_generator, "read_modern_metadata", read)
    adapter = _adapter(tmp_path, "usgs_nwis", (), input_receipt=receipt)
    origins = {"station_id": object()}
    adapter.build(native, origins)
    assert adapter.native_path == handoff / "modern-native.parquet"
    assert reads == [handoff / "modern-metadata", handoff / "retained-metadata", handoff / "retained-metadata-october"]
    assert seen == {
        "baseline_locations": baseline,
        "features": [{"id": "modern-metadata"}],
        "locations": [{"id": "USGS-001"}],
        "historical_features": [{"id": "retained-metadata"}, {"id": "retained-metadata-october"}],
        "retained_series_ids": ("retained-metadata", "retained-metadata-october"),
        "retained_locations": ("USGS-001",),
        "retrieved_at": RetrievedAt(datetime(2026, 1, 1, tzinfo=UTC)),
        "origins": origins,
    }
    baseline_path.write_text("{}")
    with pytest.raises(FatalContractError, match="differs"):
        _adapter(tmp_path, "usgs_nwis", (), input_receipt=receipt)
    with pytest.raises(FatalContractError, match="selected retained input"):
        _adapter(tmp_path, "usgs_nwis", ())


def _stations_case(provider: str) -> tuple[DeclarationCase, ...]:
    module = _module(provider, "origins")
    origins = module.MODERN_STATION_CATALOGUE_ORIGINS if provider == "usgs_nwis" else module.STATION_CATALOGUE_ORIGINS
    return (DeclarationCase("stations", origins),)


_france_origins = _module("fr_hubeau", "origins")


def _build_declarations() -> dict[ProviderId, tuple[DeclarationCase, ...]]:
    declarations: dict[ProviderId, tuple[DeclarationCase, ...]] = {}
    for provider in BUILTIN_PROVIDER_IDS:
        plugin = try_load_catalogue_plugin(provider)
        if plugin is None:
            continue
        multi = len(plugin.origins) > 1
        declarations[ProviderId(provider)] = tuple(
            DeclarationCase(key, origin_map, key if multi else None) for key, origin_map in plugin.origins.items()
        )
    for provider in (
        "ar_ina",
        "ar_snih",
        "at_ehyd",
        "au_bom",
        "ba_fhmzbih",
        "be_wal",
        "bg_nimh",
        "br_ana",
        "ca_eccc",
        "ch_foen",
        "co_ideam",
        "cz_chmi",
        "de_bayern",
        "de_niwis",
        "de_pegelonline",
        "de_rlp",
        "ee_est",
        "es_aca",
        "es_cedex",
        "fi_syke",
        "fr_hydroportail",
        "ie_opw",
        "il_iwa",
        "is_imo",
        "it_arpae",
        "it_bolzano",
        "it_piemonte",
        "it_sir",
        "lv_lvgmc",
        "nl_rws",
        "no_nve",
        "pe_senamhi",
        "pl_imgw",
        "se_smhi",
        "si_arso",
        "th_thaiwater",
        "uk_ea",
        "usgs_nwis",
        "uk_nrfa",
    ):
        declarations.setdefault(ProviderId(provider), _stations_case(provider))
    france_origins = _module("fr_hubeau", "origins")
    declarations.setdefault(
        ProviderId("fr_hubeau"),
        (
            DeclarationCase(
                "hydrometrie/referentiel/stations",
                france_origins.HYDROMETRY_STATION_CATALOGUE_ORIGINS,
                "hydrometrie/referentiel/stations",
            ),
            DeclarationCase(
                "temperature/station",
                france_origins.TEMPERATURE_STATION_CATALOGUE_ORIGINS,
                "temperature/station",
            ),
        ),
    )
    return declarations


DECLARATIONS = _build_declarations()


CASES = [(provider, case) for provider, cases in DECLARATIONS.items() for case in cases]
_PYPROJ_COORDINATE_PROVIDERS = frozenset(
    provider
    for provider, cases in DECLARATIONS.items()
    if any(
        isinstance(origin, Field) and isinstance(origin.conversion, (PyprojCrsConversion, SirMixedCoordinateConversion))
        for case in cases
        for origin in case.declarations.values()
    )
)


def test_pyproj_coordinate_provider_scope_matches_build_catalogue_conversions() -> None:
    assert (
        frozenset(
            ProviderId(provider)
            for provider in ("de_rlp", "dk_vanda", "ee_est", "es_aca", "es_cedex", "il_iwa", "it_sir", "si_arso")
        )
        == _PYPROJ_COORDINATE_PROVIDERS
    )


def _adapter_input_mark(provider: str, *additional_paths: str) -> pytest.MarkDecorator:
    plugin = try_load_catalogue_plugin(provider)
    if plugin is not None:
        scopes = (
            plugin.evidence_scopes.certification_scopes
            if plugin.evidence_scopes.uses_input_receipt and plugin.evidence_scopes.certification_scopes
            else (plugin.evidence_scopes.native_descriptor_scope,)
        )
        return pytest.mark.derived(*scopes, *additional_paths)
    paths = (
        [f"maintenance/catalogue/{provider}/official"]
        if provider
        in {
            "ar_ina",
            "ar_snih",
            "at_ehyd",
            "au_bom",
            "be_wal",
            "bg_nimh",
            "ch_foen",
            "co_ideam",
            "de_bayern",
            "de_niwis",
            "de_pegelonline",
            "de_rlp",
            "ee_est",
            "es_aca",
            "es_cedex",
            "fi_syke",
            "ie_opw",
            "il_iwa",
            "is_imo",
            "it_arpae",
            "it_bolzano",
            "it_piemonte",
            "it_sir",
            "lv_lvgmc",
            "nl_rws",
            "pe_senamhi",
            "se_smhi",
            "si_arso",
            "uk_ea",
        }
        else [f"src/rivretrieve/_internal/providers/{provider}/catalogue/native.parquet"]
    )
    if provider in {"au_bom", "fi_syke"}:
        paths.append(f"maintenance/catalogue/{provider}/official/catalogue.json")
    if provider == "usgs_nwis":
        paths = ["maintenance/catalogue/usgs_nwis"]
    if provider == "br_ana":
        paths.extend(
            (
                "tests/test_data/br_ana_inventory/capture.json",
                "tests/recordings/br_ana/manual-page11-acquisition.json",
                "tests/recordings/br_ana/manual-page11-derived.txt",
                "tests/recordings/br_ana/telemetry_15400000_2024-01-04_DIAS_30.recording.json",
            )
        )
    elif provider == "fr_hydroportail":
        paths.append("maintenance/catalogue/fr_hydroportail/evidence")
    if provider == "ba_fhmzbih":
        paths.append("maintenance/catalogue/ba_fhmzbih/inventory/baseline_workbook_access.json")
    elif provider in {"fr_hubeau", "fr_hydroportail"}:
        paths.append("maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz")
        if provider == "fr_hubeau":
            paths.append("maintenance/catalogue/fr_hubeau/inventory/native_capture.json")
    elif provider == "th_thaiwater":
        paths.append(THAI_AVAILABILITY_EVIDENCE_PATH.as_posix())
    return pytest.mark.derived(*paths, *additional_paths)


@pytest.fixture(scope="module")
def adapter(request: pytest.FixtureRequest, retained_evidence_root: Path) -> ProviderAdapter:
    plugin = try_load_catalogue_plugin(request.param)
    uses_receipt = (
        plugin.evidence_scopes.uses_input_receipt
        if plugin is not None
        else request.param
        in {
            "ar_ina",
            "ar_snih",
            "at_ehyd",
            "au_bom",
            "be_wal",
            "bg_nimh",
            "ch_foen",
            "co_ideam",
            "de_bayern",
            "de_niwis",
            "de_pegelonline",
            "de_rlp",
            "ee_est",
            "es_aca",
            "es_cedex",
            "fi_syke",
            "ie_opw",
            "il_iwa",
            "is_imo",
            "it_arpae",
            "it_bolzano",
            "it_piemonte",
            "it_sir",
            "lv_lvgmc",
            "nl_rws",
            "pe_senamhi",
            "se_smhi",
            "si_arso",
            "uk_ea",
            "usgs_nwis",
        }
    )
    receipt = request.getfixturevalue("catalogue_input_receipt") if uses_receipt else None
    return _adapter(retained_evidence_root, request.param, DECLARATIONS[request.param], input_receipt=receipt)


def _build(adapter: ProviderAdapter, native: NativeTable | None = None, origins: Mapping[str, object] | None = None):
    table = read_native_table(adapter.native_path) if native is None else native
    return adapter.build(table, adapter.origins_argument() if origins is None else origins)


def _case_frames(
    adapter: ProviderAdapter, case: DeclarationCase, native: NativeTable, stations: StationCatalog
) -> tuple[NativeTable, StationCatalog]:
    case_native = native
    if adapter.provider_id == ProviderId("br_ana"):
        case_native = adapter.generator.project_stations(native)
    if case.native_partition is not None:
        case_native = NativeTable(native.data.filter(pl.col("source_endpoint") == case.native_partition))
    station_origin = case.declarations["station_id"]
    assert isinstance(station_origin, Field)
    station_ids = case_native.data[str(station_origin.native_column)].cast(pl.String).unique()
    return case_native, stations.filter(pl.col("station_id").is_in(station_ids.implode()))


def _expected_declarations() -> dict[tuple[ProviderId, str], Mapping[str, CatalogueOrigin]]:
    def field(name: str, conversion: FieldConversion | None = None) -> Field:
        return Field(NativeColumn(name), IdentityConversion() if conversion is None else conversion)

    def authored(value: str) -> Authored:
        return Authored(AuthoredValue(value))

    def unpublished(url: str) -> NotPublished:
        return NotPublished(Evidence(url))

    def documented(url: str) -> Documented:
        return Documented(DocumentedValue("EPSG:4326"), Evidence(url))

    def withheld() -> Withheld:
        return Withheld()

    from rivretrieve._internal.providers.au_bom.origins import _GEOREFSYSTEM_TO_EPSG

    au_bom_crs = MappedCrsConversion(
        ConversionName("au_bom.georefsystem_to_epsg"),
        mapping=_GEOREFSYSTEM_TO_EPSG,
        prefix_mapping=(("MGA Zone", "EPSG:4283"), ("AMG Zone", "EPSG:4202")),
        allow_none=True,
        on_unmapped="unknown",
    )
    pe_senamhi_coord = NullableFloatConversion(ConversionName("float"), allow_none=True, allow_blank=False)
    de_pegelonline_crs = ConstantCrsConversion(
        ConversionName("pegelonline_crs_from_coordinate_presence"),
        crs="EPSG:4326",
        on_missing="unknown",
    )
    fi_syke_crs = ConstantCrsConversion(
        ConversionName("fi_syke.ertm_to_etrs89_crs"),
        crs="EPSG:4258",
        on_missing="error",
    )
    nl_rws_crs = MappedCrsConversion(
        ConversionName("nl_rws.etrs89_to_epsg4258"),
        mapping={"ETRS89": "EPSG:4258"},
        on_unmapped="error",
    )
    dk_vanda_proj = PyprojCrsConversion(
        ConversionName("utm32n_etrs89_to_wgs84"),
        source_crs="EPSG:25832",
        target_crs="EPSG:4326",
        x_column=NativeColumn("x"),
        y_column=NativeColumn("y"),
    )
    ee_est_proj = PyprojCrsConversion(
        ConversionName("lest97_epsg3301_to_wgs84"),
        source_crs="EPSG:3301",
        target_crs="EPSG:4326",
        x_column=NativeColumn("kesk_x"),
        y_column=NativeColumn("kesk_y"),
    )
    es_aca_proj = PyprojCrsConversion(
        ConversionName("etrs89_utm31n_epsg25831_to_wgs84"),
        source_crs="EPSG:25831",
        target_crs="EPSG:4326",
        x_column=NativeColumn("VALOR_UTM_X"),
        y_column=NativeColumn("VALOR_UTM_Y"),
    )
    si_arso_proj = PyprojCrsConversion(
        ConversionName("d48gk_epsg3912_to_wgs84"),
        source_crs="EPSG:3912",
        target_crs="EPSG:4326",
        x_column=NativeColumn("gky"),
        y_column=NativeColumn("gkx"),
        require_complete_pair=True,
        strict_numeric=True,
    )
    si_arso_crs = ConstantCrsConversion(
        ConversionName("d48gk_to_wgs84_crs"),
        crs="EPSG:4326",
        coordinate_columns=(NativeColumn("gky"), NativeColumn("gkx")),
        on_missing="unknown",
        require_complete_pair=True,
        strict_numeric=True,
    )
    de_rlp_proj = PyprojCrsConversion(
        ConversionName("utm32_epsg25832_to_wgs84"),
        source_crs="EPSG:25832",
        target_crs="EPSG:4326",
        x_column=NativeColumn("rechtswert"),
        y_column=NativeColumn("hochwert"),
        require_complete_pair=True,
        strict_numeric=True,
    )
    de_rlp_crs = ConstantCrsConversion(
        ConversionName("utm32_epsg25832_to_wgs84_crs"),
        crs="EPSG:4326",
        coordinate_columns=(NativeColumn("rechtswert"), NativeColumn("hochwert")),
        on_missing="unknown",
        require_complete_pair=True,
        strict_numeric=True,
    )
    es_cedex_proj = PyprojCrsConversion(
        ConversionName("etrs89_utm30n_to_wgs84"),
        source_crs="EPSG:25830",
        target_crs="EPSG:4326",
        x_column=NativeColumn("xetrs89"),
        y_column=NativeColumn("yetrs89"),
        require_complete_pair=True,
        strict_numeric=True,
    )
    es_cedex_crs = ConstantCrsConversion(
        ConversionName("etrs89_utm30n_to_wgs84_crs"),
        crs="EPSG:4326",
        coordinate_columns=(NativeColumn("xetrs89"), NativeColumn("yetrs89")),
        on_missing="unknown",
        require_complete_pair=True,
        strict_numeric=True,
    )
    il_iwa_proj = PyprojCrsConversion(
        ConversionName("itm_epsg2039_to_wgs84"),
        source_crs="EPSG:2039",
        target_crs="EPSG:4326",
        x_column=NativeColumn("itm_x"),
        y_column=NativeColumn("itm_y"),
        require_complete_pair=True,
        strict_numeric=True,
    )
    il_iwa_crs = ConstantCrsConversion(
        ConversionName("itm_epsg2039_to_wgs84_crs"),
        crs="EPSG:4326",
        coordinate_columns=(NativeColumn("itm_x"), NativeColumn("itm_y")),
        on_missing="unknown",
        require_complete_pair=True,
        strict_numeric=True,
    )

    return {
        (ProviderId("ar_ina"), "stations"): {
            "provider_id": authored("ar_ina"),
            "station_id": field("id"),
            "latitude": field("latitude"),
            "longitude": field("longitude"),
            "crs": documented("https://alerta.ina.gob.ar/a5/secciones/mapa/puntual"),
        },
        (ProviderId("at_ehyd"), "stations"): {
            "provider_id": authored("at_ehyd"),
            "station_id": field("hzbnr"),
            "latitude": field("latitude"),
            "longitude": field("longitude"),
            "crs": documented(
                "https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson"
            ),
        },
        (ProviderId("au_bom"), "stations"): {
            "provider_id": authored("au_bom"),
            "station_id": field("station_no"),
            "latitude": field("station_latitude"),
            "longitude": field("station_longitude"),
            "crs": field("station_georefsystem", au_bom_crs),
        },
        (ProviderId("br_ana"), "stations"): {
            "provider_id": authored("br_ana"),
            "station_id": field("codigoestacao"),
            "latitude": field("Latitude", FloatConversion()),
            "longitude": field("Longitude", FloatConversion()),
            "crs": withheld(),
        },
        (ProviderId("ba_fhmzbih"), "stations"): {
            "provider_id": authored("ba_fhmzbih"),
            "station_id": field("metadata_station_no"),
            "latitude": field("metadata_station_latitude", FloatConversion()),
            "longitude": field("metadata_station_longitude", FloatConversion()),
            "crs": unpublished("https://vodostaji.voda.ba/data/internet/stations/stations.json"),
        },
        (ProviderId("be_wal"), "stations"): {
            "provider_id": authored("be_wal"),
            "station_id": field("station_no"),
            "latitude": field("station_latitude", FloatConversion()),
            "longitude": field("station_longitude", FloatConversion()),
            "crs": documented(
                "https://hydrometrie.wallonie.be/services/KiWIS/KiWIS"
                "?service=kisters&type=queryServices&datasource=0&format=json"
                "&request=getStationList&returnfields=all&ca_sta=all"
            ),
        },
        (ProviderId("ar_snih"), "stations"): {
            "provider_id": authored("ar_snih"),
            "station_id": field("station_id"),
            "latitude": field("latitude", FloatConversion()),
            "longitude": field("longitude", FloatConversion()),
            "crs": documented("https://snih.hidricosargentina.gob.ar/Script/Mapa.js"),
        },
        (ProviderId("bg_nimh"), "stations"): {
            "provider_id": authored("bg_nimh"),
            "station_id": field("station_id"),
            "latitude": field("latitude", FloatConversion()),
            "longitude": field("longitude", FloatConversion()),
            "crs": documented("https://www.danubehis.org/results/BG16850_HYDRO"),
        },
        (ProviderId("it_bolzano"), "stations"): {
            "provider_id": authored("it_bolzano"),
            "station_id": field("station_id"),
            "latitude": field("latitude", FloatConversion()),
            "longitude": field("longitude", FloatConversion()),
            "crs": documented("https://geoservices.buergernetz.bz.it/services/meteo/v1/stations?coord_sys=EPSG:4326"),
        },
        (ProviderId("se_smhi"), "stations"): {
            "provider_id": authored("se_smhi"),
            "station_id": field("station_id"),
            "latitude": field("latitude", NullableFloatConversion()),
            "longitude": field("longitude", NullableFloatConversion()),
            "crs": documented("https://opendata-catalog.smhi.se/md/ba15aad9-1b42-4224-bec7-428e592bed14"),
        },
        (ProviderId("ca_eccc"), "stations"): {
            "provider_id": authored("ca_eccc"),
            "station_id": field("STATION_NUMBER"),
            "latitude": field("geometry.coordinates[1]", FloatConversion()),
            "longitude": field("geometry.coordinates[0]", FloatConversion()),
            "crs": documented("https://api.weather.gc.ca/collections/hydrometric-stations?f=json"),
        },
        (ProviderId("pe_senamhi"), "stations"): {
            "provider_id": authored("pe_senamhi"),
            "station_id": field("stationId"),
            "latitude": field("latitude", pe_senamhi_coord),
            "longitude": field("longitude", pe_senamhi_coord),
            "crs": withheld(),
        },
        (ProviderId("ch_foen"), "stations"): {
            "provider_id": authored("ch_foen"),
            "station_id": field("no"),
            "latitude": field("latitude"),
            "longitude": field("longitude"),
            "crs": documented("https://data.bafu.admin.ch/dataproduct-water-observations"),
        },
        (ProviderId("cl_dga"), "stations"): {
            "provider_id": authored("cl_dga"),
            "station_id": field("CODIGO ESTACION"),
            "latitude": field("LAT", ChileUnsignedDmsConversion()),
            "longitude": field("LONG", ChileUnsignedDmsConversion()),
            "crs": withheld(),
        },
        (ProviderId("co_ideam"), "stations"): {
            "provider_id": authored("co_ideam"),
            "station_id": field("Codigo"),
            "latitude": field("Latitud", FloatConversion()),
            "longitude": field("Longitud", FloatConversion()),
            "crs": withheld(),
        },
        (ProviderId("cz_chmi"), "stations"): {
            "provider_id": authored("cz_chmi"),
            "station_id": field("objID"),
            "latitude": field("GEOGR1", FloatConversion()),
            "longitude": field("GEOGR2", FloatConversion()),
            "crs": unpublished("https://opendata.chmi.cz/hydrology/read_me/Popis_kodu_historical.pdf"),
        },
        (ProviderId("de_bayern"), "stations"): {
            "provider_id": authored("de_bayern"),
            "station_id": field("station_id"),
            "latitude": field("latitude", FloatConversion()),
            "longitude": field("longitude", FloatConversion()),
            "crs": unpublished("https://www.gkd.bayern.de/de/fluesse/abfluss"),
        },
        (ProviderId("de_niwis"), "stations"): {
            "provider_id": authored("de_niwis"),
            "station_id": field("station_id"),
            "latitude": field("breite", NullableFloatConversion()),
            "longitude": field("laenge", NullableFloatConversion()),
            "crs": unpublished("https://niwis-online.de/api/redaktion/215"),
        },
        (ProviderId("de_pegelonline"), "stations"): {
            "provider_id": authored("de_pegelonline"),
            "station_id": field("uuid"),
            "latitude": field("latitude"),
            "longitude": field("longitude"),
            "crs": field("latitude", de_pegelonline_crs),
        },
        (ProviderId("de_rlp"), "stations"): {
            "provider_id": authored("de_rlp"),
            "station_id": field("station_id"),
            "latitude": field("hochwert", de_rlp_proj),
            "longitude": field("rechtswert", de_rlp_proj),
            "crs": field("rechtswert", de_rlp_crs),
        },
        (ProviderId("fi_syke"), "stations"): {
            "provider_id": authored("fi_syke"),
            "station_id": field("Paikka_Id"),
            "latitude": field("latitude_etrs89"),
            "longitude": field("longitude_etrs89"),
            "crs": field("KoordErTmIta", fi_syke_crs),
        },
        (ProviderId("fr_hubeau"), "hydrometrie/referentiel/stations"): {
            "provider_id": authored("fr_hubeau"),
            "station_id": field("code_station"),
            "latitude": field("latitude_station", HydrometryCoordinateConversion()),
            "longitude": field("longitude_station", HydrometryCoordinateConversion()),
            "crs": documented(
                "https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations?code_station=1011000101&format=geojson"
            ),
        },
        (ProviderId("fr_hydroportail"), "stations"): {
            "provider_id": authored("fr_hydroportail"),
            "station_id": field("bookmarkCode"),
            "latitude": field("y"),
            "longitude": field("x"),
            "crs": documented("https://hydro.eaufrance.fr/build/8529.fdb00780.js"),
        },
        (ProviderId("ie_opw"), "stations"): {
            "provider_id": authored("ie_opw"),
            "station_id": field("station_no"),
            "latitude": field("station_latitude", FloatConversion()),
            "longitude": field("station_longitude", FloatConversion()),
            "crs": documented("https://waterlevel.ie/geojson/"),
        },
        (ProviderId("is_imo"), "stations"): {
            "provider_id": authored("is_imo"),
            "station_id": field("station_no"),
            "latitude": field("station_latitude"),
            "longitude": field("station_longitude"),
            "crs": documented("https://vedurstofa.wiskiweb.kisters.cloud/config/config.json"),
        },
        (ProviderId("uk_ea"), "stations"): {
            "provider_id": authored("uk_ea"),
            "station_id": field("notation"),
            "latitude": field("lat"),
            "longitude": field("long"),
            "crs": unpublished("https://environment.data.gov.uk/hydrology/doc/reference"),
        },
        (ProviderId("fr_hubeau"), "temperature/station"): {
            "provider_id": authored("fr_hubeau"),
            "station_id": field("code_station"),
            "latitude": field("latitude", FloatConversion()),
            "longitude": field("longitude", FloatConversion()),
            "crs": documented("https://hubeau.eaufrance.fr/api/v1/temperature/station?size=2000&format=json"),
        },
        (ProviderId("lt_lhmt"), "stations"): {
            "provider_id": authored("lt_lhmt"),
            "station_id": field("code"),
            "latitude": field("coordinates", StructMemberConversion()),
            "longitude": field("coordinates", StructMemberConversion()),
            "crs": documented("https://api.meteo.lt/"),
        },
        (ProviderId("lv_lvgmc"), "stations"): {
            "provider_id": authored("lv_lvgmc"),
            "station_id": field("STATION_ID"),
            "latitude": field("GEOGR2"),
            "longitude": field("GEOGR1"),
            "crs": documented(
                "https://data.gov.lv/dati/lv/dataset/hidrometeorologiskie-noverojumi/resource/93fd5e2c-20c4-496e-a920-ff29bda20383"
            ),
        },
        (ProviderId("nl_rws"), "stations"): {
            "provider_id": authored("nl_rws"),
            "station_id": field("Code"),
            "latitude": field("Lat"),
            "longitude": field("Lon"),
            "crs": field("Coordinatenstelsel", nl_rws_crs),
        },
        (ProviderId("uk_nrfa"), "stations"): {
            "provider_id": authored("uk_nrfa"),
            "station_id": field("station_id"),
            "latitude": field("latitude"),
            "longitude": field("longitude"),
            "crs": documented(
                "https://github.com/RivRetrieve/verification-evidence/blob/fd15877bab32fe6bdd20e60dce3cccaf6e0014a2/inventory/collections.json"
            ),
        },
        (ProviderId("no_nve"), "stations"): {
            "provider_id": authored("no_nve"),
            "station_id": field("stationId"),
            "latitude": field("latitude", FloatConversion()),
            "longitude": field("longitude", FloatConversion()),
            "crs": unpublished("https://hydapi.nve.no/swagger/v1/swagger.json"),
        },
        (ProviderId("dk_vanda"), "stations"): {
            "provider_id": authored("dk_vanda"),
            "station_id": field("stationId"),
            "latitude": field("y", dk_vanda_proj),
            "longitude": field("x", dk_vanda_proj),
            "crs": documented("https://vandah.miljoeportal.dk/api/stations"),
        },
        (ProviderId("ee_est"), "stations"): {
            "provider_id": authored("ee_est"),
            "station_id": field("kkr_kood"),
            "latitude": field("kesk_y", ee_est_proj),
            "longitude": field("kesk_x", ee_est_proj),
            "crs": documented("https://keskkonnaandmed.envir.ee/f_seirejaamad"),
        },
        (ProviderId("es_aca"), "stations"): {
            "provider_id": authored("es_aca"),
            "station_id": field("COD_ESTACION_USR"),
            "latitude": field("VALOR_UTM_Y", es_aca_proj),
            "longitude": field("VALOR_UTM_X", es_aca_proj),
            "crs": documented("https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=2.0.0"),
        },
        (ProviderId("es_cedex"), "stations"): {
            "provider_id": authored("es_cedex"),
            "station_id": field("station_id"),
            "latitude": field("yetrs89", es_cedex_proj),
            "longitude": field("xetrs89", es_cedex_proj),
            "crs": field("xetrs89", es_cedex_crs),
        },
        (ProviderId("il_iwa"), "stations"): {
            "provider_id": authored("il_iwa"),
            "station_id": field("station_id"),
            "latitude": field("itm_y", il_iwa_proj),
            "longitude": field("itm_x", il_iwa_proj),
            "crs": field("itm_x", il_iwa_crs),
        },
        (ProviderId("it_arpae"), "stations"): {
            "provider_id": authored("it_arpae"),
            "station_id": field("station_id"),
            "latitude": field("latitude"),
            "longitude": field("longitude"),
            "crs": documented("https://apps.arpae.it/REST/meteo_opendata_stazioni"),
        },
        (ProviderId("it_piemonte"), "stations"): {
            "provider_id": authored("it_piemonte"),
            "station_id": field("station_id"),
            "latitude": field("latitude"),
            "longitude": field("longitude"),
            "crs": documented("https://utility.arpa.piemonte.it/meteoidro/stazione_idrologica/"),
        },
        (ProviderId("it_sir"), "stations"): {
            "provider_id": authored("it_sir"),
            "station_id": field("station_id"),
            "latitude": field("wfs_y_epsg3003", SirMixedCoordinateConversion()),
            "longitude": field("wfs_x_epsg3003", SirMixedCoordinateConversion()),
            "crs": field("wfs_x_epsg3003", SirMixedCrsConversion()),
        },
        (ProviderId("pl_imgw"), "stations"): {
            "provider_id": authored("pl_imgw"),
            "station_id": field("gauge_id"),
            "latitude": field("latitude", FloatConversion()),
            "longitude": field("longitude", FloatConversion()),
            "crs": withheld(),
        },
        (ProviderId("si_arso"), "stations"): {
            "provider_id": authored("si_arso"),
            "station_id": field("sifra"),
            "latitude": field("gkx", si_arso_proj),
            "longitude": field("gky", si_arso_proj),
            "crs": field("gky", si_arso_crs),
        },
        (ProviderId("th_thaiwater"), "stations"): {
            "provider_id": authored("th_thaiwater"),
            "station_id": field("station.id"),
            "latitude": field("station.tele_station_lat", FloatConversion()),
            "longitude": field("station.tele_station_long", FloatConversion()),
            "crs": unpublished(
                "https://standard.thaiwater.net/docs/การจัดทำมาตรฐานน้ำ-ระยะ/ข้อมูลอ้างอิง-ข้อมูลอ้า/การระบุพิกัดตำแหน่ง/"
            ),
        },
        (ProviderId("usgs_nwis"), "stations"): {
            "provider_id": authored("usgs_nwis"),
            "station_id": field("station_id"),
            "latitude": field("latitude"),
            "longitude": field("longitude"),
            "crs": field("crs"),
        },
    }


def test_provider_declarations_preserve_reviewed_identity_and_coordinate_fields() -> None:
    discovery._ensure_default_providers_registered()
    registered = frozenset(ProviderId(value) for value in discovery._registry.list_provider_ids())

    assert frozenset(DECLARATIONS) == ORIGIN_GATE_ENROLLED_PROVIDERS
    assert registered == ORIGIN_GATE_ENROLLED_PROVIDERS
    assert {(provider, case.identity): case.declarations for provider, case in CASES} == _expected_declarations()
    assert all(tuple(case.declarations) == SCHEMA_COLUMNS for _, case in CASES)


@pytest.mark.parametrize(
    ("adapter", "case"),
    [pytest.param(provider, case, marks=_adapter_input_mark(provider)) for provider, case in CASES],
    ids=[f"{provider}-{case.identity}" for provider, case in CASES],
    indirect=["adapter"],
)
def test_each_provider_build_enforces_the_origin_gate(adapter: ProviderAdapter, case: DeclarationCase) -> None:
    declarations = dict(case.declarations)
    del declarations["station_id"]
    origins = adapter.origins_argument({case.identity: declarations})

    with pytest.raises(FatalContractError) as caught:
        _build(adapter, origins=origins)

    assert {issue.code for issue in caught.value.issues} == {
        "catalogue_origin.unresolvable_alignment_key",
        "catalogue_origin.undeclared_column",
    }
    assert all(issue.provider_id == adapter.provider_id for issue in caught.value.issues)
    assert all(issue.details == {"canonical_column": "station_id"} for issue in caught.value.issues)


def _receipts(retained_evidence_root: Path) -> list[dict[str, object]]:
    value = json.loads((retained_evidence_root / RECEIPTS_PATH).read_text(encoding="utf-8"))
    assert isinstance(value, list)
    return value


RECEIPT_KEYS = {
    "provider_id",
    "declaration_map",
    "canonical_column",
    "evidence_url",
    "requested_url",
    "final_url",
    "http_status",
    "status_record",
    "retrieved_at",
    "sha256",
    "digest_method",
    "capture_path",
    "attestation_identity",
}


def _not_published_keys() -> set[tuple[str, str, str, str]]:
    return {
        (str(provider), case.identity, column, str(origin.evidence))
        for provider, case in CASES
        for column, origin in case.declarations.items()
        if isinstance(origin, NotPublished)
    }


@pytest.mark.derived("tests/test_data/catalogue_origin_evidence_receipts.json")
def test_receipt_discovery_schema_order_urls_and_statuses_fail_closed(retained_evidence_root: Path) -> None:
    receipts = _receipts(retained_evidence_root)
    keys = {
        (row["provider_id"], row["declaration_map"], row["canonical_column"], row["evidence_url"]) for row in receipts
    }

    def sort_key(row: dict[str, object]) -> tuple[object, object, object, object]:
        return (row["provider_id"], row["declaration_map"], row["canonical_column"], row["evidence_url"])

    retired_poland_geometry_evidence = {("pl_imgw", "stations", "crs", "https://danepubliczne.imgw.pl/pl/apiinfo")}
    retired_swiss_geometry_evidence = {("ch_foen", "stations", "crs", "https://api.existenz.ch/#hydro")}
    retired_dws_geometry_evidence = {
        (
            "za_dws",
            "stations",
            "crs",
            "https://www.dws.gov.za/hydrology/Verified/dwafapp2_wma/WMA1_Limpopo-Olifants_River.pdf",
        )
    }
    in_progress_port_evidence = {
        ("ie_epa", "stations", "crs", "https://epawebapp.epa.ie/Hydronet/output/internet/stations/stations.json"),
    }
    assert (
        keys
        == _not_published_keys()
        | retired_poland_geometry_evidence
        | retired_swiss_geometry_evidence
        | retired_dws_geometry_evidence
        | in_progress_port_evidence
    )
    assert receipts == sorted(receipts, key=sort_key)
    assert all(set(row) == RECEIPT_KEYS for row in receipts)
    assert all(isinstance(row["attestation_identity"], str) and row["attestation_identity"] for row in receipts)
    for row in receipts:
        for name in ("evidence_url", "requested_url"):
            parsed = urlparse(str(row[name]))
            assert parsed.scheme in {"http", "https"} and parsed.netloc
        if row["final_url"] is not None:
            parsed = urlparse(str(row["final_url"]))
            assert parsed.scheme in {"http", "https"} and parsed.netloc
        if row["status_record"] == "recorded":
            assert isinstance(row["http_status"], int) and 200 <= row["http_status"] < 300
        else:
            assert row["status_record"] == "not_recorded"
            assert row["http_status"] is None
    unrecorded = {row["provider_id"] for row in receipts if row["status_record"] == "not_recorded"}
    assert unrecorded == {"ba_fhmzbih", "pl_imgw", "th_thaiwater"}
    local = {row["provider_id"] for row in receipts if row["capture_path"] is not None}
    assert local == {
        "ba_fhmzbih",
        "ch_foen",
        "cz_chmi",
        "de_bayern",
        "de_niwis",
        "ie_epa",
        "no_nve",
        "pl_imgw",
        "th_thaiwater",
        "uk_ea",
    }
    assert [row["provider_id"] for row in receipts if row["capture_path"] is None] == ["za_dws"]


@pytest.mark.parametrize(
    "provider",
    [
        pytest.param(
            "ba_fhmzbih",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
                "tests/test_data/ba_fhmzbih_crs_evidence_stations.json",
            ),
        ),
        pytest.param(
            "ch_foen",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
                "tests/test_data/ch_foen_api_docs.html",
            ),
        ),
        pytest.param(
            "cz_chmi",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
                "tests/test_data/cz_chmi_popis_kodu_historical.pdf",
            ),
        ),
        pytest.param(
            "de_bayern",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
                "tests/test_data/de_bayern_crs_evidence_fluesse_abfluss.html",
            ),
        ),
        pytest.param(
            "de_niwis",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
                "tests/test_data/de_niwis_crs_evidence_api_docs_215.json",
            ),
        ),
        pytest.param(
            "no_nve",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
                "tests/test_data/no_nve_swagger.json",
            ),
        ),
        pytest.param(
            "pl_imgw",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
                "tests/test_data/pl_imgw_apiinfo.html",
            ),
        ),
        pytest.param(
            "th_thaiwater",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
                "tests/test_data/th_thaiwater_coordinate_standard.html",
            ),
        ),
        pytest.param(
            "uk_ea",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
                "tests/test_data/uk_ea_crs_evidence_hydrology_reference.html",
            ),
        ),
        pytest.param(
            "za_dws",
            marks=pytest.mark.governing(
                "tests/test_data/catalogue_origin_evidence_receipts.json",
            ),
        ),
    ],
)
def test_receipt_capture_digest(retained_evidence_root: Path, provider: str) -> None:
    receipts = [row for row in _receipts(retained_evidence_root) if row["provider_id"] == provider]
    assert receipts
    for receipt in receipts:
        capture_path = receipt["capture_path"]
        if capture_path is None:
            assert receipt["provider_id"] == "za_dws"
            continue
        path = retained_evidence_root / str(capture_path)
        assert path.is_relative_to(retained_evidence_root / "tests/test_data")
        assert path.is_file()
        payload = path.read_bytes()
        if receipt["digest_method"] == "raw":
            digest_payload = payload
        else:
            assert receipt["digest_method"] == (
                'json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")'
            )
            digest_payload = json.dumps(
                json.loads(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        assert hashlib.sha256(digest_payload).hexdigest() == receipt["sha256"]


@pytest.mark.derived("tests/test_data/catalogue_origin_evidence_receipts.json")
def test_receipt_provider_specific_url_bindings_and_attested_exceptions(retained_evidence_root: Path) -> None:
    rows = {row["provider_id"]: row for row in _receipts(retained_evidence_root)}
    assert rows["ch_foen"]["requested_url"] == rows["ch_foen"]["final_url"] == "https://api.existenz.ch/"
    assert rows["ch_foen"]["evidence_url"] == "https://api.existenz.ch/#hydro"
    assert rows["cz_chmi"]["evidence_url"] == rows["cz_chmi"]["requested_url"] == rows["cz_chmi"]["final_url"]
    assert rows["de_bayern"]["evidence_url"] == rows["de_bayern"]["requested_url"] == rows["de_bayern"]["final_url"]
    assert rows["de_niwis"]["evidence_url"] == rows["de_niwis"]["requested_url"] == rows["de_niwis"]["final_url"]
    assert rows["ie_epa"]["evidence_url"] == rows["ie_epa"]["requested_url"] == rows["ie_epa"]["final_url"]
    assert rows["th_thaiwater"]["evidence_url"] == rows["th_thaiwater"]["final_url"]
    assert rows["uk_ea"]["evidence_url"] == rows["uk_ea"]["requested_url"] == rows["uk_ea"]["final_url"]
    dws = rows["za_dws"]
    assert dws["evidence_url"] != dws["requested_url"] == dws["final_url"]
    assert "web.archive.org/web/20251122081546id_/" in str(dws["requested_url"])


EXPECTED_CRS_COUNTS = {
    (ProviderId("ar_ina"), "stations"): (829, "EPSG:4326"),
    (ProviderId("ar_snih"), "stations"): (778, "EPSG:4326"),
    (ProviderId("at_ehyd"), "stations"): (746, "EPSG:4326"),
    (ProviderId("ba_fhmzbih"), "stations"): (60, "unknown"),
    (ProviderId("be_wal"), "stations"): (338, "EPSG:4326"),
    (ProviderId("bg_nimh"), "stations"): (68, "EPSG:4326"),
    (ProviderId("ca_eccc"), "stations"): (8_057, "EPSG:4326"),
    (ProviderId("cz_chmi"), "stations"): (831, "unknown"),
    (ProviderId("de_bayern"), "stations"): (593, "unknown"),
    (ProviderId("de_niwis"), "stations"): (395, "unknown"),
    (ProviderId("dk_vanda"), "stations"): (1_565, "EPSG:4326"),
    (ProviderId("ee_est"), "stations"): (60, "EPSG:4326"),
    (ProviderId("es_aca"), "stations"): (91, "EPSG:4326"),
    # Native publication inventories acquired 2026-09-21.
    (ProviderId("fr_hubeau"), "hydrometrie/referentiel/stations"): (6_475, "EPSG:4326"),
    (ProviderId("fr_hubeau"), "temperature/station"): (872, "EPSG:4326"),
    (ProviderId("fr_hydroportail"), "stations"): (6_409, "EPSG:4326"),
    (ProviderId("ie_opw"), "stations"): (385, "EPSG:4326"),
    (ProviderId("is_imo"), "stations"): (67, "EPSG:4326"),
    (ProviderId("it_arpae"), "stations"): (380, "EPSG:4326"),
    (ProviderId("it_bolzano"), "stations"): (55, "EPSG:4326"),
    (ProviderId("it_piemonte"), "stations"): (144, "EPSG:4326"),
    (ProviderId("lt_lhmt"), "stations"): (97, "EPSG:4326"),
    (ProviderId("lv_lvgmc"), "stations"): (74, "EPSG:4326"),
    (ProviderId("se_smhi"), "stations"): (878, "EPSG:4326"),
    (ProviderId("uk_ea"), "stations"): (2_984, "unknown"),
    (ProviderId("uk_nrfa"), "stations"): (1_604, "EPSG:4326"),
    (ProviderId("no_nve"), "stations"): (4_902, "unknown"),
    (ProviderId("pl_imgw"), "stations"): (1_301, "unknown"),
    (ProviderId("th_thaiwater"), "stations"): (825, "unknown"),
}


@pytest.mark.derived("src/rivretrieve/_internal/providers/fr_hubeau/catalogue/native.parquet")
def test_france_provider_owned_converter_refuses_a_swapped_existing_native_column(retained_evidence_root: Path) -> None:
    adapter = _adapter(retained_evidence_root, "fr_hubeau", DECLARATIONS[ProviderId("fr_hubeau")])
    native = read_native_table(adapter.native_path)
    contradicted = dict(_france_origins.HYDROMETRY_STATION_CATALOGUE_ORIGINS)
    contradicted["latitude"] = Field(NativeColumn("longitude_station"), HydrometryCoordinateConversion())
    origins = adapter.origins_argument({"hydrometrie/referentiel/stations": contradicted})

    with pytest.raises(FatalContractError, match="cannot undergo fr_hubeau.projection_31_axis_correction"):
        _build(adapter, native, origins)


def _assert_reviewed_crs(
    adapter: ProviderAdapter,
    case: DeclarationCase,
    case_native: NativeTable,
    stations: StationCatalog,
) -> None:
    origin = case.declarations["crs"]

    assert not case_native.data.is_empty() and not stations.is_empty()
    assert stations["crs"].null_count() == 0
    if adapter.provider_id == ProviderId("ch_foen"):
        assert isinstance(origin, Documented)
        assert origin.value == "EPSG:4326"
        assert stations["crs"].unique().to_list() == ["EPSG:4326"]
        expected = case_native.data.select(pl.col("no").alias("station_id"), "latitude", "longitude").sort("station_id")
        pl_testing.assert_frame_equal(
            stations.select("station_id", "latitude", "longitude").sort("station_id"),
            expected,
            check_exact=True,
        )
    elif isinstance(origin, NotPublished):
        expected_count, expected_value = EXPECTED_CRS_COUNTS[(adapter.provider_id, case.identity)]
        assert stations.height == expected_count
        assert stations["crs"].unique().to_list() == [expected_value]
    elif isinstance(origin, Documented):
        expected_count, expected_value = EXPECTED_CRS_COUNTS[(adapter.provider_id, case.identity)]
        assert stations.height == expected_count
        assert expected_value == origin.value
        assert stations["crs"].unique().to_list() == [origin.value]
        assert "unknown" not in stations["crs"].unique().to_list()
    elif isinstance(origin, Withheld):
        assert adapter.provider_id in {
            ProviderId("pl_imgw"),
            ProviderId("br_ana"),
            ProviderId("cl_dga"),
            ProviderId("co_ideam"),
            ProviderId("pe_senamhi"),
        }
        assert origin.reason == "acquisition_not_established"
        assert stations["crs"].unique().to_list() == ["unknown"]
        if adapter.provider_id == ProviderId("co_ideam"):
            assert stations.height == 1_372
    elif adapter.provider_id == ProviderId("au_bom"):
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "station_georefsystem"
    elif adapter.provider_id == ProviderId("fi_syke"):
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "KoordErTmIta"
        assert stations["crs"].unique().to_list() == ["EPSG:4258"]
    elif adapter.provider_id == ProviderId("de_pegelonline"):
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "latitude"
        assert stations.height == 764
        assert stations.filter(pl.col("crs") == "EPSG:4326").height == 711
        assert stations.filter(pl.col("crs") == "unknown").height == 53
        expected_crs = [
            "EPSG:4326" if val is not None else "unknown" for val in case_native.data.sort("uuid")["latitude"].to_list()
        ]
        assert stations.sort("station_id")["crs"].to_list() == expected_crs
    elif adapter.provider_id == ProviderId("nl_rws"):
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "Coordinatenstelsel"
        assert stations["crs"].unique().to_list() == ["EPSG:4258"]
    elif adapter.provider_id == ProviderId("de_rlp"):
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "rechtswert"
        assert stations.height == 138
        assert stations.filter(pl.col("crs") == "EPSG:4326").height == 138
        expected_crs = [
            "EPSG:4326" if val is not None else "unknown"
            for val in case_native.data.sort("station_id")["rechtswert"].to_list()
        ]
        assert stations.sort("station_id")["crs"].to_list() == expected_crs
    elif adapter.provider_id == ProviderId("es_cedex"):
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "xetrs89"
        assert stations.height == 1_508
        assert stations["crs"].unique().to_list() == ["EPSG:4326"]
    elif adapter.provider_id == ProviderId("il_iwa"):
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "itm_x"
        assert stations.height == 459
        assert stations.filter(pl.col("crs") == "EPSG:4326").height == 458
        assert stations.filter(pl.col("crs") == "unknown").height == 1
        expected_crs = [
            "EPSG:4326" if val is not None else "unknown"
            for val in case_native.data.sort("station_id")["itm_x"].to_list()
        ]
        assert stations.sort("station_id")["crs"].to_list() == expected_crs
    elif adapter.provider_id == ProviderId("si_arso"):
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "gky"
        assert stations.height == 619
        assert stations.filter(pl.col("crs") == "EPSG:4326").height == 612
        assert stations.filter(pl.col("crs") == "unknown").height == 7
        expected_crs = [
            "EPSG:4326" if val is not None else "unknown" for val in case_native.data.sort("sifra")["gky"].to_list()
        ]
        assert stations.sort("station_id")["crs"].to_list() == expected_crs
    elif adapter.provider_id == ProviderId("it_sir"):
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "wfs_x_epsg3003"
        assert stations.height == 223
        assert stations.filter(pl.col("crs") == "EPSG:4326").height == 220
        assert stations.filter(pl.col("crs") == "unknown").height == 3
        assert sorted(stations.filter(pl.col("crs") == "unknown")["station_id"].to_list()) == [
            "TOS10004750",
            "TOS10005700",
            "TOS10005710",
        ]
    else:
        assert adapter.provider_id == ProviderId("usgs_nwis")
        assert isinstance(origin, Field)
        assert str(origin.native_column) == "crs"
        expected = case_native.data.select("station_id", "crs").sort("station_id")
        pl_testing.assert_frame_equal(stations.select("station_id", "crs").sort("station_id"), expected)


def _normalized_built_at(payload: bytes) -> bytes:
    parsed = json.loads(payload)
    if not isinstance(parsed, dict) or "built_at" not in parsed:
        return payload
    value = parsed["built_at"]
    assert isinstance(value, str)
    datetime.fromisoformat(value.replace("Z", "+00:00"))
    pattern = rb'("built_at"\s*:\s*")[^"]*(")'
    replaced, count = re.subn(pattern, rb"\g<1>2000-01-01T00:00:00Z\g<2>", payload, count=1)
    assert count == 1
    return replaced


def _catalogue_recording_paths(provider: str, *, scopes: tuple[str, ...] = ()) -> tuple[str, ...]:
    """Declare recordings through explicit retained scopes without opening their bodies."""
    header = json.loads(
        (ROOT / "src/rivretrieve/_internal/providers" / provider / "catalogue/provenance.json").read_text()
    )
    origins = _module(provider, "origins") if provider in ORIGIN_GATE_ENROLLED_PROVIDERS else None
    declared_support = (
        {path for paths in origins.CATALOGUE_SUPPORTING_INPUTS.values() for path in paths}
        if origins is not None
        else set()
    )
    return tuple(
        sorted(
            {
                evidence["recording"]["repository_path"]
                for source in header["source_records"]
                for evidence in source["evidence"]
                if not any(evidence["recording"]["repository_path"].startswith(scope + "/") for scope in scopes)
            }
            | {path for path in declared_support if not any(path.startswith(scope + "/") for scope in scopes)}
            | ({f"maintenance/catalogue/{provider}/station_metadata.json"} if origins is not None else set())
            | set(scopes)
        )
    )


def test_recording_requirement_scopes_preserve_uncovered_paths(tmp_path, monkeypatch):
    monkeypatch.setitem(_catalogue_recording_paths.__globals__, "ROOT", tmp_path)
    header = tmp_path / "src/rivretrieve/_internal/providers/synthetic/catalogue/provenance.json"
    header.parent.mkdir(parents=True)
    header.write_text(
        json.dumps(
            {
                "source_records": [
                    {
                        "evidence": [
                            {"recording": {"repository_path": path}}
                            for path in (
                                "evidence/selected/a",
                                "evidence/selected/b",
                                "evidence/selected-other/c",
                                "other/d",
                            )
                        ]
                    }
                ]
            }
        )
    )
    assert _catalogue_recording_paths("synthetic", scopes=("evidence/selected",)) == (
        "evidence/selected",
        "evidence/selected-other/c",
        "other/d",
    )


def _plugin_rebuild_params() -> list[object]:
    params: list[object] = []
    for provider in BUILTIN_PROVIDER_IDS:
        plugin = try_load_catalogue_plugin(provider)
        if plugin is None:
            continue
        scopes = list(plugin.evidence_scopes.certification_scopes)
        if not plugin.evidence_scopes.uses_input_receipt:
            scopes = list(dict.fromkeys([*_catalogue_recording_paths(provider), *scopes]))
        else:
            scopes = list(dict.fromkeys(scopes))
        kwargs: dict[str, object] = {}
        if plugin.evidence_scopes.full_verification:
            kwargs["full_verification"] = plugin.evidence_scopes.full_verification
        params.append(pytest.param(provider, marks=pytest.mark.governing(*scopes, **kwargs)))
    return params


@pytest.mark.parametrize(
    "adapter",
    [
        *_plugin_rebuild_params(),
        pytest.param(
            "au_bom",
            marks=pytest.mark.governing(
                "maintenance/catalogue/au_bom/official",
                "maintenance/catalogue/au_bom/official/catalogue.json",
                "maintenance/catalogue/au_bom/station_metadata.json",
            ),
        ),
        pytest.param(
            "fi_syke",
            marks=pytest.mark.governing(
                "maintenance/catalogue/fi_syke/official",
                "maintenance/catalogue/fi_syke/official/catalogue.json",
                "maintenance/catalogue/fi_syke/station_metadata.json",
            ),
        ),
        pytest.param(
            "ba_fhmzbih",
            marks=pytest.mark.governing(
                "maintenance/catalogue/ba_fhmzbih/inventory/baseline_workbook_access.json",
                *_catalogue_recording_paths("ba_fhmzbih"),
                "src/rivretrieve/_internal/providers/ba_fhmzbih/catalogue/native.parquet",
                "tests/test_data/ba_fhmzbih_4024_H_1Y.recording.json",
                "tests/test_data/ba_fhmzbih_4024_Q_1Y.recording.json",
                "tests/test_data/ba_fhmzbih_4110_Tvode_1Y.recording.json",
                "tests/test_data/ba_fhmzbih_metadata_index.recording.json",
                "tests/test_data/ba_fhmzbih_terms_absence.html",
                full_verification=("ba_fhmzbih",),
            ),
        ),
        pytest.param(
            "br_ana",
            marks=pytest.mark.governing(
                *_catalogue_recording_paths(
                    "br_ana", scopes=("tests/test_data/br_ana_inventory", "tests/recordings/br_ana")
                ),
                "src/rivretrieve/_internal/providers/br_ana/catalogue/native.parquet",
                "tests/test_data/br_ana_inventory/capture.json",
                "tests/recordings/br_ana",
            ),
        ),
        pytest.param(
            "ca_eccc",
            marks=pytest.mark.governing(
                *_catalogue_recording_paths("ca_eccc"),
                "src/rivretrieve/_internal/providers/ca_eccc/catalogue/native.parquet",
                "tests/test_data/ca_eccc_terms_citation.html",
                "tests/test_data/ca_eccc_terms_licence.html",
            ),
        ),
        pytest.param(
            "pe_senamhi",
            marks=pytest.mark.governing(
                "maintenance/catalogue/pe_senamhi/official",
                "maintenance/catalogue/pe_senamhi/official/selection.json",
                "maintenance/catalogue/pe_senamhi/station_metadata.json",
            ),
        ),
        pytest.param(
            "at_ehyd",
            marks=pytest.mark.governing(
                "maintenance/catalogue/at_ehyd/official",
                "maintenance/catalogue/at_ehyd/official/selection.json",
                "maintenance/catalogue/at_ehyd/station_metadata.json",
            ),
        ),
        pytest.param(
            "be_wal",
            marks=pytest.mark.governing(
                "maintenance/catalogue/be_wal/official",
                "maintenance/catalogue/be_wal/official/selection.json",
                "maintenance/catalogue/be_wal/station_metadata.json",
            ),
        ),
        pytest.param(
            "ar_snih",
            marks=pytest.mark.governing(
                "maintenance/catalogue/ar_snih/official",
                "maintenance/catalogue/ar_snih/official/selection.json",
                "maintenance/catalogue/ar_snih/station_metadata.json",
            ),
        ),
        pytest.param(
            "bg_nimh",
            marks=pytest.mark.governing(
                "maintenance/catalogue/bg_nimh/official",
                "maintenance/catalogue/bg_nimh/official/selection.json",
                "maintenance/catalogue/bg_nimh/station_metadata.json",
            ),
        ),
        pytest.param(
            "de_niwis",
            marks=pytest.mark.governing(
                "maintenance/catalogue/de_niwis/official",
                "maintenance/catalogue/de_niwis/official/selection.json",
                "maintenance/catalogue/de_niwis/station_metadata.json",
            ),
        ),
        pytest.param(
            "it_bolzano",
            marks=pytest.mark.governing(
                "maintenance/catalogue/it_bolzano/official",
                "maintenance/catalogue/it_bolzano/official/selection.json",
                "maintenance/catalogue/it_bolzano/station_metadata.json",
            ),
        ),
        pytest.param(
            "de_bayern",
            marks=pytest.mark.governing(
                "maintenance/catalogue/de_bayern/official",
                "maintenance/catalogue/de_bayern/official/selection.json",
                "maintenance/catalogue/de_bayern/station_metadata.json",
            ),
        ),
        pytest.param(
            "ee_est",
            marks=pytest.mark.governing(
                "maintenance/catalogue/ee_est/official",
                "maintenance/catalogue/ee_est/official/selection.json",
                "maintenance/catalogue/ee_est/station_metadata.json",
            ),
        ),
        pytest.param(
            "es_cedex",
            marks=pytest.mark.governing(
                "maintenance/catalogue/es_cedex/official",
                "maintenance/catalogue/es_cedex/official/selection.json",
                "maintenance/catalogue/es_cedex/station_metadata.json",
            ),
        ),
        pytest.param(
            "ie_opw",
            marks=pytest.mark.governing(
                "maintenance/catalogue/ie_opw/official",
                "maintenance/catalogue/ie_opw/official/selection.json",
                "maintenance/catalogue/ie_opw/station_metadata.json",
            ),
        ),
        pytest.param(
            "is_imo",
            marks=pytest.mark.governing(
                "maintenance/catalogue/is_imo/official",
                "maintenance/catalogue/is_imo/official/selection.json",
                "maintenance/catalogue/is_imo/station_metadata.json",
            ),
        ),
        pytest.param(
            "uk_ea",
            marks=pytest.mark.governing(
                "maintenance/catalogue/uk_ea/official",
                "maintenance/catalogue/uk_ea/official/selection.json",
                "maintenance/catalogue/uk_ea/station_metadata.json",
            ),
        ),
        pytest.param(
            "it_arpae",
            marks=pytest.mark.governing(
                "maintenance/catalogue/it_arpae/official",
                "maintenance/catalogue/it_arpae/official/selection.json",
                "maintenance/catalogue/it_arpae/station_metadata.json",
            ),
        ),
        pytest.param(
            "it_piemonte",
            marks=pytest.mark.governing(
                "maintenance/catalogue/it_piemonte/official",
                "maintenance/catalogue/it_piemonte/official/selection.json",
                "maintenance/catalogue/it_piemonte/station_metadata.json",
            ),
        ),
        pytest.param(
            "es_aca",
            marks=pytest.mark.governing(
                "maintenance/catalogue/es_aca/official",
                "maintenance/catalogue/es_aca/official/selection.json",
                "maintenance/catalogue/es_aca/station_metadata.json",
            ),
        ),
        pytest.param(
            "it_sir",
            marks=pytest.mark.governing(
                "maintenance/catalogue/it_sir/official",
                "maintenance/catalogue/it_sir/official/selection.json",
                "maintenance/catalogue/it_sir/station_metadata.json",
            ),
        ),
        pytest.param(
            "se_smhi",
            marks=pytest.mark.governing(
                "maintenance/catalogue/se_smhi/official",
                "maintenance/catalogue/se_smhi/official/selection.json",
                "maintenance/catalogue/se_smhi/station_metadata.json",
            ),
        ),
        pytest.param(
            "de_pegelonline",
            marks=pytest.mark.governing(
                "maintenance/catalogue/de_pegelonline/official",
                "maintenance/catalogue/de_pegelonline/station_metadata.json",
            ),
        ),
        pytest.param(
            "lv_lvgmc",
            marks=pytest.mark.governing(
                "maintenance/catalogue/lv_lvgmc/official",
                "maintenance/catalogue/lv_lvgmc/station_metadata.json",
            ),
        ),
        pytest.param(
            "nl_rws",
            marks=pytest.mark.governing(
                "maintenance/catalogue/nl_rws/official",
                "maintenance/catalogue/nl_rws/station_metadata.json",
            ),
        ),
        pytest.param(
            "ch_foen",
            marks=pytest.mark.governing(
                "maintenance/catalogue/ch_foen/official",
                "maintenance/catalogue/station_metadata/sources/ch_foen",
                "maintenance/catalogue/ch_foen/station_metadata.json",
            ),
        ),
        pytest.param(
            "co_ideam",
            marks=pytest.mark.governing(
                "maintenance/catalogue/co_ideam/official",
                "maintenance/catalogue/co_ideam/official/selection.json",
                "maintenance/catalogue/co_ideam/station_metadata.json",
            ),
        ),
        pytest.param(
            "cz_chmi",
            marks=pytest.mark.governing(
                *_catalogue_recording_paths("cz_chmi"),
                "src/rivretrieve/_internal/providers/cz_chmi/catalogue/native.parquet",
                "tests/test_data/cz_chmi_terms_licence.html",
                "tests/test_data/cz_meta2.json",
            ),
        ),
        pytest.param(
            "fr_hydroportail",
            marks=pytest.mark.governing(
                "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz",
                *_catalogue_recording_paths(
                    "fr_hydroportail", scopes=("maintenance/catalogue/fr_hydroportail/evidence",)
                ),
                "src/rivretrieve/_internal/providers/fr_hydroportail/catalogue/native.parquet",
                "maintenance/catalogue/fr_hydroportail/evidence",
                full_verification=("fr_hubeau",),
            ),
        ),
        pytest.param(
            "uk_nrfa",
            marks=pytest.mark.governing(
                "src/rivretrieve/_internal/providers/uk_nrfa/catalogue/native.parquet",
                "maintenance/catalogue/uk_nrfa/inputs",
                "maintenance/catalogue/uk_nrfa/inputs/crs-clarification.eml",
                "maintenance/catalogue/uk_nrfa/series-identity",
                "maintenance/catalogue/uk_nrfa/station_metadata.json",
            ),
        ),
        pytest.param(
            "no_nve",
            marks=pytest.mark.derived(
                *_catalogue_recording_paths("no_nve"),
                "src/rivretrieve/_internal/providers/no_nve/catalogue/native.parquet",
            ),
        ),
        pytest.param(
            "pl_imgw",
            marks=pytest.mark.governing(
                *_catalogue_recording_paths("pl_imgw", scopes=("tests/test_data/pl_imgw_annual",)),
                "src/rivretrieve/_internal/providers/pl_imgw/catalogue/native.parquet",
                "tests/test_data/pl_imgw_terms_regulations.html",
                "maintenance/catalogue/station_metadata/sources/pl_imgw/grdc-workbook/Metadata_GRDC_30.10.2025.xlsx",
            ),
        ),
        pytest.param(
            "th_thaiwater",
            marks=pytest.mark.governing(
                "maintenance/catalogue/th_thaiwater/inventory/governing_station_product_evidence.csv",
                *_catalogue_recording_paths("th_thaiwater"),
                "src/rivretrieve/_internal/providers/th_thaiwater/catalogue/native.parquet",
                "tests/test_data/th_thaiwater_official_app.chunk-2026-09-02.js",
                "tests/test_data/th_thaiwater_official_water_wl-2026-09-02.html",
                "tests/test_data/th_thaiwater_terms_licence-1.html",
                full_verification=("th_thaiwater",),
            ),
        ),
        pytest.param(
            "usgs_nwis",
            marks=pytest.mark.governing(
                *_catalogue_recording_paths("usgs_nwis", scopes=("maintenance/catalogue/usgs_nwis",)),
                "maintenance/catalogue/usgs_nwis",
                "tests/test_data/usgs_nwis_instantaneous_values_definition.html",
                "tests/test_data/usgs_nwis_terms_citation-1.html",
                "tests/test_data/usgs_nwis_terms_licence-1.html",
            ),
        ),
        pytest.param(
            "fr_hubeau",
            marks=pytest.mark.governing(
                "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz",
                "maintenance/catalogue/fr_hubeau/inventory/native_capture.json",
                *_catalogue_recording_paths(
                    "fr_hubeau", scopes=("maintenance/catalogue/station_metadata/sources/fr_hubeau",)
                ),
                "src/rivretrieve/_internal/providers/fr_hubeau/catalogue/native.parquet",
                "maintenance/catalogue/fr_hubeau/inventory/hydrometry-stations-2026-09-21.json.xz",
                "maintenance/catalogue/fr_hubeau/inventory/temperature-stations-2026-09-21.json.xz",
                "tests/test_data/fr_hubeau_hydrometrie.html",
                "tests/test_data/fr_hubeau_temperature_openapi.json",
                "tests/test_data/fr_hubeau_terms_licence.html",
                full_verification=("fr_hubeau",),
            ),
        ),
        pytest.param(
            "ar_ina",
            marks=pytest.mark.governing(
                "maintenance/catalogue/ar_ina/official",
                "maintenance/catalogue/ar_ina/official/selection.json",
                "maintenance/catalogue/ar_ina/station_metadata.json",
            ),
        ),
        pytest.param(
            "de_rlp",
            marks=pytest.mark.governing(
                "maintenance/catalogue/de_rlp/official",
                "maintenance/catalogue/de_rlp/official/selection.json",
                "maintenance/catalogue/de_rlp/station_metadata.json",
            ),
        ),
        pytest.param(
            "il_iwa",
            marks=pytest.mark.governing(
                "maintenance/catalogue/il_iwa/official",
                "maintenance/catalogue/il_iwa/official/selection.json",
                "maintenance/catalogue/il_iwa/station_metadata.json",
            ),
        ),
        pytest.param(
            "si_arso",
            marks=pytest.mark.governing(
                "maintenance/catalogue/si_arso/official",
                "maintenance/catalogue/si_arso/official/selection.json",
                "maintenance/catalogue/si_arso/station_metadata.json",
            ),
        ),
    ],
    indirect=True,
)
def test_native_composition_root_rebuilds_committed_artifacts_without_network(
    retained_evidence_root: Path,
    adapter: ProviderAdapter,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    catalogue_build_inputs,
    catalogue_input_receipt,
) -> None:
    calls: list[str] = []

    def denied(name: str):
        def raiser(*args: object, **kwargs: object) -> None:
            calls.append(name)
            raise AssertionError(f"network or refresh attempt: {name}")

        return raiser

    monkeypatch.setattr(transport.HttpClient, "send", denied("HttpClient.send"))
    monkeypatch.setattr(transport, "_send_with_requests", denied("_send_with_requests"))
    monkeypatch.setattr(requests, "get", denied("requests.get"))
    monkeypatch.setattr(requests, "post", denied("requests.post"))
    monkeypatch.setattr(requests, "request", denied("requests.request"))
    monkeypatch.setattr(requests.sessions.Session, "request", denied("Session.request"))
    monkeypatch.setattr(urllib.request, "urlopen", denied("urlopen"))
    monkeypatch.setattr(socket, "create_connection", denied("socket.create_connection"))
    monkeypatch.setattr(socket.socket, "connect", denied("socket.socket.connect"))
    for name in dir(adapter.generator):
        if name.startswith("refresh") and callable(getattr(adapter.generator, name)):
            monkeypatch.setattr(adapter.generator, name, denied(f"{adapter.provider_id}.{name}"))

    native_before = adapter.native_path.read_bytes()
    source_inputs_before: dict[Path, bytes] = {}
    configured_output = os.environ.get("RIVRETRIEVE_CATALOGUE_PRODUCT_OUTPUT")
    if not configured_output:
        pytest.fail("The reviewed catalogue command must supply restricted product output.", pytrace=False)
    product_root = Path(configured_output).resolve()
    if product_root.is_relative_to(ROOT.resolve()) or product_root.is_relative_to(retained_evidence_root.resolve()):
        pytest.fail("Catalogue products must stay outside the checkout and retained inputs.", pytrace=False)
    output = product_root / str(adapter.provider_id)
    plugin = try_load_catalogue_plugin(str(adapter.provider_id))
    if plugin is not None:
        if not plugin.evidence_scopes.uses_input_receipt:
            output.mkdir(mode=0o700)
        generated = _build(adapter)
        provenance = generated.acquisition_provenance
        if plugin.evidence_scopes.uses_input_receipt:
            source_inputs_before = {
                retained_evidence_root / item.consumer_path: (retained_evidence_root / item.consumer_path).read_bytes()
                for item in catalogue_input_receipt.inputs
            }
    else:
        if adapter.provider_id not in {
            "ar_ina",
            "ar_snih",
            "at_ehyd",
            "au_bom",
            "be_wal",
            "bg_nimh",
            "ch_foen",
            "co_ideam",
            "de_bayern",
            "de_niwis",
            "de_pegelonline",
            "de_rlp",
            "ee_est",
            "es_aca",
            "es_cedex",
            "fi_syke",
            "ie_opw",
            "il_iwa",
            "is_imo",
            "it_arpae",
            "it_bolzano",
            "it_piemonte",
            "it_sir",
            "lv_lvgmc",
            "nl_rws",
            "pe_senamhi",
            "se_smhi",
            "si_arso",
            "uk_ea",
        }:
            output.mkdir(mode=0o700)
        if adapter.provider_id == "br_ana":
            from tests.test_br_ana_catalogue_daily import read_catalogue_inputs

            *_, provenance, generated = read_catalogue_inputs(retained_evidence_root)
        elif adapter.provider_id in {
            "ar_ina",
            "ar_snih",
            "at_ehyd",
            "be_wal",
            "bg_nimh",
            "ch_foen",
            "co_ideam",
            "de_bayern",
            "de_niwis",
            "de_pegelonline",
            "de_rlp",
            "ee_est",
            "es_aca",
            "es_cedex",
            "ie_opw",
            "il_iwa",
            "is_imo",
            "it_arpae",
            "it_bolzano",
            "it_piemonte",
            "it_sir",
            "lv_lvgmc",
            "nl_rws",
            "pe_senamhi",
            "se_smhi",
            "si_arso",
            "uk_ea",
        }:
            generated = _build(adapter)
            provenance = generated.acquisition_provenance
            source_inputs_before = {
                retained_evidence_root / item.consumer_path: (retained_evidence_root / item.consumer_path).read_bytes()
                for item in catalogue_input_receipt.inputs
            }
        elif adapter.provider_id == "fr_hubeau":
            from rivretrieve._internal.providers.fr_hubeau.origins import (
                SITE_METADATA_LINEAGE_SHA256,
                SITE_METADATA_MANIFEST_SHA256,
                SITE_METADATA_ROOT,
            )
            from rivretrieve._internal.providers.fr_hubeau.station_metadata import read_station_metadata_sources

            metadata_sources = read_station_metadata_sources(
                retained_evidence_root,
                input_receipt=catalogue_input_receipt,
                site_root=SITE_METADATA_ROOT,
                manifest_sha256=SITE_METADATA_MANIFEST_SHA256,
                lineage_sha256=SITE_METADATA_LINEAGE_SHA256,
            )
            generated = adapter.build(
                read_native_table(adapter.native_path),
                adapter.origins_argument(),
                metadata_sources=metadata_sources,
            )
            provenance = generated.acquisition_provenance
            source_inputs_before = {
                retained_evidence_root / item.consumer_path: (retained_evidence_root / item.consumer_path).read_bytes()
                for item in catalogue_input_receipt.inputs
                if item.consumer_path.startswith("maintenance/catalogue/station_metadata/sources/fr_hubeau/")
            }
        else:
            generated = _build(adapter)
            provenance = generated.acquisition_provenance if adapter.provider_id != "usgs_nwis" else None
        if adapter.provider_id == "usgs_nwis":
            from rivretrieve._internal.acquisition_provenance import AcquisitionProvenance

            selected_graph = retained_evidence_root / "maintenance/catalogue/usgs_nwis/selected-acquisitions.json"
            provenance = AcquisitionProvenance.model_validate_json(selected_graph.read_bytes())
    native = read_native_table(adapter.native_path)
    for case in adapter.cases:
        case_native, stations = _case_frames(adapter, case, native, generated.stations)
        _assert_reviewed_crs(adapter, case, case_native, stations)

    adopted = catalogue_build_inputs(provenance)
    input_selection = product_root / f"{adapter.provider_id}.build-inputs.json"
    with input_selection.open("x", encoding="utf-8") as stream:
        stream.write(adopted.model_dump_json())
    arguments = ["--out", str(output), "--build-inputs", str(input_selection)]
    if plugin is not None:
        arguments.extend(("--evidence-root", str(retained_evidence_root)))
        if plugin.evidence_scopes.uses_input_receipt:
            selected_receipt = product_root / f"{adapter.provider_id}.input-receipt.json"
            selected_receipt.write_text(catalogue_input_receipt.model_dump_json())
            arguments.extend(("--input-receipt", str(selected_receipt)))
        else:
            arguments.extend(("--native", str(adapter.native_path)))
        if plugin.selection_path is not None:
            arguments.extend(("--selection", plugin.selection_path))
    else:
        if adapter.provider_id not in {
            "ar_ina",
            "ar_snih",
            "at_ehyd",
            "au_bom",
            "be_wal",
            "bg_nimh",
            "ch_foen",
            "co_ideam",
            "de_bayern",
            "de_niwis",
            "de_pegelonline",
            "de_rlp",
            "ee_est",
            "es_aca",
            "es_cedex",
            "fi_syke",
            "ie_opw",
            "il_iwa",
            "is_imo",
            "it_arpae",
            "it_bolzano",
            "it_piemonte",
            "it_sir",
            "lv_lvgmc",
            "nl_rws",
            "pe_senamhi",
            "se_smhi",
            "si_arso",
            "uk_ea",
        }:
            arguments.extend(("--native", str(adapter.native_path)))
        if adapter.provider_id in {
            "ar_ina",
            "au_bom",
            "ba_fhmzbih",
            "ca_eccc",
            "ch_foen",
            "cz_chmi",
            "de_bayern",
            "de_niwis",
            "de_pegelonline",
            "fi_syke",
            "lv_lvgmc",
            "nl_rws",
            "uk_nrfa",
            "no_nve",
            "th_thaiwater",
        }:
            arguments.extend(("--evidence-root", str(retained_evidence_root)))
        if adapter.provider_id in {
            "ar_ina",
            "ar_snih",
            "at_ehyd",
            "au_bom",
            "be_wal",
            "bg_nimh",
            "ch_foen",
            "co_ideam",
            "de_bayern",
            "de_niwis",
            "de_pegelonline",
            "de_rlp",
            "ee_est",
            "es_aca",
            "es_cedex",
            "fi_syke",
            "fr_hubeau",
            "ie_opw",
            "il_iwa",
            "is_imo",
            "it_arpae",
            "it_bolzano",
            "it_piemonte",
            "it_sir",
            "lv_lvgmc",
            "nl_rws",
            "pe_senamhi",
            "se_smhi",
            "si_arso",
            "uk_ea",
        }:
            selected_receipt = product_root / f"{adapter.provider_id}.input-receipt.json"
            selected_receipt.write_text(catalogue_input_receipt.model_dump_json())
            arguments.extend(("--input-receipt", str(selected_receipt)))
        if adapter.provider_id in {
            "ar_snih",
            "at_ehyd",
            "be_wal",
            "bg_nimh",
            "co_ideam",
            "de_bayern",
            "de_niwis",
            "de_rlp",
            "ee_est",
            "es_aca",
            "es_cedex",
            "ie_opw",
            "il_iwa",
            "is_imo",
            "it_arpae",
            "it_bolzano",
            "it_piemonte",
            "it_sir",
            "pe_senamhi",
            "se_smhi",
            "si_arso",
            "uk_ea",
        }:
            arguments.extend(
                (
                    "--evidence-root",
                    str(retained_evidence_root),
                    "--selection",
                    f"maintenance/catalogue/{adapter.provider_id}/official/selection.json",
                )
            )
        if adapter.provider_id == "br_ana":
            arguments.extend(
                (
                    "--evidence-root",
                    str(retained_evidence_root),
                    "--capture-record",
                    str(retained_evidence_root / "tests/test_data/br_ana_inventory/capture.json"),
                )
            )
        elif adapter.provider_id == "ba_fhmzbih":
            ledger = retained_evidence_root / "maintenance/catalogue/ba_fhmzbih/inventory/baseline_workbook_access.json"
            series_recording = retained_evidence_root / "tests/test_data/ba_fhmzbih_metadata_index.recording.json"
            source_inputs_before = {path: path.read_bytes() for path in (ledger, series_recording)}
            arguments.extend(("--workbook-access-ledger", str(ledger), "--series-recording", str(series_recording)))
        elif adapter.provider_id == "usgs_nwis":
            handoff = retained_evidence_root / "maintenance/catalogue/usgs_nwis"
            source_inputs_before = {path: path.read_bytes() for path in handoff.rglob("*") if path.is_file()}
            selected_provenance = product_root / "usgs_nwis.acquisition-provenance.json"
            selected_provenance.write_text(provenance.model_dump_json())
            arguments.extend(
                (
                    "--baseline-locations",
                    str(handoff / "baseline-monitoring-locations.json"),
                    "--baseline-sha256",
                    next(
                        item.sha256
                        for item in catalogue_input_receipt.inputs
                        if item.consumer_path == "maintenance/catalogue/usgs_nwis/baseline-monitoring-locations.json"
                    ),
                    "--modern-metadata",
                    str(handoff / "modern-metadata"),
                    "--monitoring-locations",
                    str(handoff / "monitoring-locations/locations.json"),
                    "--retention-manifest",
                    str(handoff / "retention.json"),
                    "--legacy-native",
                    str(handoff / "legacy-native.parquet"),
                    "--evidence-root",
                    str(retained_evidence_root),
                    "--acquisition-provenance",
                    str(selected_provenance),
                )
            )
        elif adapter.provider_id == "fr_hubeau":
            arguments.extend(
                (
                    "--evidence-root",
                    str(retained_evidence_root),
                    "--availability-ledger",
                    str(
                        retained_evidence_root / "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz"
                    ),
                    "--native-capture",
                    str(retained_evidence_root / "maintenance/catalogue/fr_hubeau/inventory/native_capture.json"),
                )
            )
        elif adapter.provider_id == "fr_hydroportail":
            arguments.extend(
                (
                    "--native-revision",
                    "eb2b4fcb3a38875329225b7dbe5f949216c01599",
                    "--repository-root",
                    str(retained_evidence_root),
                    "--evidence",
                    str(retained_evidence_root / "maintenance/catalogue/fr_hydroportail/evidence"),
                    "--availability-ledger",
                    str(
                        retained_evidence_root / "maintenance/catalogue/fr_hubeau/inventory/governing_evidence.json.xz"
                    ),
                )
            )
        elif adapter.provider_id == "th_thaiwater":
            arguments.extend(("--availability-evidence", str(retained_evidence_root / THAI_AVAILABILITY_EVIDENCE_PATH)))
        elif adapter.provider_id == "pl_imgw":
            from rivretrieve._internal.providers.pl_imgw.origins import WORKBOOK_CONSUMER_PATH

            workbook = retained_evidence_root / WORKBOOK_CONSUMER_PATH
            source_inputs_before = {workbook: workbook.read_bytes()}
            arguments.extend(
                (
                    "--terms-recording",
                    str(retained_evidence_root / "tests/test_data/pl_imgw_terms_regulations.html"),
                    "--grdc-workbook",
                    str(workbook),
                )
            )
    assert adapter.main(arguments) == 0
    assert calls == []
    assert adapter.native_path.read_bytes() == native_before
    assert {path: path.read_bytes() for path in source_inputs_before} == source_inputs_before

    catalogue_dir = ROOT / "src/rivretrieve/_internal/providers" / str(adapter.provider_id) / "catalogue"
    rebuilt_names = {path.name for path in output.iterdir() if path.is_file()}
    expected_names = {
        "provider.json",
        "products.parquet",
        "stations.parquet",
        "station_products.parquet",
        "provenance.json",
        "provenance_facts.parquet",
        "provenance_acquisitions.parquet",
        "provenance_bindings.parquet",
        "provenance_binding_facts.parquet",
        "provenance_external_inputs.parquet",
        "format.json",
        "physical_facts.parquet",
        "source_series.parquet",
        "series_claims.parquet",
        "croissant.json",
    }
    if plugin is not None:
        expected_names.update(plugin.extra_packaged_files)
    elif adapter.provider_id == "usgs_nwis":
        expected_names.add("monitoring_locations.json")
    elif adapter.provider_id in {"ar_snih", "de_bayern", "ee_est", "is_imo", "it_arpae", "it_piemonte"}:
        expected_names.add("station_codes.json")
    expected_names.add("station_metadata.parquet")
    expected_names.add("metadata_fields.json")
    assert rebuilt_names == expected_names
    from rivretrieve._internal.acquisition_provenance import verify_provenance_statement_recordings
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.catalogues.evidence_encoding import reconstruct_provenance
    from tests._catalogue import (
        assert_catalogue_file_equivalent,
        catalogue_content_without_build_identity,
        verify_croissant_distribution_digests,
    )

    rebuilt_evidence = load_packaged_catalogue_artifact(output, on_issue="raise").acquisition_provenance
    assert rebuilt_evidence is not None
    verify_provenance_statement_recordings(reconstruct_provenance(rebuilt_evidence), retained_evidence_root)
    unchanged = {
        "provider.json",
        "products.parquet",
        "stations.parquet",
        "station_products.parquet",
        "physical_facts.parquet",
        "source_series.parquet",
        "series_claims.parquet",
        "metadata_fields.json",
    }
    if plugin is not None:
        unchanged.update(plugin.extra_packaged_files)
    elif adapter.provider_id == "usgs_nwis":
        unchanged.add("monitoring_locations.json")
    elif adapter.provider_id in {"ar_snih", "de_bayern", "ee_est", "is_imo", "it_arpae", "it_piemonte"}:
        unchanged.add("station_codes.json")
    for name in unchanged:
        use_pyproj_tol = name == "stations.parquet" and adapter.provider_id in _PYPROJ_COORDINATE_PROVIDERS
        assert_catalogue_file_equivalent(
            name,
            output / name,
            catalogue_dir / name,
            normalize_json=_normalized_built_at,
            approx_float_columns=("latitude", "longitude") if use_pyproj_tol else (),
            abs_tol=PYPROJ_COORDINATE_ABS_TOL if use_pyproj_tol else 0.0,
        )

    def claims(path: Path):
        evidence = load_packaged_catalogue_artifact(path, on_issue="raise").acquisition_provenance
        assert evidence is not None
        document = reconstruct_provenance(evidence).model_dump(mode="json")
        document.pop("build_inputs", None)
        document["fact_universe"] = [fact for fact in document["fact_universe"] if not fact.startswith("metadata.")]
        document["fact_bindings"] = [
            binding
            for binding in document["fact_bindings"]
            if not all(fact.startswith("metadata.") for fact in binding["facts"])
        ]
        for binding in document["fact_bindings"]:
            if transform := binding.get("transformation"):
                transform.pop("executable", None)
                transform.pop("declaration", None)
        return document

    rebuilt_claims = claims(output)
    committed_claims = claims(catalogue_dir)
    assert rebuilt_claims == committed_claims
    assert_catalogue_file_equivalent(
        "station_metadata.parquet",
        output / "station_metadata.parquet",
        catalogue_dir / "station_metadata.parquet",
    )
    verify_croissant_distribution_digests(output)
    assert catalogue_content_without_build_identity(
        "croissant.json", (output / "croissant.json").read_bytes()
    ) == catalogue_content_without_build_identity("croissant.json", (catalogue_dir / "croissant.json").read_bytes())
    assert not any(path.name == "native.parquet" for path in output.iterdir())
