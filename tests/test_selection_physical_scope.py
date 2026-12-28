"""Public offline selection preserves physical intent and published alternatives."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from tests._synthetic import (
    ScriptedTransport,
    SyntheticCatalogueSpec,
    SyntheticObservationRow,
    SyntheticProductSpec,
    SyntheticProviderFixture,
    SyntheticSeriesSpec,
    SyntheticStationSpec,
    daily_discharge_product,
    daily_stage_product,
    instantaneous_discharge_product,
    synthetic_json_document,
    synthetic_series_payload,
)


def _dual_variant_spec(provider_id: str = "zz_variants") -> SyntheticCatalogueSpec:
    daily_q = daily_discharge_product(source_unit="m3/s", namespace=f"{provider_id}.discharge", published_id=None)
    daily_h = daily_stage_product(namespace=f"{provider_id}.stage", published_id=None)
    inst_q = instantaneous_discharge_product(source_unit="m3/s", namespace=f"{provider_id}.inst", published_id=None)
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        stations=(
            SyntheticStationSpec(station_id="S1", station_name="Alpha", latitude=46.0, longitude=7.0),
            SyntheticStationSpec(station_id="S2", station_name="Beta", latitude=47.0, longitude=8.0),
        ),
        products=(daily_q, daily_h, inst_q),
        series=(
            SyntheticSeriesSpec(
                station_id="S1",
                product_id="discharge_daily_mean",
                published_id="raw",
                variant="raw",
                namespace=f"{provider_id}.discharge",
                origin="catalogue",
            ),
            SyntheticSeriesSpec(
                station_id="S1",
                product_id="discharge_daily_mean",
                published_id="validated",
                variant="validated",
                namespace=f"{provider_id}.discharge",
                origin="catalogue",
            ),
            SyntheticSeriesSpec(
                station_id="S1",
                product_id="stage_daily_mean",
                published_id="validated",
                variant="validated",
                namespace=f"{provider_id}.stage",
                origin="catalogue",
            ),
            SyntheticSeriesSpec(
                station_id="S1",
                product_id="discharge_instantaneous",
                published_id="inst",
                variant="inst",
                namespace=f"{provider_id}.inst",
                origin="catalogue",
            ),
            SyntheticSeriesSpec(
                station_id="S2",
                product_id="discharge_daily_mean",
                published_id="validated",
                variant="validated",
                namespace=f"{provider_id}.discharge",
                origin="catalogue",
            ),
        ),
    )


def _wide_catalogue_spec(provider_id: str = "zz_wide") -> SyntheticCatalogueSpec:
    stations = tuple(
        SyntheticStationSpec(
            station_id=f"S{idx:04d}",
            station_name=f"Station {idx}",
            latitude=46.0 + (idx % 10) * 0.01,
            longitude=7.0 + (idx % 10) * 0.01,
        )
        for idx in range(260)
    )
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        stations=stations,
        products=(
            daily_discharge_product(source_unit="m3/s"),
            daily_stage_product(),
        ),
    )


def test_daily_discharge_discovery_includes_both_ana_consistency_series(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    def forbidden_transport():
        raise AssertionError("offline discovery must not acquire observations")

    monkeypatch.setattr(discovery, "HttpClient", forbidden_transport)
    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selected = rr.find(provider="zz_variants", station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    inspected = rr.series(selected)
    assert set(inspected["variant"].to_list()) == {"raw", "validated"}
    assert inspected["series_id"].n_unique() == 2
    narrowed = rr.pick(selected, variant="validated")
    assert rr.series(narrowed)["variant"].to_list() == ["validated"]
    assert rr.series(selected).height == 2


def test_physical_find_and_pick_have_identical_matching_series(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    broad = rr.find(provider="zz_variants", station="S1", quantity="discharge")
    narrowed = rr.pick(broad, frequency="P1D", statistic="mean")
    direct = rr.find(provider="zz_variants", station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    pl_testing.assert_frame_equal(rr.series(narrowed), rr.series(direct))


def test_selection_bundle_preserves_scope_and_explicit_restriction(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selection = rr.find(provider="zz_variants", station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    narrowed = rr.pick(selection, variant="validated")
    restored = rr.from_bundle(rr.to_bundle(narrowed))
    assert restored.scope == narrowed.scope
    assert restored.known_series == narrowed.known_series
    assert restored.inventories == narrowed.inventories
    assert restored.issues == narrowed.issues
    pl_testing.assert_frame_equal(rr.series(restored), rr.series(narrowed))


def test_disjoint_pick_is_named_empty_not_widened_scope(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from rivretrieve._internal.source_series import ScopeState

    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selection = rr.find(provider="zz_variants", station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    narrowed = rr.pick(rr.pick(selection, variant="raw"), variant="validated", on_issue="ignore")
    assert narrowed.scope.state is ScopeState.EMPTY
    assert rr.series(narrowed).is_empty()
    restored = rr.from_bundle(rr.to_bundle(narrowed))
    assert restored.scope.state is ScopeState.EMPTY
    assert rr.series(restored).is_empty()
    assert restored.issues == narrowed.issues


def test_explicit_unresolved_identity_survives_round_trip_without_sibling_fallback(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selection = rr.find(provider="zz_variants", station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    unresolved = rr.pick(selection, variant="response-owned-unseen-method", on_issue="ignore")
    assert unresolved.series == ()
    assert unresolved.scope.variants == ("response-owned-unseen-method",)
    assert unresolved.issues[-1].code == "selection.unresolved_inventory"
    restored = rr.from_bundle(rr.to_bundle(unresolved))
    assert restored.scope == unresolved.scope
    assert restored.known_series == unresolved.known_series
    assert restored.issues == unresolved.issues


@pytest.mark.parametrize("policy", ["raise", "warn", "ignore"])
def test_established_no_match_uses_issue_policy_without_fallback(
    policy: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from dataclasses import replace

    from rivretrieve._internal.issues import IssuePolicyError
    from rivretrieve._internal.source_series import InventoryCompleteness, InventorySnapshot

    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selection = rr.find(provider="zz_variants", station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    complete = InventorySnapshot(
        snapshot_id="test-complete-scope",
        scope=selection.scope,
        members=tuple(item.series_id for item in selection.series),
        completeness=InventoryCompleteness.COMPLETE,
        access="test-policy-contract",
        origin="response",
        evidence=("authored-policy-contract",),
    )
    selection = replace(selection, inventories=(complete,))
    if policy == "raise":
        with pytest.raises(IssuePolicyError):
            rr.pick(selection, variant="not-a-source-series", on_issue=policy)
    elif policy == "warn":
        with pytest.warns(RuntimeWarning, match="No source series"):
            result = rr.pick(selection, variant="not-a-source-series", on_issue=policy)
        assert result.series == ()
        assert result.issues[-1].code == "selection.no_match"
    else:
        result = rr.pick(selection, variant="not-a-source-series", on_issue=policy)
        assert result.series == ()
        assert result.issues[-1].code == "selection.no_match"


def test_complete_inventory_remains_complete_for_more_precise_physical_restriction(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from dataclasses import replace

    from rivretrieve._internal.source_series import InventoryCompleteness, InventorySnapshot

    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    broad = rr.find(provider="zz_variants", station="S1", quantity="discharge")
    inventory = InventorySnapshot(
        snapshot_id="contract-broad-scope",
        scope=broad.scope,
        members=tuple(item.series_id for item in broad.known_series),
        completeness=InventoryCompleteness.COMPLETE,
        access="contract-scope-containment",
        origin="response",
        evidence=("authored-contract",),
    )
    complete = replace(broad, inventories=(inventory,))
    selected = rr.pick(complete, frequency="P1D", statistic="mean", variant="not-published", on_issue="ignore")
    assert selected.series == ()
    assert selected.issues[-1].code == "selection.no_match"


def test_imported_selection_narrows_its_own_evidence_without_reloading_packaged_catalogues(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from rivretrieve._internal.registry import _registry

    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selection = rr.find(provider="zz_variants", station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    restored = rr.from_bundle(rr.to_bundle(selection))
    _registry.clear()
    calls = []
    original = discovery._ensure_default_providers_registered

    def counted_registration():
        calls.append("registration")
        return original()

    monkeypatch.setattr(discovery, "_ensure_default_providers_registered", counted_registration)
    narrowed = rr.pick(restored, variant="validated")
    assert rr.series(narrowed)["variant"].to_list() == ["validated"]
    assert calls == []


def test_series_inspection_associates_only_each_series_own_inventory(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from dataclasses import replace

    from rivretrieve._internal.source_series import InventoryCompleteness, InventorySnapshot

    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selection = rr.find(provider="zz_variants", station="S1")
    first, second, *_ = selection.series
    expected = {first.series_id: ["first"], second.series_id: ["second"]}
    inventories = tuple(
        InventorySnapshot(
            snapshot_id=name,
            scope=selection.scope,
            members=(identity,),
            completeness=InventoryCompleteness.INCOMPLETE,
            access="authored inspection control",
            origin="response",
            evidence=("synthetic inventory association",),
            reason="Authored subset for association testing",
        )
        for identity, names in expected.items()
        for name in names
    )
    inspected = rr.series(replace(selection, inventories=inventories))
    assert inspected.height >= 3
    for identity, inv_list in inspected.select("series_id", "inventory_ids").iter_rows():
        assert inv_list == expected.get(identity, [])


def test_public_product_shorthand_is_refused_instead_of_misclassifying_physical_meaning(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    with pytest.raises(TypeError, match="product"):
        rr.find(provider="zz_variants", product="discharge_daily_mean")
    selection = rr.find(provider="zz_variants", station="S1", quantity="discharge")
    with pytest.raises(TypeError, match="product"):
        rr.pick(selection, product="discharge_daily_mean")


@pytest.mark.usefixtures("reuse_packaged_catalogues")
@pytest.mark.recorded("tests/recordings/br_ana")
def test_explicit_catalogue_identity_routes_only_its_source_access(
    monkeypatch, tmp_path, retained_evidence_root: Path
) -> None:
    from tests.test_br_ana_public_daily import _authenticated_replay

    monkeypatch.chdir(tmp_path)
    transport = _authenticated_replay(retained_evidence_root, monkeypatch, "stage_daily_mean_consistido")
    selected = rr.pick(
        rr.find(provider="br_ana", station="15400000", quantity="stage", frequency="P1D", statistic="mean"),
        variant="consistido",
    )
    result = rr.fetch(selected, start="2020-01-10", end="2020-01-20", on_issue="ignore")
    assert result.data.height == 11
    assert transport.observation_calls == 1


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_nve_daily_resolution_does_not_make_instantaneous_version_a_mean() -> None:
    daily = rr.find(provider="no_nve", station="1.46.0", quantity="stage", frequency="P1D")
    inspected = rr.series(daily)
    assert set(inspected.select("published_id", "statistic").iter_rows()) == {("1", "mean"), ("2", "instantaneous")}
    mean = rr.pick(daily, statistic="mean")
    assert rr.series(mean)["published_id"].to_list() == ["1"]
    direct = rr.find(provider="no_nve", station="1.46.0", quantity="stage", frequency="P1D", statistic="mean")
    pl_testing.assert_frame_equal(rr.series(mean), rr.series(direct))


def test_prefetch_station_narrowing_exports_only_relevant_independent_inventory(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from io import BytesIO
    from zipfile import ZipFile

    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    broad = rr.find(provider="zz_variants", quantity="discharge")
    station_ids = rr.series(broad)["station_id"].unique().sort().to_list()[:2]
    assert len(station_ids) == 2
    two_stations = rr.pick(broad, station=station_ids)
    original_definitions = two_stations.known_series
    original_snapshots = two_stations.inventories
    selected = rr.pick(two_stations, station=station_ids[0])
    with ZipFile(BytesIO(rr.to_bundle(selected))) as archive:
        series_df = pl.read_parquet(BytesIO(archive.read("series.parquet")))
        inv_df = pl.read_parquet(BytesIO(archive.read("inventories.parquet")))
        loc_df = pl.read_parquet(BytesIO(archive.read("locations.parquet")))
    assert set(series_df["station_id"].to_list()) == {station_ids[0]}
    assert set(inv_df["scope_station_ids"].explode().to_list()) == {station_ids[0]}
    assert set(loc_df["station_id"].to_list()) == {station_ids[0]}
    assert two_stations.known_series == original_definitions
    assert two_stations.inventories == original_snapshots
    restored = rr.from_bundle(rr.to_bundle(selected))
    assert restored.known_series == selected.known_series
    assert restored.inventories == selected.inventories


def test_prefetch_coordinate_pruning_keeps_every_member_of_retained_broader_snapshot(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from dataclasses import replace

    from rivretrieve._internal.source_series import InventoryCompleteness, InventorySnapshot

    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    broad = rr.find(provider="zz_variants", quantity="discharge")
    stations = rr.series(broad)["station_id"].unique().sort().to_list()[:2]
    two = rr.pick(broad, station=stations)
    snapshot = InventorySnapshot(
        snapshot_id="contract-two-station-snapshot",
        scope=two.scope,
        members=tuple(item.series_id for item in two.known_series),
        completeness=InventoryCompleteness.INCOMPLETE,
        access="authored-coordinate-closure",
        origin="catalogue",
        evidence=("authored-coordinate-closure",),
        reason="Broader acquired scope retained unchanged for this contract test",
    )
    coupled = replace(two, inventories=(snapshot,))
    narrowed = rr.pick(coupled, station=stations[0])
    assert narrowed.inventories == (snapshot,)
    assert set(snapshot.members).issubset({item.series_id for item in narrowed.known_series})
    assert {item.station_id for item in narrowed.known_series} == set(stations)
    assert set(rr.series(narrowed)["station_id"].to_list()) == {stations[0]}
    restored = rr.from_bundle(rr.to_bundle(narrowed))
    assert restored.known_series == narrowed.known_series
    assert restored.inventories == narrowed.inventories


def test_source_series_inspection_preserves_each_selected_fact(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selected = rr.find(provider="zz_variants")
    expected = {(item.series_id, fact.facts_id) for item in selected.known_series for fact in item.facts}
    inspected = rr.series(selected)
    assert inspected.height == len(expected)
    assert set(inspected.select("series_id", "facts_id").iter_rows()) == expected


def test_inspection_orders_descriptors_without_sorting_a_wide_materialized_frame(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_wide_catalogue_spec())
    selected = rr.find(provider="zz_wide")
    original = pl.DataFrame.sort

    def checked_sort(self, *args, **kwargs):
        assert not (self.height > 512 and "series_id" in self.columns), (
            "Inspection sorted a fully materialized wide frame"
        )
        return original(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(pl.DataFrame, "sort", checked_sort)
        inspected = rr.series(selected)
    assert inspected.height > 512
    keys = ["provider_id", "station_id", "product_id", "series_id", "facts_id"]
    pl_testing.assert_frame_equal(inspected, inspected.sort(keys))


@pytest.mark.parametrize(
    ("field", "value", "choices"),
    [
        ("quantity", "water temperature", ("discharge", "stage", "temperature")),
        ("frequency", "dayly", ("PT15M", "PT1H", "P1D", "P1W", "P1M", "P1Y")),
        ("statistic", "average", ("mean", "min", "max", "instantaneous")),
        ("quantity", "Discharge", ("discharge", "stage", "temperature")),
        ("frequency", "annual", ("PT15M", "PT1H", "P1D", "P1W", "P1M", "P1Y")),
        ("statistic", "unknown", ("mean", "min", "max", "instantaneous")),
    ],
)
def test_unsupported_physical_filters_fail_at_selection(
    field,
    value,
    choices,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selected = rr.find(provider="zz_variants", quantity="temperature")
    for call in (
        lambda: rr.find(provider="zz_variants", **{field: value}, on_issue="ignore"),
        lambda: rr.pick(selected, **{field: value}, on_issue="ignore"),
    ):
        with pytest.raises(ValueError) as error:
            call()
        assert field in str(error.value)
        assert repr(value) in str(error.value)
        assert all(repr(choice) in str(error.value) for choice in choices)


@pytest.mark.parametrize("kind", ["unresolved", "complete", "contradictory"])
def test_valid_empty_fetch_reports_combined_physical_request(
    kind,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from dataclasses import replace

    from rivretrieve._internal.source_series import InventoryCompleteness, InventorySnapshot

    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selected = rr.find(provider="zz_variants", station="S1", quantity="stage")
    if kind == "complete":
        selected = replace(
            selected,
            inventories=(
                InventorySnapshot(
                    snapshot_id="authored-complete",
                    scope=selected.scope,
                    members=tuple(item.series_id for item in selected.known_series),
                    completeness=InventoryCompleteness.COMPLETE,
                    access="authored contract",
                    origin="response",
                    evidence=("authored contract",),
                ),
            ),
        )
    selected = rr.pick(selected, frequency="PT1H", statistic="max")
    if kind == "contradictory":
        selected = rr.pick(selected, quantity="discharge")
    expected = "unresolved_inventory" if kind == "unresolved" else "no_match"
    assert selected.empty_reason.code == expected
    assert selected.series == ()
    with pytest.raises(discovery.EmptySelectionError) as error:
        rr.fetch(selected, start="2023-01-01", end="2023-01-01", on_issue="ignore")
    assert error.value.reason.code == expected
    for predicate in selected.scope.predicates:
        assert f"{predicate.field}={predicate.value!r}" in str(error.value)


def test_result_pick_rejects_unsupported_physical_filters(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    pt10m = SyntheticProductSpec(
        product_id="discharge_10min_mean",
        quantity="discharge",
        frequency="PT10M",
        statistic="mean",
        temporal_support="interval",
        time_zone="+00:00",
        source_unit="m3/s",
        normalized_unit="m3/s",
        native_coordinate="Q_10m",
        published_id="Q10m",
    )
    spec = SyntheticCatalogueSpec(
        provider_id="zz_pick_live",
        stations=(SyntheticStationSpec(station_id="2018", station_name="Alpine"),),
        products=(pt10m,),
    )
    transport = ScriptedTransport(
        lambda req: synthetic_json_document(
            [
                synthetic_series_payload(
                    station_id="2018",
                    product_id="discharge_10min_mean",
                    published_id="Q10m",
                    namespace="zz_pick_live.Q_10m",
                    observations=[SyntheticObservationRow(datetime(2025, 1, 1, 0, 10), 42.5, "+00:00")],
                )
            ]
        )
    )
    synthetic_provider.mount_live(spec, transport=transport)
    selected = rr.find(provider="zz_pick_live", station="2018", quantity="discharge", frequency="PT10M")
    result = rr.fetch(selected, start="2025-01-01", end="2025-01-01", on_issue="ignore")
    for field, value, supported in (
        ("quantity", "water temperature", "temperature"),
        ("frequency", "dayly", "P1D"),
        ("statistic", "average", "mean"),
    ):
        with pytest.raises(ValueError) as error:
            rr.pick(result, **{field: value}, on_issue="ignore")
        assert field in str(error.value)
        assert repr(value) in str(error.value)
        assert repr(supported) in str(error.value)
    assert not rr.pick(result, frequency="PT10M", statistic="mean").data.is_empty()


@pytest.mark.parametrize(
    "field, values",
    [
        ("quantity", ("discharge", "stage", "temperature")),
        ("frequency", ("PT10M", "PT1H", "PT4H", "P1D", "P1W", "P1M", "P1Y")),
        ("statistic", ("mean", "min", "max", "instantaneous")),
    ],
)
def test_supported_queries_are_library_wide(
    field,
    values,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    broad = rr.find(provider="zz_variants", station="S1")
    for value in values:
        direct = rr.find(provider="zz_variants", station="S1", **{field: value})
        picked = rr.pick(broad, **{field: value})
        assert direct.scope == picked.scope
        assert direct.series == picked.series


def test_query_validation_does_not_narrow_preserved_source_facts(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    from dataclasses import replace

    from rivretrieve._internal.source_series import ClippingAxis, known

    synthetic_provider.mount_catalogue_only(_dual_variant_spec())
    selected = rr.find(provider="zz_variants", station="S1", quantity="discharge")
    definition = selected.known_series[0]
    facts = definition.facts[0].model_copy(
        update={
            "frequency": known("P2D", "authored evidence"),
            "clipping_axis": ClippingAxis.SOURCE_TIMESTAMP,
            "label_time": None,
            "statistic": known("publisher-specific-statistic", "authored evidence"),
        }
    )
    definition = definition.model_copy(update={"facts": (facts,)})
    selected = replace(selected, known_series=(definition,), inventories=())
    restored = rr.from_bundle(rr.to_bundle(selected))
    assert restored.known_series[0].facts[0].frequency.value == "P2D"
    assert restored.known_series[0].facts[0].statistic.value == "publisher-specific-statistic"
    assert rr.pick(restored, frequency="P1D").series == ()
    assert rr.pick(restored, frequency="P2D").series == (definition,)
    assert rr.pick(restored, statistic="mean").series == ()
    assert rr.pick(restored, quantity="discharge").series == (definition,)
