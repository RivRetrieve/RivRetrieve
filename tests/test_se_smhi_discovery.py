"""Offline discovery, metadata, and service-policy checks for Sweden SMHI (``se_smhi``)."""

from __future__ import annotations

import socket
import subprocess
import sys
from typing import Literal

import polars as pl
import pytest

from rivretrieve._internal.selection import UnknownStationError


def test_declaration_exposes_live_stages_lazily_without_credentials() -> None:
    from rivretrieve._internal.providers.registration import LiveStages
    from rivretrieve._internal.providers.se_smhi.declaration import declaration

    assert isinstance(declaration.observations, LiveStages)
    assert declaration.required_credentials == ()

    # Importing declaration alone must stay free of eager config/fetch/parse imports.
    code = (
        "import sys; "
        "import rivretrieve._internal.providers.se_smhi.declaration as decl; "
        "loaded = [m for m in ('config', 'fetch', 'parse', 'series') "
        "if f'rivretrieve._internal.providers.se_smhi.{m}' in sys.modules]; "
        "assert loaded == [], f'eagerly imported: {loaded}'; "
        "assert decl.declaration.required_credentials == ()"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("policy", ["raise", "warn", "ignore"])
def test_discovery_metadata_and_predicates_remain_offline(
    policy: Literal["raise", "warn", "ignore"], monkeypatch: pytest.MonkeyPatch
) -> None:
    import rivretrieve as rr

    def refuse_network(*args, **kwargs):
        pytest.fail("se_smhi offline discovery workflow attempted network access")

    monkeypatch.setattr(socket.socket, "connect", refuse_network)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse_network)

    providers_df = rr.providers()
    smhi_row = providers_df.filter(pl.col("provider_id") == "se_smhi").row(0, named=True)
    assert smhi_row == {
        "provider_id": "se_smhi",
        "required_credentials": [],
        "optional_credentials": [],
        "access": "open",
    }

    assert set(rr.products("se_smhi")) == {
        "discharge_daily",
        "discharge_15min",
        "discharge_monthly",
        "water_temperature",
    }

    selection = rr.find(provider="se_smhi", on_issue=policy)
    frame = rr.as_frame(selection)
    assert len(selection.locations) == 878
    assert frame["station_id"].n_unique() == 878
    assert {loc.crs for loc in selection.locations} == {"EPSG:4326"}

    series_df = rr.series(selection)
    assert series_df.height == 2_012
    assert series_df["provider_id"].unique().to_list() == ["se_smhi"]
    assert set(series_df["quantity"].to_list()) == {"discharge", "temperature"}

    # Masked (0.0, 0.0) coordinates on 6 inactive stations remain discoverable with null lat/lon.
    zero_coord_locs = [loc for loc in selection.locations if loc.station_id in {"10434", "8"}]
    assert len(zero_coord_locs) == 2
    assert all(loc.latitude is None and loc.longitude is None for loc in zero_coord_locs)

    meta_extra = rr.metadata(selection, extra=True)
    assert meta_extra.height == 878
    assert meta_extra["drainage_area_km2"].null_count() == 0
    assert meta_extra.filter(pl.col("drainage_area_km2") == -9999.0).height == 203
    assert meta_extra.filter(pl.col("drainage_area_km2") == 0.0).height == 1
    assert meta_extra["water_body_name"].null_count() == 878
    assert meta_extra["elevation_m"].null_count() == 878
    fields_df = rr.metadata_fields("se_smhi")
    assert set(fields_df.filter(pl.col("in_extra"))["column"].to_list()) == {
        "catchmentName",
        "catchmentNumber",
        "owner",
        "measuringStations",
        "active",
    }

    # Physical predicate selection: statistic is source_silent, so statistic="mean" matches nothing.
    assert (
        rr.find(provider="se_smhi", station="2357", quantity="discharge", statistic="mean", on_issue=policy).series
        == ()
    )

    abisko_daily = rr.find(
        provider="se_smhi",
        station="2357",
        quantity="discharge",
        frequency="P1D",
        time_zone="+02:00",
        on_issue=policy,
    )
    assert [s.product_id for s in abisko_daily.series] == ["discharge_daily"]
    assert abisko_daily.series[0].identity.namespace == "se_smhi.hydroobs.v1"
    assert abisko_daily.series[0].identity.published_id == "1"
    assert abisko_daily.series[0].variant is None

    akesta_15m = rr.find(
        provider="se_smhi",
        station="2773",
        quantity="discharge",
        frequency="PT15M",
        time_zone="+00:00",
        on_issue=policy,
    )
    assert [s.product_id for s in akesta_15m.series] == ["discharge_15min"]

    alby_temp = rr.find(
        provider="se_smhi",
        station="80057",
        quantity="temperature",
        frequency="P1D",
        on_issue=policy,
    )
    assert [s.product_id for s in alby_temp.series] == ["water_temperature"]

    # Unknown station raises UnknownStationError offline before any HTTP request.
    with pytest.raises(UnknownStationError):
        rr.find(provider="se_smhi", station="99999999", on_issue=policy)

    # Provider description carries verified CC BY 4.0 SE license.
    description = rr.describe("se_smhi")
    assert description["license"] == "Creative commons Erkännande 4.0 SE"
    assert description.get("citation") is None
