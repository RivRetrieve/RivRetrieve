"""Boundary probes are source-backed, small, and complete for every ported product."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal.discovery import EmptySelectionError
from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.providers.plugin import ProviderPlugin, load_all_provider_plugins
from rivretrieve._internal.providers.registration import (
    BulkStore,
    CatalogueOnly,
    DeclaredProvider,
    LiveStages,
    ProviderDeclaration,
    load_manifest,
)
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.store import StoreQuery, StoreRoot
from rivretrieve._internal.store.integrity import seal_store
from rivretrieve._internal.transport import HttpMethod, TransportRequest
from tests._boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    BoundaryProbe,
    BoundaryProbeContractError,
    BoundaryProbeHarness,
    StoreBoundaryProbe,
    WallClockExpectation,
    manifest_boundary_obligations,
    run_manifest_boundary_probes,
)
from tests._synthetic import (
    SyntheticProviderFixture,
    bulk_stage_spec,
    catalogue_only_spec,
    default_bulk_stage_rows,
    live_hydro_spec,
)

_PROVIDER = ProviderId("provider")
_PRODUCT = ProductId("flow_instantaneous")
_ASSERTIONS = {
    READING_COUNT: 2,
    FIRST_WALL_CLOCK_TIME: WallClockExpectation("2026-01-01T23:00:00", "+01:00"),
    LAST_WALL_CLOCK_TIME: WallClockExpectation("2026-01-02T00:00:00", "+01:00"),
}


def _recording() -> RecordingEnvelope:
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            "https://source.test/observations",
            {"start": "2026-01-01", "end": "2026-01-02"},
            ordinary_headers={"User-Agent": "RivRetrieve"},
        ),
        content=b'{"values":[]}',
        status_code=200,
        retrieved_at=datetime(2026, 1, 3, 4, 5, tzinfo=UTC),
        content_type="application/json",
    )


def _frame() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "time": [datetime(2026, 1, 1, 23), datetime(2026, 1, 2)],
            "time_zone": ["+01:00", "+01:00"],
            "value": [10.0, 11.0],
        }
    )


def _replaying_live_probe(provider_id: ProviderId, product_id: ProductId) -> BoundaryProbe:
    def run_probe(replay: ReplayTransport) -> pl.DataFrame:
        replay.send(
            TransportRequest(
                HttpMethod.GET,
                "https://source.test/observations",
                params={"start": "2026-01-01", "end": "2026-01-02"},
            )
        )
        return _frame()

    return BoundaryProbe(provider_id, product_id, (_recording(),), _ASSERTIONS, run_probe)


def _as_legacy_declared(plugin: ProviderPlugin) -> DeclaredProvider:
    return DeclaredProvider(
        plugin.provider_id,
        ProviderDeclaration(
            catalogue=plugin.catalogue,
            observations=plugin.observations,
            service_policies=plugin.service_policies,
        ),
    )


def test_invented_payload_cannot_ground_probe_and_runner_does_not_run() -> None:
    unknown = UnknownOriginFact()
    invented_payload = Payload(
        source_coordinates=SourceCoordinates("flow"),
        station_products=(("station", _PRODUCT),),
        fetch_window=_make_fetch_window(
            WindowEndpoint.from_datetime(datetime(2026, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2026, 1, 2)),
        ),
        content=b"invented",
        origin=SourceCallOrigin(unknown, unknown, unknown, unknown, unknown, unknown, unknown),
        prerequisite_calls=(),
    )
    ran = False

    def run_probe(_replay: object) -> pl.DataFrame:
        nonlocal ran
        ran = True
        return _frame()

    probe = BoundaryProbe(
        _PROVIDER,
        _PRODUCT,
        (cast("RecordingEnvelope", invented_payload),),
        _ASSERTIONS,
        run_probe,
    )
    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))

    with pytest.raises(
        BoundaryProbeContractError,
        match="no RecordingEnvelope carrying a recorded request and retrieval instant",
    ):
        harness.register(probe)

    assert ran is False


def test_oversized_probe_is_refused_naming_extra_assertion_without_running() -> None:
    ran = False

    def run_probe(_replay: object) -> pl.DataFrame:
        nonlocal ran
        ran = True
        return _frame()

    probe = BoundaryProbe(
        _PROVIDER,
        _PRODUCT,
        (_recording(),),
        {**_ASSERTIONS, "first_value": 10.0},
        run_probe,
    )
    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))

    with pytest.raises(BoundaryProbeContractError, match="extra assertion.*first_value"):
        harness.register(probe)

    assert ran is False


def test_unprobed_provider_product_is_refused_by_name_without_running_other_probe() -> None:
    ran = False

    def run_probe(_replay: object) -> pl.DataFrame:
        nonlocal ran
        ran = True
        return _frame()

    harness = BoundaryProbeHarness(
        (
            (_PROVIDER, _PRODUCT),
            (ProviderId("unprobed_provider"), ProductId("unprobed_product")),
        )
    )
    harness.register(BoundaryProbe(_PROVIDER, _PRODUCT, (_recording(),), _ASSERTIONS, run_probe))

    with pytest.raises(
        BoundaryProbeContractError,
        match="unprobed_provider/unprobed_product",
    ):
        harness.run()

    assert ran is False


def test_unexpected_extra_probe_is_refused_naming_provider_product_without_running() -> None:
    ran = False

    def run_probe(_replay: object) -> pl.DataFrame:
        nonlocal ran
        ran = True
        return _frame()

    extra_probe = BoundaryProbe(
        ProviderId("unexpected_provider"),
        ProductId("unexpected_product"),
        (_recording(),),
        _ASSERTIONS,
        run_probe,
    )
    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))

    with pytest.raises(
        BoundaryProbeContractError,
        match="not for a ported provider-product: unexpected_provider/unexpected_product",
    ):
        harness.register(extra_probe)

    assert ran is False


def test_registered_probe_replays_and_checks_the_three_literals() -> None:
    def run_probe(replay: object) -> pl.DataFrame:
        assert isinstance(replay, ReplayTransport)
        replay.send(
            TransportRequest(
                HttpMethod.GET,
                "https://source.test/observations",
                params={"start": "2026-01-01", "end": "2026-01-02"},
            )
        )
        return _frame()

    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))
    harness.register(BoundaryProbe(_PROVIDER, _PRODUCT, (_recording(),), _ASSERTIONS, run_probe))

    (result,) = harness.run()

    assert result.equals(_frame())


def test_probe_assertion_mismatch_reports_provider_product_and_reason() -> None:
    mismatched_assertions = {
        **_ASSERTIONS,
        READING_COUNT: 3,
    }

    def run_probe(replay: ReplayTransport) -> pl.DataFrame:
        replay.send(
            TransportRequest(
                HttpMethod.GET,
                "https://source.test/observations",
                params={"start": "2026-01-01", "end": "2026-01-02"},
            )
        )
        return _frame()

    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))
    harness.register(BoundaryProbe(_PROVIDER, _PRODUCT, (_recording(),), mismatched_assertions, run_probe))

    with pytest.raises(
        BoundaryProbeContractError,
        match="provider/flow_instantaneous reading_count differs: expected 3, got 2",
    ):
        harness.run()


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_ba_fhmzbih_daily_mean_absent_and_unestablished_physical_request_refused(monkeypatch) -> None:
    product_id = "discharge_daily_mean"
    assert product_id not in rr.products("ba_fhmzbih")
    selection = rr.find(
        provider="ba_fhmzbih",
        station="4024",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    assert [(item.field, item.value) for item in selection.scope.predicates] == [
        ("quantity", "discharge"),
        ("frequency", "P1D"),
        ("statistic", "mean"),
    ]

    def forbidden_transport():
        pytest.fail("Unestablished physical selection must not start retrieval")

    monkeypatch.setattr("rivretrieve._internal.discovery.HttpClient", forbidden_transport)

    with pytest.raises(EmptySelectionError, match="ba_fhmzbih") as exc_info:
        rr.fetch(selection, start="2025-03-23", end="2025-03-26")

    assert exc_info.value.reason.provider_ids == ("ba_fhmzbih",)
    assert exc_info.value.reason.station_ids == ("4024",)
    assert exc_info.value.reason.product_ids == ()
    assert tuple(rr.products("ba_fhmzbih")) == (
        "discharge_reported",
        "stage_reported",
        "water_temperature_reported",
    )


def test_probe_that_does_not_replay_its_recording_is_refused() -> None:
    def run_probe(_replay: object) -> pl.DataFrame:
        return _frame()

    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))
    harness.register(BoundaryProbe(_PROVIDER, _PRODUCT, (_recording(),), _ASSERTIONS, run_probe))

    with pytest.raises(
        BoundaryProbeContractError,
        match="did not replay recorded request.*source.test/observations",
    ):
        harness.run()


def test_store_boundary_probe_reads_validated_store_at_declared_query(tmp_path: Path) -> None:
    fixture = Path(__file__).parent / "test_data" / "source_series_store_conformance" / "valid_future_austria"
    store = StoreRoot(tmp_path / "store")
    shutil.copytree(fixture, store)
    provider_id = ProviderId("fixture_bulk")
    seal_store(store, provider_id)
    product_id = ProductId("level")
    query = StoreQuery(
        store=store,
        provider_id=provider_id,
        stations=("at-001",),
        products=(product_id,),
        start=datetime(2024, 1, 2, 7, 30),
        end=datetime(2024, 1, 2, 7, 30),
    )
    harness = BoundaryProbeHarness(((provider_id, product_id),))
    harness.register(
        StoreBoundaryProbe(
            provider_id=provider_id,
            product_id=product_id,
            query=query,
            assertions={
                READING_COUNT: 1,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2024-01-02T07:30:00", "Europe/Vienna"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2024-01-02T07:30:00", "Europe/Vienna"),
            },
        )
    )

    (result,) = harness.run()

    assert result.select("station_id", "product_id").row(0) == ("at-001", "level")


def test_store_probe_query_must_match_registered_provider_product() -> None:
    query = StoreQuery(
        store=StoreRoot(Path("unused")),
        provider_id=ProviderId("different"),
        stations=("station",),
        products=(_PRODUCT,),
        start=datetime(2026, 1, 1),
        end=datetime(2026, 1, 2),
    )
    probe = StoreBoundaryProbe(_PROVIDER, _PRODUCT, query, _ASSERTIONS)

    with pytest.raises(BoundaryProbeContractError, match="query provider different"):
        BoundaryProbeHarness(((_PROVIDER, _PRODUCT),)).register(probe)


def test_plugin_obligations_cover_live_bulk_and_exclude_catalogue_only(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_probe_live"))
    bulk = synthetic_provider.mount_bulk(bulk_stage_spec("zz_probe_bulk"))
    cat_only = synthetic_provider.mount_catalogue_only(catalogue_only_spec("zz_probe_catonly"))

    assert manifest_boundary_obligations(live.plugin) == (
        (ProviderId("zz_probe_live"), ProductId("discharge_daily_mean")),
        (ProviderId("zz_probe_live"), ProductId("discharge_instantaneous")),
    )
    assert manifest_boundary_obligations(bulk.plugin) == (
        (ProviderId("zz_probe_bulk"), ProductId("discharge_daily_mean")),
        (ProviderId("zz_probe_bulk"), ProductId("stage_daily_mean")),
    )
    assert manifest_boundary_obligations(cat_only.plugin) == ()
    assert manifest_boundary_obligations((live.plugin, bulk.plugin, cat_only.plugin)) == (
        (ProviderId("zz_probe_live"), ProductId("discharge_daily_mean")),
        (ProviderId("zz_probe_live"), ProductId("discharge_instantaneous")),
        (ProviderId("zz_probe_bulk"), ProductId("discharge_daily_mean")),
        (ProviderId("zz_probe_bulk"), ProductId("stage_daily_mean")),
    )


def test_plugin_probe_run_executes_live_and_bulk_and_skips_catalogue_only(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_probe_live"))
    bulk = synthetic_provider.mount_bulk(
        bulk_stage_spec("zz_probe_bulk"),
        rows=default_bulk_stage_rows(),
        precompile=True,
    )
    cat_only = synthetic_provider.mount_catalogue_only(catalogue_only_spec("zz_probe_catonly"))

    live_probes = (
        _replaying_live_probe(live.provider_id, ProductId("discharge_daily_mean")),
        _replaying_live_probe(live.provider_id, ProductId("discharge_instantaneous")),
    )
    bulk_assertions = {
        READING_COUNT: 1,
        FIRST_WALL_CLOCK_TIME: WallClockExpectation("2020-01-01T00:00:00", "+00:00"),
        LAST_WALL_CLOCK_TIME: WallClockExpectation("2020-01-01T00:00:00", "+00:00"),
    }
    bulk_probes = tuple(
        StoreBoundaryProbe(
            provider_id=bulk.provider_id,
            product_id=product_id,
            query=StoreQuery(
                store=bulk.store_root,
                provider_id=bulk.provider_id,
                stations=("B1",),
                products=(product_id,),
                start=datetime(2020, 1, 1),
                end=datetime(2020, 1, 1),
            ),
            assertions=bulk_assertions,
        )
        for product_id in (ProductId("discharge_daily_mean"), ProductId("stage_daily_mean"))
    )

    assert len(run_manifest_boundary_probes(live.plugin, live_probes)) == 2
    assert len(run_manifest_boundary_probes(bulk.plugin, bulk_probes)) == 2
    assert run_manifest_boundary_probes(cat_only.plugin, ()) == ()
    results = run_manifest_boundary_probes(
        (live.plugin, bulk.plugin, cat_only.plugin),
        (*live_probes, *bulk_probes),
    )
    assert len(results) == 4


def test_plugin_probe_run_refuses_missing_declared_products_by_name(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_probe_live"))
    bulk = synthetic_provider.mount_bulk(bulk_stage_spec("zz_probe_bulk"))
    cat_only = synthetic_provider.mount_catalogue_only(catalogue_only_spec("zz_probe_catonly"))

    with pytest.raises(BoundaryProbeContractError) as exc_info:
        run_manifest_boundary_probes((live.plugin, bulk.plugin, cat_only.plugin), ())

    message = str(exc_info.value)
    assert "zz_probe_live/discharge_daily_mean" in message
    assert "zz_probe_live/discharge_instantaneous" in message
    assert "zz_probe_bulk/discharge_daily_mean" in message
    assert "zz_probe_bulk/stage_daily_mean" in message
    assert "zz_probe_catonly" not in message


def test_plugin_probe_run_refuses_unexpected_extra_probe(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_probe_live"))
    cat_only = synthetic_provider.mount_catalogue_only(catalogue_only_spec("zz_probe_catonly"))
    ran = False

    def run_extra(_replay: ReplayTransport) -> pl.DataFrame:
        nonlocal ran
        ran = True
        return _frame()

    extra_probe = BoundaryProbe(
        cat_only.provider_id,
        ProductId("discharge_daily_mean"),
        (_recording(),),
        _ASSERTIONS,
        run_extra,
    )

    with pytest.raises(
        BoundaryProbeContractError,
        match="not for a ported provider-product: zz_probe_catonly/discharge_daily_mean",
    ):
        run_manifest_boundary_probes((live.plugin, cat_only.plugin), (extra_probe,))

    assert ran is False


def test_plugin_obligation_refuses_wrong_evidence_kind_before_execution(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_probe_live"))
    bulk = synthetic_provider.mount_bulk(bulk_stage_spec("zz_probe_bulk"))

    store_probe_for_live = StoreBoundaryProbe(
        live.provider_id,
        ProductId("discharge_instantaneous"),
        StoreQuery(
            store=StoreRoot(Path("must-not-be-read")),
            provider_id=live.provider_id,
            stations=("S1",),
            products=(ProductId("discharge_instantaneous"),),
            start=datetime(2020, 7, 1),
            end=datetime(2020, 7, 1, 23),
        ),
        _ASSERTIONS,
    )
    with pytest.raises(BoundaryProbeContractError, match="LiveStages.*requires ReplayTransport evidence"):
        run_manifest_boundary_probes(live.plugin, (store_probe_for_live,))

    ran = False

    def run_live_for_bulk(_replay: ReplayTransport) -> pl.DataFrame:
        nonlocal ran
        ran = True
        return _frame()

    live_probe_for_bulk = BoundaryProbe(
        bulk.provider_id,
        ProductId("discharge_daily_mean"),
        (_recording(),),
        _ASSERTIONS,
        run_live_for_bulk,
    )
    with pytest.raises(BoundaryProbeContractError, match="BulkStore.*requires validated-store evidence"):
        run_manifest_boundary_probes(bulk.plugin, (live_probe_for_bulk,))

    assert ran is False


def test_legacy_declared_provider_compatibility_and_mixed_sequences(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    live = synthetic_provider.mount_live(live_hydro_spec("zz_legacy_live"))
    bulk = synthetic_provider.mount_bulk(
        bulk_stage_spec("zz_plugin_bulk"),
        rows=default_bulk_stage_rows(),
        precompile=True,
    )
    cat_only = synthetic_provider.mount_catalogue_only(catalogue_only_spec("zz_legacy_catonly"))

    declared_live = _as_legacy_declared(live.plugin)
    declared_cat = _as_legacy_declared(cat_only.plugin)

    assert manifest_boundary_obligations(declared_live) == (
        (ProviderId("zz_legacy_live"), ProductId("discharge_daily_mean")),
        (ProviderId("zz_legacy_live"), ProductId("discharge_instantaneous")),
    )
    assert manifest_boundary_obligations((declared_live, bulk.plugin, declared_cat)) == (
        (ProviderId("zz_legacy_live"), ProductId("discharge_daily_mean")),
        (ProviderId("zz_legacy_live"), ProductId("discharge_instantaneous")),
        (ProviderId("zz_plugin_bulk"), ProductId("discharge_daily_mean")),
        (ProviderId("zz_plugin_bulk"), ProductId("stage_daily_mean")),
    )

    with pytest.raises(BoundaryProbeContractError, match="zz_legacy_live/discharge_daily_mean"):
        run_manifest_boundary_probes((declared_live, bulk.plugin, declared_cat), ())

    live_probes = (
        _replaying_live_probe(live.provider_id, ProductId("discharge_daily_mean")),
        _replaying_live_probe(live.provider_id, ProductId("discharge_instantaneous")),
    )
    bulk_assertions = {
        READING_COUNT: 1,
        FIRST_WALL_CLOCK_TIME: WallClockExpectation("2020-01-01T00:00:00", "+00:00"),
        LAST_WALL_CLOCK_TIME: WallClockExpectation("2020-01-01T00:00:00", "+00:00"),
    }
    bulk_probes = tuple(
        StoreBoundaryProbe(
            provider_id=bulk.provider_id,
            product_id=product_id,
            query=StoreQuery(
                store=bulk.store_root,
                provider_id=bulk.provider_id,
                stations=("B1",),
                products=(product_id,),
                start=datetime(2020, 1, 1),
                end=datetime(2020, 1, 1),
            ),
            assertions=bulk_assertions,
        )
        for product_id in (ProductId("discharge_daily_mean"), ProductId("stage_daily_mean"))
    )

    results = run_manifest_boundary_probes(
        (declared_live, bulk.plugin, declared_cat),
        (*live_probes, *bulk_probes),
    )
    assert len(results) == 4


def test_invalid_declared_provider_entry_is_refused() -> None:
    with pytest.raises(TypeError, match="DeclaredProvider or ProviderPlugin"):
        manifest_boundary_obligations((cast("ProviderPlugin", object()),))

    with pytest.raises(TypeError, match="DeclaredProvider or ProviderPlugin"):
        run_manifest_boundary_probes((cast("ProviderPlugin", object()),), ())


def test_builtin_plugins_define_complete_obligations_consistent_with_catalogues() -> None:
    plugins = load_all_provider_plugins()
    assert tuple(plugin.provider_id for plugin in plugins) == tuple(BUILTIN_PROVIDER_IDS)

    obligations = manifest_boundary_obligations(plugins)
    assert len(obligations) == len(set(obligations))

    expected: list[tuple[ProviderId, ProductId]] = []
    for plugin in plugins:
        catalogue_products = sorted(pl.read_parquet(plugin.catalogue / "products.parquet")["product_id"].to_list())
        plugin_obligations = manifest_boundary_obligations(plugin)
        observations = plugin.observations
        if isinstance(observations, CatalogueOnly):
            assert plugin_obligations == ()
            continue
        if isinstance(observations, LiveStages):
            declared_products = sorted(str(pid) for pid in observations.stages.config.products)
        elif isinstance(observations, BulkStore):
            declared_products = sorted(str(pid) for pid in observations.config.products)
        else:
            pytest.fail(f"Unexpected observation kind for {plugin.provider_id}: {observations!r}")
        assert declared_products == catalogue_products
        assert len(declared_products) > 0
        expected_for_plugin = tuple((ProviderId(plugin.provider_id), ProductId(pid)) for pid in catalogue_products)
        assert plugin_obligations == expected_for_plugin
        expected.extend(expected_for_plugin)

    assert obligations == tuple(expected)
    assert obligations == manifest_boundary_obligations(load_manifest(BUILTIN_PROVIDER_IDS))
