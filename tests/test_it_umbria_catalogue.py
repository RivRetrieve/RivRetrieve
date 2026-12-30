"""Focused unit and contract tests for Italy (Umbria) Servizio Idrografico (``it_umbria``) Step 2 catalogue."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    AuthoredDeclarationInput,
    CodeReference,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    RetainedInputReceipt,
    RetainedInputReference,
    SourceStatement,
)
from rivretrieve._internal.catalogues.native import RetrievedAt, write_native_table
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
)
from rivretrieve._internal.catalogues.station_metadata import build_station_metadata_v4
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_umbria.generate_catalogue import (
    EXCLUDED_NON_RIVER_IDS,
    NATIVE_SOURCE_SCHEMA,
    PRODUCT_SPECS,
    build_catalogue,
    read_catalogue_sources,
    station_native_table,
)
from rivretrieve._internal.providers.it_umbria.origins import (
    STATION_CATALOGUE_ORIGINS,
    STATION_METADATA_FIELDS,
    STATION_METADATA_NOTICE,
    VERIFIED_CITATION,
    VERIFIED_LICENSE,
    VERIFIED_TERMS,
    build_acquisition_provenance,
)
from rivretrieve._internal.providers.it_umbria.series import product_facts
from rivretrieve._internal.source_series import EvidenceState


def _make_zip(member_name: str, csv_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, csv_text.encode("utf-8"))
    return buf.getvalue()


def _sample_portata_zip() -> bytes:
    csv_text = (
        "ID_SENSORE_DETTAGLIO,ID_TIPOLOGIA_SENSORE,STRUMENTO,TIPO_STRUMENTO,UNITA_MISURA,"
        "ID_STAZIONE,COMUNE,NOME_STAZIONE,LATITUDINE,LONGITUDINE,ANNO,MESE,GIORNO,AVGDAY,MINDAY,MAXDAY\n"
        # Kept Q+H river station with clean COMUNE (mojibake in Elenco Stazioni)
        "70982,31204,Idrometro,Portata,mc/s,25300,CITTA' DELLA PIEVE,Ponticelli,42.93166667,11.96888889,2024,01,01,1.2,1.0,1.4\n"
        # Exact duplicate row (must not create duplicate station entries)
        "70982,31204,Idrometro,Portata,mc/s,25300,CITTA' DELLA PIEVE,Ponticelli,42.93166667,11.96888889,2024,01,01,1.2,1.0,1.4\n"
        # Kept Q+H flowing tributary inflow to Lake Trasimeno (74000 Anguillara)
        "70900,31204,Idrometro,Portata,mc/s,74000,CASTIGLIONE DEL LAGO,Anguillara,43.05416667,12.05694444,2024,01,01,0.5,0.4,0.6\n"
    )
    return _make_zip("rilevazioni_idrometro_portata_storico_dati_giornalieri.csv", csv_text)


def _sample_livello_zip() -> bytes:
    csv_text = (
        "ID_SENSORE_DETTAGLIO,ID_TIPOLOGIA_SENSORE,STRUMENTO,TIPO_STRUMENTO,UNITA_MISURA,"
        "ID_STAZIONE,COMUNE,NOME_STAZIONE,LATITUDINE,LONGITUDINE,ANNO,MESE,GIORNO,AVGDAY,MINDAY,MAXDAY\n"
        # Kept Q+H stations
        "12882,30104,Idrometro,Idrometro,m,25300,CITTA' DELLA PIEVE,Ponticelli,42.93166667,11.96888889,2024,01,01,0.45,0.40,0.50\n"
        "12890,30104,Idrometro,Idrometro,m,74000,CASTIGLIONE DEL LAGO,Anguillara,43.05416667,12.05694444,2024,01,01,0.30,0.28,0.32\n"
        # Kept H-only station absent from Elenco Stazioni (913200 Terria di Contra)
        "75224,30601,Idrometro,Idrometro,m,913200,FERENTILLO,Terria di Contra,42.65972222,12.82888889,2024,01,01,0.60,0.55,0.65\n"
        # Kept H-only station with blank LOCALITA in Elenco Stazioni (913300 Scheggino)
        "70243,30101,Idrometro,Idrometro,m,913300,SCHEGGINO,Scheggino,42.714385,12.83067,2024,01,01,0.70,0.68,0.72\n"
        # Excluded 5 non-river stage-only stations
        "13207,30601,Idrometro,Idrometro,m,74200,CASTIGLIONE DEL LAGO,Polvese 1,43.11472222,12.14111111,2024,01,01,-0.90,-0.91,-0.89\n"
        "13369,30101,Idrometro,Idrometro,m,75000,MAGIONE,S.Savino,43.10638889,12.18777778,2022,01,01,-0.95,-0.96,-0.94\n"
        "71154,30102,Idrometro,Idrometro,m,485300,MAGIONE,Monte del Lago,43.14336,12.15940,2024,01,01,-0.88,-0.89,-0.87\n"
        "13042,30104,Idrometro,Idrometro,m,151800,PIEDILUCO,Canale Medio Nera,42.54222222,12.75638889,2024,01,01,1.10,1.05,1.15\n"
        "33865,30604,Idrometro,Idrometro,m,407200,ORVIETO,Cassa Molino di Bagni,42.78861111,12.12250,2024,01,01,0.10,0.09,0.11\n"
    )
    return _make_zip("rilevazioni_idrometro_livello_storico_dati_giornalieri.csv", csv_text)


def _sample_elenco_stazioni() -> bytes:
    return (
        b"_id,ID_STAZIONE,NOME_STAZIONE,LAT,LON,LOCALITA,COMUNE,PROVINCIA\n"
        # Mojibake / HTML-entity COMUNE in Elenco Stazioni — must NOT overwrite clean ZIP COMUNE
        b"1,25300,Ponticelli,42.93166667,11.96888889,PONTICELLI,CITT&Agrave; DELLA PIEVE,PG\n"
        b"2,74000,Anguillara,43.05416667,12.05694444,LATACCIO,CASTIGLIONE DEL LAGO,PG\n"
        b"3,913300,Scheggino,42.714385,12.83067,,Scheggino,PG\n"
        # Non-river stations present in Elenco Stazioni
        b"4,74200,Polvese 1,43.11472222,12.14111111,PONTILE DI ATTRACCO,CASTIGLIONE DEL LAGO,PG\n"
        b"5,151800,Canale Medio Nera,42.54222222,12.75638889,IL RIVO,PIEDILUCO,TR\n"
        # Registry-only hydrometric station with 0 observation rows — must be excluded
        b"6,27000,Bastia Umbra,43.06666667,12.55000000,BASTIA,BASTIA UMBRA,PG\n"
        # Meteorological-only station — must be excluded
        b"7,495200,Pieve di Saddi,43.42694444,12.36166667,PIEVE DI SADDI,PIETRALUNGA,PG\n"
    )


def _sample_provenance(native_sha: str, native_bytes: int):
    retrieved = datetime(2026, 12, 30, 13, 40, 0, tzinfo=UTC)
    recordings = (
        RecordingReference(
            recording_id="it-umbria-terms-notelegali",
            repository_path="maintenance/catalogue/it_umbria/official/access_v1/responses/notelegali.html",
            source_url="https://dati.regione.umbria.it/notelegali/",
            retrieved_at=retrieved,
            media_type="text/html",
            sha256="a" * 64,
        ),
        RecordingReference(
            recording_id="it-umbria-sir-stazioni-meteo-rdf",
            repository_path="maintenance/catalogue/it_umbria/official/catalogue_v1/metadata/sirstazionimeteo.rdf",
            source_url="https://dati.regione.umbria.it/dataset/21315fef-24f9-4be6-a433-21a388257de4/resource/189f1d68-0fd0-4cdd-bade-282299b7ad94/download/sirstazionimeteo.rdf",
            retrieved_at=retrieved,
            media_type="application/rdf+xml",
            sha256="b" * 64,
        ),
        RecordingReference(
            recording_id="it-umbria-portata-storico-daily-zip",
            repository_path="maintenance/catalogue/it_umbria/official/access_v1/originals/rilevazioni_idrometro_portata_storico_dati_giornalieri.zip",
            source_url="https://dati.regione.umbria.it/dataset/a0323176-5014-4997-b85c-acdfc34c83dc/resource/81ac32fd-9a75-4c53-a37d-4b9d134af4e5/download/rilevazioni_idrometro_portata_storico_dati_giornalieri.zip",
            retrieved_at=retrieved,
            media_type="application/zip",
            sha256="c" * 64,
        ),
    )
    acquisitions = (
        AcquisitionRecord(
            acquisition_id="acq_umbria_terms",
            method="http_request",
            instant_type="retrieval",
            description="Retained dati.regione.umbria.it/notelegali/ HTML.",
            requested_from=("https://dati.regione.umbria.it/notelegali/",),
            retrieved_at_start="2026-12-30T13:40:00+00:00",
            recording_ids=("it-umbria-terms-notelegali",),
        ),
        AcquisitionRecord(
            acquisition_id="acq_umbria_crs",
            method="http_request",
            instant_type="retrieval",
            description="Retained sirstazionimeteo.rdf attesting WGS84.",
            requested_from=(
                "https://dati.regione.umbria.it/dataset/21315fef-24f9-4be6-a433-21a388257de4/"
                "resource/189f1d68-0fd0-4cdd-bade-282299b7ad94/download/sirstazionimeteo.rdf",
            ),
            retrieved_at_start="2026-12-30T14:34:28+00:00",
            recording_ids=("it-umbria-sir-stazioni-meteo-rdf",),
        ),
        AcquisitionRecord(
            acquisition_id="acq_umbria_obs",
            method="http_request",
            instant_type="retrieval",
            description="Retained daily storico ZIP archives and Elenco Stazioni.",
            requested_from=(
                "https://dati.regione.umbria.it/dataset/a0323176-5014-4997-b85c-acdfc34c83dc/"
                "resource/81ac32fd-9a75-4c53-a37d-4b9d134af4e5/download/"
                "rilevazioni_idrometro_portata_storico_dati_giornalieri.zip",
            ),
            retrieved_at_start="2026-12-30T13:40:06+00:00",
            recording_ids=("it-umbria-portata-storico-daily-zip",),
        ),
    )
    source_bindings = (
        FactBinding(
            fact_group="obs_inventory",
            facts=(
                "source.station.inventory",
                "source.station.elenco_stazioni",
                "source.product.tracciatorecord",
                "source.station_product.storico_daily",
            ),
            source_id="it_umbria",
            acquisition_id="acq_umbria_obs",
        ),
        FactBinding(
            fact_group="crs_wgs84",
            facts=("source.station.crs_epsg4326",),
            source_id="it_umbria",
            acquisition_id="acq_umbria_crs",
        ),
        FactBinding(
            fact_group="terms",
            facts=("source.provider.license", "source.provider.citation", "source.provider.terms"),
            source_id="it_umbria",
            acquisition_id="acq_umbria_terms",
        ),
    )
    statements = (
        SourceStatement(
            kind="license",
            exact_text=VERIFIED_LICENSE,
            recording_id="it-umbria-terms-notelegali",
            fact="source.provider.license",
            verification_status="verified_public_recording",
        ),
        SourceStatement(
            kind="citation",
            exact_text=VERIFIED_CITATION,
            recording_id="it-umbria-terms-notelegali",
            fact="source.provider.citation",
            verification_status="verified_public_recording",
        ),
        SourceStatement(
            kind="terms",
            exact_text=VERIFIED_TERMS,
            recording_id="it-umbria-terms-notelegali",
            fact="source.provider.terms",
            verification_status="verified_public_recording",
        ),
    )
    return build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path="maintenance/catalogue/it_umbria/official/native.parquet",
            revision="0" * 40,
            sha256=native_sha,
            byte_size=native_bytes,
        ),
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )


def test_excluded_non_river_ids_match_step2_audit() -> None:
    expected = frozenset({"74200", "75000", "485300", "151800", "407200"})
    assert expected == EXCLUDED_NON_RIVER_IDS


def test_station_native_table_filters_and_reconciles_metadata() -> None:
    native = station_native_table(
        _sample_portata_zip(),
        _sample_livello_zip(),
        _sample_elenco_stazioni(),
        retrieved_at=RetrievedAt(datetime(2026, 12, 30, 13, 40, 6, tzinfo=UTC)),
    )
    for col, dtype in NATIVE_SOURCE_SCHEMA.items():
        assert native.data.schema[col] == dtype
    assert "retrieved_at" in native.data.columns
    rows_by_id = {r["station_id"]: r for r in native.data.to_dicts()}

    # Keeps the 4 flowing-water stations (including 74000 Anguillara and 913200 missing from Elenco Stazioni);
    # excludes all 5 non-river stage-only stations, registry-only 27000, and meteo-only 495200.
    assert set(rows_by_id) == {"25300", "74000", "913200", "913300"}

    # Clean ZIP COMUNE preserved over HTML-entity mojibake in Elenco Stazioni
    assert rows_by_id["25300"]["COMUNE"] == "CITTA' DELLA PIEVE"
    assert rows_by_id["25300"]["PROVINCIA"] == "PG"
    assert rows_by_id["25300"]["LOCALITA"] == "PONTICELLI"
    assert rows_by_id["25300"]["has_portata"] is True
    assert rows_by_id["25300"]["has_livello"] is True

    # 74000 Anguillara retained as Q+H flowing tributary inflow
    assert rows_by_id["74000"]["has_portata"] is True
    assert rows_by_id["74000"]["has_livello"] is True

    # 913200 Terria di Contra absent from Elenco Stazioni -> PROVINCIA & LOCALITA are None
    assert rows_by_id["913200"]["NOME_STAZIONE"] == "Terria di Contra"
    assert rows_by_id["913200"]["COMUNE"] == "FERENTILLO"
    assert rows_by_id["913200"]["PROVINCIA"] is None
    assert rows_by_id["913200"]["LOCALITA"] is None
    assert rows_by_id["913200"]["has_portata"] is False
    assert rows_by_id["913200"]["has_livello"] is True

    # 913300 Scheggino blank LOCALITA normalized to None
    assert rows_by_id["913300"]["COMUNE"] == "SCHEGGINO"
    assert rows_by_id["913300"]["PROVINCIA"] == "PG"
    assert rows_by_id["913300"]["LOCALITA"] is None


def test_station_native_table_rejects_coordinate_mismatch_with_elenco_stazioni() -> None:
    bad_elenco = _sample_elenco_stazioni().replace(b"42.93166667", b"42.99999999")
    with pytest.raises(FatalContractError, match="coordinate"):
        station_native_table(
            _sample_portata_zip(),
            _sample_livello_zip(),
            bad_elenco,
            retrieved_at=RetrievedAt(datetime(2026, 12, 30, 13, 40, 6, tzinfo=UTC)),
        )


def test_build_catalogue_and_station_metadata_v4_contracts() -> None:
    native = station_native_table(
        _sample_portata_zip(),
        _sample_livello_zip(),
        _sample_elenco_stazioni(),
        retrieved_at=RetrievedAt(datetime(2026, 12, 30, 13, 40, 6, tzinfo=UTC)),
    )
    provenance = _sample_provenance("d" * 64, 1024)
    generated = build_catalogue(
        native,
        STATION_CATALOGUE_ORIGINS,
        checked_on=date(2026, 12, 30),
        provenance=provenance,
    )

    assert generated.stations.schema == STATION_CATALOG_SCHEMA.polars_schema
    assert generated.products.schema == PRODUCT_CATALOG_SCHEMA.polars_schema
    assert generated.station_products.schema == STATION_PRODUCT_CATALOG_SCHEMA.polars_schema

    assert generated.stations.height == 4
    assert set(generated.stations["crs"].to_list()) == {"EPSG:4326"}

    # 6 daily statistic products (AVGDAY renamed to *_avgday with statistic=NOT_ESTABLISHED)
    assert len(PRODUCT_SPECS) == 6
    assert generated.products.height == 6
    assert set(generated.products["product_id"].to_list()) == {
        "discharge_daily_avgday",
        "discharge_daily_min",
        "discharge_daily_max",
        "stage_daily_avgday",
        "stage_daily_min",
        "stage_daily_max",
    }

    # 2 Q+H stations * 6 + 2 H-only stations * 3 = 18 station-product pairs
    assert generated.station_products.height == 18
    assert set(generated.station_products["availability"].to_list()) == {"available"}

    # Verbatim CC-BY 4.0 license, Italian citation, and active BulkStore bulk_observations
    assert generated.provider_info["license"] == "CC-BY 4.0"
    assert generated.provider_info["citation"] == VERIFIED_CITATION
    assert generated.provider_info["bulk_observations"] == (
        "true: explicit download compiles the publisher's historical daily discharge and stage ZIP archives "
        "into a local native observation store; retrieval reads that store without network access or implicit "
        "download; no authentication required"
    )

    # Step 3 settled PhysicalFacts states
    for spec in PRODUCT_SPECS:
        facts = product_facts(spec.product_id)
        assert facts.temporal_support.state is EvidenceState.KNOWN
        assert facts.temporal_support.value == "calendar_day"
        assert facts.day_definition.state is EvidenceState.SOURCE_SILENT
        assert facts.timestamp_anchor.state is EvidenceState.SOURCE_SILENT
        assert facts.time_zone.state is EvidenceState.SOURCE_SILENT
        if spec.quantity == "stage":
            assert facts.vertical_reference.state is EvidenceState.SOURCE_SILENT
            assert facts.vertical_datum.state is EvidenceState.SOURCE_SILENT
        else:
            assert facts.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
            assert facts.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
        if spec.value_column == "AVGDAY":
            assert facts.statistic.state is EvidenceState.NOT_ESTABLISHED
        else:
            assert facts.statistic.state is EvidenceState.KNOWN

    # Format v4 curated station metadata
    metadata_df, field_catalog = build_station_metadata_v4(
        "it_umbria",
        native,
        generated.stations,
        STATION_CATALOGUE_ORIGINS["station_id"],
        STATION_METADATA_FIELDS,
    )
    assert metadata_df.height == 4
    assert [f["source_field"] for f in field_catalog] == ["NOME_STAZIONE", "COMUNE", "PROVINCIA", "LOCALITA"]
    assert set(metadata_df.columns) >= {"station_id", "station_name", "COMUNE", "PROVINCIA", "LOCALITA"}
    assert "52 flowing-water" in STATION_METADATA_NOTICE
    by_id = {r["station_id"]: r for r in metadata_df.to_dicts()}
    assert by_id["25300"]["station_name"] == "Ponticelli"
    assert by_id["25300"]["water_body_name"] is None
    assert by_id["25300"]["elevation_m"] is None
    assert by_id["25300"]["drainage_area_km2"] is None
    assert by_id["25300"]["COMUNE"] == "CITTA' DELLA PIEVE"
    assert by_id["913200"]["PROVINCIA"] is None
    assert by_id["913200"]["LOCALITA"] is None


def test_read_catalogue_sources_verifies_native_parity_and_notelegali_statements(tmp_path: Path) -> None:
    """Offline round-trip: retained originals + native.parquet + HTML notelegali statement verification."""
    base = tmp_path / "maintenance/catalogue/it_umbria/official"
    (base / "access_v1/originals").mkdir(parents=True)
    (base / "access_v1/responses").mkdir(parents=True)
    (base / "catalogue_v1/metadata").mkdir(parents=True)

    portata_bytes = _sample_portata_zip()
    livello_bytes = _sample_livello_zip()
    elenco_bytes = _sample_elenco_stazioni()
    rdf_bytes = (
        b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        b"<clv:coordinateSystem>WGS84</clv:coordinateSystem></rdf:RDF>"
    )
    notelegali_bytes = (
        b"<html><body>"
        b"<p>Salvo ove diversamente indicato, i dati e documenti pubblicati sul presente sito "
        b"sono messi a disposizione con licenza "
        b'<a href="https://creativecommons.org/licenses/by/4.0/legalcode.it">CC-BY 4.0</a>, '
        b"il cui testo integrale &egrave; disponibile al seguente indirizzo: "
        b'<a href="https://creativecommons.org/licenses/by/4.0/legalcode.it">'
        b"https://creativecommons.org/licenses/by/4.0/legalcode.it</a>.</p>"
        b"<p>Questo significa che, ove non diversamente specificato, i contenuti di questo sito "
        b"sono liberamente distribuibili e riutilizzabili, a patto che sia sempre citata la "
        b"fonte e &#8211; ove possibile &#8211; riportato l&#8217;indirizzo web della pagina originale.</p>"
        b"</body></html>"
    )

    files: dict[str, bytes] = {
        "maintenance/catalogue/it_umbria/official/access_v1/originals/rilevazioni_idrometro_portata_storico_dati_giornalieri.zip": portata_bytes,
        "maintenance/catalogue/it_umbria/official/access_v1/originals/rilevazioni_idrometro_livello_storico_dati_giornalieri.zip": livello_bytes,
        "maintenance/catalogue/it_umbria/official/access_v1/originals/elenco_stazioni.csv": elenco_bytes,
        "maintenance/catalogue/it_umbria/official/access_v1/responses/notelegali.html": notelegali_bytes,
        "maintenance/catalogue/it_umbria/official/catalogue_v1/metadata/sirstazionimeteo.rdf": rdf_bytes,
    }
    for rel, content in files.items():
        (tmp_path / rel).write_bytes(content)

    retrieved = datetime(2026, 12, 30, 13, 40, 6, tzinfo=UTC)
    native = station_native_table(
        portata_bytes,
        livello_bytes,
        elenco_bytes,
        retrieved_at=RetrievedAt(retrieved),
    )
    native_rel = "maintenance/catalogue/it_umbria/official/native.parquet"
    write_native_table(native, tmp_path / native_rel)
    native_bytes = (tmp_path / native_rel).read_bytes()

    def _rec(rid: str, rel: str, url: str, media_type: str, ts: str) -> dict[str, object]:
        return {
            "recording_id": rid,
            "repository_path": rel,
            "source_url": url,
            "retrieved_at": ts,
            "media_type": media_type,
            "sha256": hashlib.sha256(files[rel]).hexdigest(),
        }

    p_rel = "maintenance/catalogue/it_umbria/official/access_v1/originals/rilevazioni_idrometro_portata_storico_dati_giornalieri.zip"
    l_rel = "maintenance/catalogue/it_umbria/official/access_v1/originals/rilevazioni_idrometro_livello_storico_dati_giornalieri.zip"
    e_rel = "maintenance/catalogue/it_umbria/official/access_v1/originals/elenco_stazioni.csv"
    n_rel = "maintenance/catalogue/it_umbria/official/access_v1/responses/notelegali.html"
    r_rel = "maintenance/catalogue/it_umbria/official/catalogue_v1/metadata/sirstazionimeteo.rdf"

    selection = {
        "schema_version": 1,
        "provider_id": "it_umbria",
        "checked_on": "2026-12-30",
        "native_table": native_rel,
        "native_revision": "0" * 40,
        "captures": [
            {
                "kind": "portata_storico_daily_zip",
                "body": p_rel,
                "recording": _rec(
                    "r-portata",
                    p_rel,
                    "https://dati.regione.umbria.it/p.zip",
                    "application/zip",
                    "2026-12-30T13:40:06+00:00",
                ),
            },
            {
                "kind": "livello_storico_daily_zip",
                "body": l_rel,
                "recording": _rec(
                    "r-livello",
                    l_rel,
                    "https://dati.regione.umbria.it/l.zip",
                    "application/zip",
                    "2026-12-30T13:40:07+00:00",
                ),
            },
            {
                "kind": "elenco_stazioni",
                "body": e_rel,
                "recording": _rec(
                    "r-elenco", e_rel, "https://dati.regione.umbria.it/e.csv", "text/csv", "2026-12-30T13:40:04+00:00"
                ),
            },
            {
                "kind": "terms_notelegali",
                "body": n_rel,
                "recording": _rec(
                    "r-terms",
                    n_rel,
                    "https://dati.regione.umbria.it/notelegali/",
                    "text/html",
                    "2026-12-30T13:39:57+00:00",
                ),
            },
            {
                "kind": "sir_stazioni_meteo_rdf",
                "body": r_rel,
                "recording": _rec(
                    "r-rdf",
                    r_rel,
                    "https://dati.regione.umbria.it/s.rdf",
                    "application/rdf+xml",
                    "2026-12-30T14:34:28+00:00",
                ),
            },
        ],
        "publication_acquisitions": [
            {
                "acquisition_id": "acq_umbria_obs",
                "method": "http_request",
                "instant_type": "retrieval_interval",
                "description": "Retained storico ZIPs and Elenco Stazioni.",
                "requested_from": [
                    "https://dati.regione.umbria.it/p.zip",
                    "https://dati.regione.umbria.it/l.zip",
                    "https://dati.regione.umbria.it/e.csv",
                ],
                "retrieved_at_start": "2026-12-30T13:40:04+00:00",
                "retrieved_at_end": "2026-12-30T13:40:07+00:00",
                "recording_ids": ["r-portata", "r-livello", "r-elenco"],
            },
            {
                "acquisition_id": "acq_umbria_crs",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Retained RDF attesting WGS84.",
                "requested_from": ["https://dati.regione.umbria.it/s.rdf"],
                "retrieved_at_start": "2026-12-30T14:34:28+00:00",
                "recording_ids": ["r-rdf"],
            },
            {
                "acquisition_id": "acq_umbria_terms",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Retained notelegali HTML.",
                "requested_from": ["https://dati.regione.umbria.it/notelegali/"],
                "retrieved_at_start": "2026-12-30T13:39:57+00:00",
                "recording_ids": ["r-terms"],
            },
        ],
        "source_bindings": [
            {
                "fact_group": "obs_inventory",
                "facts": [
                    "source.station.inventory",
                    "source.station.elenco_stazioni",
                    "source.product.tracciatorecord",
                    "source.station_product.storico_daily",
                ],
                "source_id": "it_umbria",
                "acquisition_id": "acq_umbria_obs",
            },
            {
                "fact_group": "crs_wgs84",
                "facts": ["source.station.crs_epsg4326"],
                "source_id": "it_umbria",
                "acquisition_id": "acq_umbria_crs",
            },
            {
                "fact_group": "terms",
                "facts": ["source.provider.license", "source.provider.citation", "source.provider.terms"],
                "source_id": "it_umbria",
                "acquisition_id": "acq_umbria_terms",
            },
        ],
        "statements": [
            {
                "kind": "license",
                "exact_text": VERIFIED_LICENSE,
                "recording_id": "r-terms",
                "fact": "source.provider.license",
                "verification_status": "verified_public_recording",
            },
            {
                "kind": "citation",
                "exact_text": VERIFIED_CITATION,
                "recording_id": "r-terms",
                "fact": "source.provider.citation",
                "verification_status": "verified_public_recording",
            },
            {
                "kind": "terms",
                "exact_text": VERIFIED_TERMS,
                "recording_id": "r-terms",
                "fact": "source.provider.terms",
                "verification_status": "verified_public_recording",
            },
        ],
    }
    sel_rel = "maintenance/catalogue/it_umbria/official/selection.json"
    sel_bytes = json.dumps(selection).encode("utf-8")
    (tmp_path / sel_rel).write_bytes(sel_bytes)

    def _make_receipt(native_content: bytes) -> RetainedInputReceipt:
        items: list[tuple[str, bytes, str, str]] = [
            (p_rel, portata_bytes, "portata-zip", "publisher_original"),
            (l_rel, livello_bytes, "livello-zip", "publisher_original"),
            (e_rel, elenco_bytes, "elenco-csv", "publisher_original"),
            (n_rel, notelegali_bytes, "notelegali-html", "response_recording"),
            (r_rel, rdf_bytes, "stazioni-rdf", "publisher_original"),
            (native_rel, native_content, "native-parquet", "derived_input"),
        ]
        return RetainedInputReceipt(
            schema_version=3,
            code_revision="1" * 40,
            declaration_revision="1" * 40,
            archive_code_revision="2" * 40,
            inputs=tuple(
                RetainedInputReference(
                    archive_repository="https://github.com/RivRetrieve/verification-evidence",
                    archive_revision="2" * 40,
                    collection_id="it_umbria-test-v1",
                    manifest_sha256="f" * 64,
                    artifact_id=aid,
                    sha256=hashlib.sha256(content).hexdigest(),
                    byte_size=len(content),
                    role=role,  # type: ignore[arg-type]
                    consumer_path=rel,
                )
                for rel, content, aid, role in items
            ),
            declaration_inputs=(
                AuthoredDeclarationInput(
                    consumer_path=sel_rel,
                    declaration=CodeReference(
                        repository="https://github.com/RivRetrieve/verification-evidence",
                        revision="2" * 40,
                        repository_path="declarations/it_umbria/catalogue.json",
                    ),
                    sha256=hashlib.sha256(sel_bytes).hexdigest(),
                    byte_size=len(sel_bytes),
                ),
            ),
        )

    sources = read_catalogue_sources(tmp_path, selection_path=sel_rel, input_receipt=_make_receipt(native_bytes))
    assert sources.checked_on == date(2026, 12, 30)
    assert sources.native_table.data.height == 4

    # Corrupting native.parquet so it diverges from originals must fail closed
    tampered_native = station_native_table(
        portata_bytes,
        livello_bytes,
        elenco_bytes,
        retrieved_at=RetrievedAt(datetime(2026, 12, 30, 14, 0, 0, tzinfo=UTC)),
    )
    write_native_table(tampered_native, tmp_path / native_rel)
    tampered_bytes = (tmp_path / native_rel).read_bytes()
    with pytest.raises(FatalContractError, match="differs from selected original reconstruction"):
        read_catalogue_sources(tmp_path, selection_path=sel_rel, input_receipt=_make_receipt(tampered_bytes))


def test_packaged_catalogue_discovery_and_metadata_fields() -> None:
    """Verify packaged Format v4 it_umbria catalogue discovery via public API."""
    import rivretrieve as rr
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact

    artifact = load_packaged_catalogue_artifact(
        Path(__file__).resolve().parents[1] / "src/rivretrieve/_internal/providers/it_umbria/catalogue",
        on_issue="raise",
    )
    assert artifact.provider_info["bulk_observations"] == (
        "true: explicit download compiles the publisher's historical daily discharge and stage ZIP archives "
        "into a local native observation store; retrieval reads that store without network access or implicit "
        "download; no authentication required"
    )

    selection = rr.find(provider="it_umbria")
    assert len(selection.locations) == 52
    assert len(selection.series) == 285
    product_ids = {s.product_id for s in selection.series}
    assert product_ids == {
        "discharge_daily_avgday",
        "discharge_daily_min",
        "discharge_daily_max",
        "stage_daily_avgday",
        "stage_daily_min",
        "stage_daily_max",
    }
    discharge_stations = {s.station_id for s in selection.series if s.product_id == "discharge_daily_avgday"}
    stage_stations = {s.station_id for s in selection.series if s.product_id == "stage_daily_avgday"}
    assert len(discharge_stations) == 43
    assert len(stage_stations) == 52
    assert "74000" in discharge_stations
    assert EXCLUDED_NON_RIVER_IDS.isdisjoint(stage_stations)

    # AVGDAY must NOT match statistic="mean" queries; min matches 43 + 52 = 95 series
    assert len(rr.find(provider="it_umbria", statistic="mean").series) == 0
    assert len(rr.find(provider="it_umbria", statistic="min").series) == 95

    fields = rr.metadata_fields("it_umbria")
    assert fields.filter(fields["in_extra"])["column"].to_list() == ["COMUNE", "PROVINCIA", "LOCALITA"]

    core_meta = rr.metadata(selection)
    assert core_meta.height == 52
    assert core_meta["station_name"].null_count() == 0
    assert core_meta["water_body_name"].null_count() == 52
    assert core_meta["elevation_m"].null_count() == 52
    assert core_meta["drainage_area_km2"].null_count() == 52

    full_meta = rr.metadata(selection, extra=True)
    assert full_meta["COMUNE"].null_count() == 0
    assert full_meta["PROVINCIA"].null_count() == 1
    assert full_meta["LOCALITA"].null_count() == 2
