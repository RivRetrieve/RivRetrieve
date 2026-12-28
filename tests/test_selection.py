"""Public selection contracts for physical facts, immutable scope and durable evidence."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import polars as pl
import polars.testing as pl_testing
import pytest
from pydantic import ValidationError

import rivretrieve as rr
from rivretrieve._internal.registry import UnknownProviderError
from rivretrieve._internal.selection import UnknownStationError, _station_frame
from rivretrieve._internal.source_series import InventoryCompleteness, RestrictionKind
from tests._synthetic import (
    SyntheticCatalogueSpec,
    SyntheticProductSpec,
    SyntheticProviderFixture,
    SyntheticStationSpec,
    daily_discharge_product,
    instantaneous_discharge_product,
)


def _primary_spec(provider_id: str = "zz_sel_a") -> SyntheticCatalogueSpec:
    stage_inst = SyntheticProductSpec(
        product_id="stage_instantaneous",
        quantity="stage",
        frequency=None,
        statistic="instantaneous",
        temporal_support="instantaneous",
        time_zone="+00:00",
        source_unit="m",
        normalized_unit="m",
        native_coordinate="H_inst",
        published_id="H-inst",
    )
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        stations=(
            SyntheticStationSpec(
                station_id="01646500",
                station_name="Alpha",
                latitude=38.949777777777776,
                longitude=-77.12763888888888,
                crs="EPSG:4326",
            ),
            SyntheticStationSpec(
                station_id="01010000",
                station_name="Shared",
                latitude=45.0,
                longitude=-70.0,
                crs="EPSG:4326",
            ),
        ),
        products=(
            daily_discharge_product(source_unit="m3/s"),
            instantaneous_discharge_product(source_unit="m3/s"),
            stage_inst,
        ),
    )


def _secondary_spec(provider_id: str = "zz_sel_b") -> SyntheticCatalogueSpec:
    return SyntheticCatalogueSpec(
        provider_id=provider_id,
        stations=(
            SyntheticStationSpec(
                station_id="01010000",
                station_name="Shared Secondary",
                latitude=46.0,
                longitude=2.0,
                crs="EPSG:4326",
            ),
        ),
        products=(daily_discharge_product(source_unit="m3/s"),),
    )


def _keys(selection):
    return {(item.provider_id, item.station_id, item.product_id) for item in selection.series}


def test_selection_is_immutable_and_retains_all_matching_intent(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_primary_spec())
    selection = rr.find(provider="zz_sel_a", station="01646500")
    assert _keys(selection) == {
        ("zz_sel_a", "01646500", "discharge_daily_mean"),
        ("zz_sel_a", "01646500", "discharge_instantaneous"),
        ("zz_sel_a", "01646500", "stage_instantaneous"),
    }
    assert selection.scope.restriction is RestrictionKind.ALL
    with pytest.raises(FrozenInstanceError):
        selection.known_series = ()
    with pytest.raises(ValidationError):
        selection.series[0].product_id = "stage_daily_mean"


@pytest.mark.parametrize("extra", [{}, {"provider": "zz_sel_a"}, {"provider": "zz_sel_a", "station": "01646500"}])
def test_find_rejects_removed_product_keyword(
    extra,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_primary_spec())
    with pytest.raises(TypeError, match="product"):
        rr.find(product="stage_daily_mea", **extra)


def test_find_rejects_near_miss_station_without_correction(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_primary_spec())
    with pytest.raises(UnknownStationError, match="0164650"):
        rr.find(provider="zz_sel_a", station="0164650")


def test_unlisted_edge_does_not_claim_exhaustive_absence(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_primary_spec())
    selection = rr.find(provider="zz_sel_a", station="01646500", quantity="stage", frequency="P1D", statistic="mean")
    assert selection.series == ()
    assert selection.empty_reason.code == "unresolved_inventory"
    assert selection.scope.station_ids == ("01646500",)
    assert selection.scope.product_ids == ()
    assert {(item.field, item.value) for item in selection.scope.predicates} == {
        ("quantity", "stage"),
        ("frequency", "P1D"),
        ("statistic", "mean"),
    }
    assert rr.series(selection).is_empty()


def test_static_catalogue_inventory_is_not_current_exhaustive_discovery(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_primary_spec())
    selected = rr.find(provider="zz_sel_a", station="01646500", quantity="discharge")
    assert selected.series
    assert selected.inventories
    assert all(item.completeness is not InventoryCompleteness.COMPLETE for item in selected.inventories)
    assert all(item.evidence and item.reason for item in selected.inventories)


def test_duplicate_bare_station_ids_keep_provider_scope(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_primary_spec("zz_sel_a"))
    synthetic_provider.mount_catalogue_only(_secondary_spec("zz_sel_b"))
    all_providers = rr.find(station="01010000")
    assert {item.provider_id for item in all_providers.series} == {"zz_sel_a", "zz_sel_b"}
    for provider in ("zz_sel_a", "zz_sel_b"):
        restricted = rr.find(provider=provider, station="01010000")
        assert {item.provider_id for item in restricted.series} == {provider}
        assert _keys(restricted).issubset(_keys(all_providers))


@pytest.mark.parametrize(
    ("filters", "error"),
    [
        ({"provider": ["zz_sel_a", "missing_provider"]}, UnknownProviderError),
        ({"quantity": 42}, ValidationError),
        ({"provider": "zz_sel_a", "station": ["01646500", "0164650"]}, UnknownStationError),
    ],
)
def test_invalid_pick_lists_fail_without_mutating_original(
    filters,
    error,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_primary_spec())
    selection = rr.find(provider="zz_sel_a", station="01646500")
    before = rr.to_bundle(selection)
    with pytest.raises(error):
        rr.pick(selection, **filters)
    assert rr.from_bundle(before).scope == selection.scope
    pl_testing.assert_frame_equal(rr.series(rr.from_bundle(before)), rr.series(selection))


def test_inspection_does_not_mutate_or_supply_scientific_import_evidence(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_primary_spec())
    selection = rr.find(
        provider="zz_sel_a", station="01646500", quantity="discharge", frequency="P1D", statistic="mean"
    )
    first = rr.as_frame(selection)
    second = rr.as_frame(selection)
    pl_testing.assert_frame_equal(first, second)
    assert first is not second
    first.replace_column(first.get_column_index("unit"), pl.Series("unit", ["invented"] * first.height))
    assert first["unit"].to_list() != rr.as_frame(selection)["unit"].to_list()
    with pytest.raises(ValueError, match="bundle"):
        rr.from_frame(first)
    restored = rr.from_bundle(rr.to_bundle(selection))
    pl_testing.assert_frame_equal(rr.series(restored), second)
    assert restored.scope == selection.scope
    assert restored.known_series == selection.known_series


def test_station_geometry_remains_separate_from_series_physics(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    synthetic_provider.mount_catalogue_only(_primary_spec())
    selection = rr.find(provider="zz_sel_a", station="01646500")
    frame = _station_frame(selection)
    expected = pl.DataFrame(
        {
            "provider_id": ["zz_sel_a"],
            "station_id": ["01646500"],
            "latitude": [38.949777777777776],
            "longitude": [-77.12763888888888],
            "crs": ["EPSG:4326"],
        }
    )
    pl_testing.assert_frame_equal(frame, expected)


@pytest.mark.parametrize(
    "frame",
    [
        pl.DataFrame(),
        pl.DataFrame({"provider_id": ["zz_sel_a"], "station_id": ["01646500"], "product_id": ["discharge_daily_mean"]}),
    ],
)
def test_old_frames_are_refused_before_catalogue_reconstruction(frame) -> None:
    with pytest.raises(ValueError, match="versioned export bundle"):
        rr.from_frame(frame)
