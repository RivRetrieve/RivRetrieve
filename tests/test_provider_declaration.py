"""provider plugin bootstrap : ProviderPlugins → AtomicRegistryRegistration."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.providers import plugin as plugin_module
from rivretrieve._internal.providers import registration
from rivretrieve._internal.providers.plugin import (
    ProviderPlugin,
    load_all_provider_plugins,
    register_lazy_plugins,
    register_plugin,
    register_plugins,
)
from rivretrieve._internal.providers.registration import (
    BulkStore,
    CatalogueOnly,
    CredentialHeaderBinding,
    LiveStages,
)
from rivretrieve._internal.registry import ProviderRegistry, _registry
from tests._synthetic import (
    SyntheticProviderFixture,
    build_bulk_config,
    build_live_stages,
    bulk_stage_spec,
    catalogue_only_spec,
    default_service_policy,
    live_hydro_spec,
)


def _synthetic_bulk_config():
    return build_bulk_config(bulk_stage_spec("xx_test"))


def _synthetic_live_stages():
    return build_live_stages(live_hydro_spec("xx_test"))


def test_duplicate_id_refuses_before_loading_a_plugin() -> None:
    calls: list[str] = []

    with pytest.raises(FatalContractError, match="duplicate provider id: xx_test"):
        load_all_provider_plugins(("xx_test", "xx_test"), plugin_loader=lambda provider_id: calls.append(provider_id))

    assert calls == []


def test_mismatched_identity_names_directory_and_catalogue(
    stub_packaged_catalogue_artifact,
    tmp_path: Path,
) -> None:
    plugin = ProviderPlugin("xx_test", ("NOR",), tmp_path / "catalogue", CatalogueOnly())
    artifact = stub_packaged_catalogue_artifact("xx_other")

    with pytest.raises(FatalContractError, match="directory id xx_test.*provider_id xx_other"):
        register_plugins(
            ProviderRegistry(),
            ("xx_test",),
            plugin_loader=lambda _provider_id: plugin,
            artifact_loader=lambda _path: artifact,
        )


def test_malformed_kind_names_provider_and_unrecognised_value(tmp_path: Path) -> None:
    plugin = ProviderPlugin("xx_test", ("NOR",), tmp_path / "catalogue", "live")  # ty: ignore[invalid-argument-type]

    with pytest.raises(FatalContractError, match="Provider xx_test.*unrecognised observation kind.*live"):
        load_all_provider_plugins(("xx_test",), plugin_loader=lambda _provider_id: plugin)


def test_live_stages_without_stage_contract_refuses_before_catalogue_loading(
    stub_packaged_catalogue_artifact,
    tmp_path: Path,
) -> None:
    plugin = ProviderPlugin("xx_test", ("NOR",), tmp_path / "catalogue", LiveStages(stages=object()))  # ty: ignore[invalid-argument-type]
    registry = ProviderRegistry()
    catalogue_loads: list[Path] = []

    with pytest.raises(FatalContractError, match="Provider xx_test.*malformed LiveStages.*stages"):
        register_plugins(
            registry,
            ("xx_test",),
            plugin_loader=lambda _provider_id: plugin,
            artifact_loader=lambda path: catalogue_loads.append(path) or stub_packaged_catalogue_artifact("xx_test"),
        )

    assert catalogue_loads == []
    assert registry.list_provider_ids() == []


@pytest.mark.parametrize("operation", ["download", "compile"])
def test_bulk_store_requires_callable_operations_before_catalogue_loading(
    operation: str,
    stub_packaged_catalogue_artifact,
    tmp_path: Path,
) -> None:
    operations = {
        "download": lambda request: request,
        "compile": lambda request: request,
    }
    operations[operation] = None  # ty: ignore[invalid-assignment]
    plugin = ProviderPlugin(
        "xx_test",
        ("NOR",),
        tmp_path / "catalogue",
        BulkStore(config=_synthetic_bulk_config(), **operations),
    )
    registry = ProviderRegistry()
    catalogue_loads: list[Path] = []

    with pytest.raises(
        FatalContractError,
        match=rf"Provider xx_test.*malformed BulkStore.*{operation}",
    ):
        register_plugins(
            registry,
            ("xx_test",),
            plugin_loader=lambda _provider_id: plugin,
            artifact_loader=lambda path: catalogue_loads.append(path) or stub_packaged_catalogue_artifact("xx_test"),
        )

    assert catalogue_loads == []
    assert registry.list_provider_ids() == []


def test_default_registration_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    original = plugin_module.register_lazy_plugins

    def counted_register_lazy_plugins(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(plugin_module, "register_lazy_plugins", counted_register_lazy_plugins)

    assert len(rr.providers()) == len(BUILTIN_PROVIDER_IDS)
    assert rr.find(provider=BUILTIN_PROVIDER_IDS[0])
    assert rr.products()
    assert calls == 1


def test_missing_catalogue_does_not_block_unrelated_provider_but_refuses_manifest_and_target(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.setattr(discovery, "_DEFAULT_PROVIDER_REGISTRATION_ENABLED", False)
    synthetic_provider.mount_catalogue_only(catalogue_only_spec("zz_healthy"))
    missing = tmp_path / "missing-catalogue"
    missing_plugin = ProviderPlugin(
        provider_id="zz_missing",
        countries=("NOR",),
        catalogue=missing,
        observations=CatalogueOnly(),
    )
    register_plugin(_registry, missing_plugin, cache_root=tmp_path / "cache", lazy=True)

    assert rr.find(provider="zz_healthy", station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    with pytest.raises(FatalContractError, match=rf"Packaged catalogue directory does not exist: {missing}"):
        rr.find(provider="zz_missing", station="S1")
    with pytest.raises(FatalContractError, match=rf"Packaged catalogue directory does not exist: {missing}"):
        rr.products("zz_missing")


def test_builtin_provider_plugins_state_their_required_credentials() -> None:
    plugins = {plugin.provider_id: plugin for plugin in load_all_provider_plugins(BUILTIN_PROVIDER_IDS)}

    assert plugins["no_nve"].required_credentials == ("NVE_API_KEY",)
    assert plugins["br_ana"].required_credentials == ("ANA_IDENTIFICADOR", "ANA_SENHA")
    assert all(
        plugin.required_credentials == ()
        for provider_id, plugin in plugins.items()
        if provider_id not in {"no_nve", "br_ana"}
    )


def test_environment_template_matches_declared_credentials() -> None:
    template = Path(__file__).parents[1] / ".env.example"
    assignments = {
        line.partition("=")[0]: line
        for line in template.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    }
    plugins = load_all_provider_plugins(BUILTIN_PROVIDER_IDS)
    expected: dict[str, tuple[str, bool]] = {}
    for item in plugins:
        for variable in item.required_credentials:
            expected[variable] = (item.provider_id, False)
        for variable in item.optional_credentials:
            expected[variable] = (item.provider_id, True)

    assert set(assignments) == set(expected)
    for variable, (provider_id, is_optional) in expected.items():
        line = assignments[variable]
        assert provider_id in line
        assert "https://" in line
        if is_optional:
            assert "optional" in line.casefold()


@pytest.mark.parametrize(
    "credentials",
    [
        ["TOKEN"],
        ("",),
        ("lowercase",),
        ("TOKEN", "TOKEN"),
        (1,),
    ],
)
def test_malformed_required_credentials_refuse_before_catalogue_loading(
    credentials: object,
    tmp_path: Path,
) -> None:
    plugin = ProviderPlugin(
        "xx_test",
        ("NOR",),
        tmp_path / "catalogue",
        CatalogueOnly(),
        required_credentials=cast("tuple[str, ...]", credentials),
    )

    with pytest.raises(FatalContractError, match="Provider xx_test has malformed required credentials"):
        load_all_provider_plugins(("xx_test",), plugin_loader=lambda _provider_id: plugin)


def test_live_credentials_require_exact_header_bindings(tmp_path: Path) -> None:
    plugin = ProviderPlugin(
        "xx_test",
        ("NOR",),
        tmp_path / "catalogue",
        LiveStages(stages=_synthetic_live_stages()),
        required_credentials=("TOKEN",),
    )

    with pytest.raises(FatalContractError, match="live credential bindings do not match"):
        load_all_provider_plugins(("xx_test",), plugin_loader=lambda _provider_id: plugin)


def test_credential_header_binding_rejects_undeclared_variable(tmp_path: Path) -> None:
    plugin = ProviderPlugin(
        "xx_test",
        ("NOR",),
        tmp_path / "catalogue",
        CatalogueOnly(),
        credential_headers=(CredentialHeaderBinding("TOKEN", "X-Token", ("https://example.test",)),),
    )

    with pytest.raises(FatalContractError, match="references undeclared variable 'TOKEN'"):
        load_all_provider_plugins(("xx_test",), plugin_loader=lambda _provider_id: plugin)


def _exchange_plugin(tmp_path: Path) -> ProviderPlugin:
    from rivretrieve._internal.authentication import ExchangeSpec
    from rivretrieve._internal.request_policy import OperatingRecommendation, PublisherServicePolicy

    return ProviderPlugin(
        "xx_test",
        ("BRA",),
        tmp_path / "catalogue",
        LiveStages(stages=_synthetic_live_stages()),
        required_credentials=("IDENTIFIER", "PASSWORD"),
        credential_exchange=registration.CredentialExchangeBinding(
            ExchangeSpec(
                exchange_url="https://auth.example.test/oauth/token",
                token_json_path=("items", "token"),
                output_scheme="Bearer",
                lifetime_seconds=3600,
                refresh_after_seconds=3300,
                allowed_data_origin="https://auth.example.test",
            ),
            (
                CredentialHeaderBinding("IDENTIFIER", "identificador", ("https://auth.example.test",)),
                CredentialHeaderBinding("PASSWORD", "senha", ("https://auth.example.test",)),
            ),
        ),
        service_policies=(
            PublisherServicePolicy(
                service_id="xx_exchange.api",
                host_origins=("https://auth.example.test",),
                operations=("observations",),
                recommendations=OperatingRecommendation(0.0, 1),
            ),
        ),
    )


def test_exchange_plugin_propagates_to_registry(tmp_path, stub_packaged_catalogue_artifact):
    plugin = _exchange_plugin(tmp_path)
    registry = ProviderRegistry()
    register_plugins(
        registry,
        ("xx_test",),
        plugin_loader=lambda _: plugin,
        artifact_loader=lambda _: stub_packaged_catalogue_artifact("xx_test"),
    )
    assert registry.get("xx_test").credential_exchange == plugin.credential_exchange
    assert registry.get("xx_test").credential_headers == ()


@pytest.mark.parametrize(
    "defect",
    [
        "mixed",
        "catalogue",
        "spec",
        "missing",
        "extra",
        "duplicate_variable",
        "duplicate_header",
        "origin",
        "extra_origin",
        "bindings",
        "binding",
    ],
)
def test_exchange_plugin_refuses_invalid_contract(tmp_path, defect):
    plugin = _exchange_plugin(tmp_path)
    exchange = plugin.credential_exchange
    assert exchange is not None
    bindings = exchange.credential_headers
    if defect == "mixed":
        plugin = replace(plugin, credential_headers=bindings)
    elif defect == "catalogue":
        plugin = replace(plugin, observations=CatalogueOnly())
    elif defect == "spec":
        exchange = replace(exchange, spec="ana")
    elif defect == "missing":
        exchange = replace(exchange, credential_headers=bindings[:1])
    elif defect == "extra":
        exchange = replace(exchange, credential_headers=(*bindings, replace(bindings[0], variable="OTHER")))
    elif defect == "duplicate_variable":
        exchange = replace(exchange, credential_headers=(bindings[0], bindings[0]))
    elif defect == "duplicate_header":
        exchange = replace(exchange, credential_headers=(bindings[0], replace(bindings[1], header="IDENTIFICADOR")))
    elif defect == "origin":
        exchange = replace(
            exchange, credential_headers=(replace(bindings[0], origins=("https://other.test",)), bindings[1])
        )
    elif defect == "extra_origin":
        exchange = replace(
            exchange,
            credential_headers=(
                replace(bindings[0], origins=("https://www.ana.gov.br", "https://other.test")),
                bindings[1],
            ),
        )
    elif defect == "bindings":
        exchange = replace(exchange, credential_headers=list(bindings))
    elif defect == "binding":
        exchange = replace(exchange, credential_headers=("bad",))
    plugin = replace(plugin, credential_exchange=exchange)
    with pytest.raises(FatalContractError):
        load_all_provider_plugins(("xx_test",), plugin_loader=lambda _: plugin)


def test_live_stages_rejects_compiled_store_but_accepts_max_retention(tmp_path: Path) -> None:
    from datetime import timedelta

    from rivretrieve._internal.engine import CacheConfig, ObservationStoreConfig, ProductWindowDeclarations

    base_stages = _synthetic_live_stages()
    policies = (default_service_policy("xx_test.api"),)

    class _WithStore:
        observation_source = "live"
        config = replace(base_stages.config, cache=CacheConfig(store=ObservationStoreConfig(format_version=1)))
        window_declarations = ProductWindowDeclarations(base_stages.window_declarations.products)
        request_planner = base_stages.request_planner
        parse = staticmethod(base_stages.parse)

    with pytest.raises(FatalContractError, match="LiveStages cannot declare a compiled store"):
        load_all_provider_plugins(
            ("xx_test",),
            eager_stages=True,
            plugin_loader=lambda _: ProviderPlugin(
                "xx_test",
                ("NOR",),
                tmp_path / "catalogue",
                LiveStages(stages=_WithStore),
                service_policies=policies,
            ),
        )

    class _WithRetention:
        observation_source = "live"
        config = replace(base_stages.config, cache=CacheConfig(max_retention=timedelta(days=30)))
        window_declarations = ProductWindowDeclarations(base_stages.window_declarations.products)
        request_planner = base_stages.request_planner
        parse = staticmethod(base_stages.parse)

    loaded = load_all_provider_plugins(
        ("xx_test",),
        eager_stages=True,
        plugin_loader=lambda _: ProviderPlugin(
            "xx_test",
            ("NOR",),
            tmp_path / "catalogue",
            LiveStages(stages=_WithRetention),
            service_policies=policies,
        ),
    )
    assert len(loaded) == 1


def test_lazy_live_stages_and_bulk_store_equality_and_thread_safety(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    def _loader_a() -> object:
        return object()

    def _loader_b() -> object:
        return object()

    def _dl(_req: object) -> tuple[()]:
        return ()

    def _cp(req: object) -> object:
        return req

    assert LiveStages(stages_loader=_loader_a) == LiveStages(stages_loader=_loader_a)
    assert LiveStages(stages_loader=_loader_a) != LiveStages(stages_loader=_loader_b)
    assert BulkStore(config_loader=_loader_a, download=_dl, compile=_cp) == BulkStore(  # type: ignore[arg-type]
        config_loader=_loader_a,
        download=_dl,
        compile=_cp,  # type: ignore[arg-type]
    )
    assert BulkStore(config_loader=_loader_a, download=_dl, compile=_cp) != BulkStore(  # type: ignore[arg-type]
        config_loader=_loader_b,
        download=_dl,
        compile=_cp,  # type: ignore[arg-type]
    )

    stage_calls = 0
    stages = _synthetic_live_stages()

    def _slow_stages() -> object:
        nonlocal stage_calls
        stage_calls += 1
        return stages

    live = LiveStages(stages_loader=_slow_stages)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = [f.result() for f in [pool.submit(lambda: live.stages) for _ in range(16)]]
    assert stage_calls == 1
    assert all(item is results[0] for item in results)

    cfg_calls = 0
    bulk_cfg = _synthetic_bulk_config()

    def _slow_cfg():
        nonlocal cfg_calls
        cfg_calls += 1
        return replace(bulk_cfg)

    bulk = BulkStore(config_loader=_slow_cfg, download=lambda req: (), compile=lambda req: req)  # type: ignore[arg-type]
    with ThreadPoolExecutor(max_workers=8) as pool:
        cfg_results = [f.result() for f in [pool.submit(lambda: bulk.config) for _ in range(16)]]
    assert cfg_calls == 1
    assert all(item is cfg_results[0] for item in cfg_results)


def test_bulk_store_validates_missing_observation_store_eagerly_and_lazily(tmp_path: Path) -> None:
    from rivretrieve._internal.engine import CacheConfig

    bad_cfg = replace(_synthetic_bulk_config(), cache=CacheConfig(store=None))
    lazy_bad = ProviderPlugin(
        "xx_test",
        ("NOR",),
        tmp_path / "catalogue",
        BulkStore(config_loader=lambda: bad_cfg, download=lambda req: (), compile=lambda req: req),  # type: ignore[arg-type]
        service_policies=(default_service_policy("xx_test.api"),),
    )
    with pytest.raises(FatalContractError, match="observation store"):
        load_all_provider_plugins(("xx_test",), eager_stages=True, plugin_loader=lambda _: lazy_bad)

    registry = ProviderRegistry()
    register_lazy_plugins(registry, ("xx_test",), plugin_loader=lambda _: lazy_bad, cache_root=tmp_path)
    with pytest.raises(FatalContractError, match="observation store"):
        _ = registry.get("xx_test")._store_config
