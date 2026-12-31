"""Offline synthetic and contract tests for Germany (Baden-Württemberg) LUBW UDO 4.0 (``de_bw``) Step 2 catalogue."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.catalogues.cli import run_catalogue_cli
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.catalogues.plugin import select_plugin_build_inputs
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.registration import LiveStages
from tests._synthetic.archive import RetainedArchiveBuilder

_VERIFIED_TERMS = (
    "Die LUBW Landesanstalt für Umwelt Baden-Württemberg ist Nutzungsrechtsinhaber von "
    "Geometrie- und Sachdaten, Dokumenten und Bildern aus dem Staatlich-Kommunalen "
    'Datenverbund (SKDV), kurz: "UIS-Daten". Der Nutzer kann die UIS-Daten von der LUBW '
    "unter folgenden Bedingungen herunterladen:"
)
_VERIFIED_CITATION = (
    "Bei der Weiterverwendung der Daten ist an geeigneter Stelle wie folgt auf die LUBW "
    "hinzuweisen: „Grundlage: Daten aus dem Umweltinformationssystem (UIS) der LUBW "
    'Landesanstalt für Umwelt Baden-Württemberg".'
)
_VERIFIED_RIPS_ACCESS = "Es gelten keine Zugriffsbeschränkungen"

_SAMPLE_KML = b"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <Placemark>
      <ExtendedData><SchemaData>
        <SimpleData name="Messstellennummer">105</SimpleData>
        <SimpleData name="Station">Kirchen-Hausen</SimpleData>
        <SimpleData name="Gew\xc3\xa4sser">Donau</SimpleData>
      </SchemaData></ExtendedData>
      <Point><coordinates>8.679572520705884,47.92552123261748</coordinates></Point>
    </Placemark>
    <Placemark>
      <ExtendedData><SchemaData>
        <SimpleData name="Messstellennummer">906</SimpleData>
        <SimpleData name="Station">Konstanz</SimpleData>
        <SimpleData name="Gew\xc3\xa4sser">Bodensee</SimpleData>
      </SchemaData></ExtendedData>
      <Point><coordinates>9.1799,47.6593</coordinates></Point>
    </Placemark>
    <Placemark>
      <ExtendedData><SchemaData>
        <SimpleData name="Messstellennummer">913</SimpleData>
        <SimpleData name="Station">Friedrichshafen</SimpleData>
        <SimpleData name="Gew\xc3\xa4sser">Bodensee</SimpleData>
      </SchemaData></ExtendedData>
      <Point><coordinates>9.4775,47.6486</coordinates></Point>
    </Placemark>
    <Placemark>
      <ExtendedData><SchemaData>
        <SimpleData name="Messstellennummer">76171</SimpleData>
        <SimpleData name="Station">Radolfzell</SimpleData>
        <SimpleData name="Gew\xc3\xa4sser">Bodensee (Untersee)</SimpleData>
      </SchemaData></ExtendedData>
      <Point><coordinates>8.9722,47.7343</coordinates></Point>
    </Placemark>
    <Placemark>
      <ExtendedData><SchemaData>
        <SimpleData name="Messstellennummer">1118</SimpleData>
        <SimpleData name="Station">K\xc3\xb6nigsbronn</SimpleData>
        <SimpleData name="Gew\xc3\xa4sser">Leerausbach</SimpleData>
      </SchemaData></ExtendedData>
      <Point><coordinates>0.0,90.0</coordinates></Point>
    </Placemark>
    <Placemark>
      <ExtendedData><SchemaData>
        <SimpleData name="Messstellennummer">1462</SimpleData>
        <SimpleData name="Station">Wendlingen-Kl\xc3\xa4ranlage</SimpleData>
        <SimpleData name="Gew\xc3\xa4sser">Neckar</SimpleData>
      </SchemaData></ExtendedData>
      <Point><coordinates>0.0,90.0</coordinates></Point>
    </Placemark>
    <Placemark>
      <ExtendedData><SchemaData>
        <SimpleData name="Messstellennummer">2301</SimpleData>
        <SimpleData name="Station">Riegel-Pumpwerksteg</SimpleData>
        <SimpleData name="Gew\xc3\xa4sser">Alte Elz</SimpleData>
      </SchemaData></ExtendedData>
      <Point><coordinates>7.7521,48.1512</coordinates></Point>
    </Placemark>
    <Placemark>
      <ExtendedData><SchemaData>
        <SimpleData name="Messstellennummer">61307</SimpleData>
        <SimpleData name="Station">Weinheim</SimpleData>
        <SimpleData name="Gew\xc3\xa4sser">Weschnitz</SimpleData>
      </SchemaData></ExtendedData>
      <Point><coordinates>8.6681,49.5511</coordinates></Point>
    </Placemark>
    <Placemark>
      <ExtendedData><SchemaData>
        <SimpleData name="Messstellennummer">76167</SimpleData>
        <SimpleData name="Station">Bleibach-WKA (Add.)</SimpleData>
        <SimpleData name="Gew\xc3\xa4sser">Elz</SimpleData>
      </SchemaData></ExtendedData>
      <Point><coordinates>7.997180457447616,48.13039900410774</coordinates></Point>
    </Placemark>
  </Document>
</kml>
"""

_SAMPLE_TABLEDATA = json.dumps(
    {
        "rowsTotal": 9,
        "rows": [
            {"values": ["Kirchen-Hausen (105), Donau", 105, "Donau"]},
            {"values": ["Konstanz (906), Bodensee", 906, "Bodensee"]},
            {"values": ["Friedrichshafen (913), Bodensee", 913, "Bodensee"]},
            {"values": ["Radolfzell (76171), Bodensee (Untersee)", 76171, "Bodensee (Untersee)"]},
            {"values": ["Königsbronn (1118), Leerausbach", 1118, "Leerausbach"]},
            {"values": ["Wendlingen-Kläranlage (1462), Neckar", 1462, "Neckar"]},
            # Deliberate double-space glitch as observed on live UDO 4.0 D Messstelle:
            {"values": ["Riegel-Pumpwerksteg  (2301), Alte Elz", 2301, "Alte Elz"]},
            {"values": ["Weinheim (61307), Weschnitz", 61307, "Weschnitz"]},
            {"values": ["Bleibach-WKA (Add.) (76167), Elz", 76167, "Elz"]},
        ],
    },
    ensure_ascii=False,
).encode("utf-8")

_SAMPLE_TAGESAKTUELLE_Q = json.dumps(
    {
        "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter"],
        "values": [
            [105, "30.12.2026 11:00", "7,22", "m³/s", "Abfluss Q"],
            [1118, "30.12.2026 11:00", "0,41", "m³/s", "Abfluss Q"],
            [1462, "30.12.2026 11:00", "18,5", "m³/s", "Abfluss Q"],
            [2301, "30.12.2026 11:00", "3,10", "m³/s", "Abfluss Q"],
        ],
    },
    ensure_ascii=False,
).encode("utf-8")

_SAMPLE_TAGESAKTUELLE_W = json.dumps(
    {
        "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter"],
        "values": [
            [105, "30.12.2026 11:00", "78,7", "cm", "Wasserstand W"],
            [906, "30.12.2026 11:00", "312", "cm", "Wasserstand W"],
            [913, "30.12.2026 11:00", "311", "cm", "Wasserstand W"],
            [76171, "30.12.2026 11:00", "308", "cm", "Wasserstand W"],
            [1118, "30.12.2026 11:00", "42,0", "cm", "Wasserstand W"],
            [1462, "30.12.2026 11:00", "115", "cm", "Wasserstand W"],
            [2301, "30.12.2026 11:00", "64,5", "cm", "Wasserstand W"],
            [61307, "30.12.2026 11:00", "51,2", "cm", "Wasserstand W"],
        ],
    },
    ensure_ascii=False,
).encode("utf-8")

_SAMPLE_TERMS_HTML = (
    f"<html><body><p>{_VERIFIED_TERMS}</p><ul><li>{_VERIFIED_CITATION}</li></ul></body></html>"
).encode()
_SAMPLE_CSW_XML = (
    f"<gmd:MD_Metadata><gmd:otherConstraints>{_VERIFIED_RIPS_ACCESS}</gmd:otherConstraints></gmd:MD_Metadata>".encode()
)
_SAMPLE_WORKBOOK_HTML = b"<html><body>landespegel-bw-tagesmittelwert landespegel-bw-tagesaktuelle-werte</body></html>"
_SAMPLE_SERIES_WITNESS = json.dumps(
    {
        "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension"],
        "values": [
            [105, "29.12.2026 00:00", "-999", "m³/s"],
            [105, "30.12.2026 00:00", "1080", "m³/s"],
        ],
    },
    ensure_ascii=False,
).encode("utf-8")


def test_station_native_table_filters_bodensee_nulls_north_pole_and_keeps_clean_kml_names() -> None:
    from rivretrieve._internal.providers.de_bw.generate_catalogue import station_native_table

    native = station_native_table(
        _SAMPLE_KML,
        _SAMPLE_TABLEDATA,
        _SAMPLE_TAGESAKTUELLE_Q,
        _SAMPLE_TAGESAKTUELLE_W,
        retrieved_at=RetrievedAt(datetime(2026, 12, 30, 14, 28, 9, tzinfo=UTC)),
    )
    by_id = {row["station_id"]: row for row in native.data.to_dicts()}

    # 9 total - 3 Bodensee (906, 913, 76171) = 6 kept
    assert set(by_id) == {"105", "1118", "1462", "2301", "61307", "76167"}
    # Clean KML name preserved (no double-space glitch from D Messstelle)
    assert by_id["2301"]["Station"] == "Riegel-Pumpwerksteg"
    assert by_id["76167"]["Station"] == "Bleibach-WKA (Add.)"
    # Valid BW coordinates preserved; (0.0, 90.0) North Pole placeholders nulled to None
    assert by_id["105"]["latitude"] == pytest.approx(47.92552123261748)
    assert by_id["105"]["longitude"] == pytest.approx(8.679572520705884)
    for sentinel_id in ("1118", "1462"):
        assert by_id[sentinel_id]["latitude"] is None
        assert by_id[sentinel_id]["longitude"] is None
        assert by_id[sentinel_id]["has_15min_q"] is True
        assert by_id[sentinel_id]["has_15min_w"] is True
    # 61307 is W-only on 15-min; 76167 ((Add.)) is absent from both 15-min snapshots
    assert by_id["61307"]["has_15min_q"] is False
    assert by_id["61307"]["has_15min_w"] is True
    assert by_id["76167"]["has_15min_q"] is False
    assert by_id["76167"]["has_15min_w"] is False


def test_station_native_table_rejects_excluded_bodensee_with_discharge_or_id_mismatch() -> None:
    from rivretrieve._internal.providers.de_bw.generate_catalogue import station_native_table

    bad_q = json.dumps(
        {
            "columns": ["messstellen_id", "messzeitpunkt", "messwert", "dimension", "parameter"],
            "values": [[906, "30.12.2026 11:00", "1,0", "m³/s", "Abfluss Q"]],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    with pytest.raises(FatalContractError, match="906"):
        station_native_table(
            _SAMPLE_KML,
            _SAMPLE_TABLEDATA,
            bad_q,
            _SAMPLE_TAGESAKTUELLE_W,
            retrieved_at=RetrievedAt(datetime(2026, 12, 30, 14, 28, 9, tzinfo=UTC)),
        )

    bad_tabledata = json.dumps(
        {"rowsTotal": 1, "rows": [{"values": ["Kirchen-Hausen (105), Donau", 105, "Donau"]}]}
    ).encode("utf-8")
    with pytest.raises(FatalContractError, match="mismatch"):
        station_native_table(
            _SAMPLE_KML,
            bad_tabledata,
            _SAMPLE_TAGESAKTUELLE_Q,
            _SAMPLE_TAGESAKTUELLE_W,
            retrieved_at=RetrievedAt(datetime(2026, 12, 30, 14, 28, 9, tzinfo=UTC)),
        )


def test_de_bw_offline_catalogue_plugin_round_trip(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.de_bw.catalogue_build import CATALOGUE_PLUGIN
    from rivretrieve._internal.providers.de_bw.origins import STATION_METADATA_FIELDS
    from rivretrieve._internal.providers.de_bw.plugin import PLUGIN

    assert PLUGIN.provider_id == "de_bw"
    assert PLUGIN.countries == ("DEU",)
    assert isinstance(PLUGIN.observations, LiveStages)
    assert [(f.source_field, f.core_column) for f in STATION_METADATA_FIELDS] == [
        ("Station", "station_name"),
        ("Gewässer", "water_body_name"),
    ]

    evidence_root = tmp_path / "evidence"
    builder = RetainedArchiveBuilder(evidence_root, "de_bw")
    prefix = "maintenance/catalogue/de_bw/official"

    kml_file = builder.write_input(f"{prefix}/web/de-bw-udo-landespegel-kml.body", _SAMPLE_KML)
    tbl_file = builder.write_input(f"{prefix}/web/de-bw-udo-d-messstelle-tabledata.body", _SAMPLE_TABLEDATA)
    aq_file = builder.write_input(f"{prefix}/web/de-bw-export-tagesaktuelle-all-q.body", _SAMPLE_TAGESAKTUELLE_Q)
    aw_file = builder.write_input(f"{prefix}/web/de-bw-export-tagesaktuelle-all-w.body", _SAMPLE_TAGESAKTUELLE_W)
    terms_file = builder.write_input(f"{prefix}/web/de-bw-terms-uis-nutzungsvereinbarung.body", _SAMPLE_TERMS_HTML)
    csw_file = builder.write_input(f"{prefix}/web/de-bw-rips-meta-pegel-csw-xml.body", _SAMPLE_CSW_XML)
    wb_file = builder.write_input(f"{prefix}/web/de-bw-udo-landespegel-workbook-html.body", _SAMPLE_WORKBOOK_HTML)
    w_series_file = builder.write_input(
        f"{prefix}/series_v1/web/de-bw-series-daily-3329-q.body", _SAMPLE_SERIES_WITNESS
    )

    def _cap(
        kind: str, staged, rec_id: str, url: str, media_type: str, retrieved_at: str = "2026-12-30T14:28:09+00:00"
    ) -> dict[str, object]:
        rcpt_path = staged.consumer_path.removesuffix(".body") + ".receipt.json"
        builder.write_input(
            rcpt_path,
            json.dumps(
                {
                    "acquisition_id": rec_id,
                    "request_url": url,
                    "status_code": 200,
                    "sha256": staged.sha256,
                    "byte_size": staged.byte_size,
                }
            ).encode("utf-8"),
        )
        return {
            "kind": kind,
            "body": staged.consumer_path,
            "receipt": rcpt_path,
            "recording": {
                "recording_id": rec_id,
                "repository_path": staged.consumer_path,
                "source_url": url,
                "retrieved_at": retrieved_at,
                "media_type": media_type,
                "sha256": staged.sha256,
            },
        }

    selection: dict[str, object] = {
        "schema_version": 1,
        "provider_id": "de_bw",
        "checked_on": "2026-12-30",
        "native_table": f"{prefix}/native.parquet",
        "native_revision": builder.code_revision,
        "captures": [
            _cap(
                "udo_kml",
                kml_file,
                "de-bw-udo-landespegel-kml",
                "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel",
                "application/vnd.google-earth.kml+xml",
                "2026-12-30T14:28:09+00:00",
            ),
            _cap(
                "udo_d_messstelle",
                tbl_file,
                "de-bw-udo-d-messstelle-tabledata",
                "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel",
                "application/json",
                "2026-12-30T14:28:05+00:00",
            ),
            _cap(
                "tagesaktuelle_all_q",
                aq_file,
                "de-bw-export-tagesaktuelle-all-q",
                "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel-bw-tagesaktuelle-werte?filter.parameter-id=1&dataType=json",
                "application/json",
                "2026-12-30T14:28:20+00:00",
            ),
            _cap(
                "tagesaktuelle_all_w",
                aw_file,
                "de-bw-export-tagesaktuelle-all-w",
                "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel-bw-tagesaktuelle-werte?filter.parameter-id=2&dataType=json",
                "application/json",
                "2026-12-30T14:28:24+00:00",
            ),
            _cap(
                "terms_uis",
                terms_file,
                "de-bw-terms-uis-nutzungsvereinbarung",
                "https://www.lubw.baden-wuerttemberg.de/umweltinformationssystem/nutzungsvereinbarung",
                "text/html",
                "2026-12-30T14:27:57+00:00",
            ),
            _cap(
                "rips_meta_csw_xml",
                csw_file,
                "de-bw-rips-meta-pegel-csw-xml",
                "https://rips-metadaten.lubw.de/csw?service=CSW&version=2.0.2&request=GetRecordById&id=6fd202a3-e14f-4bf7-ad7f-631aa36f9abf",
                "application/xml",
                "2026-12-30T14:27:59+00:00",
            ),
            _cap(
                "udo_workbook_html",
                wb_file,
                "de-bw-udo-landespegel-workbook-html",
                "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel",
                "text/html",
                "2026-12-30T14:28:04+00:00",
            ),
            _cap(
                "series_daily_3329_q",
                w_series_file,
                "de-bw-series-daily-3329-q",
                "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel-bw-tagesmittelwert?filter.messstellen-id=3329&filter.parameter-id=1&dataType=json",
                "application/json",
                "2026-12-30T17:23:24+00:00",
            ),
        ],
        "publication_acquisitions": [
            {
                "acquisition_id": "acq_de_bw_catalogue",
                "method": "http_request",
                "instant_type": "retrieval_interval",
                "description": "UDO 4.0 Landespegel KML, D Messstelle tableData, workbook HTML, RIPS-Metadaten CSW XML, and unfiltered tagesaktuelle-werte snapshots",
                "requested_from": [
                    "https://rips-metadaten.lubw.de/csw?service=CSW&version=2.0.2&request=GetRecordById&id=6fd202a3-e14f-4bf7-ad7f-631aa36f9abf",
                    "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel",
                    "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel-bw-tagesaktuelle-werte?filter.parameter-id=1&dataType=json",
                    "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel-bw-tagesaktuelle-werte?filter.parameter-id=2&dataType=json",
                ],
                "retrieved_at_start": "2026-12-30T14:27:59+00:00",
                "retrieved_at_end": "2026-12-30T14:28:24+00:00",
                "recording_ids": [
                    "de-bw-rips-meta-pegel-csw-xml",
                    "de-bw-udo-landespegel-workbook-html",
                    "de-bw-udo-d-messstelle-tabledata",
                    "de-bw-udo-landespegel-kml",
                    "de-bw-export-tagesaktuelle-all-q",
                    "de-bw-export-tagesaktuelle-all-w",
                ],
            },
            {
                "acquisition_id": "acq_de_bw_terms",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "LUBW UIS-Nutzungsvereinbarung legal terms and mandatory attribution notice",
                "requested_from": [
                    "https://www.lubw.baden-wuerttemberg.de/umweltinformationssystem/nutzungsvereinbarung",
                ],
                "retrieved_at_start": "2026-12-30T14:27:57+00:00",
                "recording_ids": [
                    "de-bw-terms-uis-nutzungsvereinbarung",
                ],
            },
            {
                "acquisition_id": "acq_de_bw_series_meaning",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Step 3 LUBW UDO 4.0 EXPORTVIEWS series-meaning witness capture",
                "requested_from": [
                    "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel-bw-tagesmittelwert?filter.messstellen-id=3329&filter.parameter-id=1&dataType=json",
                ],
                "retrieved_at_start": "2026-12-30T17:23:24+00:00",
                "recording_ids": [
                    "de-bw-series-daily-3329-q",
                ],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "udo_catalogue",
                "facts": [
                    "source.station.udo_inventory",
                    "source.station.crs_epsg4326",
                    "source.product.exportviews",
                    "source.station_product.tagesaktuelle_q",
                    "source.station_product.tagesaktuelle_w",
                ],
                "source_id": "de_bw",
                "acquisition_id": "acq_de_bw_catalogue",
            },
            {
                "fact_group": "terms",
                "facts": [
                    "source.provider.terms",
                    "source.provider.citation",
                ],
                "source_id": "de_bw",
                "acquisition_id": "acq_de_bw_terms",
            },
            {
                "fact_group": "series_meaning",
                "facts": [
                    "source.product.series_meaning_witnesses",
                ],
                "source_id": "de_bw",
                "acquisition_id": "acq_de_bw_series_meaning",
            },
        ],
        "statements": [
            {
                "kind": "terms",
                "exact_text": _VERIFIED_TERMS,
                "verification_status": "verified_public_recording",
                "recording_id": "de-bw-terms-uis-nutzungsvereinbarung",
                "fact": "source.provider.terms",
            },
            {
                "kind": "citation",
                "exact_text": _VERIFIED_CITATION,
                "verification_status": "verified_public_recording",
                "recording_id": "de-bw-terms-uis-nutzungsvereinbarung",
                "fact": "source.provider.citation",
            },
        ],
    }
    builder.write_declaration(
        f"{prefix}/selection.json",
        json.dumps(selection, ensure_ascii=False).encode("utf-8"),
        archive_repository_path="declarations/de_bw/catalogue.json",
    )
    builder.write_station_metadata_declaration()

    # First materialize native.parquet via --native-only CLI handoff
    native_out = tmp_path / "native_out"
    native_path = builder.stage_native_only_handoff(
        CATALOGUE_PLUGIN,
        native_out,
        receipt_path=tmp_path / "native_receipt.json",
        selection=f"{prefix}/selection.json",
    )
    builder.write_input(
        f"{prefix}/native.parquet",
        native_path.read_bytes(),
        role="derived_input",
        artifact_id="native-parquet",
        collection_id="de_bw-catalogue-native-mock-v1",
    )

    # Then publish full Format v4 catalogue offline via CLI
    full_receipt = builder.build_receipt()
    full_receipt_path = builder.write_receipt(tmp_path / "full_receipt.json")
    prepared = CATALOGUE_PLUGIN.prepare_inputs(evidence_root, full_receipt, f"{prefix}/selection.json")
    build_inputs = select_plugin_build_inputs(CATALOGUE_PLUGIN, prepared.provenance, full_receipt, evidence_root)
    build_inputs_path = tmp_path / "build_inputs.json"
    build_inputs_path.write_text(build_inputs.model_dump_json(), encoding="utf-8")

    out_dir = tmp_path / "out_catalogue"
    exit_code = run_catalogue_cli(
        CATALOGUE_PLUGIN,
        [
            "--out",
            str(out_dir),
            "--build-inputs",
            str(build_inputs_path),
            "--evidence-root",
            str(evidence_root),
            "--input-receipt",
            str(full_receipt_path),
            "--selection",
            f"{prefix}/selection.json",
        ],
    )
    assert exit_code == 0

    stations = pl.read_parquet(out_dir / "stations.parquet").sort("station_id")
    assert stations.height == 6
    assert stations.filter(pl.col("crs") == "EPSG:4326").height == 4
    assert stations.filter(pl.col("crs") == "unknown").select("station_id").to_series().to_list() == ["1118", "1462"]
    assert stations.filter(pl.col("crs") == "unknown")["latitude"].null_count() == 2
    assert stations.filter(pl.col("crs") == "unknown")["longitude"].null_count() == 2

    products = pl.read_parquet(out_dir / "products.parquet").sort("product_id")
    assert products["product_id"].to_list() == [
        "15min_discharge",
        "15min_stage",
        "daily_discharge",
        "daily_stage",
    ]
    assert products["unit"].to_list() == ["m3/s", "m", "m3/s", "m"]
    assert products["frequency"].to_list() == ["PT15M", "PT15M", "P1D", "P1D"]
    assert products["statistic"].unique().to_list() == ["mean"]

    sp = pl.read_parquet(out_dir / "station_products.parquet")
    assert sp.height == 24  # 6 stations * 4 products
    assert sp.filter(pl.col("product_id") == "daily_discharge")["availability"].unique().to_list() == ["unknown"]
    assert sp.filter(pl.col("product_id") == "daily_stage")["availability"].unique().to_list() == ["unknown"]
    assert sp.filter((pl.col("product_id") == "15min_discharge") & (pl.col("availability") == "available")).height == 4
    assert sp.filter((pl.col("product_id") == "15min_stage") & (pl.col("availability") == "available")).height == 5

    provider_json = json.loads((out_dir / "provider.json").read_text(encoding="utf-8"))
    assert provider_json["license"] is None
    assert provider_json["citation"] == _VERIFIED_CITATION


def test_de_bw_packaged_discovery_and_metadata_fields() -> None:
    from importlib.resources import files

    import rivretrieve as rr

    selection = rr.find(provider="de_bw")
    found = rr.as_frame(selection)
    assert found.height == 1_020
    assert found["station_id"].n_unique() == 255
    assert sorted(found["product_id"].unique().to_list()) == [
        "15min_discharge",
        "15min_stage",
        "daily_discharge",
        "daily_stage",
    ]

    # Verify excluded Bodensee lake gauges are absent and kept edge cases are present
    station_ids = set(found["station_id"].unique().to_list())
    assert station_ids.isdisjoint({"906", "913", "76171"})
    assert {"105", "1118", "1462", "2301", "47540", "61307", "76167", "76273"}.issubset(station_ids)

    # Verify station-level CRS, coordinates, and metadata via public rr.metadata(...)
    meta = rr.metadata(selection)
    assert meta.height == 255
    assert meta.filter(pl.col("crs") == "EPSG:4326").height == 253
    unknown_coords = meta.filter(pl.col("crs") == "unknown").sort("station_id")
    assert unknown_coords["station_id"].to_list() == ["1118", "1462"]
    assert unknown_coords["latitude"].null_count() == 2
    assert unknown_coords["longitude"].null_count() == 2

    # Clean KML station names without double-space glitches and verbatim (Add.) preservation
    by_id = {row["station_id"]: row for row in meta.to_dicts()}
    assert by_id["2301"]["station_name"] == "Riegel-Pumpwerksteg"
    assert by_id["47540"]["station_name"] == "Stefansweiler Mühle"
    assert by_id["76167"]["station_name"] == "Bleibach-WKA (Add.)"

    # Packaged products and station_products availability counts across all 4 products
    cat_dir = Path(str(files("rivretrieve._internal.providers").joinpath("de_bw", "catalogue")))
    products = pl.read_parquet(cat_dir / "products.parquet").sort("product_id")
    assert products["frequency"].to_list() == ["PT15M", "PT15M", "P1D", "P1D"]
    assert products["statistic"].unique().to_list() == ["mean"]
    sp = pl.read_parquet(cat_dir / "station_products.parquet")
    assert sp.height == 1_020
    assert sp.filter(pl.col("product_id") == "daily_discharge")["availability"].unique().to_list() == ["unknown"]
    assert sp.filter(pl.col("product_id") == "daily_stage")["availability"].unique().to_list() == ["unknown"]
    assert (
        sp.filter((pl.col("product_id") == "15min_discharge") & (pl.col("availability") == "available")).height == 241
    )
    assert sp.filter((pl.col("product_id") == "15min_discharge") & (pl.col("availability") == "unknown")).height == 14
    assert sp.filter((pl.col("product_id") == "15min_stage") & (pl.col("availability") == "available")).height == 249
    assert sp.filter((pl.col("product_id") == "15min_stage") & (pl.col("availability") == "unknown")).height == 6

    fields = rr.metadata_fields("de_bw")
    assert fields["source_field"].to_list() == ["Station", "Gewässer"]
    assert fields["core_column"].to_list() == ["station_name", "water_body_name"]
    assert fields["in_extra"].to_list() == [False, False]


@pytest.mark.parametrize("bad_kml_id", ["0", "00", "١٠٥", "-105", "abc"])
def test_kml_station_parser_rejects_zero_and_non_ascii_ids(bad_kml_id: str) -> None:
    from rivretrieve._internal.providers.de_bw.generate_catalogue import _parse_kml_stations

    bad_kml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark>'
        "<ExtendedData><SchemaData>"
        f'<SimpleData name="Messstellennummer">{bad_kml_id}</SimpleData>'
        '<SimpleData name="Station">Test</SimpleData>'
        '<SimpleData name="Gewässer">Donau</SimpleData>'
        "</SchemaData></ExtendedData>"
        "<Point><coordinates>8.68,47.92</coordinates></Point>"
        "</Placemark></Document></kml>"
    ).encode()
    with pytest.raises(FatalContractError):
        _parse_kml_stations(bad_kml)


@pytest.mark.parametrize("bad_table_id", [True, False, 0, -5, "105", 105.0])
def test_d_messstelle_parser_rejects_booleans_and_non_positive_ints(bad_table_id: object) -> None:
    from rivretrieve._internal.providers.de_bw.generate_catalogue import _parse_d_messstelle_tabledata

    bad_table = json.dumps({"rowsTotal": 1, "rows": [{"values": ["Test", bad_table_id, "Donau"]}]}).encode()
    with pytest.raises(FatalContractError):
        _parse_d_messstelle_tabledata(bad_table)
