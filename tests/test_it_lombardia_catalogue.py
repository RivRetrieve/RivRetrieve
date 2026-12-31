"""Offline unit and contract tests for Italy (Lombardy) ARPA Lombardia (``it_lombardia``) station catalogue."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.issues import FatalContractError


def _sample_nf78_rows() -> list[dict[str, object]]:
    return [
        # Active stage + co-located discharge station (both archive and live present)
        {
            "idsensore": "8394",
            "tipologia": "Livello Idrometrico",
            "unit_dimisura": "cm",
            "idstazione": "916",
            "nomestazione": "Pizzighettone ponte Trento e Trieste",
            "quota": "47",
            "provincia": "CR",
            "datastart": "2025-01-01T00:00:00.000",
            "storico": "N",
            "cgb_nord": "5003947",
            "cgb_est": "561219",
            "lng": "9.77927456",
            "lat": "45.18635161",
            "location": {"type": "Point", "coordinates": [9.77927456, 45.18635161]},
        },
        {
            "idsensore": "10805",
            "tipologia": "Portata fiume",
            "unit_dimisura": "m3/s",
            "idstazione": "916",
            "nomestazione": "Pizzighettone ponte Trento e Trieste",
            "quota": "47",
            "provincia": "CR",
            "datastart": "2026-01-01T00:00:00.000",
            "storico": "N",
            "cgb_nord": "5003947",
            "cgb_est": "561219",
            "lng": "9.77927456",
            "lat": "45.18635161",
            "location": {"type": "Point", "coordinates": [9.77927456, 45.18635161]},
        },
        # Active stage-only station absent from stage archives (stage_validated=unknown, stage_live=available)
        {
            "idsensore": "19881",
            "tipologia": "Livello Idrometrico",
            "unit_dimisura": "cm",
            "idstazione": "92",
            "nomestazione": "Valfurva Confinale",
            "quota": "2300",
            "provincia": "SO",
            "datastart": "2021-03-30T00:00:00.000",
            "storico": "N",
            "cgb_nord": "5144310",
            "cgb_est": "612927",
            "lng": "10.47018800",
            "lat": "46.44292000",
            "location": {"type": "Point", "coordinates": [10.470188, 46.44292]},
        },
        # Active station with silent live discharge (discharge_validated=available, discharge_live=unknown)
        {
            "idsensore": "8129",
            "tipologia": "Livello Idrometrico",
            "unit_dimisura": "cm",
            "idstazione": "867",
            "nomestazione": "Caslino d'Erba v. 4 novembre",
            "quota": "312",
            "provincia": "CO",
            "datastart": "2025-01-01T00:00:00.000",
            "storico": "N",
            "cgb_nord": "5075000",
            "cgb_est": "517000",
            "lng": "9.22000000",
            "lat": "45.83000000",
            "location": {"type": "Point", "coordinates": [9.22, 45.83]},
        },
        {
            "idsensore": "10802",
            "tipologia": "Portata fiume",
            "unit_dimisura": "m3/s",
            "idstazione": "867",
            "nomestazione": "Caslino d'Erba v. 4 novembre",
            "quota": "312",
            "provincia": "CO",
            "datastart": "2026-01-01T00:00:00.000",
            "storico": "N",
            "cgb_nord": "5075000",
            "cgb_est": "517000",
            "lng": "9.22000000",
            "lat": "45.83000000",
            "location": {"type": "Point", "coordinates": [9.22, 45.83]},
        },
        # Excluded: storico='S' retired stage entry
        {
            "idsensore": "92",
            "tipologia": "Livello Idrometrico",
            "unit_dimisura": "cm",
            "idstazione": "49",
            "nomestazione": "Morbegno ponte ferroviario",
            "quota": "250",
            "provincia": "SO",
            "datastart": "2001-12-01T00:00:00.000",
            "datastop": "2021-02-11T00:00:00.000",
            "storico": "S",
            "cgb_nord": "5110000",
            "cgb_est": "544000",
            "lng": "9.57000000",
            "lat": "46.14000000",
            "location": {"type": "Point", "coordinates": [9.57, 46.14]},
        },
        # Excluded: meteorological sensor (air temperature)
        {
            "idsensore": "99999",
            "tipologia": "Temperatura",
            "unit_dimisura": "°C",
            "idstazione": "916",
            "nomestazione": "Pizzighettone ponte Trento e Trieste",
            "quota": "47",
            "provincia": "CR",
            "datastart": "2020-01-01T00:00:00.000",
            "storico": "N",
            "cgb_nord": "5003947",
            "cgb_est": "561219",
            "lng": "9.77927456",
            "lat": "45.18635161",
            "location": {"type": "Point", "coordinates": [9.77927456, 45.18635161]},
        },
    ]


def _synthetic_provenance(native_sha: str, native_size: int):
    from rivretrieve._internal.providers.it_lombardia.origins import build_acquisition_provenance

    rec = RecordingReference(
        recording_id="rec-1",
        repository_path="maintenance/catalogue/it_lombardia/official/access_v1/responses/catalogue_nf78-nj6b.json",
        source_url="https://www.dati.lombardia.it/resource/nf78-nj6b.json?%24limit=50000",
        retrieved_at=datetime(2026, 12, 30, 17, 35, 6, tzinfo=UTC),
        media_type="application/json",
        sha256="a" * 64,
    )
    acq = AcquisitionRecord(
        acquisition_id="acq-1",
        method="http_request",
        instant_type="retrieval",
        description="Synthetic test acquisition",
        requested_from=(rec.source_url,),
        retrieved_at_start=rec.retrieved_at,
        recording_ids=("rec-1",),
    )
    all_facts = (
        "source.catalogue.nf78_nj6b",
        "source.station.crs_epsg4326",
        "source.product.archive_views",
        "source.product.live_647i_nhxk",
        "source.series.codici_qualita",
        "source.series.semantic_witnesses",
        "source.station_product.archive_membership",
        "source.station_product.live_membership",
        "source.provider.terms_cc0",
        "source.provider.terms_cc0_legalcode",
        "source.provider.terms_iodl_view",
        "source.provider.terms_iodl",
        "source.provider.terms_portal",
    )
    binding = FactBinding(
        fact_group="all",
        facts=all_facts,
        source_id="it_lombardia",
        acquisition_id="acq-1",
    )
    statements = (
        SourceStatement(
            kind="terms",
            exact_text="Creative Commons 1.0 Universal (Public Domain Dedication)",
            recording_id="rec-1",
            fact="source.provider.terms_cc0",
            verification_status="verified_public_recording",
        ),
        SourceStatement(
            kind="terms",
            exact_text="Italian Open Data License 2.0",
            recording_id="rec-1",
            fact="source.provider.terms_iodl",
            verification_status="verified_public_recording",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/it_lombardia/official/native.parquet",
            revision="0" * 40,
            sha256=native_sha,
            byte_size=native_size,
        ),
        (rec,),
        acquisitions=(acq,),
        source_bindings=(binding,),
        statements=statements,
    )


def test_station_native_table_filters_active_hydro_builds_sensor_ids_and_catalogue() -> None:
    from rivretrieve._internal.providers.it_lombardia.generate_catalogue import (
        build_catalogue,
        build_sensor_ids_bytes,
        station_native_table,
    )
    from rivretrieve._internal.providers.it_lombardia.origins import STATION_CATALOGUE_ORIGINS

    native = station_native_table(
        _sample_nf78_rows(),
        stage_validated_sensors=frozenset({"8394", "8129"}),
        stage_live_sensors=frozenset({"8394", "19881", "8129"}),
        discharge_validated_sensors=frozenset({"10805", "10802"}),
        discharge_live_sensors=frozenset({"10805"}),
        retrieved_at=RetrievedAt(datetime(2026, 12, 30, 17, 35, 6, tzinfo=UTC)),
    )
    assert native.data["station_id"].to_list() == ["867", "916", "92"]
    assert native.data["quota"].to_list() == [312.0, 47.0, 2300.0]

    sensor_ids = json.loads(build_sensor_ids_bytes(native))
    assert sensor_ids == {
        "867": {"discharge": "10802", "stage": "8129"},
        "916": {"discharge": "10805", "stage": "8394"},
        "92": {"stage": "19881"},
    }

    prov = _synthetic_provenance("b" * 64, 1234)
    generated = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 30),
        provenance=prov,
    )
    assert generated.provider_info["provider_id"] == "it_lombardia"
    assert generated.provider_info["license"] is None
    assert generated.provider_info["citation"] is None
    assert generated.stations.height == 3
    assert set(generated.stations["crs"].to_list()) == {"EPSG:4326"}
    assert generated.products.height == 4

    # 3 stations: 3*2 stage + 2*2 discharge = 10 station-product rows (8 available, 2 unknown)
    sp = generated.station_products
    assert sp.height == 10
    assert sp["published_record_start_date"].null_count() == 10
    assert sp["published_record_end_date"].null_count() == 10
    by_pair = {
        (row["station_id"], row["product_id"]): (row["availability"], row["availability_reason"])
        for row in sp.iter_rows(named=True)
    }
    assert by_pair[("92", "stage_validated")][0] == "unknown"
    assert by_pair[("92", "stage_validated")][1] is not None
    assert by_pair[("92", "stage_live")][0] == "available"
    assert by_pair[("867", "discharge_validated")][0] == "available"
    assert by_pair[("867", "discharge_live")][0] == "unknown"
    assert by_pair[("867", "discharge_live")][1] is not None
    assert by_pair[("916", "discharge_live")][0] == "available"


def test_station_native_table_rejects_metadata_conflicts_and_orphan_discharge() -> None:
    from rivretrieve._internal.providers.it_lombardia.generate_catalogue import station_native_table

    bad_conflict = _sample_nf78_rows()
    bad_conflict[1] = {**bad_conflict[1], "quota": "999"}
    with pytest.raises(FatalContractError, match="quota"):
        station_native_table(
            bad_conflict,
            stage_validated_sensors=frozenset({"8394"}),
            stage_live_sensors=frozenset({"8394"}),
            discharge_validated_sensors=frozenset({"10805"}),
            discharge_live_sensors=frozenset({"10805"}),
            retrieved_at=RetrievedAt(datetime(2026, 12, 30, 17, 35, 6, tzinfo=UTC)),
        )

    orphan_q = [_sample_nf78_rows()[1]]
    with pytest.raises(FatalContractError, match="stage"):
        station_native_table(
            orphan_q,
            stage_validated_sensors=frozenset(),
            stage_live_sensors=frozenset(),
            discharge_validated_sensors=frozenset({"10805"}),
            discharge_live_sensors=frozenset({"10805"}),
            retrieved_at=RetrievedAt(datetime(2026, 12, 30, 17, 35, 6, tzinfo=UTC)),
        )


def test_origins_rejects_single_issuer_license_or_citation_statements() -> None:
    from rivretrieve._internal.providers.it_lombardia.origins import build_acquisition_provenance

    rec = RecordingReference(
        recording_id="rec-1",
        repository_path="maintenance/catalogue/it_lombardia/official/access_v1/responses/view_nf78-nj6b.json",
        source_url="https://www.dati.lombardia.it/api/views/nf78-nj6b.json",
        retrieved_at=datetime(2026, 12, 30, 17, 34, 52, tzinfo=UTC),
        media_type="application/json",
        sha256="a" * 64,
    )
    acq = AcquisitionRecord(
        acquisition_id="acq-1",
        method="http_request",
        instant_type="retrieval",
        description="Synthetic test acquisition",
        requested_from=(rec.source_url,),
        retrieved_at_start=rec.retrieved_at,
        recording_ids=("rec-1",),
    )
    all_facts = (
        "source.catalogue.nf78_nj6b",
        "source.station.crs_epsg4326",
        "source.product.archive_views",
        "source.product.live_647i_nhxk",
        "source.series.codici_qualita",
        "source.series.semantic_witnesses",
        "source.station_product.archive_membership",
        "source.station_product.live_membership",
        "source.provider.terms_cc0",
        "source.provider.terms_cc0_legalcode",
        "source.provider.terms_iodl_view",
        "source.provider.terms_iodl",
        "source.provider.terms_portal",
    )
    binding = FactBinding(
        fact_group="all",
        facts=all_facts,
        source_id="it_lombardia",
        acquisition_id="acq-1",
    )
    for forbidden_kind in ("license", "citation"):
        with pytest.raises(ValueError, match=forbidden_kind):
            build_acquisition_provenance(
                NativeTableIdentity(
                    location_kind="retained",
                    repository_path="maintenance/catalogue/it_lombardia/official/native.parquet",
                    revision="0" * 40,
                    sha256="b" * 64,
                    byte_size=1234,
                ),
                (rec,),
                acquisitions=(acq,),
                source_bindings=(binding,),
                statements=(
                    SourceStatement(
                        kind=forbidden_kind,
                        exact_text="Creative Commons 1.0 Universal (Public Domain Dedication)",
                        recording_id="rec-1",
                        fact="source.provider.terms_cc0",
                        verification_status="verified_public_recording",
                    ),
                ),
            )


def test_packaged_it_lombardia_catalogue_and_offline_discovery_apis() -> None:
    import polars as pl

    import rivretrieve as rr
    from rivretrieve._internal.catalogues.verified_json import load_verified_catalogue_json
    from rivretrieve._internal.providers.it_lombardia.plugin import PLUGIN

    providers = rr.providers()
    row = providers.filter(providers["provider_id"] == "it_lombardia")
    assert row.height == 1
    assert row["required_credentials"][0].to_list() == []
    assert row["optional_credentials"][0].to_list() == ["IT_LOMBARDIA_APP_TOKEN"]

    raw_provider = json.loads((PLUGIN.catalogue / "provider.json").read_text(encoding="utf-8"))
    assert raw_provider["license"] is None
    assert raw_provider["citation"] is None

    products = rr.products("it_lombardia")
    assert set(products) == {
        "stage_validated",
        "stage_live",
        "discharge_validated",
        "discharge_live",
    }

    sp = pl.read_parquet(PLUGIN.catalogue / "station_products.parquet")
    assert sp.height == 230
    assert sp.filter(sp["availability"] == "available").height == 219
    unknowns = sp.filter(sp["availability"] == "unknown")
    assert unknowns.height == 11
    assert unknowns["availability_reason"].null_count() == 0
    assert sp["published_record_start_date"].null_count() == 230
    assert sp["published_record_end_date"].null_count() == 230

    sel = rr.find(provider="it_lombardia")
    frame = rr.as_frame(sel)
    assert frame["station_id"].n_unique() == 80
    assert frame.height == 230

    series_df = rr.series(sel)
    assert series_df.height == 230

    core_meta = rr.metadata(sel)
    assert core_meta.height == 80
    assert core_meta["station_name"].null_count() == 0
    assert core_meta["water_body_name"].null_count() == 80
    assert core_meta["drainage_area_km2"].null_count() == 80
    assert core_meta["elevation_m"].null_count() == 80
    assert core_meta["elevation_datum"].null_count() == 80

    extra_meta = rr.metadata(sel, extra=True)
    assert extra_meta.height == 80
    assert {"station_name", "provincia", "quota"} <= set(extra_meta.columns)
    assert extra_meta["provincia"].null_count() == 0
    assert extra_meta["quota"].null_count() == 0
    assert extra_meta["quota"].min() == pytest.approx(10.0)
    assert extra_meta["quota"].max() == pytest.approx(2300.0)

    fields_df = rr.metadata_fields("it_lombardia")
    assert set(fields_df["column"].to_list()) == {"nomestazione", "provincia", "quota"}

    described = rr.describe("it_lombardia")
    assert "it_lombardia" in str(described)
    prov_summary = rr.provenance("it_lombardia")
    assert "it_lombardia" in str(prov_summary)

    sensor_ids = load_verified_catalogue_json(
        PLUGIN.catalogue,
        "sensor_ids.json",
        label="it_lombardia sensor_ids",
    )
    assert len(sensor_ids) == 80
    assert sum(1 for entry in sensor_ids.values() if isinstance(entry, dict) and "stage" in entry) == 80
    assert sum(1 for entry in sensor_ids.values() if isinstance(entry, dict) and "discharge" in entry) == 35
