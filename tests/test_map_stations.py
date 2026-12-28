from __future__ import annotations

from typing import Any

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.issues import FatalContractError, IssuePolicyError, MissingOptionalDependencyError
from rivretrieve._internal.station_map import StationMap
from tests._synthetic import (
    SyntheticCatalogueSpec,
    SyntheticProviderFixture,
    SyntheticStationSpec,
    daily_discharge_product,
    instantaneous_discharge_product,
)


def _map_spec(provider_id: str = "zz_map") -> SyntheticCatalogueSpec:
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
        ),
        products=(
            daily_discharge_product(source_unit="m3/s"),
            instantaneous_discharge_product(source_unit="m3/s"),
        ),
    )


class FakeMap:
    def __init__(self, *, location: list[float], zoom_start: int, control_scale: bool) -> None:
        self.location = location
        self.zoom_start = zoom_start
        self.control_scale = control_scale
        self.markers: list[FakeMarker] = []


class FakeIcon:
    def __init__(self, *, color: str) -> None:
        self.color = color


class FakeMarker:
    def __init__(
        self,
        *,
        location: list[float],
        tooltip: str,
        popup: str,
        icon: FakeIcon,
    ) -> None:
        self.location = location
        self.tooltip = tooltip
        self.popup = popup
        self.icon = icon

    def add_to(self, station_map: FakeMap) -> None:
        station_map.markers.append(self)


class FakeFolium:
    Map = FakeMap
    Marker = FakeMarker
    Icon = FakeIcon


def test_map_rejects_non_rivretrieve_selection() -> None:
    with pytest.raises(TypeError, match="^selection must be a RivRetrieve selection$"):
        rr.map(object())  # type: ignore[arg-type]


def test_map_missing_backend_raises_fatal_contract(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    def import_without_folium(name: str) -> Any:
        if name == "folium":
            raise ModuleNotFoundError("No module named 'folium'")
        raise AssertionError(f"unexpected import: {name}")

    monkeypatch.setattr("rivretrieve._internal.station_map.import_module", import_without_folium)
    synthetic_provider.mount_catalogue_only(_map_spec())
    selection = rr.find(provider="zz_map", station="01646500")

    with pytest.raises(MissingOptionalDependencyError) as exc_info:
        rr.map(selection)

    assert isinstance(exc_info.value, FatalContractError)
    message = str(exc_info.value)
    assert "folium" in message
    assert "pip install rivretrieve[map]" in message
    chain: list[BaseException] = []
    current: BaseException | None = exc_info.value
    while current is not None:
        chain.append(current)
        current = current.__cause__
    assert not any(isinstance(exc, IssuePolicyError) for exc in chain)


def test_map_empty_selection_has_no_markers(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.setattr("rivretrieve._internal.station_map._load_folium", lambda: FakeFolium)
    synthetic_provider.mount_catalogue_only(_map_spec())
    selection = rr.find(
        provider="zz_map",
        station="01646500",
        quantity="stage",
        frequency="P1D",
        statistic="mean",
    )

    station_map = rr.map(selection)

    assert selection.empty_reason is not None
    assert selection.empty_reason.code == "unresolved_inventory"
    assert isinstance(station_map, FakeMap)
    assert station_map.location == [0.0, 0.0]
    assert station_map.markers == []


def test_map_selection_deduplicates_established_geometry_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.setattr("rivretrieve._internal.station_map._load_folium", lambda: FakeFolium)
    mounted = synthetic_provider.mount_catalogue_only(_map_spec())
    selection = rr.find(provider="zz_map", station="01646500")
    before = rr.as_frame(selection)
    stations_before = load_packaged_catalogue_artifact(mounted.catalogue_dir, on_issue="raise").stations
    assert before.height > 1
    assert before["station_id"].unique().to_list() == ["01646500"]
    station_map = rr.map(selection)
    assert isinstance(station_map, FakeMap)
    assert len(station_map.markers) == 1
    assert station_map.markers[0].popup.endswith("<br>crs: EPSG:4326")
    assert station_map.markers[0].icon.color == "blue"
    pl_testing.assert_frame_equal(rr.as_frame(selection), before, check_exact=True)
    pl_testing.assert_frame_equal(
        load_packaged_catalogue_artifact(mounted.catalogue_dir, on_issue="raise").stations,
        stations_before,
        check_exact=True,
    )


def test_map_established_crs_uses_distinct_marker_colour_and_exact_popup(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    monkeypatch.setattr("rivretrieve._internal.station_map._load_folium", lambda: FakeFolium)
    synthetic_provider.mount_catalogue_only(_map_spec())
    selection = rr.find(
        provider="zz_map",
        station="01646500",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )

    station_map = rr.map(selection)

    assert isinstance(station_map, FakeMap)
    assert len(station_map.markers) == 1
    marker = station_map.markers[0]
    assert marker.location == [38.949777777777776, -77.12763888888888]
    assert marker.tooltip == "zz_map (01646500)"
    assert marker.popup == (
        "<strong>zz_map</strong><br>Station: 01646500"
        "<br>Latitude: 38.949777777777776<br>Longitude: -77.12763888888888"
        "<br>crs: EPSG:4326"
    )
    assert marker.icon.color == "blue"
    assert marker.icon.color != "orange"


def test_station_map_real_backend_returns_folium_map_for_selected_station(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    folium = pytest.importorskip("folium")

    synthetic_provider.mount_catalogue_only(_map_spec())
    selection = rr.find(provider="zz_map", station="01646500")
    station_map = rr.map(selection)

    assert isinstance(station_map, folium.Map)
    html = station_map.get_root().render()
    assert "zz_map" in html
    assert "01646500" in html


def test_station_map_real_backend_renders_five_column_station_frame() -> None:
    folium = pytest.importorskip("folium")

    station_map = StationMap(_five_column_station_frame()).render()

    assert isinstance(station_map, folium.Map)
    html = station_map.get_root().render()
    assert "zz_map" in html
    assert "nullable-1" in html


@pytest.mark.parametrize("include_located", [False, True])
def test_map_omits_unknown_coordinate_pairs_without_mutating_stations(monkeypatch, include_located):
    monkeypatch.setattr("rivretrieve._internal.station_map._load_folium", lambda: FakeFolium)
    stations = _five_column_station_frame().clear()
    rows = [
        ("zz_map", "unknown", None, None, "unknown"),
        ("zz_map", "latitude-only", 80.0, None, "unknown"),
        ("zz_map", "longitude-only", None, 90.0, "unknown"),
    ]
    if include_located:
        rows.append(("zz_map", "located", 47.0, 8.0, "unknown"))
    stations = pl.DataFrame(rows, schema=stations.schema, orient="row")
    before = stations.clone()

    station_map = StationMap(stations).render()

    assert station_map.location == ([47.0, 8.0] if include_located else [0.0, 0.0])
    assert [marker.location for marker in station_map.markers] == ([[47.0, 8.0]] if include_located else [])
    pl_testing.assert_frame_equal(stations, before)


def _five_column_station_frame() -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                "provider_id": "zz_map",
                "station_id": "nullable-1",
                "latitude": 47.0,
                "longitude": 8.0,
                "crs": "unknown",
            }
        ],
        schema={
            "provider_id": pl.Utf8,
            "station_id": pl.Utf8,
            "latitude": pl.Float64,
            "longitude": pl.Float64,
            "crs": pl.Utf8,
        },
    )
