"""Core runtime provider plugin attachment, discovery, and validation contracts."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from rivretrieve._internal.authentication import ExchangeSpec
from rivretrieve._internal.engine import CacheConfig, ProductWindowDeclarations
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.ca_eccc.config import config as bulk_config
from rivretrieve._internal.providers.no_nve import declaration as no_nve_declaration
from rivretrieve._internal.providers.registration import (
    BulkStore,
    CatalogueOnly,
    CredentialExchangeBinding,
    CredentialHeaderBinding,
    LiveStages,
)
from rivretrieve._internal.registry import ProviderRegistry
from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy


def _policy(service_id: str = "xx_test.api", origin: str = "https://example.test") -> PublisherServicePolicy:
    return PublisherServicePolicy(
        service_id=service_id,
        host_origins=(origin,),
        operations=("observations",),
        recommendations=OperatingRecommendation(0.0, 1),
    )


def test_marker_gated_discovery_finds_plugins_and_legacy_and_ignores_stale_directories(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.plugin import (
        DiscoveredProvider,
        discover_provider_ids,
        discover_providers,
    )

    (tmp_path / "aa_native").mkdir()
    (tmp_path / "aa_native" / "plugin.py").write_text("PLUGIN = None\n", encoding="utf-8")

    (tmp_path / "bb_legacy").mkdir()
    (tmp_path / "bb_legacy" / "declaration.py").write_text("declaration = None\n", encoding="utf-8")

    (tmp_path / "jp_mlit" / "__pycache__").mkdir(parents=True)
    (tmp_path / "jp_mlit" / "__pycache__" / "declaration.cpython-313.pyc").write_bytes(b"stale")
    (tmp_path / "za_dws" / "__pycache__").mkdir(parents=True)
    (tmp_path / "za_dws" / "__pycache__" / "config.cpython-313.pyc").write_bytes(b"stale")
    (tmp_path / "empty_dir").mkdir()
    (tmp_path / "_private_dir").mkdir()
    (tmp_path / "_private_dir" / "plugin.py").write_text("PLUGIN = None\n", encoding="utf-8")
    (tmp_path / "not_a_dir.py").write_text("x = 1\n", encoding="utf-8")

    discovered = discover_providers(tmp_path)
    assert discovered == (
        DiscoveredProvider("aa_native", "plugin"),
        DiscoveredProvider("bb_legacy", "legacy"),
    )
    assert discover_provider_ids(tmp_path) == ("aa_native", "bb_legacy")


def test_marker_gated_discovery_rejects_dual_plugin_and_legacy_markers(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.plugin import discover_providers

    pkg = tmp_path / "xx_ambiguous"
    pkg.mkdir()
    (pkg / "plugin.py").write_text("PLUGIN = None\n", encoding="utf-8")
    (pkg / "declaration.py").write_text("declaration = None\n", encoding="utf-8")

    with pytest.raises(FatalContractError, match="xx_ambiguous.*both plugin.py and.*declaration.py"):
        discover_providers(tmp_path)


def test_provider_plugin_validation_supports_catalogue_only_credentials_and_countries(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.plugin import ProviderPlugin, register_plugin, validate_provider_plugin

    catalogue_only = ProviderPlugin(
        provider_id="zz_catonly",
        countries=("CHE", "DEU"),
        catalogue=tmp_path / "catalogue",
        observations=CatalogueOnly(),
    )
    validated = validate_provider_plugin(catalogue_only)
    assert validated == catalogue_only

    registry = ProviderRegistry()
    handle = register_plugin(registry, catalogue_only, cache_root=tmp_path)
    assert handle.countries == ("CHE", "DEU")
    assert handle._stages is None
    assert handle._store_config is None
    assert handle._bulk_operations is None

    stages = no_nve_declaration.declaration.observations.stages  # type: ignore[union-attr]
    with_creds = ProviderPlugin(
        provider_id="zz_creds",
        countries=("NOR",),
        catalogue=tmp_path / "catalogue",
        observations=LiveStages(stages_loader=lambda: stages),
        required_credentials=("REQ_KEY",),
        optional_credentials=("OPT_KEY",),
        credential_headers=(
            CredentialHeaderBinding("REQ_KEY", "X-Required", ("https://example.test",)),
            CredentialHeaderBinding("OPT_KEY", "X-Optional", ("https://example.test",)),
        ),
        service_policies=(_policy("zz_creds.api"),),
    )
    handle_creds = register_plugin(registry, with_creds, cache_root=tmp_path)
    assert handle_creds.required_credentials == ("REQ_KEY",)
    assert handle_creds.optional_credentials == ("OPT_KEY",)
    assert handle_creds.countries == ("NOR",)

    with_exchange = ProviderPlugin(
        provider_id="zz_exchange",
        countries=("BRA",),
        catalogue=tmp_path / "catalogue",
        observations=LiveStages(stages_loader=lambda: stages),
        required_credentials=("EX_USER", "EX_PASS"),
        credential_exchange=CredentialExchangeBinding(
            ExchangeSpec.ana(),
            (
                CredentialHeaderBinding("EX_USER", "identificador", ("https://www.ana.gov.br",)),
                CredentialHeaderBinding("EX_PASS", "senha", ("https://www.ana.gov.br",)),
            ),
        ),
        service_policies=(_policy("zz_exchange.api", "https://www.ana.gov.br"),),
    )
    handle_ex = register_plugin(registry, with_exchange, cache_root=tmp_path)
    assert handle_ex.credential_exchange == with_exchange.credential_exchange


@pytest.mark.parametrize(
    ("countries", "expected"),
    [
        ((), "countries"),
        (("lt",), "countries"),
        (("LTU", "LTU"), "countries"),
        (("LTU", "123"), "countries"),
    ],
)
def test_provider_plugin_rejects_invalid_countries(tmp_path: Path, countries: tuple[str, ...], expected: str) -> None:
    from rivretrieve._internal.providers.plugin import ProviderPlugin, validate_provider_plugin

    plugin = ProviderPlugin(
        provider_id="zz_bad",
        countries=countries,
        catalogue=tmp_path / "catalogue",
        observations=CatalogueOnly(),
    )
    with pytest.raises(FatalContractError, match=expected):
        validate_provider_plugin(plugin)


def test_lazy_live_stages_contract_is_validated_on_first_resolution(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.plugin import ProviderPlugin, register_plugin

    base_stages = no_nve_declaration.declaration.observations.stages  # type: ignore[union-attr]

    class _MissingMembers:
        observation_source = "live"

    class _WithLegacyFetch:
        observation_source = "live"
        config = base_stages.config
        window_declarations = ProductWindowDeclarations(base_stages.window_declarations.products)
        request_planner = base_stages.request_planner
        parse = staticmethod(base_stages.parse)
        fetch = staticmethod(lambda *args, **kwargs: None)

    class _WithBadPlanner:
        observation_source = "live"
        config = base_stages.config
        window_declarations = ProductWindowDeclarations(base_stages.window_declarations.products)
        request_planner = object()
        parse = staticmethod(base_stages.parse)

    for suffix, bad_stages, pattern in (
        ("missing", _MissingMembers, "missing required members"),
        ("legacy_fetch", _WithLegacyFetch, "legacy stages.fetch"),
        ("bad_planner", _WithBadPlanner, "SourceRequestPlanner"),
    ):
        registry = ProviderRegistry()
        plugin = ProviderPlugin(
            provider_id=f"zz_{suffix}",
            countries=("LTU",),
            catalogue=tmp_path / "catalogue",
            observations=LiveStages(stages_loader=lambda s=bad_stages: s),
            service_policies=(_policy(f"zz_{suffix}.api"),),
        )
        handle = register_plugin(registry, plugin, cache_root=tmp_path)
        with pytest.raises(FatalContractError, match=pattern):
            _ = handle._stages


def test_lazy_bulk_store_contract_is_validated_on_first_resolution(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.plugin import ProviderPlugin, register_plugin

    for suffix, bad_config in (
        ("not_config", object()),
        ("no_store", replace(bulk_config, cache=CacheConfig(store=None))),
    ):
        registry = ProviderRegistry()
        plugin = ProviderPlugin(
            provider_id=f"zz_bulk_{suffix}",
            countries=("CHL",),
            catalogue=tmp_path / "catalogue",
            observations=BulkStore(
                config_loader=lambda cfg=bad_config: cfg,  # type: ignore[arg-type,return-value]
                download=lambda req: (),
                compile=lambda req: req,  # type: ignore[arg-type,return-value]
            ),
            service_policies=(_policy(f"zz_bulk_{suffix}.api"),),
        )
        handle = register_plugin(registry, plugin, cache_root=tmp_path)
        with pytest.raises(FatalContractError, match="observation store"):
            _ = handle._store_config


def test_single_auto_discovered_roster_drives_all_internal_provider_sets() -> None:
    from rivretrieve._internal.catalogue_origins import ORIGIN_GATE_ENROLLED_PROVIDERS
    from rivretrieve._internal.catalogues.artifact import ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
    from rivretrieve._internal.providers.plugin import discover_provider_ids

    discovered = discover_provider_ids()
    assert discovered == BUILTIN_PROVIDER_IDS
    assert frozenset(ProviderId(pid) for pid in discovered) == ORIGIN_GATE_ENROLLED_PROVIDERS
    assert frozenset(discovered) == ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS
    assert "dk_vanda" in ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS
    assert "pe_senamhi" in ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS
    assert "fi_syke" in ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS
    assert "si_arso" in ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS


def _write_synthetic_v4_catalogue(
    catalogue_dir: Path,
    provider_id: str,
    *,
    extra_files: dict[str, bytes] | None = None,
) -> None:
    import hashlib
    import json
    from datetime import UTC, date, datetime

    import polars as pl

    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionProvenance,
        AcquisitionRecord,
        ArchiveMemberReference,
        CatalogueBuildInputs,
        CodeReference,
        ExternalFactReference,
        FactBinding,
        NativeTableIdentity,
        RetainedInputUse,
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
    from rivretrieve._internal.source_series import PhysicalFacts, SourceIdentity, known, stable_id

    retrieved_at = RetrievedAt(datetime(2026, 1, 1, tzinfo=UTC))
    native_frame = pl.DataFrame(
        {
            "station_code": ["S1"],
            "station_label": ["Alpha"],
            "lat": [54.7],
            "lon": [25.3],
            "region_code": ["R1"],
        }
    )
    native = stamp_native_table(native_frame, retrieved_at)
    catalogue_dir.parent.mkdir(parents=True, exist_ok=True)
    native_path = catalogue_dir.parent / "native.parquet"
    native.data.write_parquet(native_path)
    native_bytes = native_path.read_bytes()
    native_sha = hashlib.sha256(native_bytes).hexdigest()

    native_rel = f"maintenance/catalogue/{provider_id}/official/native.parquet"
    rev = "a" * 40
    archive_rev = "b" * 40
    manifest_sha = "c" * 64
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
                "issuer": "Synthetic Hydrology Agency",
                "acquisitions": (
                    AcquisitionRecord(
                        acquisition_id="stations_snapshot",
                        method="http_request",
                        instant_type="retrieval",
                        description="Synthetic station list",
                        requested_from=("https://example.test/stations",),
                        retrieved_at_start=datetime(2026, 1, 1, tzinfo=UTC),
                    ),
                ),
            },
        ),
        fact_bindings=(
            FactBinding(
                fact_group="source_stations",
                facts=("source.station.registry",),
                source_id=provider_id,
                acquisition_id="stations_snapshot",
            ),
        ),
        fact_universe=("source.station.registry",),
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
    source_descriptions = SourceDescriptions(
        provider_id=provider_id,
        descriptions=(
            SourceDescription(
                product_id="discharge_daily_mean",
                station_id="S1",
                native_coordinate="Q",
                identity=SourceIdentity(
                    namespace=f"{provider_id}.q",
                    published_id="Q",
                    origin="mapping",
                    evidence=("https://example.test/docs",),
                ),
                facts=(facts,),
            ),
        ),
    )
    products = pl.DataFrame(
        [product_row(provider_id, "discharge_daily_mean", "Q", facts)],
        schema=PRODUCT_CATALOG_SCHEMA.polars_schema,
    )
    stations = pl.DataFrame(
        [{"provider_id": provider_id, "station_id": "S1", "latitude": 54.7, "longitude": 25.3, "crs": "EPSG:4326"}],
        schema=STATION_CATALOG_SCHEMA.polars_schema,
    )
    station_products = pl.DataFrame(
        [
            {
                "provider_id": provider_id,
                "station_id": "S1",
                "product_id": "discharge_daily_mean",
                "availability": "available",
                "availability_reason": "Synthetic test availability",
                "published_record_start_date": None,
                "published_record_end_date": None,
                "last_catalogue_check": date(2026, 1, 1),
            }
        ],
        schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema,
    )
    provider_info: dict[str, object] = {
        "provider_id": provider_id,
        "name": "Synthetic Hydrology Agency",
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": "2026-01-01",
        "license": None,
        "citation": None,
    }
    metadata_fields = (
        StationMetadataField("station_label", "String", core_column="station_name"),
        StationMetadataField("region_code", "String"),
    )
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
        source_descriptions=source_descriptions,
        extra_files=extra_files,
    )
    assert json.loads((catalogue_dir / "provider.json").read_text())["provider_id"] == provider_id


def test_synthetic_plugin_routes_every_public_verb_through_registry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import datetime

    import polars as pl

    import rivretrieve as rr
    from rivretrieve._internal import discovery
    from rivretrieve._internal.bulk import BulkOperationsUnavailableError
    from rivretrieve._internal.engine import (
        Daily,
        DailyLabelTime,
        DayDefinition,
        Payload,
        ProductConfig,
        ProductWindowDeclarations,
        ProviderConfig,
        SourceCoordinates,
        StopConvention,
        Unit,
        WindowDeclaration,
        WindowGranularity,
        WindowRenderingVocabulary,
        ZoneValue,
    )
    from rivretrieve._internal.issues import ObservationsUnavailableError
    from rivretrieve._internal.primitives import ProductId
    from rivretrieve._internal.providers.plugin import ProviderPlugin, register_plugin
    from rivretrieve._internal.registry import _registry
    from rivretrieve._internal.request_planning import (
        ConsumerNeed,
        ObservationPlan,
        PlannedObservationRequest,
        failure_targets_for_consumers,
    )
    from rivretrieve._internal.source_series import (
        ParsedSeries,
        PhysicalFacts,
        known,
        stable_id,
    )
    from rivretrieve._internal.store.validation import ObservationStoreRefusedError
    from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    live_cat = tmp_path / "zz_synth_live" / "catalogue"
    catonly_cat = tmp_path / "zz_synth_catonly" / "catalogue"
    _write_synthetic_v4_catalogue(live_cat, "zz_synth_live")
    _write_synthetic_v4_catalogue(catonly_cat, "zz_synth_catonly")

    cfg = ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={
            ProductId("discharge_daily_mean"): ProductConfig(
                coordinates=SourceCoordinates("Q"),
                unit=Unit.M3_S,
                semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")),
            )
        },
    )
    win = ProductWindowDeclarations(
        products={
            ProductId("discharge_daily_mean"): WindowDeclaration(
                granularity=WindowGranularity("year-month"),
                rendering=WindowRenderingVocabulary.YEAR_MONTH,
                stop_convention=StopConvention.INCLUSIVE,
            )
        }
    )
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

    class _Planner:
        def plan_lookups(self, needs, config):
            return ()

        def plan_observations(self, needs: tuple[ConsumerNeed, ...], lookups, config):
            requests = tuple(
                PlannedObservationRequest(
                    consumers=(need,),
                    request=TransportRequest(HttpMethod.GET, f"https://example.test/obs/{need.station}"),
                    source_coordinates=config.products[need.product].coordinates,
                    fetch_window=need.fetch_window,
                    service_id="zz_synth_live.api",
                    failure_targets=failure_targets_for_consumers((need,)),
                )
                for need in needs
            )
            return ObservationPlan(requests=requests)

    from rivretrieve._internal.engine import WithIssues
    from rivretrieve._internal.provider_series import NATIVE_SCHEMA, SeriesMapping, parse_mapped_series

    mapping = SeriesMapping(
        namespace="zz_synth_live.q",
        published_id="Q",
        quantity="discharge",
        source_unit="m3/s",
        normalized_unit="m3/s",
        frequency="P1D",
        statistic="mean",
        day_definition=None,
        time_zone="+00:00",
        evidence=("https://example.test/docs",),
        temporal_support="interval",
        label_time="00:00",
    )

    def _parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
        station, product = payload.station_products[0]
        frame = pl.DataFrame(
            {
                "station_id": [station],
                "product_id": [str(product)],
                "time": [datetime(2024, 1, 1)],
                "value": [12.5],
                "time_zone": ["+00:00"],
            },
            schema=NATIVE_SCHEMA,
        )
        return parse_mapped_series(
            payload,
            config,
            provider="zz_synth_live",
            mappings={"discharge_daily_mean": mapping},
            native_parse=lambda _payload, _cfg: WithIssues(value=frame, issues=()),
        )

    class _Stages:
        observation_source = "live"
        config = cfg
        window_declarations = win
        request_planner = _Planner()
        parse = staticmethod(_parse)

    live_plugin = ProviderPlugin(
        provider_id="zz_synth_live",
        countries=("LTU",),
        catalogue=live_cat,
        observations=LiveStages(stages_loader=lambda: _Stages),
        service_policies=(_policy("zz_synth_live.api"),),
    )
    catonly_plugin = ProviderPlugin(
        provider_id="zz_synth_catonly",
        countries=("DNK",),
        catalogue=catonly_cat,
        observations=CatalogueOnly(),
    )

    register_plugin(_registry, live_plugin, cache_root=tmp_path / "cache")
    register_plugin(_registry, catonly_plugin, cache_root=tmp_path / "cache")
    try:
        assert "zz_synth_live" in rr.providers()["provider_id"].to_list()
        assert "zz_synth_catonly" in rr.providers()["provider_id"].to_list()
        assert rr.policy("zz_synth_live").services[0].service_id == "zz_synth_live.api"
        assert rr.products("zz_synth_live") == ["discharge_daily_mean"]

        sel = rr.find(provider="zz_synth_live")
        picked = rr.pick(sel, station="S1")
        assert rr.series(picked).height == 1

        meta_core = rr.metadata(picked)
        assert meta_core["station_name"].to_list() == ["Alpha"]
        meta_extra = rr.metadata(picked, extra=True)
        assert meta_extra["region_code"].to_list() == ["R1"]
        assert "zz_synth_live" in rr.metadata_by_provider(picked)

        fields_single = rr.metadata_fields("zz_synth_live")
        assert set(fields_single["column"].to_list()) == {"station_label", "region_code"}
        fields_all = rr.metadata_fields()
        assert "zz_synth_live" in fields_all["provider_id"].to_list()

        desc = rr.describe("zz_synth_live")
        assert desc["name"] == "rivretrieve-zz_synth_live-catalogue"
        ev = rr.provenance("zz_synth_live")
        assert ev.header.provider_id == "zz_synth_live"

        bundle = rr.to_bundle(picked, include_provenance=True)
        restored = rr.from_bundle(bundle)
        assert rr.series(restored).height == 1
        bprov = rr.bundle_provenance(bundle)
        assert bprov["zz_synth_live"].header.provider_id == "zz_synth_live"

        assert rr.cache_status("zz_synth_live").presence.value == "absent"
        assert rr.clear_cache("zz_synth_live").existed is False
        assert rr.recover_cache("zz_synth_live").status.presence.value == "absent"
        with pytest.raises(ObservationStoreRefusedError):
            rr.audit_cache("zz_synth_live")

        class _FakeTransport:
            def send(self, request: TransportRequest) -> TransportResponse:
                from datetime import UTC

                return TransportResponse(
                    status_code=200,
                    content=b"{}",
                    url=request.url,
                    retrieved_at=datetime(2024, 1, 2, tzinfo=UTC),
                    content_type="application/json",
                    request_parameters=(),
                )

        monkeypatch.setattr(discovery, "HttpClient", lambda *args, **kwargs: _FakeTransport())
        fetched = rr.fetch(picked, start="2024-01-01", end="2024-01-02")
        assert fetched.data["value"].to_list() == [12.5]
        fetched_map = rr.fetch_by_provider(picked, start="2024-01-01", end="2024-01-02")
        assert fetched_map["zz_synth_live"].data["value"].to_list() == [12.5]

        catonly_sel = rr.find(provider="zz_synth_catonly")
        with pytest.raises(ObservationsUnavailableError):
            rr.fetch(catonly_sel, start="2024-01-01", end="2024-01-02")
        with pytest.raises(BulkOperationsUnavailableError):
            rr.download("zz_synth_catonly")
    finally:
        for pid in ("zz_synth_live", "zz_synth_catonly"):
            if pid in _registry.list_provider_ids():
                _registry.unregister(pid)


def test_synthetic_bulk_plugin_download_routes_through_registry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib
    from datetime import date, datetime

    import polars as pl

    import rivretrieve as rr
    from rivretrieve._internal.engine import (
        CacheConfig,
        Daily,
        DailyLabelTime,
        DayDefinition,
        ObservationStoreConfig,
        ProductConfig,
        ProviderConfig,
        SourceCoordinates,
        Unit,
        ZoneValue,
    )
    from rivretrieve._internal.primitives import ProductId, ProviderId
    from rivretrieve._internal.providers.plugin import ProviderPlugin, register_plugin
    from rivretrieve._internal.providers.registration import (
        BulkCompileRequest,
        BulkDownloadRequest,
        DownloadedBulkArtifact,
    )
    from rivretrieve._internal.registry import _registry
    from rivretrieve._internal.source_series import (
        PhysicalFacts,
        SourceIdentity,
        SourceSeries,
        known,
        stable_id,
    )
    from rivretrieve._internal.store import (
        ENGINE_COLUMN_TYPES,
        ArtifactChecksum,
        Disposition,
        NativeStoreRows,
        PublisherArtifact,
        SourceColumn,
        SourceColumnDisposition,
        StoreCompileRequest,
        ValidatedStore,
        ValueState,
        compile_store,
    )

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    bulk_cat = tmp_path / "zz_synth_bulk" / "catalogue"
    _write_synthetic_v4_catalogue(bulk_cat, "zz_synth_bulk")
    calls: list[str] = []

    cfg = ProviderConfig(
        zone=ZoneValue("+00:00"),
        products={
            ProductId("discharge_daily_mean"): ProductConfig(
                coordinates=SourceCoordinates("Q"),
                unit=Unit.M3_S,
                semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00")),
            )
        },
        cache=CacheConfig(store=ObservationStoreConfig(format_version=1)),
    )

    def _download(request: BulkDownloadRequest) -> tuple[DownloadedBulkArtifact, ...]:
        calls.append("download")
        request.destination.write_bytes(b"payload")
        return (DownloadedBulkArtifact(request.destination, "https://example.test/archive.zip", date(2026, 1, 1)),)

    def _compile(request: BulkCompileRequest) -> ValidatedStore:
        calls.append("compile")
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
        identity = SourceIdentity(
            namespace="zz_synth_bulk.q",
            published_id="Q",
            origin="mapping",
            evidence=("https://example.test/docs",),
        )
        sid = stable_id("zz_synth_bulk", "S1", "discharge_daily_mean", identity.namespace, identity.published_id)
        series = SourceSeries(
            provider_id="zz_synth_bulk",
            station_id="S1",
            product_id="discharge_daily_mean",
            series_id=sid,
            identity=identity,
            facts=(facts,),
        )
        artifact = request.publisher_artifacts[0]
        raw = artifact.path.read_bytes()
        pub_artifact = PublisherArtifact(
            url=artifact.url,
            sha256=ArtifactChecksum(f"sha256:{hashlib.sha256(raw).hexdigest()}"),
        )
        rows = pl.DataFrame(
            {
                "product": ["discharge_daily_mean"],
                "station_id": ["S1"],
                "time": [datetime(2026, 1, 1)],
                "time_zone": ["+00:00"],
                "value": [12.5],
                "value_state": [ValueState.PUBLISHED_VALUE.value],
                "series_id": [sid],
                "facts_id": [facts.facts_id],
                "source_unit": ["m3/s"],
                "raw_q": [12.5],
            },
            schema={**ENGINE_COLUMN_TYPES, "raw_q": pl.Float64()},
        )
        col = SourceColumn("raw_q", "float64")
        return compile_store(
            StoreCompileRequest(
                destination=request.destination,
                provider_id=ProviderId("zz_synth_bulk"),
                compiler_version=request.compiler_version,
                built_at=request.built_at,
                source_vintage=artifact.source_vintage,
                publisher_artifact=pub_artifact,
                source_columns=(col,),
                source_column_dispositions=(SourceColumnDisposition("raw_q", Disposition.RETAINED, None, None),),
                series=(series,),
            ),
            NativeStoreRows(rows),
        )

    bulk_plugin = ProviderPlugin(
        provider_id="zz_synth_bulk",
        countries=("CHL",),
        catalogue=bulk_cat,
        observations=BulkStore(
            config_loader=lambda: cfg,
            download=_download,
            compile=_compile,
        ),
        service_policies=(_policy("zz_synth_bulk.archive"),),
    )
    register_plugin(_registry, bulk_plugin, cache_root=tmp_path / "cache")
    try:
        validated = rr.download("zz_synth_bulk")
        assert calls == ["download", "compile"]
        assert isinstance(validated, ValidatedStore)
        assert rr.cache_status("zz_synth_bulk").presence.value == "present"
    finally:
        if "zz_synth_bulk" in _registry.list_provider_ids():
            _registry.unregister("zz_synth_bulk")


def test_pilot_single_string_rename_propagates_across_runtime_and_maintainer_surfaces(tmp_path: Path) -> None:
    import importlib
    import shutil
    import sys

    from rivretrieve._internal.primitives import ProviderId

    src_pilot = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/lt_lhmt"
    pkg_parent = tmp_path / "renamed_providers_pkg"
    pkg_parent.mkdir()
    (pkg_parent / "__init__.py").write_text("", encoding="utf-8")
    dst_pilot = pkg_parent / "lt_renamed"
    shutil.copytree(src_pilot, dst_pilot, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    plugin_path = dst_pilot / "plugin.py"
    original_text = plugin_path.read_text(encoding="utf-8")
    assert original_text.count('ProviderId("lt_lhmt")') == 1
    plugin_path.write_text(
        original_text.replace('ProviderId("lt_lhmt")', 'ProviderId("lt_renamed")', 1),
        encoding="utf-8",
    )

    sys.path.insert(0, str(tmp_path))
    try:
        plugin_mod = importlib.import_module("renamed_providers_pkg.lt_renamed.plugin")
        config_mod = importlib.import_module("renamed_providers_pkg.lt_renamed.config")
        origins_mod = importlib.import_module("renamed_providers_pkg.lt_renamed.origins")
        cat_mod = importlib.import_module("renamed_providers_pkg.lt_renamed.catalogue_build")

        assert ProviderId("lt_renamed") == plugin_mod.PROVIDER_ID
        assert plugin_mod.PLUGIN.provider_id == "lt_renamed"
        assert plugin_mod.SERVICE_ID == "lt_renamed.meteo_lt"
        assert plugin_mod.PLUGIN.service_policies[0].service_id == "lt_renamed.meteo_lt"
        assert config_mod.SERIES_MAPPINGS["discharge_daily_mean"].namespace == "lt_renamed/waterDischarge"
        assert origins_mod.STATION_CATALOGUE_ORIGINS["provider_id"].value == "lt_renamed"
        assert cat_mod.CATALOGUE_PLUGIN.provider_id == "lt_renamed"
    finally:
        sys.path.remove(str(tmp_path))
        for name in [
            mod for mod in sys.modules if mod == "renamed_providers_pkg" or mod.startswith("renamed_providers_pkg.")
        ]:
            del sys.modules[name]


def test_fresh_subprocess_discovery_and_metadata_never_import_heavy_pilot_or_maintainer_modules() -> None:
    import subprocess
    import sys

    script = """
import sys
import rivretrieve as rr

rr.providers()
for pid in ("lt_lhmt", "dk_vanda", "cl_dga"):
    rr.policy(pid)
    rr.products(pid)
    sel = rr.find(provider=pid)
    rr.metadata(sel)
    rr.metadata_fields(pid)
    rr.describe(pid)
    rr.provenance(pid)

forbidden_modules = {
    "rivretrieve._internal.catalogues.plugin",
    "rivretrieve._internal.catalogues.cli",
}
for pid in ("lt_lhmt", "dk_vanda", "cl_dga"):
    for leaf in ("fetch", "parse", "bulk", "config", "series", "annotations", "origins", "generate_catalogue", "catalogue_build"):
        forbidden_modules.add(f"rivretrieve._internal.providers.{pid}.{leaf}")

loaded_forbidden = sorted(forbidden_modules & set(sys.modules))
assert not loaded_forbidden, f"Unexpected eager imports: {loaded_forbidden}"
"""
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_coverage_map_derives_pilot_and_multi_country_plugins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import importlib.util

    from rivretrieve._internal.providers.plugin import ProviderPlugin

    script_path = Path(__file__).parents[1] / "docs/scripts/coverage_map.py"
    spec = importlib.util.spec_from_file_location("coverage_map_under_test", script_path)
    assert spec is not None and spec.loader is not None
    coverage_map = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(coverage_map)

    for pilot_id, expected_iso in (("lt_lhmt", ("LTU",)), ("dk_vanda", ("DNK",)), ("cl_dga", ("CHL",))):
        assert pilot_id not in coverage_map._LEGACY_PROVIDER_COUNTRY
        assert coverage_map.PROVIDER_COUNTRIES[pilot_id] == expected_iso

    multi = ProviderPlugin(
        provider_id="zz_multi",
        countries=("CHE", "DEU"),
        catalogue=tmp_path / "catalogue",
        observations=CatalogueOnly(),
    )
    monkeypatch.setattr(coverage_map, "load_all_provider_plugins", lambda: (multi,))
    assert coverage_map.provider_countries() == {"zz_multi": ("CHE", "DEU")}


def test_registry_unregister_and_scoped_plugin_lifecycle(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.plugin import ProviderPlugin, scoped_plugin
    from rivretrieve._internal.registry import ProviderRegistry, UnknownProviderError

    reg = ProviderRegistry()
    cat = tmp_path / "zz_scoped" / "catalogue"
    _write_synthetic_v4_catalogue(cat, "zz_scoped")
    plugin = ProviderPlugin(
        provider_id="zz_scoped",
        countries=("NOR",),
        catalogue=cat,
        observations=CatalogueOnly(),
    )

    with pytest.raises(UnknownProviderError):
        reg.unregister("zz_scoped")

    with scoped_plugin(reg, plugin) as handle:
        assert handle.provider_id == "zz_scoped"
        assert "zz_scoped" in reg.list_provider_ids()
    assert "zz_scoped" not in reg.list_provider_ids()

    with pytest.raises(RuntimeError, match="boom"), scoped_plugin(reg, plugin):
        assert "zz_scoped" in reg.list_provider_ids()
        raise RuntimeError("boom")
    assert "zz_scoped" not in reg.list_provider_ids()


def test_metadata_fields_all_skips_memory_only_provider_without_catalogue_path(tmp_path: Path) -> None:
    from dataclasses import replace

    import rivretrieve as rr
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.registry import _registry

    cat = tmp_path / "zz_mem_only" / "catalogue"
    _write_synthetic_v4_catalogue(cat, "zz_mem_only")
    artifact = replace(load_packaged_catalogue_artifact(cat, on_issue="raise"), catalogue_dir=None)
    _registry.register("zz_mem_only", artifact)
    try:
        all_fields = rr.metadata_fields()
        assert all_fields.height > 0
        assert "zz_mem_only" not in all_fields["provider_id"].to_list()
        with pytest.raises(FatalContractError, match="unavailable"):
            rr.metadata_fields("zz_mem_only")
    finally:
        _registry.unregister("zz_mem_only")


def test_lazy_live_stages_validation_runs_once_per_handle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rivretrieve._internal.engine import ProviderConfig, ZoneValue
    from rivretrieve._internal.providers import registration
    from rivretrieve._internal.providers.plugin import ProviderPlugin, register_plugin
    from rivretrieve._internal.registry import ProviderRegistry
    from rivretrieve._internal.request_planning import ObservationPlan

    class _Planner:
        def plan_lookups(self, needs, config):
            return ()

        def plan_observations(self, needs, lookups, config):
            return ObservationPlan(requests=())

    class _ValidStages:
        observation_source = "live"
        config = ProviderConfig(zone=ZoneValue("+00:00"), products={})
        window_declarations = {}
        request_planner = _Planner()
        parse = staticmethod(lambda *args, **kwargs: None)

    calls = 0
    original = registration._validate_live_stages_contract

    def _counting_validator(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(registration, "_validate_live_stages_contract", _counting_validator)

    cat = tmp_path / "zz_cached_val" / "catalogue"
    _write_synthetic_v4_catalogue(cat, "zz_cached_val")
    plugin = ProviderPlugin(
        provider_id="zz_cached_val",
        countries=("LTU",),
        catalogue=cat,
        observations=LiveStages(stages_loader=lambda: _ValidStages),
        service_policies=(_policy("zz_cached_val.api"),),
    )
    reg = ProviderRegistry()
    handle = register_plugin(reg, plugin, lazy=True)
    assert calls == 0
    _ = handle._stages
    _ = handle._stages
    _ = handle._observation_source
    assert calls == 1


def test_eager_disk_backed_plugin_supports_describe_and_bundle_provenance(tmp_path: Path) -> None:
    from dataclasses import replace

    import rivretrieve as rr
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.providers.plugin import ProviderPlugin, scoped_plugin
    from rivretrieve._internal.registry import _registry

    cat = tmp_path / "zz_eager_disk" / "catalogue"
    _write_synthetic_v4_catalogue(cat, "zz_eager_disk")
    plugin = ProviderPlugin(
        provider_id="zz_eager_disk",
        countries=("NOR",),
        catalogue=cat,
        observations=CatalogueOnly(),
    )

    with scoped_plugin(_registry, plugin, lazy=False):
        descriptor = rr.describe("zz_eager_disk")
        assert descriptor["name"] == "rivretrieve-zz_eager_disk-catalogue"
        sel = rr.find(provider="zz_eager_disk")
        bundle_bytes = rr.to_bundle(sel, include_provenance=True)
        extracted = rr.bundle_provenance(bundle_bytes)
        assert "zz_eager_disk" in extracted

    mem_only_artifact = replace(load_packaged_catalogue_artifact(cat, on_issue="raise"), catalogue_dir=None)
    _registry.register("zz_eager_disk", mem_only_artifact)
    try:
        with pytest.raises(FatalContractError, match="unavailable in memory-only store"):
            rr.describe("zz_eager_disk")
    finally:
        _registry.unregister("zz_eager_disk")
