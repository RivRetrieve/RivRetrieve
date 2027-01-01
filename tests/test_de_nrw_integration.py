"""End-to-end public-API, lazy-import, failure-isolation, and defensive BulkStore tests for ``de_nrw``."""

from __future__ import annotations

import gc
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal import bulk as bulk_shared
from rivretrieve._internal import discovery as discovery_shared
from rivretrieve._internal.issues import FatalContractError, IssuePolicyError
from rivretrieve._internal.observations import ReceiptAuthorship, StoreExcerptReceipt
from rivretrieve._internal.providers.de_nrw.bulk import (
    DeNrwCompileRequest,
    compile_de_nrw,
    decode_de_nrw_batches,
)
from rivretrieve._internal.providers.de_nrw.discovery import (
    BASELINE_CATCHMENT_PREFIXES,
    HYDRO_Q_INDEX_URL,
    HYDRO_W_INDEX_URL,
    parse_hydro_index_json,
)
from rivretrieve._internal.providers.de_nrw.plugin import PLUGIN
from rivretrieve._internal.providers.registration import BulkCompileRequest, BulkStore, DownloadedBulkArtifact
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.store import StorePresence, StoreRoot

_SORTED_CATCHMENTS: tuple[str, ...] = tuple(sorted(BASELINE_CATCHMENT_PREFIXES))


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _hydro_url(product: str, filename: str) -> str:
    folder = "q" if product == "discharge" else "w"
    return (
        f"https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/{folder}/{filename}"
    )


def _sample_opengeodata_payloads() -> dict[str, bytes]:
    """Build a complete 16-catchment OpenGeodata.NRW hydro/{q,w} fixture covering all 5 native units."""
    q_datasets: list[dict[str, object]] = []
    w_datasets: list[dict[str, object]] = []
    payloads: dict[str, bytes] = {}

    gravenhorst_naive = (
        b"station_name;station_no;dateTime;value[cm]\n"
        b"Gravenhorst-Ostfeld;3448310000300;1900-01-21 00:15:00;NA\n"
        b"Gravenhorst-Ostfeld;3448310000300;1902-01-21 00:15:00;-4\n"
        b"Gravenhorst-Ostfeld;3448310000300;1902-01-21 09:45:00;NA\n"
    )

    for idx, prefix in enumerate(_SORTED_CATCHMENTS):
        q_files: list[dict[str, object]] = []
        w_files: list[dict[str, object]] = []

        q_name = f"{prefix}-NRW-Q_2020-2029_EPSG25832_CSV.zip"
        if prefix == "Ahreinzugsgebiet":
            q_zip = _zip_bytes(
                {
                    "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                        "station_name;station_no;dateTime;value[m³/s]\n"
                        "Ahrhütte-Neuhof;2718193000100;2025-12-31T23:45:00+01:00;5.100\n"
                        "Ahrhütte-Neuhof;2718193000100;2026-01-01T00:00:00+01:00;NA\n"
                    ).encode()
                }
            )
        elif prefix == "Siegeinzugsgebiet-Oestl":
            q_zip = _zip_bytes(
                {
                    "2721230000100_Helgersdorf_2020-2025_Abfluss_ls.csv": (
                        b"station_name;station_no;dateTime;value[l/s]\n"
                        b"Helgersdorf;2721230000100;2025-07-01T12:00:00+01:00;250\n"
                    )
                }
            )
        else:
            sid = f"990000000{idx:04d}"
            q_zip = _zip_bytes(
                {
                    f"{sid}_Catchment{idx}_2020-2025_Abfluss_m3s.csv": (
                        f"station_name;station_no;dateTime;value[m³/s]\n"
                        f"Catchment{idx};{sid};2025-01-01T00:00:00+01:00;1.50\n"
                    ).encode()
                }
            )
        payloads[_hydro_url("discharge", q_name)] = q_zip
        q_files.append({"name": q_name, "size": str(len(q_zip)), "timestamp": "2026-12-25T05:54:02"})
        q_datasets.append({"name": f"{prefix}_Abfluesse_CSV", "files": q_files})

        if prefix == "Emseinzugsgebiet":
            w_1900s_name = f"{prefix}-NRW-W_1900-1909_EPSG25832_CSV.zip"
            w_1900s_zip = _zip_bytes(
                {"3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv": gravenhorst_naive}
            )
            payloads[_hydro_url("stage", w_1900s_name)] = w_1900s_zip
            w_files.append({"name": w_1900s_name, "size": str(len(w_1900s_zip)), "timestamp": "2026-12-25T03:00:00"})

            w_1910s_name = f"{prefix}-NRW-W_1910-1919_EPSG25832_CSV.zip"
            w_1910s_zip = _zip_bytes(
                {
                    "3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv": gravenhorst_naive,
                    "2783990000100_Lippstadt 2_1911-1919_Wasserstand_cm.csv": (
                        b"station_name;station_no;dateTime;value[cm]\n"
                        b"Lippstadt 2;2783990000100;1912-06-15 00:00:00;42.5\n"
                        b"Lippstadt 2;2783990000100;1912-06-16T00:00:00+01:00;43.5\n"
                    ),
                }
            )
            payloads[_hydro_url("stage", w_1910s_name)] = w_1910s_zip
            w_files.append({"name": w_1910s_name, "size": str(len(w_1910s_zip)), "timestamp": "2026-12-25T03:00:01"})
        else:
            w_name = f"{prefix}-NRW-W_2020-2029_EPSG25832_CSV.zip"
            if prefix == "Lippeeinzugsgebiet":
                w_zip = _zip_bytes(
                    {
                        "2785710000100_Hovestadt_2020-2025_Wasserstand_m.csv": (
                            b"station_name;station_no;dateTime;value[m]\n"
                            b"Hovestadt;2785710000100;2025-07-01T12:00:00+01:00;1.234\n"
                        ),
                        "2783990000100_Lippstadt 2_2020-2025_Wasserstand_cm.csv": (
                            b"station_name;station_no;dateTime;value[cm]\n"
                            b"Lippstadt 2;2783990000100;2025-01-01T00:00:00+01:00;NA\n"
                        ),
                    }
                )
            elif prefix == "Siegeinzugsgebiet-Oestl":
                w_zip = _zip_bytes(
                    {
                        "2721221000100_Netphen_2020-2025_Wasserstand_mm.csv": (
                            b"station_name;station_no;dateTime;value[mm]\n"
                            b"Netphen;2721221000100;2025-07-01T12:00:00+01:00;450\n"
                        )
                    }
                )
            else:
                sid = f"990000000{idx:04d}"
                w_zip = _zip_bytes(
                    {
                        f"{sid}_Catchment{idx}_2020-2025_Wasserstand_cm.csv": (
                            f"station_name;station_no;dateTime;value[cm]\n"
                            f"Catchment{idx};{sid};2025-01-01T00:00:00+01:00;55.0\n"
                        ).encode()
                    }
                )
            payloads[_hydro_url("stage", w_name)] = w_zip
            w_files.append({"name": w_name, "size": str(len(w_zip)), "timestamp": "2026-12-25T03:00:02"})
        w_datasets.append({"name": f"{prefix}_Wasserstaende_CSV", "files": w_files})

    payloads[HYDRO_Q_INDEX_URL] = json.dumps({"datasets": q_datasets}).encode()
    payloads[HYDRO_W_INDEX_URL] = json.dumps({"datasets": w_datasets}).encode()
    return payloads


def test_de_nrw_plugin_registers_lazy_bulk_store_and_rejects_dated_compile(tmp_path: Path) -> None:
    assert isinstance(PLUGIN.observations, BulkStore)

    dummy_zip = tmp_path / "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip"
    dummy_zip.write_bytes(b"zip")
    with pytest.raises(ValueError, match="source_vintage"):
        PLUGIN.observations.compile(
            BulkCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(
                        path=dummy_zip,
                        url=_hydro_url("discharge", dummy_zip.name),
                        source_vintage=date(2026, 12, 31),
                    ),
                ),
                destination=StoreRoot(tmp_path / "store"),
                built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )


def test_de_nrw_public_bulk_lifecycle_two_segment_tz_and_failure_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(bulk_shared, "_available_bytes", lambda _path: 50_000_000_000)

    payloads = _sample_opengeodata_payloads()
    fail_http = False
    http_methods: list[str] = []

    class FakeHttpClient:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs

        def send(self, request):
            http_methods.append(str(request.method))
            assert str(request.method).upper() == "GET"
            if fail_http:
                return SimpleNamespace(status_code=503, content=b"unavailable")
            return SimpleNamespace(status_code=200, content=payloads[request.url])

    monkeypatch.setattr(discovery_shared, "HttpClient", FakeHttpClient)
    monkeypatch.setattr(bulk_shared, "HttpClient", FakeHttpClient)

    rr.download("de_nrw")
    assert set(http_methods) == {"GET"}
    status = rr.cache_status("de_nrw")
    assert status.presence is StorePresence.PRESENT
    assert status.source_vintage is None
    # 17 discharge (Ahr 2 + Sieg 1 + 14 others) + 21 stage (Ems 5 deduped + Lippe 2 + Sieg 1 + 13 others) = 38
    assert rr.audit_cache("de_nrw").rows_checked == 38

    # Multi-unit discharge (m³/s + l/s) + published NA + StoreExcerptReceipt
    q_sel = rr.find(provider="de_nrw", station=["2718193000100", "2721230000100"], quantity="discharge")
    assert len(q_sel.series) == 2
    q_res = rr.fetch(q_sel, start="2025-01-01", end="2026-12-31", receipts=True, on_issue="raise")
    q_by_key = {
        (r["station_id"], r["time"]): (r["value"], r["unit"], r["source_unit"])
        for r in q_res.data.iter_rows(named=True)
    }
    assert q_by_key[("2718193000100", datetime(2025, 12, 31, 23, 45))] == (pytest.approx(5.1), "m3/s", "m³/s")
    assert q_by_key[("2718193000100", datetime(2026, 1, 1, 0, 0))] == (None, "m3/s", "m³/s")
    assert q_by_key[("2721230000100", datetime(2025, 7, 1, 12, 0))] == (pytest.approx(0.25), "m3/s", "l/s")
    assert q_res.provenance.source_vintage is None
    assert rr.series(q_res).height == 2

    excerpt_entries = [e for e in q_res.receipts.entries if isinstance(e, StoreExcerptReceipt)]
    assert excerpt_entries
    assert all(e.authorship is ReceiptAuthorship.STORE_EXCERPT and e.source_vintage is None for e in excerpt_entries)
    ex_df = pl.concat([pl.read_parquet(io.BytesIO(e.content)) for e in excerpt_entries])
    ahr_ex = ex_df.filter(pl.col("station_id") == "2718193000100").sort("time")
    assert ahr_ex["hydro.station_name"].to_list() == ["Ahrhütte-Neuhof", "Ahrhütte-Neuhof"]
    assert ahr_ex["hydro.value"].to_list() == ["5.100", "NA"]
    assert ahr_ex["value_state"].to_list() == ["published_value", "published_null"]

    # Multi-unit stage (m + mm + all-NA cm)
    w_sel = rr.find(provider="de_nrw", station=["2785710000100", "2721221000100", "2783990000100"], quantity="stage")
    w_res = rr.fetch(w_sel, start="2025-01-01", end="2025-12-31", on_issue="raise")
    w_by_st = {r["station_id"]: (r["value"], r["unit"], r["source_unit"]) for r in w_res.data.iter_rows(named=True)}
    assert w_by_st["2785710000100"] == (pytest.approx(1.234), "m", "m")
    assert w_by_st["2721221000100"] == (pytest.approx(0.45), "m", "mm")
    assert w_by_st["2783990000100"] == (None, "m", "cm")

    # Explicit rr.pick(..., series_id=...) round-trip parity
    picked_q = rr.pick(q_sel, series_id=[q_sel.series[0].series_id])
    picked_res = rr.fetch(picked_q, start="2025-01-01", end="2026-12-31", on_issue="raise")
    assert picked_res.data.height > 0
    assert set(picked_res.data["series_id"].to_list()) == {q_sel.series[0].series_id}

    # Naive-only Gravenhorst-Ostfeld returns 3 deduplicated unknown-tz rows and is excluded from time_zone="+01:00"
    grav_all_sel = rr.find(provider="de_nrw", station="3448310000300", quantity="stage")
    grav_all_res = rr.fetch(grav_all_sel, start="1900-01-01", end="1915-12-31", on_issue="raise")
    assert grav_all_res.data.sort("time")["time_zone"].to_list() == ["unknown", "unknown", "unknown"]
    assert grav_all_res.data.sort("time")["value"].to_list() == [None, pytest.approx(-0.04), None]
    assert len(rr.find(provider="de_nrw", station="3448310000300", quantity="stage", time_zone="+01:00").series) == 0

    # Two-segment time_zone filtering through public rr.fetch on a +01:00 catalogue station
    two_seg_all = rr.fetch(
        rr.find(provider="de_nrw", station="2783990000100", quantity="stage"),
        start="1912-06-01",
        end="1912-06-30",
        on_issue="raise",
    )
    assert two_seg_all.data.sort("time")["time_zone"].to_list() == ["unknown", "+01:00"]
    two_seg_cet = rr.fetch(
        rr.find(provider="de_nrw", station="2783990000100", quantity="stage", time_zone="+01:00"),
        start="1912-06-01",
        end="1912-06-30",
        on_issue="raise",
    )
    assert two_seg_cet.data["time_zone"].to_list() == ["+01:00"]
    assert two_seg_cet.data["value"].to_list() == [pytest.approx(0.435)]

    # Empty date window returns OutcomeStatus.EMPTY
    empty_res = rr.fetch(q_sel, start="1950-01-01", end="1950-01-31", on_issue="ignore")
    assert empty_res.data.is_empty()
    assert all(o.status is OutcomeStatus.EMPTY for o in empty_res.outcomes)

    # Bundle round-trip preserves observations and None source_vintage
    restored = rr.from_bundle(rr.to_bundle(q_res))
    assert restored.data.equals(q_res.data)
    assert restored.provenance.source_vintage is None

    # cache="refresh" refuses explicitly on BulkStore
    with pytest.raises(FatalContractError, match=r'rivretrieve\.download\("de_nrw"\)'):
        rr.fetch(q_sel, start="2025-12-31", end="2025-12-31", cache="refresh")

    # Failed refresh (HTTP 503) leaves existing committed store intact
    fail_http = True
    with pytest.raises(FatalContractError, match="HTTP 503"):
        rr.download("de_nrw")
    still_ok = rr.fetch(q_sel, start="2025-12-31", end="2025-12-31", on_issue="raise")
    assert still_ok.data["value"].to_list() == [pytest.approx(5.1)]

    rr.clear_cache("de_nrw")
    assert rr.cache_status("de_nrw").presence is StorePresence.ABSENT


@pytest.mark.parametrize("policy", ["raise", "warn", "ignore"])
def test_de_nrw_missing_bulk_store_reports_unresolved_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: str
) -> None:
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path))

    class NoNetwork:
        def send(self, request):
            pytest.fail(f"Missing local bulk store must not issue network requests: {request}")

    monkeypatch.setattr(discovery_shared, "HttpClient", NoNetwork)
    selection = rr.find(provider="de_nrw", station="2718193000100", quantity="discharge")
    assert len(selection.series) == 1
    assert list(tmp_path.iterdir()) == []

    def _run():
        return rr.fetch(selection, start="2025-01-01", end="2025-01-02", receipts=True, on_issue=policy)

    if policy == "raise":
        with pytest.raises(IssuePolicyError) as exc_info:
            _run()
        assert any(issue.code == "bulk.store_missing" for issue in exc_info.value.issues)
    else:
        if policy == "warn":
            with pytest.warns(RuntimeWarning, match="No compiled observation store exists"):
                result = _run()
        else:
            result = _run()
        assert result.data.is_empty()
        assert len(result.outcomes) == 1
        assert result.outcomes[0].status is OutcomeStatus.UNRESOLVED
        assert any(issue.code == "bulk.store_missing" for issue in result.issues)
    assert list(tmp_path.iterdir()) == []


def test_de_nrw_discovery_and_policy_preserve_cold_lazy_import_isolation() -> None:
    src_root = Path(__file__).parents[1] / "src"
    env = {**os.environ, "PYTHONPATH": str(src_root)}
    code = (
        "import sys, rivretrieve as rr\n"
        "assert 'de_nrw' in rr.providers()['provider_id'].to_list()\n"
        "sel = rr.find(provider='de_nrw', station='2718193000100')\n"
        "assert len(sel.series) == 2\n"
        "pol = rr.policy('de_nrw')\n"
        "assert pol.services[0].service_id == 'de_nrw.opengeodata_nrw'\n"
        "forbidden = [\n"
        "    'rivretrieve._internal.providers.de_nrw.bulk',\n"
        "    'rivretrieve._internal.providers.de_nrw.config',\n"
        "    'rivretrieve._internal.providers.de_nrw.discovery',\n"
        "    'rivretrieve._internal.providers.de_nrw.series',\n"
        "    'rivretrieve._internal.providers.de_nrw.catalogue_build',\n"
        "    'rivretrieve._internal.providers.de_nrw.generate_catalogue',\n"
        "    'rivretrieve._internal.providers.de_nrw.origins',\n"
        "]\n"
        "loaded = [m for m in forbidden if m in sys.modules]\n"
        "assert loaded == [], f'Eagerly loaded forbidden modules: {loaded}'\n"
    )
    proc = subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"


def test_de_nrw_defensive_validation_and_abandoned_iterator_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # DeNrwCompileRequest errors: empty, duplicate path, duplicate URL, non-None source_vintage
    with pytest.raises(ValueError, match="at least one"):
        DeNrwCompileRequest(
            publisher_artifacts=(),
            destination=StoreRoot(tmp_path / "s-empty"),
            built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )

    q_name = "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip"
    q_url = _hydro_url("discharge", q_name)
    q_path = tmp_path / q_name
    q_path.write_bytes(
        _zip_bytes(
            {
                "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                    "station_name;station_no;dateTime;value[m³/s]\n"
                    "Ahrhütte-Neuhof;2718193000100;2025-01-01T00:00:00+01:00;1.0\n"
                ).encode()
            }
        )
    )
    with pytest.raises(ValueError, match="Duplicate"):
        DeNrwCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(path=q_path, url=q_url, source_vintage=None),
                DownloadedBulkArtifact(path=q_path, url=q_url, source_vintage=None),
            ),
            destination=StoreRoot(tmp_path / "s-duppath"),
            built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )

    q_path2 = tmp_path / f"copy-{q_name}"
    q_path2.write_bytes(q_path.read_bytes())
    with pytest.raises(ValueError, match="Duplicate"):
        DeNrwCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(path=q_path, url=q_url, source_vintage=None),
                DownloadedBulkArtifact(path=q_path2, url=q_url, source_vintage=None),
            ),
            destination=StoreRoot(tmp_path / "s-dupurl"),
            built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )

    with pytest.raises(ValueError, match="source_vintage"):
        DeNrwCompileRequest(
            publisher_artifacts=(DownloadedBulkArtifact(path=q_path, url=q_url, source_vintage=date(2026, 12, 31)),),
            destination=StoreRoot(tmp_path / "s-vintage"),
            built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )

    # discovery.py malformed JSON and duplicate filename across datasets
    with pytest.raises(ValueError, match="valid UTF-8 JSON"):
        parse_hydro_index_json(b"{not-json", product_id="discharge")

    dup_idx = json.dumps(
        {
            "datasets": [
                {
                    "name": "Ahreinzugsgebiet_Abfluesse_CSV",
                    "files": [{"name": q_name, "size": "100", "timestamp": "2026-12-25T00:00:00"}],
                },
                {
                    "name": "Ahreinzugsgebiet_Dup_Abfluesse_CSV",
                    "files": [{"name": q_name, "size": "100", "timestamp": "2026-12-25T00:00:00"}],
                },
            ]
        }
    ).encode()
    with pytest.raises(ValueError, match="duplicate file"):
        parse_hydro_index_json(dup_idx, product_id="discharge")

    # Surrounding whitespace on station_no fails closed
    ws_zip = tmp_path / f"ws-{q_name}"
    ws_zip.write_bytes(
        _zip_bytes(
            {
                "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                    "station_name;station_no;dateTime;value[m³/s]\n"
                    "Ahrhütte-Neuhof; 2718193000100;2025-01-01T00:00:00+01:00;1.0\n"
                ).encode()
            }
        )
    )
    with pytest.raises(ValueError, match="whitespace"):
        compile_de_nrw(
            DeNrwCompileRequest(
                publisher_artifacts=(DownloadedBulkArtifact(path=ws_zip, url=q_url, source_vintage=None),),
                destination=StoreRoot(tmp_path / "s-ws"),
                built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )

    # Same wall-clock timestamp with mixed timezones (+01:00 vs naive) is preserved verbatim as two distinct segment rows
    mixed_tz_zip = tmp_path / f"mixed-{q_name}"
    mixed_tz_zip.write_bytes(
        _zip_bytes(
            {
                "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                    "station_name;station_no;dateTime;value[m³/s]\n"
                    "Ahrhütte-Neuhof;2718193000100;2025-01-01T00:00:00+01:00;1.0\n"
                    "Ahrhütte-Neuhof;2718193000100;2025-01-01 00:00:00;1.0\n"
                ).encode()
            }
        )
    )
    mixed_store = compile_de_nrw(
        DeNrwCompileRequest(
            publisher_artifacts=(DownloadedBulkArtifact(path=mixed_tz_zip, url=q_url, source_vintage=None),),
            destination=StoreRoot(tmp_path / "s-mixed"),
            built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )
    )
    assert sum(mixed_store.manifest.partition_row_counts.values()) == 2
    assert len(mixed_store.manifest.series[0].facts) == 2

    # Abandoned iterator closes SQLite sort DB before removing spill directory
    # Use two catchments so station 2718193000100 (Ahr) precedes 1000000000001 (Diemel), forcing external sort.
    unsorted_ahr = tmp_path / f"u1-{q_name}"
    unsorted_ahr.write_bytes(
        _zip_bytes(
            {
                "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                    "station_name;station_no;dateTime;value[m³/s]\n"
                    "Ahrhütte-Neuhof;2718193000100;2025-01-01T00:00:00+01:00;1.0\n"
                    "Ahrhütte-Neuhof;2718193000100;2025-01-01T00:15:00+01:00;1.1\n"
                ).encode()
            }
        )
    )
    diemel_name = "Diemeleinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip"
    unsorted_diemel = tmp_path / f"u2-{diemel_name}"
    unsorted_diemel.write_bytes(
        _zip_bytes(
            {
                "1000000000001_Alpha_2020-2025_Abfluss_m3s.csv": (
                    "station_name;station_no;dateTime;value[m³/s]\n"
                    "Alpha;1000000000001;2025-01-01T00:00:00+01:00;2.0\n"
                    "Alpha;1000000000001;2025-01-01T00:15:00+01:00;2.1\n"
                ).encode()
            }
        )
    )
    from rivretrieve._internal.providers.de_nrw import bulk as bulk_mod

    monkeypatch.setattr(bulk_mod, "DE_NRW_ROWS_PER_BATCH", 1)
    events: list[str] = []
    real_connect = sqlite3.connect
    real_cleanup = tempfile.TemporaryDirectory.cleanup

    class TrackedConn:
        def __init__(self, conn: sqlite3.Connection) -> None:
            self._conn = conn

        def __getattr__(self, name: str):
            return getattr(self._conn, name)

        def close(self) -> None:
            events.append("sqlite_close")
            self._conn.close()

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: TrackedConn(real_connect(*a, **kw)))

    def tracked_cleanup(self: tempfile.TemporaryDirectory[str]) -> None:
        if Path(self.name).name.startswith(".de-nrw-spill-"):
            events.append("spill_cleanup")
        real_cleanup(self)

    monkeypatch.setattr(tempfile.TemporaryDirectory, "cleanup", tracked_cleanup)

    workspace = tmp_path / "abandoned"
    workspace.mkdir()
    stream = decode_de_nrw_batches((unsorted_ahr, unsorted_diemel), workspace=workspace)
    iterator = iter(stream.batches)
    first_batch = next(iterator)
    assert first_batch.rows.height == 1
    assert events == []
    del first_batch, iterator, stream
    gc.collect()
    assert events == ["sqlite_close", "spill_cleanup"]
    assert not list(workspace.glob(".de-nrw-spill-*"))
