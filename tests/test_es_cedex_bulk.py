"""Offline unit and end-to-end BulkStore tests for Spain MITECO & CEDEX (``es_cedex``)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from rivretrieve._internal.providers.es_cedex.discovery import DEMARCACIONES_URL

_BASIN_META: tuple[tuple[str, str, str, str], ...] = (
    ("cantabrico", "CANTABRICO_csv.asp", "CANTABRICO", "1080"),
    ("duero", "DUERO_csv.asp", "DUERO", "2001"),
    ("ebro", "EBRO_csv.asp", "EBRO", "9002"),
    ("galicia-costa", "GALICIA COSTA_csv.asp", "GALICIA COSTA", "1510"),
    ("guadalquivir", "GUADALQUIVIR_csv.asp", "GUADALQUIVIR", "5066"),
    ("guadiana", "GUADIANA_csv.asp", "GUADIANA", "4019"),
    ("jucar", "JUCAR_csv.asp", "JUCAR", "8001"),
    ("mino-sil", "MINO_SIL.asp", "MIÑO-SIL", "1122"),
    ("segura", "SEGURA_csv.asp", "SEGURA", "7043"),
    ("tajo", "TAJO_csv.asp", "TAJO", "3010"),
)

_ESTAF_HEADER = (
    "indroea;lugar;comentario;serv;suprest;suprcnc;hoja_id;alti;altimax;naa;naam;naai;"
    "num_cuenca;muni_id;xutm;yutm;xutm30;yutm30;long;lat;longwgs84;latwgs84;"
    "observ1;observ2;observ3;observ4;observ5;xetrs89;yetrs89;cod_saih\r\n"
)
_AFLIQ_HEADER = "indroea;fecha;altura;caudal\r\n"


def _estaf_row(sid: str, *, observ1: str = "", comentario: str = "") -> str:
    return (
        f"{sid};LUGAR {sid}  ;{comentario}  ;1;100;150;100;250;900;10;10;10;"
        f"100;1000;0;0;0;0;0;0;0;0;{observ1}  ;;;;;;500000;4500000;\r\n"
    )


def _sample_portal_payloads(
    *,
    edition: str = "2021-2022",
    extra_estaf_by_basin: dict[str, list[str]] | None = None,
    afliq_rows_by_basin: dict[str, list[str]] | None = None,
) -> dict[str, bytes]:
    extra_estaf = extra_estaf_by_basin or {}
    custom_afliq = afliq_rows_by_basin or {}
    payloads: dict[str, bytes] = {}

    dem_links = "\n".join(f'<a href="{page}">{page}</a>' for _, page, _, _ in _BASIN_META)
    payloads[DEMARCACIONES_URL] = f"<html><body>{dem_links}</body></html>".encode("iso-8859-1")

    for slug, page, folder, default_sid in _BASIN_META:
        page_encoded = page.replace(" ", "%20")
        page_url = f"https://ceh.cedex.es/anuarioaforos/{page_encoded}"
        folder_encoded = folder.replace(" ", "%20").replace("Ñ", "%C3%91")
        raw_base = f"https://ceh-flumen64.cedex.es/anuarioaforos/anuario-{edition}/{folder}"
        norm_base = f"https://ceh.cedex.es/anuarioaforos/anuario-{edition}/{folder_encoded}"
        payloads[page_url] = (
            f'<html><body><a href="{raw_base}\\estaf.csv">estaf</a>'
            f'<a href="{raw_base}\\afliq.csv">afliq</a></body></html>'
        ).encode("iso-8859-1")

        estaf_lines = [_ESTAF_HEADER]
        if slug == "ebro":
            estaf_lines.append(
                _estaf_row(
                    default_sid,
                    observ1="AÑO 2021/2022 PROVISIONAL",
                    comentario="OBTENCION DE DATOS DIARIOS SEGUN DIA HIDROLOGICO (8 A 8)",
                )
            )
            # Zero-row station present in estaf.csv but absent from afliq.csv
            estaf_lines.append(_estaf_row("999999", observ1="ZERO ROWS"))
        else:
            estaf_lines.append(_estaf_row(default_sid))
        estaf_lines.extend(extra_estaf.get(slug, []))
        payloads[f"{norm_base}/estaf.csv"] = "".join(estaf_lines).encode("iso-8859-1")

        if slug in custom_afliq:
            afliq_lines = [_AFLIQ_HEADER, *custom_afliq[slug]]
        elif slug == "ebro":
            afliq_lines = [
                _AFLIQ_HEADER,
                f"{default_sid};29/02/2020;4.31;999\r\n",
                f"{default_sid};30/09/2020;0.50;\r\n",
                f"{default_sid};01/10/2020;;0.0\r\n",
                f"{default_sid};02/10/2020;;\r\n",
            ]
        elif slug == "segura":
            afliq_lines = [_AFLIQ_HEADER, f"{default_sid};07/10/1962;-10;1.251\r\n"]
        else:
            afliq_lines = [_AFLIQ_HEADER, f"{default_sid};01/10/2020;0.45;2.150\r\n"]
        payloads[f"{norm_base}/afliq.csv"] = "".join(afliq_lines).encode("iso-8859-1")

    return payloads


def test_download_es_cedex_history_discovers_20_artifacts_without_probe(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.es_cedex.bulk import download_es_cedex_history

    payloads = _sample_portal_payloads()
    destination = tmp_path / "publisher-artifact.download"

    def fail_probe(url: str) -> int:
        raise AssertionError(f"HEAD probe must not be called: {url}")

    def transfer(url: str, target: Path) -> None:
        target.write_bytes(payloads[url])

    downloaded = download_es_cedex_history(
        destination,
        today=date(2026, 12, 21),
        probe=fail_probe,
        transfer=transfer,
        max_in_flight=2,
    )
    assert len(downloaded) == 20
    assert all(item.source_vintage is None for item in downloaded)
    assert all(item.path.is_file() and item.path.stat().st_size > 0 for item in downloaded)
    assert sum(1 for item in downloaded if item.path.name.endswith("-afliq.csv")) == 10
    assert sum(1 for item in downloaded if item.path.name.endswith("-estaf.csv")) == 10

    # Refuses existing target
    with pytest.raises(FileExistsError):
        download_es_cedex_history(
            destination,
            today=date(2026, 12, 21),
            transfer=transfer,
        )

    # Cleans up partial downloads on transfer failure
    partial_dest = tmp_path / "partial.download"

    def failing_transfer(url: str, target: Path) -> None:
        if url.endswith("/afliq.csv") and "TAJO" in url:
            target.write_bytes(b"partial")
            raise OSError("simulated reset")
        target.write_bytes(payloads[url])

    with pytest.raises(OSError, match="simulated reset"):
        download_es_cedex_history(
            partial_dest,
            today=date(2026, 12, 21),
            transfer=failing_transfer,
            max_in_flight=1,
        )
    assert not list(tmp_path.glob("partial.download-*"))


def test_compile_es_cedex_fails_closed_on_orphan_duplicate_key_and_bad_rows(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.es_cedex.bulk import (
        EsCedexCompileRequest,
        compile_es_cedex,
        download_es_cedex_history,
    )
    from rivretrieve._internal.store import StoreRoot

    def _run_case(label: str, afliq_override: dict[str, list[str]]) -> None:
        payloads = _sample_portal_payloads(afliq_rows_by_basin=afliq_override)
        dl_dir = tmp_path / f"dl_{label}"
        dl_dir.mkdir()
        downloaded = download_es_cedex_history(
            dl_dir / "publisher-artifact.download",
            today=date(2026, 12, 21),
            transfer=lambda url, target: target.write_bytes(payloads[url]),
        )
        compile_es_cedex(
            EsCedexCompileRequest(
                publisher_artifacts=downloaded,
                destination=StoreRoot(tmp_path / f"store_{label}"),
                built_at=datetime(2026, 12, 21, 14, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )

    # Orphan station absent from estaf.csv
    with pytest.raises(ValueError, match="(?i)orphan|estaf"):
        _run_case("orphan", {"ebro": ["888888;01/10/2020;1.0;2.0\r\n"]})

    # Duplicate (indroea, fecha) key — out-of-order (exercises Pass 2 O(1)-RAM detector)
    with pytest.raises(ValueError, match="(?i)duplicate"):
        _run_case(
            "dup_oob",
            {
                "ebro": [
                    "9002;01/10/2020;1.0;2.0\r\n",
                    "9002;02/10/2020;1.0;2.0\r\n",
                    "9002;01/10/2020;1.1;2.1\r\n",
                ]
            },
        )

    # Non-numeric value fails closed
    with pytest.raises(ValueError, match="(?i)caudal|altura|non-standard"):
        _run_case("bad_num", {"ebro": ["9002;01/10/2020;1.0;N/A\r\n"]})

    # Header-only empty afliq.csv fails closed
    with pytest.raises(ValueError, match="(?i)empty|zero|no observation"):
        _run_case("header_only", {"ebro": []})

    # CompileRequest rejects wrong artifact count, dated vintage, and cross-artifact edition mismatch
    from rivretrieve._internal.providers.registration import DownloadedBulkArtifact

    valid_payloads = _sample_portal_payloads()
    dl_ok = tmp_path / "dl_req"
    dl_ok.mkdir()
    ok_artifacts = download_es_cedex_history(
        dl_ok / "publisher-artifact.download",
        today=date(2026, 12, 21),
        transfer=lambda url, target: target.write_bytes(valid_payloads[url]),
    )
    with pytest.raises(ValueError, match="20 publisher artifacts"):
        EsCedexCompileRequest(
            publisher_artifacts=ok_artifacts[:19],
            destination=StoreRoot(tmp_path / "store_short"),
            built_at=datetime(2026, 12, 21, 14, 0, tzinfo=UTC),
            compiler_version="test",
        )
    with pytest.raises(ValueError, match="source_vintage"):
        EsCedexCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(ok_artifacts[0].path, ok_artifacts[0].url, date(2022, 9, 30)),
                *ok_artifacts[1:],
            ),
            destination=StoreRoot(tmp_path / "store_dated"),
            built_at=datetime(2026, 12, 21, 14, 0, tzinfo=UTC),
            compiler_version="test",
        )
    with pytest.raises(ValueError, match="conflicting editions"):
        EsCedexCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(
                    ok_artifacts[0].path,
                    ok_artifacts[0].url.replace("anuario-2021-2022", "anuario-2022-2023"),
                    None,
                ),
                *ok_artifacts[1:],
            ),
            destination=StoreRoot(tmp_path / "store_ed"),
            built_at=datetime(2026, 12, 21, 14, 0, tzinfo=UTC),
            compiler_version="test",
        )


def test_es_cedex_end_to_end_public_api_annotations_blanks_and_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import rivretrieve as rr
    from rivretrieve._internal import bulk as bulk_shared
    from rivretrieve._internal import discovery
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.observations import ReceiptAuthorship, StoreExcerptReceipt
    from rivretrieve._internal.providers.es_cedex.series import source_series
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.store import StorePresence

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # Include a new-edition river station ("999001") absent from packaged stations.parquet
    v1_payloads = _sample_portal_payloads(
        edition="2021-2022",
        extra_estaf_by_basin={"ebro": [_estaf_row("999001", observ1="NEW IN 2021-2022")]},
        afliq_rows_by_basin={
            "ebro": [
                "9002;29/02/2020;4.31;999\r\n",
                "9002;30/09/2020;0.50;\r\n",
                "9002;01/10/2020;;0.0\r\n",
                "9002;02/10/2020;;\r\n",
                "999001;01/10/2020;1.25;3.50\r\n",
            ]
        },
    )
    current_payloads = v1_payloads
    fail_http = False
    http_methods: list[str] = []

    class FakeHttpClient:
        def send(self, request):
            http_methods.append(str(request.method))
            assert str(request.method).upper() == "GET"
            if fail_http:
                return SimpleNamespace(status_code=503, content=b"unavailable")
            return SimpleNamespace(status_code=200, content=current_payloads[request.url])

    monkeypatch.setattr(discovery, "HttpClient", FakeHttpClient)
    monkeypatch.setattr(bulk_shared, "HttpClient", FakeHttpClient)

    rr.download("es_cedex")
    assert set(http_methods) == {"GET"}
    status = rr.cache_status("es_cedex")
    assert status.presence is StorePresence.PRESENT
    assert status.source_vintage is None
    # 5 ebro rows + 9 other-basin rows = 14 afliq records * 2 products = 28 emitted rows
    assert rr.audit_cache("es_cedex").rows_checked == 28

    ebro_sel = rr.find(provider="es_cedex", station="9002", frequency="P1D", statistic="mean")
    assert len(ebro_sel.series) == 2

    res = rr.fetch(ebro_sel, start="2020-02-29", end="2020-10-02", receipts=True, on_issue="raise")
    q_rows = res.data.filter(pl.col("product_id") == "caudal").sort("time")
    h_rows = res.data.filter(pl.col("product_id") == "altura").sort("time")

    assert q_rows["time"].to_list() == [
        datetime(2020, 2, 29),
        datetime(2020, 9, 30),
        datetime(2020, 10, 1),
        datetime(2020, 10, 2),
    ]
    assert q_rows["value"].to_list() == [999.0, None, 0.0, None]
    assert h_rows["value"].to_list() == [4.31, 0.5, None, None]
    assert res.provenance.source_vintage is None

    # Exact series_id agreement with es_cedex.series.source_series + SERIES annotations
    series_df = rr.series(res, annotations=True)
    assert series_df.height == 2
    by_prod = {r["product_id"]: r for r in series_df.to_dicts()}
    assert by_prod["caudal"]["series_id"] == source_series("9002", "caudal").series_id
    assert by_prod["altura"]["series_id"] == source_series("9002", "altura").series_id
    for prod in ("caudal", "altura"):
        assert by_prod[prod]["anuario_edition"] == "2021-2022"
        assert by_prod[prod]["observ1"] == "AÑO 2021/2022 PROVISIONAL"
        assert by_prod[prod]["comentario"] == "OBTENCION DE DATOS DIARIOS SEGUN DIA HIDROLOGICO (8 A 8)"

    # Store excerpt receipt preserves PUBLISHED_BLANK and raw source columns
    assert res.receipts is not None
    excerpt_entries = [e for e in res.receipts.entries if isinstance(e, StoreExcerptReceipt)]
    assert excerpt_entries
    assert all(e.authorship is ReceiptAuthorship.STORE_EXCERPT and e.source_vintage is None for e in excerpt_entries)
    ex_df = pl.concat([pl.read_parquet(BytesIO(e.content)) for e in excerpt_entries])
    q_ex = ex_df.filter(pl.col("product") == "caudal").sort("time")
    assert q_ex["value_state"].to_list() == ["published_value", "published_blank", "published_value", "published_blank"]
    assert q_ex["afliq.fecha"].to_list() == ["29/02/2020", "30/09/2020", "01/10/2020", "02/10/2020"]

    # Negative stage preserved verbatim on Segura 7043
    segura_sel = rr.find(provider="es_cedex", station="7043", quantity="stage")
    seg_res = rr.fetch(segura_sel, start="1962-10-07", end="1962-10-07", on_issue="raise")
    assert seg_res.data["value"].to_list() == [-10.0]

    # Empty date window returns OutcomeStatus.EMPTY (not a failure)
    empty_res = rr.fetch(ebro_sel, start="1950-01-01", end="1950-01-31", on_issue="ignore")
    assert empty_res.data.is_empty()
    assert all(o.status is OutcomeStatus.EMPTY for o in empty_res.outcomes)

    # Bundle round-trip preserves data and unknown source_vintage
    restored = rr.from_bundle(rr.to_bundle(res))
    assert restored.data.equals(res.data)
    assert restored.provenance.source_vintage is None

    # cache="refresh" refuses explicitly on BulkStore
    with pytest.raises(FatalContractError, match=r'rivretrieve\.download\("es_cedex"\)'):
        rr.fetch(ebro_sel, start="2020-02-29", end="2020-02-29", cache="refresh")

    # Failed refresh preserves existing committed valid store
    fail_http = True
    with pytest.raises(FatalContractError, match="HTTP 503"):
        rr.download("es_cedex")
    still_ok = rr.fetch(ebro_sel, start="2020-02-29", end="2020-02-29", on_issue="raise")
    assert still_ok.data.filter(pl.col("product_id") == "caudal")["value"].to_list() == [999.0]

    rr.clear_cache("es_cedex")
    assert rr.cache_status("es_cedex").presence is StorePresence.ABSENT


def test_download_es_cedex_history_refuses_per_artifact_and_symlink_targets(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.es_cedex.bulk import download_es_cedex_history

    payloads = _sample_portal_payloads()
    base = tmp_path / "publisher-artifact.download"

    def transfer_pages_only(url: str, target: Path) -> None:
        if url.endswith(".csv"):
            raise AssertionError(f"CSV transfer must not run when target exists: {url}")
        target.write_bytes(payloads[url])

    existing_csv = tmp_path / "publisher-artifact.download-ebro-afliq.csv"
    existing_csv.write_bytes(b"existing-ebro")
    with pytest.raises(FileExistsError):
        download_es_cedex_history(
            base,
            today=date(2026, 12, 21),
            transfer=transfer_pages_only,
        )
    existing_csv.unlink()

    symlink_csv = tmp_path / "publisher-artifact.download-cantabrico-estaf.csv"
    symlink_csv.symlink_to(tmp_path / "dangling")
    with pytest.raises(FileExistsError):
        download_es_cedex_history(
            base,
            today=date(2026, 12, 21),
            transfer=transfer_pages_only,
        )
    symlink_csv.unlink()


def test_download_es_cedex_history_concurrent_preserves_order_and_cleans_partials_on_failure(
    tmp_path: Path,
) -> None:
    import threading

    from rivretrieve._internal.providers.es_cedex.bulk import download_es_cedex_history

    payloads = _sample_portal_payloads()
    destination = tmp_path / "publisher-artifact.download"

    with pytest.raises(ValueError, match="max_in_flight"):
        download_es_cedex_history(
            destination,
            today=date(2026, 12, 21),
            transfer=lambda _u, _p: None,
            max_in_flight=0,
        )

    csv_barrier = threading.Barrier(2, timeout=5.0)
    barrier_hit = threading.Event()
    csv_calls = 0
    lock = threading.Lock()

    def concurrent_transfer(url: str, target: Path) -> None:
        nonlocal csv_calls
        if url.endswith(".csv"):
            with lock:
                idx = csv_calls
                csv_calls += 1
            if idx < 2:
                csv_barrier.wait()
                barrier_hit.set()
        target.write_bytes(payloads[url])

    downloaded = download_es_cedex_history(
        destination,
        today=date(2026, 12, 21),
        transfer=concurrent_transfer,
        max_in_flight=2,
    )
    assert barrier_hit.is_set()
    assert len(downloaded) == 20
    expected_names = [
        f"publisher-artifact.download-{slug}-{table}.csv"
        for slug, _, _, _ in sorted(_BASIN_META)
        for table in ("afliq", "estaf")
    ]
    assert [item.path.name for item in downloaded] == expected_names

    fail_dir = tmp_path / "concurrent_fail"
    fail_dir.mkdir()
    fail_barrier = threading.Barrier(2, timeout=5.0)
    fail_csv_calls = 0

    def fail_concurrent(url: str, target: Path) -> None:
        nonlocal fail_csv_calls
        if url.endswith(".csv"):
            with lock:
                idx = fail_csv_calls
                fail_csv_calls += 1
            if idx < 2:
                fail_barrier.wait()
            if idx == 1:
                target.write_bytes(b"partial-concurrent")
                raise RuntimeError("concurrent csv failure")
        target.write_bytes(payloads[url])

    with pytest.raises(RuntimeError, match="concurrent csv failure"):
        download_es_cedex_history(
            fail_dir / "artifact.download",
            today=date(2026, 12, 21),
            transfer=fail_concurrent,
            max_in_flight=2,
        )
    assert list(fail_dir.iterdir()) == []


def test_es_cedex_source_dispositions_and_compile_space_preflight(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.es_cedex.bulk import (
        ES_CEDEX_SOURCE_COLUMNS,
        ES_CEDEX_SOURCE_DISPOSITIONS,
        EsCedexCompileRequest,
        compile_es_cedex,
        download_es_cedex_history,
    )
    from rivretrieve._internal.store import Disposition, StoreRoot
    from rivretrieve._internal.store.resources import InsufficientPreparationSpaceError

    assert len(ES_CEDEX_SOURCE_COLUMNS) == 4
    assert len(ES_CEDEX_SOURCE_DISPOSITIONS) == 4
    by_col = {d.source_column: d for d in ES_CEDEX_SOURCE_DISPOSITIONS}
    assert by_col["afliq.indroea"].disposition is Disposition.RECONSTRUCTIBLE
    for retained in ("afliq.fecha", "afliq.altura", "afliq.caudal"):
        assert by_col[retained].disposition is Disposition.RETAINED

    payloads = _sample_portal_payloads()
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()
    downloaded = download_es_cedex_history(
        dl_dir / "publisher-artifact.download",
        today=date(2026, 12, 21),
        transfer=lambda url, target: target.write_bytes(payloads[url]),
    )
    with pytest.raises(InsufficientPreparationSpaceError):
        compile_es_cedex(
            EsCedexCompileRequest(
                publisher_artifacts=downloaded,
                destination=StoreRoot(tmp_path / "store"),
                built_at=datetime(2026, 12, 21, 14, 0, tzinfo=UTC),
                compiler_version="0.1.0",
                free_space_probe=lambda _path: 10,
            )
        )


def test_compile_es_cedex_hashes_each_artifact_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import rivretrieve._internal.store.certification as certification
    from rivretrieve._internal.providers.es_cedex.bulk import (
        EsCedexCompileRequest,
        compile_es_cedex,
        download_es_cedex_history,
    )
    from rivretrieve._internal.store import StoreRoot

    payloads = _sample_portal_payloads()
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()
    downloaded = download_es_cedex_history(
        dl_dir / "publisher-artifact.download",
        today=date(2026, 12, 21),
        transfer=lambda url, target: target.write_bytes(payloads[url]),
    )
    hash_calls: list[Path] = []
    real_sha256 = certification.file_sha256

    def spy_sha256(path: Path):
        hash_calls.append(path)
        return real_sha256(path)

    monkeypatch.setattr(certification, "file_sha256", spy_sha256)
    compile_es_cedex(
        EsCedexCompileRequest(
            publisher_artifacts=downloaded,
            destination=StoreRoot(tmp_path / "store"),
            built_at=datetime(2026, 12, 21, 14, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )
    )
    assert len(hash_calls) == 20


def test_compile_es_cedex_multi_batch_unsorted_replay_and_abandoned_sqlite_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import gc
    import sqlite3
    import tempfile

    from rivretrieve._internal.providers.es_cedex import bulk as bulk_mod
    from rivretrieve._internal.store import StoreRoot
    from rivretrieve._internal.store.integrity import audit_store

    monkeypatch.setattr(bulk_mod, "ES_CEDEX_ROWS_PER_BATCH", 2)
    payloads = _sample_portal_payloads(
        extra_estaf_by_basin={"ebro": [_estaf_row("9001"), _estaf_row("9003")]},
        afliq_rows_by_basin={
            "ebro": [
                "9003;01/01/2024;1.0;10.0\r\n",
                "9001;02/01/2024;2.0;20.0\r\n",
                "9002;03/01/2024;3.0;30.0\r\n",
                "9001;01/01/2024;4.0;40.0\r\n",
                "9003;04/01/2024;5.0;50.0\r\n",
            ]
        },
    )
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()
    downloaded = bulk_mod.download_es_cedex_history(
        dl_dir / "publisher-artifact.download",
        today=date(2026, 12, 21),
        transfer=lambda url, target: target.write_bytes(payloads[url]),
    )
    store_root = StoreRoot(tmp_path / "store")
    validated = bulk_mod.compile_es_cedex(
        bulk_mod.EsCedexCompileRequest(
            publisher_artifacts=downloaded,
            destination=store_root,
            built_at=datetime(2026, 12, 21, 14, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )
    )
    # 5 ebro rows + 9 other-basin rows = 14 records * 2 products = 28 emitted rows
    assert audit_store(store_root, validated.manifest.provider_id).rows_checked == 28
    part = pl.read_parquet(Path(store_root) / "product=caudal" / "year=2024" / "part-0.parquet")
    assert part["station_id"].to_list() == ["9001", "9001", "9002", "9003", "9003"]
    assert not list(tmp_path.glob(".es-cedex-spill-*"))

    # Abandoned iterator closes SQLite connection before spill directory cleanup
    events: list[str] = []
    real_connect = sqlite3.connect
    real_cleanup = tempfile.TemporaryDirectory.cleanup

    class TrackedConnection:
        def __init__(self, conn: sqlite3.Connection) -> None:
            self._conn = conn

        def __getattr__(self, name: str):
            return getattr(self._conn, name)

        def close(self) -> None:
            events.append("sqlite_close")
            self._conn.close()

    def tracked_connect(*args, **kwargs):
        return TrackedConnection(real_connect(*args, **kwargs))

    def tracked_cleanup(self: tempfile.TemporaryDirectory[str]) -> None:
        if Path(self.name).name.startswith(".es-cedex-spill-"):
            events.append("spill_cleanup")
        real_cleanup(self)

    monkeypatch.setattr(sqlite3, "connect", tracked_connect)
    monkeypatch.setattr(tempfile.TemporaryDirectory, "cleanup", tracked_cleanup)

    dl_dir2 = tmp_path / "dl_abandoned"
    dl_dir2.mkdir()
    downloaded2 = bulk_mod.download_es_cedex_history(
        dl_dir2 / "publisher-artifact.download",
        today=date(2026, 12, 21),
        transfer=lambda url, target: target.write_bytes(payloads[url]),
    )
    ordered_paths = tuple(item.path for item in downloaded2)
    workspace = tmp_path / "abandoned_work"
    workspace.mkdir()
    stream = bulk_mod.decode_es_cedex_batches(
        ordered_paths,
        edition="2021-2022",
        workspace=workspace,
    )
    iterator = iter(stream.batches)
    # Advance to the first batch inside unsorted year 2020 (multi-basin station IDs) so SQLite sort is actively open
    for batch in iterator:
        if batch.rows["time"][0].year == 2020:
            break
    assert events == []
    del batch, iterator, stream
    gc.collect()

    assert events == ["sqlite_close", "spill_cleanup"]
    assert not list(workspace.glob(".es-cedex-spill-*"))


def test_parse_estaf_preserves_embedded_newlines_and_c1_bytes_and_rejects_mismatched_basin_url(
    tmp_path: Path,
) -> None:
    from rivretrieve._internal.providers.es_cedex import bulk as bulk_mod
    from rivretrieve._internal.providers.registration import DownloadedBulkArtifact

    estaf_by_basin: dict[str, Path] = {}
    for slug, _page, _folder, sid in _BASIN_META:
        path = tmp_path / f"{slug}-estaf.csv"
        if slug == "ebro":
            row = (
                '9002;CASTEJON;"LINE1\nLINE2";1;100;150;100;250;900;10;10;10;'
                "100;1000;0;0;0;0;0;0;0;0;NOTE\x85CONTINUED;;;;;;500000;4500000;\r\n"
            )
        else:
            row = _estaf_row(sid)
        path.write_bytes((_ESTAF_HEADER + row).encode("iso-8859-1"))
        estaf_by_basin[slug] = path

    ids_by_basin, notes_by_station = bulk_mod._parse_estaf_files(estaf_by_basin)
    assert ids_by_basin["ebro"] == {"9002"}
    assert notes_by_station["9002"] == ("NOTE\x85CONTINUED", "LINE1\nLINE2")

    # Swapped (filename, URL) basin pair must fail closed
    mismatched = DownloadedBulkArtifact(
        path=tmp_path / "ebro-afliq.csv",
        url="https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/DUERO/afliq.csv",
        source_vintage=None,
    )
    with pytest.raises(ValueError, match="basin"):
        bulk_mod._classify_artifact_spec(mismatched)
