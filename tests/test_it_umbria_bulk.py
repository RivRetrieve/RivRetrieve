"""Offline tests for Italy (Umbria) ``it_umbria`` bulk discovery, download, and streaming compilation."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from rivretrieve._internal.engine import Daily, DailyLabelTime, DayDefinition, Unit, ZoneValue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.it_umbria import bulk, config
from rivretrieve._internal.providers.it_umbria.series import EXCLUDED_NON_RIVER_IDS, STORICO_HEADER, source_descriptions
from rivretrieve._internal.providers.registration import DownloadedBulkArtifact
from rivretrieve._internal.store import Disposition, StoreRoot, ValueState
from rivretrieve._internal.store.reader import StoreQuery, StoreReader
from rivretrieve._internal.store.resources import InsufficientPreparationSpaceError

_HEADER = ",".join(STORICO_HEADER) + "\n"
_PORTATA_URL = (
    "https://dati.regione.umbria.it/dataset/a0323176-5014-4997-b85c-acdfc34c83dc/"
    "resource/81ac32fd-9a75-4c53-a37d-4b9d134af4e5/download/"
    f"{bulk.IT_UMBRIA_PORTATA_FILENAME}"
)
_LIVELLO_URL = (
    "https://dati.regione.umbria.it/dataset/ce27279a-a1f9-451e-965a-9049ee550de6/"
    "resource/b709e02b-4bfb-4b4e-b186-5b01e54bba1b/download/"
    f"{bulk.IT_UMBRIA_LIVELLO_FILENAME}"
)


def _ckan_payload(resources: list[dict[str, object]], *, success: bool = True) -> bytes:
    return json.dumps({"success": success, "result": {"resources": resources}}).encode("utf-8")


def _make_zip_bytes(member_name: str, csv_bytes: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, csv_bytes)
    return buf.getvalue()


def _write_zip(path: Path, member_name: str, csv_bytes: bytes) -> Path:
    path.write_bytes(_make_zip_bytes(member_name, csv_bytes))
    return path


def _sample_portata_csv() -> bytes:
    return (
        "\ufeff"
        + _HEADER
        # Fan-out duplicate differing only on ID_TIPOLOGIA_SENSORE (31202 vs 31204)
        + "70950,31202,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,26.25,16.28,36.22\n"
        + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,26.25,16.28,36.22\n"
        # Byte-identical duplicate + NA published_null row
        + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,2,NA,NA,NA\n"
        + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,2,NA,NA,NA\n"
        # Negative discharge verbatim extreme + comma in station name + newly added station
        + '80100,31204,Idrometro,Portata,mc/s,496000,TERNI,"Ponte, Test",42.5,12.6,2023,12,31,-0.395,-0.5,-0.29\n'
        + "99001,31204,Idrometro,Portata,mc/s,999000,PERUGIA,Nuova Stazione,43.2,12.5,2024,01,01,5.0,4.0,6.0\n"
    ).encode("utf-8")


def _sample_livello_csv() -> bytes:
    return (
        _HEADER
        # Excluded-only year (1984): Lake Trasimeno 74200 must be counted in publisher_records but emit 0 rows
        + "10001,30104,Idrometro,Idrometro,m,74200,CASTIGLIONE DEL LAGO,Polvese 1,43.1,12.1,1984,06,15,1.2,1.1,1.3\n"
        # Excluded non-river station in active year
        + "10002,30104,Idrometro,Idrometro,m,151800,TERNI,Canale Medio Nera,42.6,12.7,2024,01,01,2.0,1.9,2.1\n"
        # Verbatim extreme spikes + NA + identical duplicate
        + "45001,30104,Idrometro,Idrometro,m,451200,CHIUSI,Ponte Tresa,43.0,12.0,2024,01,01,1310.7,-291.8,2621.44\n"
        + "45001,30104,Idrometro,Idrometro,m,451200,CHIUSI,Ponte Tresa,43.0,12.0,2024,01,01,1310.7,-291.8,2621.44\n"
        + "45001,30104,Idrometro,Idrometro,m,451200,CHIUSI,Ponte Tresa,43.0,12.0,2024,01,02,NA,NA,NA\n"
        # Station missing from Elenco Stazioni
        + "91321,30604,Idrometro,Idrometro,m,913200,FERENTILLO,Terria di Contra,42.66,12.83,2023,05,01,0.5,0.4,0.6\n"
    ).encode("utf-8")


def _sample_ckan_payloads() -> dict[str, bytes]:
    return {
        bulk.IT_UMBRIA_PORTATA_PACKAGE_URL: _ckan_payload([{"format": "ZIP", "url": _PORTATA_URL}]),
        bulk.IT_UMBRIA_LIVELLO_PACKAGE_URL: _ckan_payload([{"format": "ZIP", "url": _LIVELLO_URL}]),
        _PORTATA_URL: _make_zip_bytes("portata.csv", _sample_portata_csv()),
        _LIVELLO_URL: _make_zip_bytes("livello.csv", _sample_livello_csv()),
    }


def test_config_and_service_policy_match_step4_contract() -> None:
    cfg = config.config
    assert cfg.zone == ZoneValue("unknown")
    assert cfg.cache is not None
    assert cfg.cache.store is not None
    assert cfg.cache.store.format_version == 12
    assert cfg.cache.store.required_free_bytes == config.IT_UMBRIA_REQUIRED_FREE_BYTES
    assert set(cfg.products) == {
        ProductId("discharge_daily_avgday"),
        ProductId("discharge_daily_min"),
        ProductId("discharge_daily_max"),
        ProductId("stage_daily_avgday"),
        ProductId("stage_daily_min"),
        ProductId("stage_daily_max"),
    }
    for pid, pcfg in cfg.products.items():
        assert pcfg.semantics == Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))
        assert pcfg.unit == (Unit.M3_S if str(pid).startswith("discharge_") else Unit.M)

    pol = bulk.IT_UMBRIA_BULK_POLICY
    assert pol.service_id == "it_umbria.ckan_bulk"
    assert pol.host_origins == ("https://dati.regione.umbria.it",)
    assert pol.operations == ("bulk_index", "bulk_download")
    assert pol.recommendations is not None
    assert pol.recommendations.minimum_interval_seconds == 0.5
    assert pol.recommendations.max_in_flight == 2
    assert pol.recommendations.stream_read_timeout_seconds == 120.0
    assert pol.recommendations.stream_chunk_bytes == 262_144


def test_discover_it_umbria_artifacts_resolves_both_ckan_zips() -> None:
    payloads = {
        bulk.IT_UMBRIA_PORTATA_PACKAGE_URL: _ckan_payload(
            [
                {"format": "CSV", "url": "https://dati.regione.umbria.it/download/tracciatorecord.csv"},
                {"format": "zip", "url": _PORTATA_URL},
            ]
        ),
        bulk.IT_UMBRIA_LIVELLO_PACKAGE_URL: _ckan_payload(
            [
                {"format": "CSV", "url": "https://dati.regione.umbria.it/download/tracciatorecord.csv"},
                {"format": "ZIP", "url": _LIVELLO_URL},
            ]
        ),
    }
    plans = bulk.discover_it_umbria_artifacts(lambda url: payloads[url], max_in_flight=2)
    assert [(p.archive_kind, p.filename, p.url) for p in plans] == [
        ("portata", bulk.IT_UMBRIA_PORTATA_FILENAME, _PORTATA_URL),
        ("livello", bulk.IT_UMBRIA_LIVELLO_FILENAME, _LIVELLO_URL),
    ]


@pytest.mark.parametrize(
    ("label", "portata_bytes", "match"),
    [
        ("invalid_json", b"not-json", "JSON"),
        ("success_false", _ckan_payload([{"format": "ZIP", "url": _PORTATA_URL}], success=False), "success"),
        (
            "missing_zip",
            _ckan_payload([{"format": "CSV", "url": "https://dati.regione.umbria.it/download/other.csv"}]),
            "exactly 1",
        ),
        (
            "duplicate_zip",
            _ckan_payload([{"format": "ZIP", "url": _PORTATA_URL}, {"format": "ZIP", "url": _PORTATA_URL}]),
            "exactly 1",
        ),
        (
            "http_scheme",
            _ckan_payload([{"format": "ZIP", "url": _PORTATA_URL.replace("https://", "http://")}]),
            "HTTPS",
        ),
        (
            "off_host",
            _ckan_payload(
                [{"format": "ZIP", "url": f"https://evil.example.com/download/{bulk.IT_UMBRIA_PORTATA_FILENAME}"}]
            ),
            "host",
        ),
        (
            "credentials_in_url",
            _ckan_payload(
                [
                    {
                        "format": "ZIP",
                        "url": f"https://user:pass@dati.regione.umbria.it/download/{bulk.IT_UMBRIA_PORTATA_FILENAME}",
                    }
                ]
            ),
            "credentials|host",
        ),
        (
            "fragment_in_url",
            _ckan_payload([{"format": "ZIP", "url": _PORTATA_URL + "#frag"}]),
            "fragment",
        ),
    ],
)
def test_discover_it_umbria_artifacts_fails_closed(label: str, portata_bytes: bytes, match: str) -> None:
    del label
    payloads = {
        bulk.IT_UMBRIA_PORTATA_PACKAGE_URL: portata_bytes,
        bulk.IT_UMBRIA_LIVELLO_PACKAGE_URL: _ckan_payload([{"format": "ZIP", "url": _LIVELLO_URL}]),
    }
    with pytest.raises(ValueError, match=match):
        bulk.discover_it_umbria_artifacts(lambda url: payloads[url])


def test_download_it_umbria_history_transfers_and_cleans_up_on_failure(tmp_path: Path) -> None:
    portata_zip = _make_zip_bytes("portata.csv", _sample_portata_csv())
    livello_zip = _make_zip_bytes("livello.csv", _sample_livello_csv())
    responses = {
        bulk.IT_UMBRIA_PORTATA_PACKAGE_URL: _ckan_payload([{"format": "ZIP", "url": _PORTATA_URL}]),
        bulk.IT_UMBRIA_LIVELLO_PACKAGE_URL: _ckan_payload([{"format": "ZIP", "url": _LIVELLO_URL}]),
        _PORTATA_URL: portata_zip,
        _LIVELLO_URL: livello_zip,
    }

    def fake_transfer(url: str, dest: Path) -> None:
        dest.write_bytes(responses[url])

    base = tmp_path / "publisher-artifact.download"
    artifacts = bulk.download_it_umbria_history(base, today=date(2026, 12, 30), transfer=fake_transfer, max_in_flight=2)
    assert len(artifacts) == 2
    assert artifacts[0].url == _PORTATA_URL
    assert artifacts[1].url == _LIVELLO_URL
    assert all(item.source_vintage is None for item in artifacts)
    assert artifacts[0].path.read_bytes() == portata_zip
    assert artifacts[1].path.read_bytes() == livello_zip

    # Partial failure cleans up already downloaded file
    fail_base = tmp_path / "fail-artifact.download"

    def failing_transfer(url: str, dest: Path) -> None:
        if url == _LIVELLO_URL:
            raise OSError("simulated network drop")
        dest.write_bytes(responses[url])

    with pytest.raises(OSError, match="simulated network drop"):
        bulk.download_it_umbria_history(fail_base, today=date(2026, 12, 30), transfer=failing_transfer, max_in_flight=1)
    assert not fail_base.with_name(f"{fail_base.name}-{bulk.IT_UMBRIA_PORTATA_FILENAME}").exists()
    assert not fail_base.with_name(f"{fail_base.name}-{bulk.IT_UMBRIA_LIVELLO_FILENAME}").exists()

    # Empty transfer output fails closed and cleans up
    empty_base = tmp_path / "empty-artifact.download"

    def empty_transfer(url: str, dest: Path) -> None:
        dest.write_bytes(b"" if url == _PORTATA_URL else responses[url])

    with pytest.raises(OSError, match="non-empty"):
        bulk.download_it_umbria_history(empty_base, today=date(2026, 12, 30), transfer=empty_transfer, max_in_flight=1)
    assert not empty_base.with_name(f"{empty_base.name}-{bulk.IT_UMBRIA_PORTATA_FILENAME}").exists()


def test_compile_it_umbria_request_validation(tmp_path: Path) -> None:
    p_zip = _write_zip(tmp_path / f"x-{bulk.IT_UMBRIA_PORTATA_FILENAME}", "p.csv", _sample_portata_csv())
    l_zip = _write_zip(tmp_path / f"x-{bulk.IT_UMBRIA_LIVELLO_FILENAME}", "l.csv", _sample_livello_csv())
    store_root = StoreRoot(tmp_path / "store")
    built_at = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)

    with pytest.raises(ValueError, match="2 publisher artifacts"):
        bulk.ItUmbriaCompileRequest(
            publisher_artifacts=(DownloadedBulkArtifact(p_zip, _PORTATA_URL, None),),
            destination=store_root,
            built_at=built_at,
            compiler_version="0.1.0",
        )
    with pytest.raises(ValueError, match="source_vintage"):
        bulk.ItUmbriaCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(p_zip, _PORTATA_URL, date(2026, 12, 28)),
                DownloadedBulkArtifact(l_zip, _LIVELLO_URL, date(2026, 12, 28)),
            ),
            destination=store_root,
            built_at=built_at,
            compiler_version="0.1.0",
        )
    with pytest.raises(ValueError, match="host"):
        bulk.ItUmbriaCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(p_zip, f"https://evil.example.com/{bulk.IT_UMBRIA_PORTATA_FILENAME}", None),
                DownloadedBulkArtifact(l_zip, _LIVELLO_URL, None),
            ),
            destination=store_root,
            built_at=built_at,
            compiler_version="0.1.0",
        )


def test_compile_it_umbria_certifies_and_reads_back_all_six_products(tmp_path: Path) -> None:
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir()
    p_zip = _write_zip(artifacts_dir / f"dl-{bulk.IT_UMBRIA_PORTATA_FILENAME}", "portata.csv", _sample_portata_csv())
    l_zip = _write_zip(artifacts_dir / f"dl-{bulk.IT_UMBRIA_LIVELLO_FILENAME}", "livello.csv", _sample_livello_csv())
    store_root = StoreRoot(tmp_path / "store")

    # Supply reversed artifact order to confirm request canonicalization
    validated = bulk.compile_it_umbria(
        bulk.ItUmbriaCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(l_zip, _LIVELLO_URL, None),
                DownloadedBulkArtifact(p_zip, _PORTATA_URL, None),
            ),
            destination=store_root,
            built_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )
    )
    # Certified compilation deletes source artifacts after atomic commit
    assert not p_zip.exists()
    assert not l_zip.exists()

    manifest = validated.manifest
    assert manifest.format_version == 12
    assert manifest.source_vintage is None
    assert len(manifest.source_schema.columns) == 32
    assert len(manifest.source_column_dispositions) == 32
    disps = {d.source_column: d for d in manifest.source_column_dispositions}
    assert disps["portata_storico.ID_TIPOLOGIA_SENSORE"].disposition is Disposition.DELIBERATELY_DISCARDED
    assert disps["livello_storico.ID_TIPOLOGIA_SENSORE"].disposition is Disposition.DELIBERATELY_DISCARDED
    for prefix in ("portata_storico", "livello_storico"):
        for col in ("ID_STAZIONE", "STRUMENTO", "TIPO_STRUMENTO", "UNITA_MISURA"):
            assert disps[f"{prefix}.{col}"].disposition is Disposition.RECONSTRUCTIBLE
        for col in (
            "ID_SENSORE_DETTAGLIO",
            "COMUNE",
            "NOME_STAZIONE",
            "LATITUDINE",
            "LONGITUDINE",
            "ANNO",
            "MESE",
            "GIORNO",
            "AVGDAY",
            "MINDAY",
            "MAXDAY",
        ):
            assert disps[f"{prefix}.{col}"].disposition is Disposition.RETAINED

    # Exact partition row counts:
    # Discharge: 2023 -> 1 unique (496000); 2024 -> 3 unique (77000x2 + 999000x1) => 4 rows per discharge product
    # Stage: 1984 -> 0 kept (excluded-only 74200); 2023 -> 1 unique (913200); 2024 -> 2 unique (451200x2) => 3 per stage product
    counts = {str(k): v for k, v in manifest.partition_row_counts.items()}
    assert counts == {
        "product=discharge_daily_avgday/year=2023": 1,
        "product=discharge_daily_avgday/year=2024": 3,
        "product=discharge_daily_max/year=2023": 1,
        "product=discharge_daily_max/year=2024": 3,
        "product=discharge_daily_min/year=2023": 1,
        "product=discharge_daily_min/year=2024": 3,
        "product=stage_daily_avgday/year=2023": 1,
        "product=stage_daily_avgday/year=2024": 2,
        "product=stage_daily_max/year=2023": 1,
        "product=stage_daily_max/year=2024": 2,
        "product=stage_daily_min/year=2023": 1,
        "product=stage_daily_min/year=2024": 2,
    }

    reader = StoreReader()
    result = reader.query(
        StoreQuery(
            store=store_root,
            provider_id=bulk.PROVIDER_ID,
            stations=("77000", "496000", "999000", "451200", "913200", "74200", "151800"),
            products=(
                ProductId("discharge_daily_avgday"),
                ProductId("discharge_daily_min"),
                ProductId("discharge_daily_max"),
                ProductId("stage_daily_avgday"),
                ProductId("stage_daily_min"),
                ProductId("stage_daily_max"),
            ),
            start=datetime(1984, 1, 1),
            end=datetime(2024, 12, 31),
        )
    )
    rows = result.physical_rows
    assert rows.height == 21
    # Excluded non-river stations are absent
    assert set(rows["station_id"].unique().to_list()).isdisjoint(EXCLUDED_NON_RIVER_IDS)
    # Future valid river station 999000 compiled cleanly
    assert "999000" in rows["station_id"].unique().to_list()
    # Verbatim negative discharge, stage spikes, comma-containing name, and NA published_null preserved
    st496 = rows.filter((pl.col("station_id") == "496000") & (pl.col("product") == "discharge_daily_avgday"))
    assert st496["value"].to_list() == [pytest.approx(-0.395)]
    assert st496["portata_storico.NOME_STAZIONE"].to_list() == ["Ponte, Test"]
    assert st496["source_unit"].to_list() == ["mc/s"]
    st451_min = rows.filter(
        (pl.col("station_id") == "451200")
        & (pl.col("product") == "stage_daily_min")
        & (pl.col("value_state") == ValueState.PUBLISHED_VALUE.value)
    )
    assert st451_min["value"].to_list() == [pytest.approx(-291.8)]
    st451_max = rows.filter(
        (pl.col("station_id") == "451200")
        & (pl.col("product") == "stage_daily_max")
        & (pl.col("value_state") == ValueState.PUBLISHED_VALUE.value)
    )
    assert st451_max["value"].to_list() == [pytest.approx(2621.44)]
    na_rows = rows.filter(pl.col("value_state") == ValueState.PUBLISHED_NULL.value)
    assert na_rows.height == 6  # 3 discharge (77000 2024-01-02) + 3 stage (451200 2024-01-02)
    assert na_rows["value"].null_count() == 6

    expected_facts = {d.product_id: d.facts[0].facts_id for d in source_descriptions().descriptions}
    for prod, fid in rows.select("product", "facts_id").unique().iter_rows():
        assert fid == expected_facts[prod]


@pytest.mark.parametrize(
    ("label", "portata_csv", "match"),
    [
        (
            "conflicting_duplicate_value",
            _HEADER
            + "70950,31202,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,26.25,16.28,36.22\n"
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,99.99,16.28,36.22\n",
            "conflicting duplicate",
        ),
        (
            "conflicting_duplicate_station_metadata",
            _HEADER
            + "70950,31202,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,26.25,16.28,36.22\n"
            + "70950,31204,Idrometro,Portata,mc/s,77000,TERNI,Ponte Felcino,43.1,12.4,2024,01,01,26.25,16.28,36.22\n",
            "conflicting duplicate",
        ),
        (
            "multi_sensor_disjoint_years",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2023,12,31,1.0,1.0,1.0\n"
            + "70951,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,2.0,2.0,2.0\n",
            "ID_SENSORE_DETTAGLIO",
        ),
        (
            "multi_sensor_same_date",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n"
            + "70951,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n",
            "ID_SENSORE_DETTAGLIO",
        ),
        (
            "blank_sensor_id",
            _HEADER + ",31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n",
            "ID_SENSORE_DETTAGLIO",
        ),
        (
            "extra_unexpected_column",
            ",".join((*STORICO_HEADER, "EXTRA_COL"))
            + "\n70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0,foo\n",
            "header",
        ),
        (
            "header_only_csv",
            _HEADER,
            "no observation rows",
        ),
        (
            "nul_byte",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte\x00Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n",
            "NUL",
        ),
        (
            "wrong_unit",
            _HEADER + "70950,31204,Idrometro,Portata,m,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.0,1.0,1.0\n",
            "UNITA_MISURA",
        ),
        (
            "invalid_date",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2023,02,29,1.0,1.0,1.0\n",
            "date",
        ),
        (
            "non_finite_inf",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,inf,1.0,1.0\n",
            "AVGDAY",
        ),
        (
            "all_excluded_rows_zero_kept",
            _HEADER + "70950,31204,Idrometro,Portata,mc/s,74200,PERUGIA,Polvese,43.1,12.1,2024,01,01,1.0,1.0,1.0\n",
            "no kept river observation rows",
        ),
    ],
)
def test_compile_it_umbria_fails_closed_on_malformed_or_conflicting_csv(
    tmp_path: Path, label: str, portata_csv: str, match: str
) -> None:
    del label
    p_zip = _write_zip(tmp_path / f"dl-{bulk.IT_UMBRIA_PORTATA_FILENAME}", "portata.csv", portata_csv.encode("utf-8"))
    l_zip = _write_zip(tmp_path / f"dl-{bulk.IT_UMBRIA_LIVELLO_FILENAME}", "livello.csv", _sample_livello_csv())
    with pytest.raises(ValueError, match=match):
        bulk.compile_it_umbria(
            bulk.ItUmbriaCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(p_zip, _PORTATA_URL, None),
                    DownloadedBulkArtifact(l_zip, _LIVELLO_URL, None),
                ),
                destination=StoreRoot(tmp_path / "store"),
                built_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )


def test_compile_it_umbria_rejects_bad_zip_symlink_and_low_disk_space(tmp_path: Path) -> None:
    l_zip = _write_zip(tmp_path / f"dl-{bulk.IT_UMBRIA_LIVELLO_FILENAME}", "livello.csv", _sample_livello_csv())

    # Symlink member inside ZIP
    sym_zip = tmp_path / f"sym-{bulk.IT_UMBRIA_PORTATA_FILENAME}"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        info = zipfile.ZipInfo("portata.csv")
        info.external_attr = (0o120777) << 16
        zf.writestr(info, _sample_portata_csv())
    with pytest.raises(ValueError, match="symlink"):
        bulk.compile_it_umbria(
            bulk.ItUmbriaCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(sym_zip, _PORTATA_URL, None),
                    DownloadedBulkArtifact(l_zip, _LIVELLO_URL, None),
                ),
                destination=StoreRoot(tmp_path / "store-sym"),
                built_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )

    # Multi-member ZIP
    multi_zip = tmp_path / f"multi-{bulk.IT_UMBRIA_PORTATA_FILENAME}"
    with zipfile.ZipFile(multi_zip, "w") as zf:
        zf.writestr("a.csv", _sample_portata_csv())
        zf.writestr("b.csv", _sample_portata_csv())
    with pytest.raises(ValueError, match="single"):
        bulk.compile_it_umbria(
            bulk.ItUmbriaCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(multi_zip, _PORTATA_URL, None),
                    DownloadedBulkArtifact(l_zip, _LIVELLO_URL, None),
                ),
                destination=StoreRoot(tmp_path / "store-multi"),
                built_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )

    # Insufficient free disk space
    p_zip = _write_zip(tmp_path / f"ok-{bulk.IT_UMBRIA_PORTATA_FILENAME}", "portata.csv", _sample_portata_csv())
    with pytest.raises(InsufficientPreparationSpaceError):
        bulk.compile_it_umbria(
            bulk.ItUmbriaCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(p_zip, _PORTATA_URL, None),
                    DownloadedBulkArtifact(l_zip, _LIVELLO_URL, None),
                ),
                destination=StoreRoot(tmp_path / "store-space"),
                built_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
                free_space_probe=lambda _path: 1,
            )
        )


def test_it_umbria_plugin_lazy_imports_and_compile_vintage_guard(tmp_path: Path) -> None:
    """Importing it_umbria.plugin must stay free of eager bulk, config, or maintainer imports."""
    script = (
        "import sys; "
        "import rivretrieve._internal.providers.it_umbria.plugin as p; "
        "bad = [m for m in ("
        "'rivretrieve._internal.providers.it_umbria.bulk', "
        "'rivretrieve._internal.providers.it_umbria.config', "
        "'rivretrieve._internal.providers.it_umbria.generate_catalogue', "
        "'rivretrieve._internal.providers.it_umbria.catalogue_build'"
        ") if m in sys.modules]; "
        "assert not bad, bad; "
        "assert p.PLUGIN.provider_id == 'it_umbria'"
    )
    completed = subprocess.run([sys.executable, "-c", script], check=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr

    from rivretrieve._internal.providers.it_umbria import plugin
    from rivretrieve._internal.providers.registration import BulkCompileRequest

    p_zip = _write_zip(tmp_path / f"v-{bulk.IT_UMBRIA_PORTATA_FILENAME}", "p.csv", _sample_portata_csv())
    l_zip = _write_zip(tmp_path / f"v-{bulk.IT_UMBRIA_LIVELLO_FILENAME}", "l.csv", _sample_livello_csv())
    with pytest.raises(ValueError, match="source_vintage"):
        plugin._compile(
            BulkCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(p_zip, _PORTATA_URL, date(2026, 12, 28)),
                    DownloadedBulkArtifact(l_zip, _LIVELLO_URL, date(2026, 12, 28)),
                ),
                destination=StoreRoot(tmp_path / "store-vintage"),
                built_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )


def test_it_umbria_end_to_end_public_api_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise rr.policy, rr.download, cache_status, audit_cache, find, fetch, bundle, refresh, rollback, clear."""
    import rivretrieve as rr
    from rivretrieve._internal import bulk as bulk_shared
    from rivretrieve._internal import discovery
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.observations import ReceiptAuthorship, StoreExcerptReceipt
    from rivretrieve._internal.providers.it_umbria.origins import VERIFIED_CITATION, VERIFIED_LICENSE
    from rivretrieve._internal.selection import UnknownStationError
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StorePresence

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    policy = rr.policy("it_umbria")
    svc = policy.service("it_umbria.ckan_bulk")
    assert svc.minimum_interval_seconds == 0.5
    assert svc.max_in_flight == 2
    assert svc.stream_read_timeout_seconds == 120.0
    assert svc.stream_chunk_bytes == 262_144

    prov_row = rr.providers().filter(pl.col("provider_id") == "it_umbria").to_dicts()
    assert prov_row == [
        {
            "provider_id": "it_umbria",
            "required_credentials": [],
            "optional_credentials": [],
            "access": "open",
        }
    ]

    assert rr.cache_status("it_umbria").presence is StorePresence.ABSENT

    portata_zip = _make_zip_bytes("portata.csv", _sample_portata_csv())
    livello_zip = _make_zip_bytes("livello.csv", _sample_livello_csv())
    payloads = {
        bulk.IT_UMBRIA_PORTATA_PACKAGE_URL: _ckan_payload([{"format": "ZIP", "url": _PORTATA_URL}]),
        bulk.IT_UMBRIA_LIVELLO_PACKAGE_URL: _ckan_payload([{"format": "ZIP", "url": _LIVELLO_URL}]),
        _PORTATA_URL: portata_zip,
        _LIVELLO_URL: livello_zip,
    }
    fail_http = False
    http_methods: list[str] = []

    class FakeHttpClient:
        def send(self, request):
            http_methods.append(str(request.method))
            assert str(request.method).upper() == "GET"
            if fail_http:
                return SimpleNamespace(status_code=503, content=b"unavailable")
            return SimpleNamespace(status_code=200, content=payloads[request.url])

    monkeypatch.setattr(discovery, "HttpClient", FakeHttpClient)
    monkeypatch.setattr(bulk_shared, "HttpClient", FakeHttpClient)

    rr.download("it_umbria")
    assert set(http_methods) == {"GET"}
    status = rr.cache_status("it_umbria")
    assert status.presence is StorePresence.PRESENT
    assert status.source_vintage is None
    assert rr.audit_cache("it_umbria").rows_checked == 21

    assert len(rr.find(provider="it_umbria", statistic="mean").series) == 0

    for excluded_id in ("74200", "151800"):
        with pytest.raises(UnknownStationError):
            rr.find(provider="it_umbria", station=excluded_id)

    http_methods.clear()
    q_sel = rr.find(provider="it_umbria", station=["77000", "496000"], quantity="discharge")
    assert len(q_sel.series) == 6
    q_res = rr.fetch(q_sel, start="2023-12-31", end="2024-01-02", receipts=True, on_issue="raise")
    assert http_methods == []
    assert q_res.data["unit"].unique().to_list() == ["m3/s"]
    assert q_res.data["time_zone"].unique().to_list() == ["unknown"]
    assert q_res.provenance.source_vintage is None
    assert q_res.provenance.license == VERIFIED_LICENSE
    assert q_res.provenance.citation == VERIFIED_CITATION

    st77_avg = q_res.data.filter(
        (pl.col("station_id") == "77000") & (pl.col("product_id") == "discharge_daily_avgday")
    ).sort("time")
    assert st77_avg["time"].to_list() == [datetime(2024, 1, 1), datetime(2024, 1, 2)]
    assert st77_avg["value"].to_list() == [pytest.approx(26.25), None]

    st496_avg = q_res.data.filter(
        (pl.col("station_id") == "496000") & (pl.col("product_id") == "discharge_daily_avgday")
    )
    assert st496_avg["value"].to_list() == [pytest.approx(-0.395)]

    assert q_res.receipts is not None
    excerpt_entries = [e for e in q_res.receipts.entries if isinstance(e, StoreExcerptReceipt)]
    assert excerpt_entries
    assert all(e.authorship is ReceiptAuthorship.STORE_EXCERPT and e.source_vintage is None for e in excerpt_entries)
    ex_df = pl.concat([pl.read_parquet(io.BytesIO(e.content)) for e in excerpt_entries])
    st77_ex = ex_df.filter((pl.col("station_id") == "77000") & (pl.col("product") == "discharge_daily_avgday")).sort(
        "time"
    )
    assert st77_ex["value_state"].to_list() == [ValueState.PUBLISHED_VALUE.value, ValueState.PUBLISHED_NULL.value]
    assert st77_ex["source_unit"].unique().to_list() == ["mc/s"]

    h_sel = rr.find(provider="it_umbria", station=["451200", "913200"], quantity="stage")
    h_res = rr.fetch(h_sel, start="2023-05-01", end="2024-01-02", on_issue="raise")
    assert h_res.data["unit"].unique().to_list() == ["m"]
    assert h_res.data.filter((pl.col("station_id") == "451200") & (pl.col("product_id") == "stage_daily_min"))[
        "value"
    ].min() == pytest.approx(-291.8)
    assert h_res.data.filter((pl.col("station_id") == "451200") & (pl.col("product_id") == "stage_daily_max"))[
        "value"
    ].max() == pytest.approx(2621.44)

    empty_res = rr.fetch(q_sel, start="1950-01-01", end="1950-01-31", on_issue="ignore")
    assert empty_res.data.is_empty()
    assert all(o.status is OutcomeStatus.EMPTY for o in empty_res.outcomes)

    restored = rr.from_bundle(rr.to_bundle(q_res))
    assert restored.data.equals(q_res.data)
    assert restored.provenance.source_vintage is None

    with pytest.raises(FatalContractError, match=r'rivretrieve\.download\("it_umbria"\)'):
        rr.fetch(q_sel, start="2024-01-01", end="2024-01-01", cache="refresh")

    fail_http = True
    with pytest.raises(FatalContractError, match="HTTP 503"):
        rr.download("it_umbria")
    still_ok = rr.fetch(q_sel, start="2023-12-31", end="2023-12-31", on_issue="raise")
    assert still_ok.data.filter(
        (pl.col("station_id") == "496000") & (pl.col("product_id") == "discharge_daily_avgday")
    )["value"].to_list() == [pytest.approx(-0.395)]

    rr.clear_cache("it_umbria")
    assert rr.cache_status("it_umbria").presence is StorePresence.ABSENT


@pytest.mark.parametrize(
    ("case_id", "bad_portata", "match"),
    [
        (
            "quoted_newline_in_cell",
            _HEADER
            + '70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,"Ponte\nFelcino",43.1,12.4,2024,01,01,1.0,1.0,1.0\n',
            "newline|carriage return|line break",
        ),
        (
            "quoted_carriage_return_in_cell",
            _HEADER
            + '70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,"Ponte\rFelcino",43.1,12.4,2024,01,01,1.0,1.0,1.0\n',
            "newline|carriage return|line break",
        ),
        (
            "underscore_in_year",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2_024,01,01,1.0,1.0,1.0\n",
            "invalid calendar date",
        ),
        (
            "non_ascii_digits_in_year",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,٢٠٢٤,01,01,1.0,1.0,1.0\n",
            "invalid calendar date",
        ),
        (
            "underscore_in_numeric_value",
            _HEADER
            + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1_000.5,1.0,1.0\n",
            "non-numeric AVGDAY",
        ),
    ],
)
def test_compile_rejects_multiline_cells_and_non_strict_numeric_tokens(
    tmp_path: Path, case_id: str, bad_portata: str, match: str
) -> None:
    p_zip = _write_zip(
        tmp_path / f"{case_id}_{bulk.IT_UMBRIA_PORTATA_FILENAME}", "portata.csv", bad_portata.encode("utf-8")
    )
    l_zip = _write_zip(tmp_path / f"{case_id}_{bulk.IT_UMBRIA_LIVELLO_FILENAME}", "livello.csv", _sample_livello_csv())

    with pytest.raises(ValueError, match=match):
        bulk.compile_it_umbria(
            bulk.ItUmbriaCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(p_zip, _PORTATA_URL, None),
                    DownloadedBulkArtifact(l_zip, _LIVELLO_URL, None),
                ),
                destination=StoreRoot(tmp_path / f"store-{case_id}"),
                built_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )


def test_compile_skips_excluded_station_metadata_mismatch_while_counting_record(tmp_path: Path) -> None:
    livello_with_excluded_bad_unit = (
        _HEADER
        + "10001,30104,Idrometro,Idrometro,cm,74200,CASTIGLIONE DEL LAGO,Polvese 1,43.1,12.1,1984,06,15,1.2,1.1,1.3\n"
        + "45001,30104,Idrometro,Idrometro,m,451200,CHIUSI,Ponte Tresa,43.0,12.0,2024,01,01,1.5,1.4,1.6\n"
    ).encode("utf-8")
    p_zip = _write_zip(tmp_path / bulk.IT_UMBRIA_PORTATA_FILENAME, "portata.csv", _sample_portata_csv())
    l_zip = _write_zip(tmp_path / bulk.IT_UMBRIA_LIVELLO_FILENAME, "livello.csv", livello_with_excluded_bad_unit)

    validated = bulk.compile_it_umbria(
        bulk.ItUmbriaCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(p_zip, _PORTATA_URL, None),
                DownloadedBulkArtifact(l_zip, _LIVELLO_URL, None),
            ),
            destination=StoreRoot(tmp_path / "store-excluded"),
            built_at=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )
    )
    assert sum(validated.manifest.partition_row_counts.values()) == 15
    assert all(s.station_id != "74200" for s in validated.manifest.series)


def test_full_catalogue_series_id_parity_unsorted_sort_reuse_and_mixed_queries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import rivretrieve as rr
    from rivretrieve._internal import bulk as bulk_shared
    from rivretrieve._internal import discovery
    from rivretrieve._internal.providers.it_umbria.series import source_series
    from rivretrieve._internal.source_series import OutcomeStatus

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # Full 285-series catalogue <-> runtime source_series() parity
    cat_series = rr.series(rr.find(provider="it_umbria"))
    assert cat_series.height == 285
    for row in cat_series.iter_rows(named=True):
        rt = source_series(row["station_id"], row["product_id"])
        assert row["series_id"] == rt.series_id
        assert row["published_id"] == rt.identity.published_id
        assert row["variant"] == rt.variant

    # Unsorted stations within the same year (2024: "77000" -> "354500" -> "143000") force SQLite external sort
    unsorted_portata = (
        _HEADER
        + "70950,31204,Idrometro,Portata,mc/s,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,26.25,16.28,36.22\n"
        + "35450,31204,Idrometro,Portata,mc/s,354500,CANNARA,Cannara,42.99,12.58,2024,01,01,6.84,6.40,7.28\n"
        + "14300,31204,Idrometro,Portata,mc/s,143000,NARNI,Narni Scalo,42.58,12.25,2024,01,01,12.0,11.0,13.0\n"
    ).encode("utf-8")
    unsorted_livello = (
        _HEADER
        + "91321,30604,Idrometro,Idrometro,m,913200,FERENTILLO,Terria di Contra,42.66,12.83,2024,01,01,0.50,0.40,0.60\n"
        + "70951,30104,Idrometro,Idrometro,m,77000,PERUGIA,Ponte Felcino,43.1,12.4,2024,01,01,1.20,1.10,1.30\n"
        + "35451,30104,Idrometro,Idrometro,m,354500,CANNARA,Cannara,42.99,12.58,2024,01,01,0.53,0.50,0.56\n"
    ).encode("utf-8")
    payloads = {
        bulk.IT_UMBRIA_PORTATA_PACKAGE_URL: _ckan_payload([{"format": "ZIP", "url": _PORTATA_URL}]),
        bulk.IT_UMBRIA_LIVELLO_PACKAGE_URL: _ckan_payload([{"format": "ZIP", "url": _LIVELLO_URL}]),
        _PORTATA_URL: _make_zip_bytes("portata.csv", unsorted_portata),
        _LIVELLO_URL: _make_zip_bytes("livello.csv", unsorted_livello),
    }
    calls = 0

    class FakeHttpClient:
        def send(self, request):
            nonlocal calls
            calls += 1
            return SimpleNamespace(status_code=200, content=payloads[request.url])

    monkeypatch.setattr(discovery, "HttpClient", FakeHttpClient)
    monkeypatch.setattr(bulk_shared, "HttpClient", FakeHttpClient)

    rr.download("it_umbria")
    calls = 0

    # Mixed Q+H ("77000") + H-only ("913200") fetch + rr.pick(series_id=...) parity + cache="reuse" vs "bypass"
    mixed_sel = rr.find(provider="it_umbria", station=["77000", "913200"])
    expected_ids = set(rr.series(mixed_sel)["series_id"].to_list())
    assert len(expected_ids) == 9
    picked = rr.pick(mixed_sel, series_id=sorted(expected_ids))
    res_reuse = rr.fetch(picked, start="2024-01-01", end="2024-01-01", cache="reuse", on_issue="raise")
    res_bypass = rr.fetch(picked, start="2024-01-01", end="2024-01-01", cache="bypass", on_issue="raise")
    assert calls == 0
    assert res_reuse.data.equals(res_bypass.data)
    assert set(res_reuse.data["series_id"].to_list()) == expected_ids

    # H-only station queried for discharge yields empty selection
    assert len(rr.find(provider="it_umbria", station="913200", quantity="discharge").series) == 0

    # Catalogued station ("25300") absent from compiled store reports UNRESOLVED + source.inventory_unresolved
    missing_sel = rr.find(provider="it_umbria", station="25300", quantity="stage")
    missing_res = rr.fetch(missing_sel, start="2024-01-01", end="2024-01-01", on_issue="ignore")
    assert missing_res.data.is_empty()
    assert missing_res.outcomes
    assert all(o.status is OutcomeStatus.UNRESOLVED for o in missing_res.outcomes)
    assert any(issue.code == "source.inventory_unresolved" for issue in missing_res.issues)
