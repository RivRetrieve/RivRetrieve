"""Focused unit tests for Germany (Bavaria) LfU GKD Bayern (``de_bayern``) Step 2 catalogue."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_bayern.declaration import declaration
from rivretrieve._internal.providers.de_bayern.generate_catalogue import (
    build_catalogue,
    build_native_table,
    extract_route_slug,
    is_wt_download_enabled,
    parse_einzugsgebiet,
    parse_map_pointers,
    parse_pegelnullpunkt,
    parse_stammdaten_html,
)
from rivretrieve._internal.providers.de_bayern.origins import (
    STATION_CATALOGUE_ORIGINS,
    VERIFIED_CITATION,
    VERIFIED_LICENSE,
    build_acquisition_provenance,
)
from rivretrieve._internal.providers.de_bayern.series import PRODUCT_SPECS
from rivretrieve._internal.providers.de_bayern.station_metadata import project_station_metadata
from rivretrieve._internal.providers.registration import LiveStages


def _map_html(pointers: list[dict[str, object]]) -> bytes:
    payload = json.dumps({"pointer": pointers}, ensure_ascii=False)
    return f"<html><body><script>LfUMap.init({payload});</script></body></html>".encode()


def _stammdaten_html(rows: list[tuple[str, str]], *, title: str = "Stammdaten") -> bytes:
    trs = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows)
    return f'<html><body><table class="no-dt"><tr><th colspan="2">{title}</th></tr>{trs}</table></body></html>'.encode()


def _synthetic_provenance():
    retrieved_at = datetime(2026, 12, 4, 10, 36, 33, tzinfo=UTC)
    recordings = (
        RecordingReference(
            recording_id="de-bayern-fluesse-map-abfluss",
            repository_path="maintenance/catalogue/de_bayern/official/access_web/fluesse-map-abfluss.body",
            source_url="https://www.gkd.bayern.de/de/fluesse/abfluss",
            retrieved_at=retrieved_at,
            media_type="text/html",
            sha256="a" * 64,
        ),
        RecordingReference(
            recording_id="de-bayern-gkd-impressum",
            repository_path="maintenance/catalogue/de_bayern/official/access_web/gkd-impressum.body",
            source_url="https://www.gkd.bayern.de/de/impressum",
            retrieved_at=retrieved_at,
            media_type="text/html",
            sha256="b" * 64,
        ),
    )
    acquisitions = (
        AcquisitionRecord(
            acquisition_id="de-bayern-access-fluesse-map-abfluss",
            method="http_campaign",
            instant_type="retrieval",
            description="Synthetic map index capture",
            requested_from=("https://www.gkd.bayern.de/de/fluesse/abfluss",),
            retrieved_at_start=retrieved_at,
            recording_ids=("de-bayern-fluesse-map-abfluss",),
        ),
        AcquisitionRecord(
            acquisition_id="de-bayern-access-terms",
            method="http_request",
            instant_type="retrieval",
            description="Synthetic impressum capture",
            requested_from=("https://www.gkd.bayern.de/de/impressum",),
            retrieved_at_start=retrieved_at,
            recording_ids=("de-bayern-gkd-impressum",),
        ),
    )
    bindings = (
        FactBinding(
            source_id="de_bayern",
            acquisition_id="de-bayern-access-fluesse-map-abfluss",
            facts=(
                "source.station.lfumap_abfluss",
                "source.station.lfumap_wasserstand",
                "source.station.lfumap_wassertemperatur",
                "source.station.wt_download_eligibility",
                "source.station.stammdaten_fields",
                "source.station.wt_stammdaten_fields",
                "source.station.pegelnullpunkt_definition",
                "source.product.download_methodology",
                "source.product.series_meaning_witnesses",
                "source.station_product.daily_table_witnesses",
                "source.station_product.subdaily_table_witnesses",
            ),
            fact_group="synthetic_map",
        ),
        FactBinding(
            source_id="de_bayern",
            acquisition_id="de-bayern-access-terms",
            facts=("source.provider.license", "source.provider.citation"),
            fact_group="synthetic_terms",
        ),
    )
    statements = (
        SourceStatement(
            kind="license",
            exact_text=VERIFIED_LICENSE,
            recording_id="de-bayern-gkd-impressum",
            fact="source.provider.license",
            verification_status="verified_public_recording",
        ),
        SourceStatement(
            kind="citation",
            exact_text=VERIFIED_CITATION,
            recording_id="de-bayern-gkd-impressum",
            fact="source.provider.citation",
            verification_status="verified_public_recording",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/de_bayern/official/native.parquet",
            revision="0" * 40,
            sha256="c" * 64,
            byte_size=1234,
        ),
        recordings,
        acquisitions=acquisitions,
        source_bindings=bindings,
        statements=statements,
    )


def test_declaration_is_live_stages_with_unified_service_policy() -> None:
    assert isinstance(declaration.observations, LiveStages)
    assert declaration.required_credentials == ()
    assert len(declaration.service_policies) == 1
    policy = declaration.service_policies[0]
    assert policy.service_id == "de_bayern.gkd"
    assert policy.host_origins == ("https://www.gkd.bayern.de",)
    assert policy.operations == ("observations", "catalogue_capture")
    assert policy.recommendations.minimum_interval_seconds == 1.0
    assert policy.recommendations.max_in_flight == 1
    assert policy.recommendations.timeout_seconds == 60.0


def test_parse_german_numbers_and_download_eligibility() -> None:
    assert parse_einzugsgebiet("359,10 km2") == pytest.approx(359.10)
    assert parse_einzugsgebiet("1.234,50 km²") == pytest.approx(1234.50)
    assert parse_einzugsgebiet("--") is None
    assert parse_einzugsgebiet("") is None

    assert parse_pegelnullpunkt("437,85 m NHN (DHHN2016)") == (pytest.approx(437.85), "m NHN (DHHN2016)")
    assert parse_pegelnullpunkt("1.026,62 m NHN (DHHN2016)") == (pytest.approx(1026.62), "m NHN (DHHN2016)")
    assert parse_pegelnullpunkt("286,44 m NN (DHHN12)") == (pytest.approx(286.44), "m NN (DHHN12)")
    assert parse_pegelnullpunkt("312,10 m NN (Alt_System)") == (pytest.approx(312.10), "m NN (Alt_System)")
    assert parse_pegelnullpunkt("--") == (None, None)

    assert is_wt_download_enabled(b"<p>Datenbestand vom 01.11.1980 bis zum 04.12.2026</p>") is True
    assert is_wt_download_enabled(b"<p>F\xc3\xbcr diese Station ist kein Daten-Download m\xc3\xb6glich.</p>") is False
    with pytest.raises(FatalContractError):
        is_wt_download_enabled(b"<p>Unrecognized page body</p>")


def test_extract_route_slug_and_parse_stammdaten() -> None:
    assert (
        extract_route_slug(
            "https://www.gkd.bayern.de/de/fluesse/wasserstand/passau/passau-10091008/messwerte",
            theme="wasserstand",
            station_id="10091008",
        )
        == "passau/passau-10091008"
    )
    assert (
        extract_route_slug(
            "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/passau/passau-donau-10091008/messwerte",
            theme="wassertemperatur",
            station_id="10091008",
        )
        == "passau/passau-donau-10091008"
    )
    with pytest.raises(FatalContractError):
        extract_route_slug(
            "https://www.gkd.bayern.de/de/fluesse/abfluss/bad/wrong-99999999/messwerte",
            theme="abfluss",
            station_id="10091008",
        )

    parsed = parse_stammdaten_html(
        _stammdaten_html(
            [
                ("Messstellen-Nr.", "11416006"),
                ("Betreiber", "Wasserwirtschaftsamt Kempten"),
                ("Gew&auml;sser", "Trettach"),
                ("Einzugsgebiet", "1.020,50 km2"),
                ("Pegelnullpunktshöhe", "1.026,62 m NHN (DHHN2016)"),
            ]
        )
    )
    assert parsed["Messstellen-Nr."] == "11416006"
    assert parsed["Gewässer"] == "Trettach"
    assert parsed["Pegelnullpunktshöhe"] == "1.026,62 m NHN (DHHN2016)"


def test_build_native_catalogue_and_metadata_partition() -> None:
    q_map = parse_map_pointers(
        _map_html(
            [
                # Eligible hydrometric Q+W+WT station (virtual gauge)
                {
                    "p": "16005703",
                    "n": "München (virtuell)",
                    "g": "Isar mit Stadtbächen",
                    "lat": "48.1317",
                    "lon": "11.5844",
                    "dl": "2",
                    "uri": "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/muenchen-virtuell-16005703/messwerte",
                },
                # Inactive gauge 24569000: Q dl==2, W has dl==2 but v=None
                {
                    "p": "24569000",
                    "n": "Bischbrunn",
                    "g": "Metzenbach",
                    "lat": "49.9059",
                    "lon": "9.4625",
                    "dl": "2",
                    "uri": "https://www.gkd.bayern.de/de/fluesse/abfluss/main_unten/bischbrunn-24569000/messwerte",
                },
                # Excluded dl != 2 station
                {
                    "p": "11402770",
                    "n": "Aitrach KW",
                    "g": "Iller",
                    "lat": "47.9400",
                    "lon": "10.0900",
                    "dl": "1",
                    "uri": "https://www.gkd.bayern.de/de/fluesse/abfluss/iller_lech/aitrach-kw-11402770/messwerte",
                },
            ]
        )
    )
    w_map = parse_map_pointers(
        _map_html(
            [
                # Eligible W+WT station with slug divergence
                {
                    "p": "10091008",
                    "n": "Passau",
                    "g": "Donau",
                    "lat": "48.5740",
                    "lon": "13.4650",
                    "dl": "2",
                    "v": "W",
                    "uri": "https://www.gkd.bayern.de/de/fluesse/wasserstand/passau/passau-10091008/messwerte",
                },
                # v is None -> not eligible for stage under strict v == "W" rule
                {
                    "p": "24569000",
                    "n": "Bischbrunn",
                    "g": "Metzenbach",
                    "lat": "49.9059",
                    "lon": "9.4625",
                    "dl": "2",
                    "uri": "https://www.gkd.bayern.de/de/fluesse/wasserstand/main_unten/bischbrunn-24569000/messwerte",
                },
                # Defensive exclusion: v == "S" even if dl were "2"
                {
                    "p": "11606353",
                    "n": "Balzhausen HRB Becken",
                    "g": "Balzhausen HRB",
                    "lat": "48.2345",
                    "lon": "10.4912",
                    "dl": "2",
                    "v": "S",
                    "uri": "https://www.gkd.bayern.de/de/fluesse/wasserstand/kelheim/balzhausen-hrb-becken-11606353/messwerte",
                },
            ]
        )
    )
    wt_map = parse_map_pointers(
        _map_html(
            [
                {
                    "p": "10091008",
                    "n": "Passau-Donau",
                    "g": "Donau",
                    "lat": "48.5740",
                    "lon": "13.4650",
                    "uri": "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/passau/passau-donau-10091008/messwerte",
                },
                # WT-only cross-border station
                {
                    "p": "24088001",
                    "n": "Frankfurt Osthafen",
                    "g": "Main",
                    "lat": "50.1072",
                    "lon": "8.7186",
                    "uri": "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/bayern/frankfurt-osthafen-24088001/messwerte",
                },
                # WT station with download disabled
                {
                    "p": "99990001",
                    "n": "Disabled WT",
                    "g": "Testbach",
                    "lat": "48.5000",
                    "lon": "11.5000",
                    "uri": "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/bayern/disabled-wt-99990001/messwerte",
                },
            ]
        )
    )
    wt_dl = {
        "10091008": b"Datenbestand vom 01.11.1980 bis zum 04.12.2026",
        "24088001": b"Datenbestand vom 01.01.2009 bis zum 03.12.2026",
        "99990001": "Für diese Station ist kein Daten-Download möglich.".encode(),
    }
    stammdaten = {
        "10091008": (
            "w",
            _stammdaten_html(
                [
                    ("Messstellen-Nr.", "10091008"),
                    ("Betreiber", "Wasserstraßen- und Schifffahrtsamt Donau MDK"),
                    ("Gewässer", "Donau"),
                    ("Gemeinde", "Passau"),
                    ("Landkreis", "Passau (Stadt)"),
                    ("Einzugsgebiet", "76.653,00 km2"),
                    ("Pegelnullpunktshöhe", "286,44 m NHN (DHHN2016)"),
                    ("Flusskilometer", "2.226,70 km"),
                    ("Beobachtet seit", "1826"),
                ]
            ),
        ),
        "16005703": (
            "q",
            _stammdaten_html(
                [
                    ("Messstellen-Nr.", "16005703"),
                    ("Betreiber", "Wasserwirtschaftsamt München"),
                    ("Gewässer", "Isar mit Stadtbächen"),
                    ("Gemeinde", "München"),
                    ("Landkreis", "München (Stadt)"),
                    ("Einzugsgebiet", "2.865,00 km2"),
                    ("Pegelnullpunktshöhe", "--"),
                    ("Flusskilometer", "146,50 km"),
                    ("Beobachtet seit", "1951"),
                ]
            ),
        ),
        "24088001": (
            "wt",
            _stammdaten_html(
                [
                    ("Messstellen-Nr.", "24088001"),
                    ("Betreiber", "HLNUG"),
                    ("Gewässer", "Main"),
                    ("Gemeinde", "Frankfurt am Main"),
                    ("Landkreis", "--"),
                    ("Geländehöhe", "95,00 m ü. NN"),
                ]
            ),
        ),
        "24569000": (
            "w",
            _stammdaten_html(
                [
                    ("Messstellen-Nr.", "24569000"),
                    ("Betreiber", "Wasserwirtschaftsamt Aschaffenburg"),
                    ("Gewässer", "Metzenbach"),
                    ("Gemeinde", "Bischbrunn"),
                    ("Landkreis", "Main-Spessart"),
                    ("Einzugsgebiet", "--"),
                    ("Pegelnullpunktshöhe", "380,07 m NHN (DHHN2016)"),
                    ("Flusskilometer", "--"),
                    ("Beobachtet seit", "1977"),
                ]
            ),
        ),
    }

    native = build_native_table(
        q_map=q_map,
        w_map=w_map,
        wt_map=wt_map,
        wt_download_bodies=wt_dl,
        stammdaten_bodies=stammdaten,
        retrieved_at=RetrievedAt(datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)),
    )
    assert native.data["station_id"].to_list() == ["10091008", "16005703", "24088001", "24569000"]
    by_id = {r["station_id"]: r for r in native.data.to_dicts()}
    assert by_id["10091008"]["wasserstand_slug"] == "passau/passau-10091008"
    assert by_id["10091008"]["wassertemperatur_slug"] == "passau/passau-donau-10091008"
    assert by_id["16005703"]["is_virtual_gauge"] is True
    assert by_id["24569000"]["abfluss_eligible"] is True
    assert by_id["24569000"]["wasserstand_eligible"] is False

    prov = _synthetic_provenance()
    checked_on = date(2026, 12, 4)
    stations_preview = native.data.select(
        pl.lit("de_bayern").alias("provider_id"),
        pl.col("station_id"),
        pl.col("latitude"),
        pl.col("longitude"),
        pl.lit("unknown").alias("crs"),
    )
    station_metadata, field_catalog = project_station_metadata(native, stations_preview)
    cat = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=checked_on,
        provenance=prov,
    )
    assert cat.station_metadata is not None
    assert cat.station_metadata.equals(station_metadata)
    assert cat.metadata_field_catalog == field_catalog

    assert cat.stations["crs"].unique().to_list() == ["unknown"]
    assert cat.products.height == len(PRODUCT_SPECS) == 12
    assert set(cat.products["observed_property"].to_list()) == {"discharge", "stage", "water_temperature"}
    assert set(cat.products["unit"].to_list()) == {"m3/s", "m", "degC"}
    daily_products = cat.products.filter(pl.col("product_id").str.contains("_daily_"))
    subdaily_products = cat.products.filter(pl.col("product_id").str.ends_with("_subdaily"))
    assert daily_products["frequency"].unique().to_list() == ["P1D"]
    assert set(daily_products["statistic"].to_list()) == {"mean", "max", "min"}
    assert set(daily_products.filter(pl.col("product_id").str.ends_with("_mean"))["period_type"].to_list()) == {
        "interval"
    }
    assert set(daily_products.filter(~pl.col("product_id").str.ends_with("_mean"))["period_type"].to_list()) == {
        "unknown"
    }
    assert subdaily_products["frequency"].unique().to_list() == ["unknown"]
    assert cat.products["period_anchor"].unique().to_list() == ["unknown"]
    # Station-scoped descriptions cover only the available pairs (2 Q + 1 W + 2 WT = 5 * 4 = 20 series).
    described_pairs = {
        (sid, desc.product_id) for desc in cat.source_descriptions.descriptions for sid in (desc.station_ids or ())
    }
    assert len(described_pairs) == 20
    assert ("24569000", "discharge_daily_mean") in described_pairs
    assert ("24569000", "stage_daily_mean") not in described_pairs
    assert ("24088001", "temperature_daily_mean") in described_pairs
    assert ("24088001", "stage_daily_mean") not in described_pairs

    assert cat.station_products.height == 4 * 12
    assert set(cat.station_products["availability"].to_list()) == {"available", "unknown"}
    assert cat.station_products["published_record_start_date"].null_count() == 4 * 12
    assert cat.station_products["published_record_end_date"].null_count() == 4 * 12
    assert cat.station_products["last_catalogue_check"].unique().to_list() == [checked_on]

    # Check 24569000 stage is unknown (v absent), discharge is available
    sp_24569000 = {
        r["product_id"]: (r["availability"], r["availability_reason"])
        for r in cat.station_products.filter(pl.col("station_id") == "24569000").to_dicts()
    }
    assert sp_24569000["discharge_daily_mean"][0] == "available"
    assert sp_24569000["stage_daily_mean"][0] == "unknown"
    assert "v=" in sp_24569000["stage_daily_mean"][1]

    meta_by_id = {r["station_id"]: r for r in station_metadata.to_dicts()}
    assert meta_by_id["10091008"]["station_name"] == "Passau"
    assert meta_by_id["10091008"]["water_body_name"] == "Donau"
    assert meta_by_id["10091008"]["drainage_area_km2"] == pytest.approx(76653.0)
    assert meta_by_id["10091008"]["Einzugsgebiet"] == "76.653,00 km2"
    assert meta_by_id["10091008"]["elevation_m"] == pytest.approx(286.44)
    assert meta_by_id["10091008"]["elevation_datum"] == "m NHN (DHHN2016)"
    assert meta_by_id["10091008"]["Pegelnullpunktshöhe"] == "286,44 m NHN (DHHN2016)"
    assert meta_by_id["10091008"]["Flusskilometer"] == "2.226,70 km"
    assert meta_by_id["10091008"]["Geländehöhe"] is None
    assert meta_by_id["10091008"]["source_scopes"] == [
        "gkd_map_pointer",
        "gkd_stammdaten",
        "gkd_stammdaten_hydrometric",
    ]
    assert meta_by_id["16005703"]["elevation_m"] is None
    assert meta_by_id["16005703"]["elevation_datum"] is None
    assert meta_by_id["16005703"]["Pegelnullpunktshöhe"] == "--"
    assert meta_by_id["24569000"]["drainage_area_km2"] is None
    assert meta_by_id["24569000"]["Einzugsgebiet"] == "--"
    assert meta_by_id["24088001"]["drainage_area_km2"] is None
    assert meta_by_id["24088001"]["Einzugsgebiet"] is None
    assert meta_by_id["24088001"]["elevation_m"] is None
    assert meta_by_id["24088001"]["elevation_datum"] is None
    assert meta_by_id["24088001"]["Geländehöhe"] == "95,00 m ü. NN"
    assert meta_by_id["24088001"]["source_scopes"] == [
        "gkd_map_pointer",
        "gkd_stammdaten",
        "gkd_stammdaten_wassertemperatur",
    ]
    assert "n" not in station_metadata.columns
    assert "g" not in station_metadata.columns
    assert "gauge_zero_m" not in station_metadata.columns
    assert "gauge_zero_unit" not in station_metadata.columns

    assert cat.provider_info["license"] == VERIFIED_LICENSE
    assert cat.provider_info["citation"] == VERIFIED_CITATION
    assert cat.provider_info["catalogue_version"] == "2026-12-04"
    assert cat.provider_info["live_stations"] is False


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_packaged_catalogue_offline_discovery_and_metadata() -> None:
    selection = rr.find(provider="de_bayern")
    frame = rr.as_frame(selection)
    assert frame["station_id"].n_unique() == 593
    assert frame.height == 4_940
    assert set(frame["quantity"].to_list()) == {"discharge", "stage", "temperature"}
    assert set(frame["unit"].to_list()) == {"m3/s", "m", "degC"}

    daily_mean = rr.as_frame(rr.find(provider="de_bayern", frequency="P1D", statistic="mean"))
    assert daily_mean.height == 529 + 550 + 156
    assert set(daily_mean["temporal_support"].to_list()) == {"interval"}

    daily_max = rr.as_frame(rr.find(provider="de_bayern", frequency="P1D", statistic="max"))
    assert daily_max.height == 529 + 550 + 156
    assert daily_max["temporal_support"].null_count() == daily_max.height

    subdaily = frame.filter(pl.col("product_id").str.ends_with("_subdaily"))
    assert subdaily.height == 529 + 550 + 156
    assert subdaily["frequency"].null_count() == subdaily.height
    assert subdaily["time_zone"].null_count() == subdaily.height
    assert set(subdaily.filter(pl.col("product_id") == "stage_subdaily")["statistic"].to_list()) == {"mean"}
    assert set(subdaily.filter(pl.col("product_id") == "temperature_subdaily")["statistic"].to_list()) == {"mean"}
    assert subdaily.filter(pl.col("product_id") == "discharge_subdaily")["statistic"].null_count() == 529
    assert set(subdaily.filter(pl.col("product_id") == "discharge_subdaily")["statistic_state"].to_list()) == {
        "source_silent"
    }

    stage_11416006 = frame.filter(
        (pl.col("station_id") == "11416006") & (pl.col("product_id") == "stage_daily_mean")
    ).to_dicts()[0]
    assert stage_11416006["vertical_reference"] == "gauge_zero"
    assert stage_11416006["vertical_datum"] == "m NHN (DHHN2016)"

    stage_24118355 = frame.filter(
        (pl.col("station_id") == "24118355") & (pl.col("product_id") == "stage_daily_mean")
    ).to_dicts()[0]
    assert stage_24118355["vertical_reference"] == "gauge_zero"
    assert stage_24118355["vertical_datum"] is None
    assert stage_24118355["vertical_datum_state"] == "source_silent"

    station_products = pl.read_parquet(declaration.catalogue / "station_products.parquet")
    assert station_products.height == 7_116
    assert station_products.filter(pl.col("availability") == "available").height == 4_940
    assert station_products.filter(pl.col("availability") == "unknown").height == 2_176
    assert station_products.filter(pl.col("availability") == "unavailable").height == 0

    bischbrunn = station_products.filter(pl.col("station_id") == "24569000")
    assert sorted(bischbrunn.filter(pl.col("availability") == "available")["product_id"].to_list()) == [
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
        "discharge_subdaily",
    ]
    assert set(bischbrunn.filter(pl.col("product_id").str.starts_with("stage_"))["availability"].to_list()) == {
        "unknown"
    }

    meta = rr.metadata(selection)
    assert meta.height == 593
    assert meta["station_name"].null_count() == 0

    alpine = meta.filter(pl.col("station_id") == "11416006").to_dicts()[0]
    assert alpine["station_name"] == "Spielmannsau"
    assert alpine["water_body_name"] == "Traufbach"
    assert alpine["drainage_area_km2"] == pytest.approx(8.3)
    assert alpine["elevation_m"] == pytest.approx(1026.62)
    assert alpine["elevation_datum"] == "m NHN (DHHN2016)"

    wt_only = meta.filter(pl.col("station_id") == "10060455").to_dicts()[0]
    assert wt_only["station_name"] == "Regensburg Pfaffenstein"
    assert wt_only["water_body_name"] == "Donau"
    assert wt_only["drainage_area_km2"] is None
    assert wt_only["elevation_m"] is None
    assert wt_only["elevation_datum"] is None

    extra = rr.metadata(selection, extra=True)
    assert extra.height == 593
    alpine_extra = extra.filter(pl.col("station_id") == "11416006").to_dicts()[0]
    assert alpine_extra["Einzugsgebiet"] == "8,30 km2"
    assert alpine_extra["Pegelnullpunktshöhe"] == "1.026,62 m NHN (DHHN2016)"
    assert alpine_extra["Betreiber"] == "Wasserwirtschaftsamt Kempten"
    assert alpine_extra["Geländehöhe"] is None
    assert alpine_extra["source_scopes"] == [
        "gkd_map_pointer",
        "gkd_stammdaten",
        "gkd_stammdaten_hydrometric",
    ]
    wt_only_extra = extra.filter(pl.col("station_id") == "10060455").to_dicts()[0]
    assert wt_only_extra["Einzugsgebiet"] is None
    assert wt_only_extra["Pegelnullpunktshöhe"] is None
    assert wt_only_extra["Geländehöhe"] is not None
    assert wt_only_extra["source_scopes"] == [
        "gkd_map_pointer",
        "gkd_stammdaten",
        "gkd_stammdaten_wassertemperatur",
    ]
    fields = rr.metadata_fields("de_bayern")
    assert fields.height == 13

    descriptor = rr.describe("de_bayern")
    assert descriptor["license"] == VERIFIED_LICENSE
    assert descriptor["citation"] == VERIFIED_CITATION
    assert descriptor["version"] == "2026-12-04"
    provenance = rr.provenance("de_bayern")
    assert provenance.header.provider_id == "de_bayern"
    assert provenance.facts.height == 56


def test_packaged_de_bayern_station_codes_verified_against_croissant() -> None:
    from rivretrieve._internal.providers.de_bayern.config import load_station_codes
    from rivretrieve._internal.providers.de_bayern.declaration import declaration

    codes = load_station_codes(declaration.catalogue)
    assert len(codes) == 593
    assert sum(1 for entry in codes.values() if entry.abfluss_slug is not None) == 529
    assert sum(1 for entry in codes.values() if entry.wasserstand_slug is not None) == 550
    assert sum(1 for entry in codes.values() if entry.wassertemperatur_slug is not None) == 156
    assert sum(1 for entry in codes.values() if entry.is_virtual_gauge) == 9
    assert codes["10091008"].wasserstand_slug == "passau/passau-10091008"
    assert codes["10091008"].wassertemperatur_slug == "passau/passau-donau-10091008"
    assert codes["24569000"].abfluss_slug == "main_unten/bischbrunn-24569000"
    assert codes["24569000"].wasserstand_slug is None
    assert codes["16005703"].is_virtual_gauge is True
    assert "11606353" not in codes
    assert "13134055" not in codes
