"""Synthetic selected modern provenance; no retained source inputs."""

from datetime import UTC, datetime

import polars as pl
import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    ArchiveMemberReference,
    CatalogueBuildInputs,
    CodeReference,
    MaterialIdentity,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputUse,
    verified_provider_terms,
)
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.catalogues.schemas import (
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
)
from rivretrieve._internal.providers.us_usgs import generate_catalogue as generator
from rivretrieve._internal.providers.us_usgs import origins
from rivretrieve._internal.providers.us_usgs.catalogue_series import modern_source_descriptions


def selected_graph():
    records = tuple(
        RecordingReference(
            recording_id=f"record-{i}",
            repository_path=f"inputs/{i}.gz",
            source_url=f"https://example.test/{i}",
            retrieved_at=datetime(2026, 1, i + 1, tzinfo=UTC),
            media_type="application/gzip",
            sha256=str(i) * 64,
        )
        for i in range(2)
    )
    acquisitions = tuple(
        AcquisitionRecord(
            acquisition_id=f"original-{i}",
            method="http_campaign",
            instant_type="retrieval",
            description="Synthetic source campaign",
            requested_from=(record.source_url,),
            retrieved_at_start=record.retrieved_at,
            recording_ids=(record.recording_id,),
        )
        for i, record in enumerate(records)
    )
    baseline = AcquisitionRecord(
        acquisition_id="baseline-git",
        method="repository_recovery",
        instant_type="provenance_lower_bound",
        description="Recovered published baseline identity map",
        requested_from=("https://github.com/RivRetrieve/RivRetrieve/blob/" + "a" * 40 + "/monitoring_locations.json",),
        retrieved_at_start=datetime(2026, 1, 3, tzinfo=UTC),
        material=MaterialIdentity(filename="monitoring_locations.json", byte_count=2, sha256="f" * 64),
    )
    native = NativeTableIdentity(
        repository_path="inputs/modern-native.parquet", revision="a" * 40, sha256="b" * 64, byte_size=1
    )
    return origins.build_modern_acquisition_provenance(
        native,
        acquisitions,
        records,
        role_acquisitions={
            "modern_monitoring_locations": ("original-0", "original-1"),
            "modern_series": ("original-0",),
            "retained_historical_metadata": ("original-1",),
        },
        baseline=baseline,
    )


def test_two_original_events_support_stable_roles_and_direct_metadata_leaves():
    graph = selected_graph()
    modern = next(
        binding for binding in graph.fact_bindings if binding.facts == ("selected.modern_monitoring_locations",)
    )
    assert [ref.fact for ref in modern.transformation.external_inputs] == [
        "source.modern_monitoring_locations.input_0",
        "source.modern_monitoring_locations.input_1",
    ]
    bindings = {fact: binding for binding in graph.fact_bindings for fact in binding.facts}
    assert [bindings[ref.fact].acquisition_id for ref in modern.transformation.external_inputs] == [
        "original-0",
        "original-1",
    ]
    fields = origins.selected_station_metadata_fields(graph)
    name = next(field for field in fields if field.core_column == "station_name")
    assert name.source_facts == tuple(ref.fact for ref in modern.transformation.external_inputs)
    assert bindings["source.station.baseline_identity"].acquisition_id == "baseline-git"
    assert "source.station.nwis_identity_location_datum" not in graph.fact_universe
    assert "selected.legacy_series_claims" not in graph.fact_universe


def test_two_event_graph_publishes_and_loads_pure_wdfn_catalogue(tmp_path, monkeypatch):
    graph = selected_graph()
    stations = pl.DataFrame(
        [("us_usgs", "001", 40.0, -75.0, "EPSG:4326")], schema=STATION_CATALOG_SCHEMA.polars_schema, orient="row"
    )
    modern = NativeTable(
        pl.DataFrame(
            {
                "station_id": ["001"],
                "monitoring_location_number": ["001"],
                "agency_code": ["USGS"],
                "monitoring_location_id": ["USGS-001"],
                "id": ["USGS-001"],
                "monitoring_location_name": ["Modern name"],
                "site_type_code": ["ST"],
                "site_type": ["Stream"],
                "hydrologic_unit_code": ["02070008"],
                "basin_code": [None],
                "drainage_area": [2.0],
                "contributing_drainage_area": [1.5],
                "altitude": [3.0],
                "vertical_datum": ["NAVD88"],
                "vertical_datum_name": ["North American Vertical Datum of 1988"],
                "altitude_accuracy": [0.1],
                "altitude_method_code": ["L"],
                "altitude_method_name": ["Level"],
                "horizontal_positional_accuracy_code": ["S"],
                "horizontal_position_method_code": ["M"],
                "original_horizontal_datum": ["NAD83"],
                "country_code": ["US"],
                "state_code": ["24"],
                "state_name": ["Maryland"],
                "county_code": ["031"],
                "county_name": ["Montgomery County"],
                "district_code": ["24"],
                "time_zone_abbreviation": ["EST"],
                "uses_daylight_savings": ["Y"],
                "retrieved_at": [datetime(2026, 1, 1, tzinfo=UTC)],
            },
            schema={
                "station_id": pl.String,
                "monitoring_location_number": pl.String,
                "agency_code": pl.String,
                "monitoring_location_id": pl.String,
                "id": pl.String,
                "monitoring_location_name": pl.String,
                "site_type_code": pl.String,
                "site_type": pl.String,
                "hydrologic_unit_code": pl.String,
                "basin_code": pl.String,
                "drainage_area": pl.Float64,
                "contributing_drainage_area": pl.Float64,
                "altitude": pl.Float64,
                "vertical_datum": pl.String,
                "vertical_datum_name": pl.String,
                "altitude_accuracy": pl.Float64,
                "altitude_method_code": pl.String,
                "altitude_method_name": pl.String,
                "horizontal_positional_accuracy_code": pl.String,
                "horizontal_position_method_code": pl.String,
                "original_horizontal_datum": pl.String,
                "country_code": pl.String,
                "state_code": pl.String,
                "state_name": pl.String,
                "county_code": pl.String,
                "county_name": pl.String,
                "district_code": pl.String,
                "time_zone_abbreviation": pl.String,
                "uses_daylight_savings": pl.String,
                "retrieved_at": pl.Datetime("us", "UTC"),
            },
        )
    )

    def code(path, symbol):
        return CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision="a" * 40,
            repository_path=path,
            symbol=symbol,
        )

    prefix = "src/rivretrieve/_internal/providers/us_usgs/"
    declarations = tuple(
        code(prefix + path, symbol)
        for path, symbol in [
            ("origins.py", "build_modern_acquisition_provenance"),
            ("origins.py", "STATION_METADATA_FIELDS"),
            ("generate_catalogue.py", "build_modern_catalogue"),
            ("station_metadata.py", "project_modern_station_metadata"),
        ]
    )
    direct = tuple(
        f
        for binding in graph.fact_bindings
        if binding.transformation is None
        for f in binding.facts
        if not f.startswith("source.observation.")
    )
    reference = ArchiveMemberReference(
        archive_repository="https://github.com/RivRetrieve/verification-evidence",
        archive_revision="a" * 40,
        collection_id="synthetic",
        manifest_sha256="c" * 64,
        artifact_id="native",
        sha256="b" * 64,
        byte_size=1,
        role="derived_input",
    )
    build = CatalogueBuildInputs(
        build=code(prefix + "catalogue_build.py", "CATALOGUE_PLUGIN"),
        declarations=declarations,
        inputs=(RetainedInputUse(reference=reference, usage="native_table", facts=direct),),
    )
    provider = {
        "provider_id": "us_usgs",
        "name": "Synthetic",
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": None,
        "license": None,
        "citation": None,
    }
    catalogue = generator.GeneratedUsUsgsCatalogue(
        provider_info=provider,
        products=generator.build_products(),
        stations=stations,
        station_products=pl.DataFrame(schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema),
        source_native=modern.data,
        source_descriptions=modern_source_descriptions(
            [
                {
                    "id": "modern-17",
                    "monitoring_location_id": "USGS-001",
                    "parameter_code": "00060",
                    "statistic_id": "00003",
                    "unit_of_measure": "ft^3/s",
                    "computation_period_identifier": "Daily",
                    "computation_identifier": "Mean",
                    "web_description": "modern description",
                    "sublocation_identifier": None,
                }
            ],
            {"001": "USGS-001"},
        ),
    )
    import json

    from rivretrieve._internal.acquisition_provenance import verified_provider_terms
    from rivretrieve._internal.catalogues.plugin import BuiltCatalogue, publish_catalogue_plugin
    from rivretrieve._internal.providers.us_usgs.catalogue_build import CATALOGUE_PLUGIN
    from rivretrieve._internal.providers.us_usgs.origins import selected_station_metadata_fields
    from rivretrieve._internal.providers.us_usgs.station_metadata import project_modern_station_metadata

    prov_terms = verified_provider_terms(graph.source_records, graph.fact_bindings, graph.withheld_facts)
    provider_info_doc = {
        **catalogue.provider_info,
        "license": prov_terms.get("license"),
        "citation": prov_terms.get("citation"),
    }
    station_metadata, metadata_field_catalog = project_modern_station_metadata(
        modern, catalogue.stations, selected_station_metadata_fields(graph)
    )
    location_map = dict(catalogue.source_native.select("station_id", "monitoring_location_id").iter_rows())
    publish_catalogue_plugin(
        CATALOGUE_PLUGIN,
        BuiltCatalogue(
            provider_info=provider_info_doc,
            products=catalogue.products,
            stations=catalogue.stations,
            station_products=catalogue.station_products,
            acquisition_provenance=graph,
            source_descriptions=catalogue.source_descriptions,
            station_metadata=station_metadata,
            metadata_field_catalog=metadata_field_catalog,
            catalogue_claims=None,
            extra_files={
                "monitoring_locations.json": (
                    json.dumps(location_map, sort_keys=True, separators=(",", ":")) + "\n"
                ).encode()
            },
        ),
        tmp_path,
        build_inputs=build,
        native_table=modern,
    )
    loaded = load_packaged_catalogue_artifact(tmp_path)
    claims = pl.read_parquet(tmp_path / "series_claims.parquet")
    assert claims.height == 0
    assert loaded.provider_info["provider_id"] == "us_usgs"
    metadata = pl.read_parquet(tmp_path / "station_metadata.parquet")
    row_001 = metadata.filter(pl.col("station_id") == "001").row(0, named=True)
    assert row_001["drainage_area"] == pytest.approx(2.0)
    assert row_001["contributing_drainage_area"] == pytest.approx(1.5)
    assert row_001["drainage_area_km2"] == pytest.approx(2.0 * 2.589988110336)
    assert row_001["elevation_m"] == pytest.approx(3.0 * 0.3048)
    assert row_001["elevation_datum"] == "NAVD88"
    import rivretrieve as rr
    import rivretrieve._internal.discovery as discovery
    from rivretrieve._internal.catalogues.store import DiskCatalogueStore
    from rivretrieve._internal.catalogues.terms import verified_catalogue_terms
    from rivretrieve._internal.registry import ProviderRegistry
    from rivretrieve._internal.selection import _Selection
    from rivretrieve._internal.source_series import SeriesScope, SourceSeries

    test_registry = ProviderRegistry()
    test_registry.register_lazy("us_usgs", DiskCatalogueStore("us_usgs", tmp_path))
    monkeypatch.setattr(discovery, "_registry", test_registry)
    monkeypatch.setattr(discovery, "_ensure_default_providers_registered", lambda: None)
    description = catalogue.source_descriptions.descriptions[0]
    series = SourceSeries(
        provider_id="us_usgs",
        station_id="001",
        product_id=description.product_id,
        series_id=description.series_id,
        identity=description.identity,
        facts=description.facts,
    )
    selection = _Selection(scope=SeriesScope(provider_ids=("us_usgs",)), known_series=(series,))
    fields = rr.metadata_fields(selection)
    assert fields.filter(pl.col("source_field") == "contributing_drainage_area").height == 1
    summary = rr.metadata(selection, extra=True)
    assert summary.select("latitude", "longitude").rows() == [(40.0, -75.0)]
    assert summary.row(0, named=True)["drainage_area"] == pytest.approx(2.0)
    assert summary["elevation_m"].to_list() == [pytest.approx(3.0 * 0.3048)]
    descriptor = rr.describe("us_usgs")
    expected_terms = {
        statement.kind: statement.exact_text
        for statement in graph.source_records[0].statements
        if statement.kind in {"license", "citation"}
    }
    assert verified_catalogue_terms(loaded.acquisition_provenance) == expected_terms
    for kind, exact_text in expected_terms.items():
        assert loaded.provider_info[kind] == exact_text
        assert descriptor[kind] == exact_text
    assert any(item["contentUrl"] == "provenance_facts.parquet" for item in descriptor["distribution"])


def test_selected_graph_uses_only_modern_waterdata_observation_routes():
    graph = selected_graph()
    source = next(source for source in graph.source_records if source.source_id == "us_usgs")
    assert source.operator == "Water Data for the Nation"
    acquisitions = {item.acquisition_id: item for item in source.acquisitions}
    bindings = {fact: binding for binding in graph.fact_bindings for fact in binding.facts}
    assert "observation_request" not in acquisitions
    assert "source.observation.nwis_values_qualifiers_and_timestamps" not in bindings
    assert (
        bindings["source.observation.modern_values_qualifiers_and_timestamps"].acquisition_id
        == "modern_observation_request"
    )
    assert acquisitions["modern_observation_request"].requested_from == (
        "https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items",
        "https://api.waterdata.usgs.gov/ogcapi/v1/collections/continuous/items",
    )
    assert "waterservices.usgs.gov" not in graph.model_dump_json()


def test_selected_provider_terms_depend_only_on_usgs_issuer():
    graph = selected_graph()
    source = next(source for source in graph.source_records if source.source_id == "us_usgs")
    expected = {
        statement.kind: statement.exact_text
        for statement in source.statements
        if statement.kind in {"license", "citation"} and statement.verification_status == "verified_public_recording"
    }
    assert set(expected) == {"license", "citation"}
    assert verified_provider_terms(graph.source_records, graph.fact_bindings, graph.withheld_facts) == expected
    for kind in expected:
        binding = next(binding for binding in graph.fact_bindings if f"provider.{kind}" in binding.facts)
        assert [(ref.source_id, ref.fact) for ref in binding.transformation.external_inputs] == [
            ("us_usgs", f"source.usgs.{kind}_statement")
        ]
