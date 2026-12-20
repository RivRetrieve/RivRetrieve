"""Offline discovery remains independent of the live Colombia IDEAM stages."""

import polars as pl
import pytest


def test_declaration_exposes_live_stages_without_credentials():
    from rivretrieve._internal.providers.co_ideam.declaration import declaration
    from rivretrieve._internal.providers.registration import LiveStages

    assert isinstance(declaration.observations, LiveStages)
    assert declaration.required_credentials == ()


@pytest.mark.parametrize("policy", ["raise", "warn", "ignore"])
def test_discovery_and_metadata_remain_offline(policy, monkeypatch):
    import socket

    import rivretrieve as rr

    def refuse_network(*args, **kwargs):
        pytest.fail("IDEAM offline discovery workflow attempted network access")

    monkeypatch.setattr(socket.socket, "connect", refuse_network)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse_network)

    selection = rr.find(provider="co_ideam", on_issue=policy)
    frame = rr.as_frame(selection)
    assert len(selection.locations) == 1_372
    assert frame["station_id"].n_unique() == 1_372
    assert {loc.crs for loc in selection.locations} == {"unknown"}

    series = rr.series(selection)
    assert series.height == 19_690
    assert series["provider_id"].unique().to_list() == ["co_ideam"]
    assert set(series["quantity"]) == {"discharge", "stage"}
    assert all(inventory.completeness.value == "incomplete" for inventory in selection.inventories)

    meta_extra = rr.metadata(selection, extra=True)
    assert meta_extra.height == 1_372
    assert meta_extra["drainage_area_km2"].null_count() == 1_372
    assert meta_extra["Altitud"].null_count() == 0
    assert meta_extra["elevation_m"].null_count() == 1_372
    assert meta_extra["elevation_datum"].null_count() == 1_372
    alt_field = rr.metadata_fields("co_ideam").filter(pl.col("column") == "Altitud").row(0, named=True)
    assert alt_field["source_unit"] is None
    assert alt_field["datum"] is None

    blank_waterbody = meta_extra.filter(pl.col("station_id") == "0013085010")
    assert blank_waterbody["water_body_name"].to_list() == [None]

    named_waterbody = meta_extra.filter(pl.col("station_id") == "0024017690")
    assert named_waterbody["water_body_name"].null_count() == 0

    daily_mean_q = rr.find(
        provider="co_ideam",
        station="0011017010",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
        on_issue=policy,
    )
    assert [item.product_id for item in daily_mean_q.series] == ["q_media_d"]
    assert [item.identity.published_id for item in daily_mean_q.series] == ["Q_MEDIA_D"]

    all_q = rr.find(provider="co_ideam", station="0011017010", quantity="discharge", on_issue=policy)
    by_product = {item.product_id: item for item in all_q.series}
    assert len(by_product) == 10
    assert by_product["caudal_h"].identity.published_id == "CAUDAL_H"
    assert by_product["caudal_h"].facts[0].frequency.value is None
    assert by_product["caudal_h"].facts[0].statistic.value is None
    assert by_product["caudal_h"].facts[0].time_zone.value is None

    tz_filtered = rr.find(provider="co_ideam", station="0011017010", time_zone="America/Bogota", on_issue=policy)
    assert tz_filtered.series == ()

    description = rr.describe("co_ideam")
    assert description["license"] == "Creative Commons Attribution | Share Alike 4.0 International"
    assert (
        description["citation"] == "Instituto de Hidrología, Meteorología y Estudios Ambientales - IDEAM, Bogotá D.C."
    )
