"""Offline unit, discovery, compilation, and failure-mode tests for Germany NRW (``de_nrw``) Step 4 retrieval."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from rivretrieve._internal.conversion import convert
from rivretrieve._internal.engine import RequestedWindow, UnknownTemporalSupport, WindowEndpoint, ZoneValue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.providers.de_nrw.series import (
    parse_hydro_csv_value,
    physical_facts,
    source_series,
)
from rivretrieve._internal.providers.registration import DownloadedBulkArtifact
from rivretrieve._internal.store import Disposition, StoreQuery, StoreRoot, ValueState, read_store

_SIXTEEN_CATCHMENTS: tuple[str, ...] = (
    "Ahreinzugsgebiet",
    "Diemeleinzugsgebiet",
    "Edereinzugsgebiet",
    "Emseinzugsgebiet",
    "Erfteinzugsgebiet",
    "Issel-Berkel-Vechteeinzugsgebiet",
    "Lahneinzugsgebiet",
    "Lippeeinzugsgebiet",
    "Niers-u-Schwalmeinzugsgebiet",
    "RheingrabenNord",
    "Ruhreinzugsgebiet",
    "Rureinzugsgebiet",
    "Siegeinzugsgebiet-Oestl",
    "Siegeinzugsgebiet-Westl",
    "Weserzufluesse",
    "Wuppereinzugsgebiet",
)


def _make_index_json(
    product: str,
    *,
    catchments: tuple[str, ...] = _SIXTEEN_CATCHMENTS,
    decades_by_catchment: dict[str, tuple[str, ...]] | None = None,
    extra_datasets: list[dict[str, object]] | None = None,
) -> bytes:
    letter = "Q" if product == "discharge" else "W"
    suffix = "Abfluesse_CSV" if product == "discharge" else "Wasserstaende_CSV"
    decades_map = decades_by_catchment or {}
    datasets: list[dict[str, object]] = []
    for prefix in catchments:
        decades = decades_map.get(prefix, ("2020-2029",))
        files = [
            {
                "name": f"{prefix}-NRW-{letter}_{dec}_EPSG25832_CSV.zip",
                "size": "12345",
                "timestamp": "2026-12-25T05:54:02.000000",
            }
            for dec in decades
        ]
        datasets.append({"name": f"{prefix}_{suffix}", "files": files})
    if extra_datasets:
        datasets.extend(extra_datasets)
    return json.dumps({"datasets": datasets}).encode("utf-8")


def _make_zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def _make_zip_bytes(members: dict[str, bytes]) -> bytes:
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


def test_series_hardening_rejects_numeric_underscores_and_supports_naive_only_series() -> None:
    with pytest.raises(UnsupportedSourceStructureError):
        parse_hydro_csv_value("1_000")
    with pytest.raises(UnsupportedSourceStructureError):
        parse_hydro_csv_value("12.3_4")

    naive_only = source_series(
        "3448310000300",
        "stage",
        "cm",
        include_known_timezone=False,
        include_naive_timezone=True,
    )
    assert naive_only.facts == (physical_facts("stage", "cm", time_zone_known=False),)

    mixed = source_series(
        "3448310000300",
        "stage",
        "cm",
        include_known_timezone=True,
        include_naive_timezone=True,
    )
    assert mixed.facts == (
        physical_facts("stage", "cm", time_zone_known=True),
        physical_facts("stage", "cm", time_zone_known=False),
    )


def test_config_declares_revision12_bulk_store_with_unknown_temporal_support() -> None:
    from rivretrieve._internal.providers.de_nrw.config import DE_NRW_REQUIRED_FREE_BYTES, config

    assert config.zone == ZoneValue("unknown")
    assert set(config.products) == {ProductId("discharge"), ProductId("stage")}
    assert config.products[ProductId("discharge")].semantics == UnknownTemporalSupport()
    assert config.products[ProductId("stage")].semantics == UnknownTemporalSupport()
    assert config.cache is not None and config.cache.store is not None
    assert config.cache.store.format_version == 12
    assert config.cache.store.required_free_bytes == DE_NRW_REQUIRED_FREE_BYTES
    assert DE_NRW_REQUIRED_FREE_BYTES >= 10_000_000_000


def test_discover_de_nrw_artifacts_enforces_16_catchments_and_allows_dynamic_decades() -> None:
    from rivretrieve._internal.providers.de_nrw.discovery import (
        BASELINE_CATCHMENT_PREFIXES,
        HYDRO_Q_INDEX_URL,
        discover_de_nrw_artifacts,
        parse_hydro_index_json,
    )

    assert len(BASELINE_CATCHMENT_PREFIXES) == 16
    assert "RheingrabenNord" in BASELINE_CATCHMENT_PREFIXES

    q_index = _make_index_json(
        "discharge",
        catchments=(*_SIXTEEN_CATCHMENTS, "Neueseinzugsgebiet"),
        decades_by_catchment={"Ahreinzugsgebiet": ("2010-2019", "2020-2029", "2030-2039")},
    )
    w_index = _make_index_json(
        "stage",
        decades_by_catchment={"Emseinzugsgebiet": ("1900-1909", "1910-1919")},
    )

    result = discover_de_nrw_artifacts(
        lambda url: q_index if url == HYDRO_Q_INDEX_URL else w_index,
        max_in_flight=2,
    )
    assert len(result.artifacts) == (17 + 2) + (16 + 1)
    assert any(item.start_year == 2030 and item.end_year == 2039 for item in result.artifacts)
    assert any(item.catchment_prefix == "Neueseinzugsgebiet" for item in result.artifacts)

    # Missing one of the 16 baseline catchments must fail closed
    missing_one = _make_index_json("discharge", catchments=_SIXTEEN_CATCHMENTS[:-1])
    with pytest.raises(ValueError, match="missing baseline catchment"):
        parse_hydro_index_json(missing_one, product_id="discharge")

    # Non-ZIP entry or bad filename must fail closed
    bad_file = _make_index_json(
        "discharge",
        extra_datasets=[
            {
                "name": "Extra_Abfluesse_CSV",
                "files": [{"name": "readme.txt", "size": "10", "timestamp": "2026-12-25T00:00:00"}],
            }
        ],
    )
    with pytest.raises(ValueError):
        parse_hydro_index_json(bad_file, product_id="discharge")

    # Wrong product letter (W ZIP under hydro/q/index.json) must fail closed
    wrong_product = _make_index_json(
        "discharge",
        extra_datasets=[
            {
                "name": "Extra_Abfluesse_CSV",
                "files": [
                    {
                        "name": "Extra-NRW-W_2020-2029_EPSG25832_CSV.zip",
                        "size": "100",
                        "timestamp": "2026-12-25T00:00:00",
                    }
                ],
            }
        ],
    )
    with pytest.raises(ValueError):
        parse_hydro_index_json(wrong_product, product_id="discharge")

    # Non-positive declared size must fail closed
    zero_size = _make_index_json(
        "discharge",
        extra_datasets=[
            {
                "name": "Extra_Abfluesse_CSV",
                "files": [
                    {
                        "name": "Extra-NRW-Q_2020-2029_EPSG25832_CSV.zip",
                        "size": "0",
                        "timestamp": "2026-12-25T00:00:00",
                    }
                ],
            }
        ],
    )
    with pytest.raises(ValueError):
        parse_hydro_index_json(zero_size, product_id="discharge")


def test_download_de_nrw_history_transfers_and_cleans_up_atomically(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.de_nrw.bulk import download_de_nrw_history
    from rivretrieve._internal.providers.de_nrw.discovery import HYDRO_Q_INDEX_URL, HYDRO_W_INDEX_URL

    q_index = _make_index_json("discharge")
    w_index = _make_index_json("stage")
    zip_payload = _make_zip_bytes(
        {
            "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                "station_name;station_no;dateTime;value[m³/s]\n"
                "Ahrhütte-Neuhof;2718193000100;2020-01-01T00:00:00+01:00;1.250\n"
            ).encode()
        }
    )

    def transfer(url: str, target: Path) -> None:
        if url == HYDRO_Q_INDEX_URL:
            target.write_bytes(q_index)
        elif url == HYDRO_W_INDEX_URL:
            target.write_bytes(w_index)
        else:
            target.write_bytes(zip_payload)

    dest = tmp_path / "publisher-artifact.download"
    downloaded = download_de_nrw_history(dest, today=date(2026, 12, 31), transfer=transfer, max_in_flight=2)
    assert len(downloaded) == 32
    assert all(item.source_vintage is None for item in downloaded)
    assert all(item.path.is_file() and item.path.stat().st_size > 0 for item in downloaded)

    # Atomic cleanup on mid-transfer failure
    partial_dest = tmp_path / "partial.download"

    def failing_transfer(url: str, target: Path) -> None:
        if url.endswith("Wuppereinzugsgebiet-NRW-W_2020-2029_EPSG25832_CSV.zip"):
            target.write_bytes(b"partial")
            raise OSError("network reset")
        transfer(url, target)

    with pytest.raises(OSError, match="network reset"):
        download_de_nrw_history(partial_dest, today=date(2026, 12, 31), transfer=failing_transfer, max_in_flight=1)
    assert not list(tmp_path.glob("partial.download-*"))


def test_compile_de_nrw_multi_unit_two_segment_tz_dedup_na_and_read_back(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.de_nrw.bulk import (
        DE_NRW_SOURCE_DISPOSITIONS,
        DeNrwCompileRequest,
        compile_de_nrw,
    )
    from rivretrieve._internal.providers.de_nrw.config import config

    disp_map = {d.source_column: d.disposition for d in DE_NRW_SOURCE_DISPOSITIONS}
    assert disp_map == {
        "hydro.station_name": Disposition.RETAINED,
        "hydro.station_no": Disposition.RECONSTRUCTIBLE,
        "hydro.dateTime": Disposition.RECONSTRUCTIBLE,
        "hydro.value": Disposition.RETAINED,
    }

    gravenhorst_csv = (
        b"station_name;station_no;dateTime;value[cm]\n"
        b"Gravenhorst-Ostfeld;3448310000300;1900-01-21 00:15:00;NA\n"
        b"Gravenhorst-Ostfeld;3448310000300;1902-01-21 00:15:00;-4\n"
        b"Gravenhorst-Ostfeld;3448310000300;1902-01-21 09:45:00;NA\n"
    )

    # Discharge ZIPs: m3/s + l/s + lagging 2020-2025 filename containing 2026 row
    q_2020s_name = "Siegeinzugsgebiet-Oestl-NRW-Q_2020-2029_EPSG25832_CSV.zip"
    q_2020s = _make_zip(
        tmp_path / q_2020s_name,
        {
            "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                "station_name;station_no;dateTime;value[m³/s]\n"
                "Ahrhütte-Neuhof;2718193000100;2025-12-31T23:45:00+01:00;5.100\n"
                "Ahrhütte-Neuhof;2718193000100;2026-01-01T00:00:00+01:00;NA\n"
            ).encode(),
            "2721230000100_Helgersdorf_2020-2025_Abfluss_ls.csv": (
                b"station_name;station_no;dateTime;value[l/s]\n"
                b"Helgersdorf;2721230000100;2025-07-01T12:00:00+01:00;250\n"
            ),
        },
    )

    # Stage ZIPs: 1900-1909 + 1910-1919 sharing byte-identical Gravenhorst CSV + 1910s +01:00 row on same station
    # + 2020-2029 with value[m], value[mm], negative cm, and all-NA station
    w_1900s_name = "Emseinzugsgebiet-NRW-W_1900-1909_EPSG25832_CSV.zip"
    w_1900s = _make_zip(
        tmp_path / w_1900s_name,
        {"3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv": gravenhorst_csv},
    )
    w_1910s_name = "Emseinzugsgebiet-NRW-W_1910-1919_EPSG25832_CSV.zip"
    w_1910s = _make_zip(
        tmp_path / w_1910s_name,
        {
            "3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv": gravenhorst_csv,
            "3448310000300_Gravenhorst-Ostfeld_1911-1919_Wasserstand_cm.csv": (
                b"station_name;station_no;dateTime;value[cm]\n"
                b"Gravenhorst-Ostfeld;3448310000300;1912-06-15T00:00:00+01:00;42.5\n"
            ),
        },
    )
    w_2020s_name = "Lippeeinzugsgebiet-NRW-W_2020-2029_EPSG25832_CSV.zip"
    w_2020s = _make_zip(
        tmp_path / w_2020s_name,
        {
            "2785710000100_Hovestadt_2020-2025_Wasserstand_m.csv": (
                b"station_name;station_no;dateTime;value[m]\nHovestadt;2785710000100;2025-07-01T12:00:00+01:00;1.234\n"
            ),
            "2721221000100_Netphen_2020-2025_Wasserstand_mm.csv": (
                b"station_name;station_no;dateTime;value[mm]\nNetphen;2721221000100;2025-07-01T12:00:00+01:00;450\n"
            ),
            "2783990000100_Lippstadt 2_2020-2025_Wasserstand_cm.csv": (
                b"station_name;station_no;dateTime;value[cm]\nLippstadt 2;2783990000100;2025-01-01T00:00:00+01:00;NA\n"
            ),
        },
    )

    artifacts = (
        DownloadedBulkArtifact(path=q_2020s, url=_hydro_url("discharge", q_2020s_name), source_vintage=None),
        DownloadedBulkArtifact(path=w_1900s, url=_hydro_url("stage", w_1900s_name), source_vintage=None),
        DownloadedBulkArtifact(path=w_1910s, url=_hydro_url("stage", w_1910s_name), source_vintage=None),
        DownloadedBulkArtifact(path=w_2020s, url=_hydro_url("stage", w_2020s_name), source_vintage=None),
    )
    store_root = StoreRoot(tmp_path / "store")
    validated = compile_de_nrw(
        DeNrwCompileRequest(
            publisher_artifacts=artifacts,
            destination=store_root,
            built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )
    )
    assert validated.manifest.source_vintage is None
    # 3 discharge + 3 Gravenhorst (deduped once!) + 1 Gravenhorst 1912 + 3 Lippe = 10 total rows
    assert sum(validated.manifest.partition_row_counts.values()) == 10
    assert validated.manifest.partition_row_counts["product=discharge/year=2026"] == 1
    assert validated.manifest.partition_row_counts["product=stage/year=1900"] == 1
    assert validated.manifest.partition_row_counts["product=stage/year=1902"] == 2
    assert validated.manifest.partition_row_counts["product=stage/year=1912"] == 1

    # Read back Gravenhorst-Ostfeld (mixed naive + +01:00) and verify raw retained value strings
    read_grav = read_store(
        StoreQuery(
            store=store_root,
            provider_id=ProviderId("de_nrw"),
            stations=("3448310000300",),
            products=(ProductId("stage"),),
            start=datetime(1900, 1, 1),
            end=datetime(1915, 12, 31, 23, 59, 59),
        )
    )
    assert read_grav.physical_rows.height == 4
    assert read_grav.physical_rows["hydro.value"].to_list() == ["NA", "-4", "NA", "42.5"]
    assert read_grav.physical_rows["value_state"].to_list() == [
        ValueState.PUBLISHED_NULL.value,
        ValueState.PUBLISHED_VALUE.value,
        ValueState.PUBLISHED_NULL.value,
        ValueState.PUBLISHED_VALUE.value,
    ]
    assert read_grav.physical_rows["time_zone"].to_list() == ["unknown", "unknown", "unknown", "+01:00"]

    # Convert multi-unit discharge (m³/s and l/s) to canonical m3/s
    read_q = read_store(
        StoreQuery(
            store=store_root,
            provider_id=ProviderId("de_nrw"),
            stations=("2718193000100", "2721230000100"),
            products=(ProductId("discharge"),),
            start=datetime(2025, 1, 1),
            end=datetime(2026, 12, 31, 23, 59, 59),
        )
    )
    converted_q = convert(
        read_q.rows,
        config,
        RequestedWindow(
            WindowEndpoint(2025, 1, 1, 0, 0, 0, 0),
            WindowEndpoint(2026, 12, 31, 23, 59, 59, 999999),
        ),
        series=validated.manifest.series,
    ).value
    by_station_q = {
        (row["station_id"], row["time"].year): (row["value"], row["unit"], row["source_unit"])
        for row in converted_q.iter_rows(named=True)
    }
    assert by_station_q[("2718193000100", 2025)] == (pytest.approx(5.1), "m3/s", "m³/s")
    assert by_station_q[("2721230000100", 2025)] == (pytest.approx(0.25), "m3/s", "l/s")
    assert by_station_q[("2718193000100", 2026)] == (None, "m3/s", "m³/s")  # published NA preserved as null

    # Convert multi-unit stage (m, mm, cm negative) to canonical m
    read_w = read_store(
        StoreQuery(
            store=store_root,
            provider_id=ProviderId("de_nrw"),
            stations=("2785710000100", "2721221000100", "3448310000300"),
            products=(ProductId("stage"),),
            start=datetime(1900, 1, 1),
            end=datetime(2025, 12, 31, 23, 59, 59),
        )
    )
    converted_w = convert(
        read_w.rows,
        config,
        RequestedWindow(
            WindowEndpoint(1900, 1, 1, 0, 0, 0, 0),
            WindowEndpoint(2025, 12, 31, 23, 59, 59, 999999),
        ),
        series=validated.manifest.series,
    ).value
    by_station_w = {
        (row["station_id"], row["time"]): (row["value"], row["unit"], row["source_unit"])
        for row in converted_w.iter_rows(named=True)
    }
    assert by_station_w[("2785710000100", datetime(2025, 7, 1, 12, 0))] == (pytest.approx(1.234), "m", "m")
    assert by_station_w[("2721221000100", datetime(2025, 7, 1, 12, 0))] == (pytest.approx(0.45), "m", "mm")
    assert by_station_w[("3448310000300", datetime(1902, 1, 21, 0, 15))] == (pytest.approx(-0.04), "m", "cm")
    assert by_station_w[("3448310000300", datetime(1902, 1, 21, 9, 45))] == (None, "m", "cm")
    assert by_station_w[("3448310000300", datetime(1912, 6, 15, 0, 0))] == (pytest.approx(0.425), "m", "cm")


@pytest.mark.parametrize(
    ("case_name", "zips"),
    [
        (
            "conflicting_duplicate_csv",
            [
                (
                    "stage",
                    "Emseinzugsgebiet-NRW-W_1900-1909_EPSG25832_CSV.zip",
                    {
                        "3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv": (
                            b"station_name;station_no;dateTime;value[cm]\n"
                            b"Gravenhorst-Ostfeld;3448310000300;1902-01-21 00:15:00;-4\n"
                        )
                    },
                ),
                (
                    "stage",
                    "Emseinzugsgebiet-NRW-W_1910-1919_EPSG25832_CSV.zip",
                    {
                        "3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv": (
                            b"station_name;station_no;dateTime;value[cm]\n"
                            b"Gravenhorst-Ostfeld;3448310000300;1902-01-21 00:15:00;-5\n"
                        )
                    },
                ),
            ],
        ),
        (
            "station_no_mismatch",
            [
                (
                    "discharge",
                    "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip",
                    {
                        "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                            "station_name;station_no;dateTime;value[m³/s]\n"
                            "Ahrhütte-Neuhof;9999999999999;2020-01-01T00:00:00+01:00;1.0\n"
                        ).encode()
                    },
                )
            ],
        ),
        (
            "surrounding_whitespace_on_datetime",
            [
                (
                    "discharge",
                    "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip",
                    {
                        "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                            "station_name;station_no;dateTime;value[m³/s]\n"
                            "Ahrhütte-Neuhof;2718193000100; 2020-01-01T00:00:00+01:00;1.0\n"
                        ).encode()
                    },
                )
            ],
        ),
        (
            "header_only_csv",
            [
                (
                    "discharge",
                    "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip",
                    {
                        "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                            "station_name;station_no;dateTime;value[m³/s]\n"
                        ).encode()
                    },
                )
            ],
        ),
        (
            "conflicting_unit_across_decades",
            [
                (
                    "discharge",
                    "Ahreinzugsgebiet-NRW-Q_2010-2019_EPSG25832_CSV.zip",
                    {
                        "2718193000100_Ahrhuette-Neuhof_2010-2019_Abfluss_m3s.csv": (
                            "station_name;station_no;dateTime;value[m³/s]\n"
                            "Ahrhütte-Neuhof;2718193000100;2019-12-31T23:45:00+01:00;1.0\n"
                        ).encode()
                    },
                ),
                (
                    "discharge",
                    "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip",
                    {
                        "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_ls.csv": (
                            "station_name;station_no;dateTime;value[l/s]\n"
                            "Ahrhütte-Neuhof;2718193000100;2020-01-01T00:00:00+01:00;1000\n"
                        ).encode()
                    },
                ),
            ],
        ),
        (
            "dst_plus_0200_offset",
            [
                (
                    "discharge",
                    "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip",
                    {
                        "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                            "station_name;station_no;dateTime;value[m³/s]\n"
                            "Ahrhütte-Neuhof;2718193000100;2020-07-01T12:00:00+02:00;1.0\n"
                        ).encode()
                    },
                )
            ],
        ),
        (
            "comma_decimal_value",
            [
                (
                    "discharge",
                    "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip",
                    {
                        "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                            "station_name;station_no;dateTime;value[m³/s]\n"
                            "Ahrhütte-Neuhof;2718193000100;2020-07-01T12:00:00+01:00;1,5\n"
                        ).encode()
                    },
                )
            ],
        ),
        (
            "underscore_numeric_value",
            [
                (
                    "discharge",
                    "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip",
                    {
                        "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                            "station_name;station_no;dateTime;value[m³/s]\n"
                            "Ahrhütte-Neuhof;2718193000100;2020-07-01T12:00:00+01:00;1_000\n"
                        ).encode()
                    },
                )
            ],
        ),
    ],
)
def test_compile_de_nrw_fails_closed_on_structural_and_duplicate_errors(
    tmp_path: Path,
    case_name: str,
    zips: list[tuple[str, str, dict[str, bytes]]],
) -> None:
    from rivretrieve._internal.providers.de_nrw.bulk import DeNrwCompileRequest, compile_de_nrw

    artifacts = tuple(
        DownloadedBulkArtifact(
            path=_make_zip(tmp_path / f"{case_name}-{filename}", members),
            url=_hydro_url(prod, filename),
            source_vintage=None,
        )
        for prod, filename, members in zips
    )
    with pytest.raises((ValueError, UnsupportedSourceStructureError)):
        compile_de_nrw(
            DeNrwCompileRequest(
                publisher_artifacts=artifacts,
                destination=StoreRoot(tmp_path / f"store-{case_name}"),
                built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )


def test_compile_de_nrw_rejects_symlink_zip_member(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.de_nrw.bulk import DeNrwCompileRequest, compile_de_nrw

    filename = "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip"
    zip_path = tmp_path / filename
    with zipfile.ZipFile(zip_path, "w") as zf:
        info = zipfile.ZipInfo("2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv")
        info.external_attr = (0o120777) << 16
        zf.writestr(info, b"/etc/passwd")

    with pytest.raises(ValueError, match="symlink"):
        compile_de_nrw(
            DeNrwCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(
                        path=zip_path,
                        url=_hydro_url("discharge", filename),
                        source_vintage=None,
                    ),
                ),
                destination=StoreRoot(tmp_path / "store-symlink"),
                built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )


def test_compile_de_nrw_naive_only_station_and_duplicate_only_decade_zip(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.de_nrw.bulk import DeNrwCompileRequest, compile_de_nrw

    gravenhorst_csv = (
        b"station_name;station_no;dateTime;value[cm]\n"
        b"Gravenhorst-Ostfeld;3448310000300;1900-01-21 00:15:00;NA\n"
        b"Gravenhorst-Ostfeld;3448310000300;1902-01-21 00:15:00;-4\n"
        b"Gravenhorst-Ostfeld;3448310000300;1902-01-21 09:45:00;NA\n"
    )
    w_1900s_name = "Emseinzugsgebiet-NRW-W_1900-1909_EPSG25832_CSV.zip"
    w_1910s_name = "Emseinzugsgebiet-NRW-W_1910-1919_EPSG25832_CSV.zip"
    w_1900s = _make_zip(
        tmp_path / w_1900s_name,
        {"3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv": gravenhorst_csv},
    )
    w_1910s = _make_zip(
        tmp_path / w_1910s_name,
        {"3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv": gravenhorst_csv},
    )

    validated = compile_de_nrw(
        DeNrwCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(path=w_1900s, url=_hydro_url("stage", w_1900s_name), source_vintage=None),
                DownloadedBulkArtifact(path=w_1910s, url=_hydro_url("stage", w_1910s_name), source_vintage=None),
            ),
            destination=StoreRoot(tmp_path / "store-naive-only"),
            built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
        )
    )
    assert sum(validated.manifest.partition_row_counts.values()) == 3
    assert len(validated.manifest.series) == 1
    assert validated.manifest.series[0].facts == (physical_facts("stage", "cm", time_zone_known=False),)


def test_compile_de_nrw_require_complete_catchments_and_zip_edge_errors(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.de_nrw.bulk import DeNrwCompileRequest, compile_de_nrw

    q_name = "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip"
    q_zip = _make_zip(
        tmp_path / q_name,
        {
            "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                "station_name;station_no;dateTime;value[m³/s]\n"
                "Ahrhütte-Neuhof;2718193000100;2020-01-01T00:00:00+01:00;1.0\n"
            ).encode()
        },
    )
    with pytest.raises(ValueError, match="missing baseline"):
        DeNrwCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(path=q_zip, url=_hydro_url("discharge", q_name), source_vintage=None),
            ),
            destination=StoreRoot(tmp_path / "store-incomplete"),
            built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            compiler_version="0.1.0",
            require_complete_catchments=True,
        )

    # Empty ZIP and bad ZIP bytes fail closed
    empty_zip = _make_zip(tmp_path / f"empty-{q_name}", {})
    with pytest.raises(ValueError, match="no members"):
        compile_de_nrw(
            DeNrwCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(path=empty_zip, url=_hydro_url("discharge", q_name), source_vintage=None),
                ),
                destination=StoreRoot(tmp_path / "store-empty"),
                built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )

    bad_zip = tmp_path / f"bad-{q_name}"
    bad_zip.write_bytes(b"not a zip archive")
    with pytest.raises(ValueError, match="not a valid ZIP"):
        compile_de_nrw(
            DeNrwCompileRequest(
                publisher_artifacts=(
                    DownloadedBulkArtifact(path=bad_zip, url=_hydro_url("discharge", q_name), source_vintage=None),
                ),
                destination=StoreRoot(tmp_path / "store-bad"),
                built_at=datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
                compiler_version="0.1.0",
            )
        )


def test_compile_merges_cross_decade_boundary_year_in_strict_order(tmp_path: Path) -> None:
    """Real LANUK 1940-1949 Ems stage ZIPs carry trailing 1950 NA rows overlapping 1950-1959."""
    import polars as pl

    from rivretrieve._internal.providers.de_nrw.bulk import DeNrwCompileRequest, compile_de_nrw

    w40_name = "Emseinzugsgebiet-NRW-W_1940-1949_EPSG25832_CSV.zip"
    w50_ems_name = "Emseinzugsgebiet-NRW-W_1950-1959_EPSG25832_CSV.zip"
    w50_diemel_name = "Diemeleinzugsgebiet-NRW-W_1950-1959_EPSG25832_CSV.zip"

    w40_zip = _make_zip(
        tmp_path / w40_name,
        {
            "3111900000300_Espeln (Ems)_1940-1949_Wasserstand_cm.csv": (
                b"station_name;station_no;dateTime;value[cm]\n"
                b"Espeln (Ems);3111900000300;1949-11-06T10:30:00+01:00;NA\n"
                b"Espeln (Ems);3111900000300;1950-11-04T10:30:00+01:00;NA\n"
            ),
            "3119000000200_Rheda_1940-1949_Wasserstand_cm.csv": (
                b"station_name;station_no;dateTime;value[cm]\n"
                b"Rheda;3119000000200;1949-04-26T11:50:00+01:00;NA\n"
                b"Rheda;3119000000200;1950-04-26T11:50:00+01:00;NA\n"
            ),
        },
    )
    w50_ems_zip = _make_zip(
        tmp_path / w50_ems_name,
        {
            "3119000000200_Rheda_1950-1959_Wasserstand_cm.csv": (
                b"station_name;station_no;dateTime;value[cm]\n"
                b"Rheda;3119000000200;1950-01-01T00:00:00+01:00;NA\n"
                b"Rheda;3119000000200;1950-10-31T23:59:00+01:00;198\n"
            ),
        },
    )
    w50_diemel_zip = _make_zip(
        tmp_path / w50_diemel_name,
        {
            "4433000000100_Westheim_1950-1959_Wasserstand_cm.csv": (
                b"station_name;station_no;dateTime;value[cm]\nWestheim;4433000000100;1950-01-01T00:00:00+01:00;55\n"
            ),
        },
    )

    store_dir = tmp_path / "store-cross-decade"
    validated = compile_de_nrw(
        DeNrwCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(path=w40_zip, url=_hydro_url("stage", w40_name), source_vintage=None),
                DownloadedBulkArtifact(path=w50_ems_zip, url=_hydro_url("stage", w50_ems_name), source_vintage=None),
                DownloadedBulkArtifact(
                    path=w50_diemel_zip, url=_hydro_url("stage", w50_diemel_name), source_vintage=None
                ),
            ),
            destination=StoreRoot(store_dir),
            built_at=datetime(2026, 12, 31, 16, 0, tzinfo=UTC),
            compiler_version="0.1.0",
            require_complete_catchments=False,
        )
    )
    assert sum(validated.manifest.partition_row_counts.values()) == 7
    assert sorted(validated.manifest.partition_row_counts) == [
        "product=stage/year=1949",
        "product=stage/year=1950",
    ]

    parquet_1950 = sorted(store_dir.rglob("*year=1950*/*.parquet"))
    assert len(parquet_1950) == 1
    part_1950 = pl.read_parquet(parquet_1950[0]).sort("station_id", "time")
    assert part_1950.height == 5
    rheda_1950 = part_1950.filter(pl.col("station_id") == "3119000000200").sort("time")
    assert rheda_1950["time"].to_list() == [
        datetime(1950, 1, 1, 0, 0),
        datetime(1950, 4, 26, 11, 50),
        datetime(1950, 10, 31, 23, 59),
    ]
    assert rheda_1950["hydro.value"].to_list() == ["NA", "NA", "198"]
    assert rheda_1950["value"].to_list() == [None, None, pytest.approx(198.0)]


def test_compile_preserves_published_duplicate_timestamps_verbatim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real LANUK RheingrabenNord 1970s stage CSV (Kranenburg) publishes -77.7 and NA at the same timestamp.

    Per docs/design/observation-store-layout.md, duplicate source rows inside a publisher CSV
    MUST be preserved verbatim rather than dropped, merged, or rejected.
    """
    import rivretrieve as rr
    from rivretrieve._internal.providers.de_nrw.bulk import DeNrwCompileRequest, compile_de_nrw

    w_name = "RheingrabenNord-NRW-W_1970-1979_EPSG25832_CSV.zip"
    w_zip = _make_zip(
        tmp_path / w_name,
        {
            "2799222000100_Kranenburg_1970-1979_Wasserstand_cm.csv": (
                b"station_name;station_no;dateTime;value[cm]\n"
                b"Kranenburg;2799222000100;1977-04-12T15:36:00+01:00;-77.7\n"
                b"Kranenburg;2799222000100;1977-04-12T15:36:00+01:00;NA\n"
                b"Kranenburg;2799222000100;1977-04-12T15:37:05+01:00;28\n"
            )
        },
    )

    cache_dir = tmp_path / "cache"
    store_dir = cache_dir / "de_nrw" / "store"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_dir))

    validated = compile_de_nrw(
        DeNrwCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(path=w_zip, url=_hydro_url("stage", w_name), source_vintage=None),
            ),
            destination=StoreRoot(store_dir),
            built_at=datetime(2026, 12, 31, 16, 0, tzinfo=UTC),
            compiler_version="0.1.0",
            require_complete_catchments=False,
        )
    )
    assert sum(validated.manifest.partition_row_counts.values()) == 3
    assert rr.audit_cache("de_nrw").rows_checked == 3

    sel = rr.find(provider="de_nrw", station="2799222000100", quantity="stage")
    res = rr.fetch(sel, start="1977-04-12", end="1977-04-12", receipts=True, on_issue="raise")
    assert res.data.height == 3
    at_dup = res.data.filter(res.data["time"] == datetime(1977, 4, 12, 15, 36))
    assert at_dup.height == 2
    values = at_dup["value"].to_list()
    assert None in values
    assert any(v is not None and v == pytest.approx(-0.777) for v in values)


def test_classify_path_strips_dotless_hyphenated_prefix_and_preserves_hyphenated_catchments() -> None:
    from rivretrieve._internal.providers.de_nrw.bulk import _classify_path

    # Dotless prefix before a standard catchment filename
    prod, catchment, start_year, end_year, fname = _classify_path(
        Path("u1-Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip")
    )
    assert (prod, catchment, start_year, end_year, fname) == (
        "discharge",
        "Ahreinzugsgebiet",
        2020,
        2029,
        "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip",
    )

    # Dotless prefix before a hyphenated catchment name (Siegeinzugsgebiet-Oestl)
    prod2, catchment2, start_year2, end_year2, fname2 = _classify_path(
        Path("u1-Siegeinzugsgebiet-Oestl-NRW-Q_2020-2029_EPSG25832_CSV.zip")
    )
    assert (prod2, catchment2, start_year2, end_year2, fname2) == (
        "discharge",
        "Siegeinzugsgebiet-Oestl",
        2020,
        2029,
        "Siegeinzugsgebiet-Oestl-NRW-Q_2020-2029_EPSG25832_CSV.zip",
    )


def test_parse_hydro_index_json_rejects_oversized_json_integer() -> None:
    from rivretrieve._internal.providers.de_nrw.discovery import parse_hydro_index_json

    huge_int_payload = (
        '{"datasets": [{"name": "A", "files": [{"name": "x", "size": ' + ("9" * 5000) + "}]}]}"
    ).encode()
    with pytest.raises(ValueError, match="not valid UTF-8 JSON"):
        parse_hydro_index_json(huge_int_payload, product_id="discharge")


def test_compile_de_nrw_deduplicates_nested_rollover_csvs_and_rejects_ambiguous_overlaps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real LANUK New-Year rollover (2027-01-01) retains both 2020-2025 and 2020-2026 CSVs in one ZIP.

    Keep only the widest-end-year superseding CSV for nested same-start-year rollovers,
    and fail closed on different start years, duplicate ranges, unit conflicts, or duplicate member names.
    """
    import rivretrieve as rr
    from rivretrieve._internal.providers.de_nrw.bulk import DeNrwCompileRequest, compile_de_nrw

    w_name = "Ahreinzugsgebiet-NRW-W_2020-2029_EPSG25832_CSV.zip"
    w_zip = _make_zip(
        tmp_path / w_name,
        {
            "2718193000100_Ahrhuette-Neuhof_2020-2025_Wasserstand_cm.csv": (
                b"station_name;station_no;dateTime;value[cm]\n"
                b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2024-01-01T00:00:00+01:00;31.23\n"
                b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2026-12-24T01:00:00+01:00;NA\n"
            ),
            "2718193000100_Ahrhuette-Neuhof_2020-2026_Wasserstand_cm.csv": (
                b"station_name;station_no;dateTime;value[cm]\n"
                b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2024-01-01T00:00:00+01:00;31.23\n"
                b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2026-12-30T00:00:00+01:00;NA\n"
                b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2026-12-31T01:00:00+01:00;NA\n"
            ),
        },
    )

    cache_dir = tmp_path / "cache"
    store_dir = cache_dir / "de_nrw" / "store"
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_dir))

    validated = compile_de_nrw(
        DeNrwCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(path=w_zip, url=_hydro_url("stage", w_name), source_vintage=None),
            ),
            destination=StoreRoot(store_dir),
            built_at=datetime(2027, 1, 1, 10, 0, tzinfo=UTC),
            compiler_version="0.1.0",
            require_complete_catchments=False,
        )
    )
    assert sum(validated.manifest.partition_row_counts.values()) == 3
    assert rr.audit_cache("de_nrw").rows_checked == 3

    sel = rr.find(provider="de_nrw", station="2718193000100", quantity="stage")
    res = rr.fetch(sel, start="2024-01-01", end="2027-01-01", on_issue="raise")
    assert res.data.height == 3
    assert res.data.sort("time")["time"].to_list() == [
        datetime(2024, 1, 1, 0, 0),
        datetime(2026, 12, 30, 0, 0),
        datetime(2026, 12, 31, 1, 0),
    ]

    # Ambiguous multi-CSV cases must fail closed
    for tag, members in [
        (
            "partial_overlap",
            {
                "2718193000100_Ahrhuette-Neuhof_2020-2024_Wasserstand_cm.csv": (
                    b"station_name;station_no;dateTime;value[cm]\n"
                    b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2023-01-01T00:00:00+01:00;30\n"
                ),
                "2718193000100_Ahrhuette-Neuhof_2023-2026_Wasserstand_cm.csv": (
                    b"station_name;station_no;dateTime;value[cm]\n"
                    b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2024-01-01T00:00:00+01:00;31\n"
                ),
            },
        ),
        (
            "same_range",
            {
                "2718193000100_Ahrhuette-Neuhof_2020-2026_Wasserstand_cm.csv": (
                    b"station_name;station_no;dateTime;value[cm]\n"
                    b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2024-01-01T00:00:00+01:00;31\n"
                ),
                "2718193000100_Ahrhuette_Neuhof_2020-2026_Wasserstand_cm.csv": (
                    b"station_name;station_no;dateTime;value[cm]\n"
                    b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2024-01-01T00:00:00+01:00;31\n"
                ),
            },
        ),
        (
            "unit_conflict",
            {
                "2718193000100_Ahrhuette-Neuhof_2020-2025_Wasserstand_cm.csv": (
                    b"station_name;station_no;dateTime;value[cm]\n"
                    b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2024-01-01T00:00:00+01:00;31\n"
                ),
                "2718193000100_Ahrhuette-Neuhof_2020-2026_Wasserstand_mm.csv": (
                    b"station_name;station_no;dateTime;value[mm]\n"
                    b"Ahrh\xc3\xbctte-Neuhof;2718193000100;2024-01-01T00:00:00+01:00;310\n"
                ),
            },
        ),
    ]:
        bad_zip = _make_zip(tmp_path / f"{tag}-{w_name}", members)
        with pytest.raises(ValueError):
            compile_de_nrw(
                DeNrwCompileRequest(
                    publisher_artifacts=(
                        DownloadedBulkArtifact(path=bad_zip, url=_hydro_url("stage", w_name), source_vintage=None),
                    ),
                    destination=StoreRoot(tmp_path / f"bad-{tag}"),
                    built_at=datetime(2027, 1, 1, 10, 0, tzinfo=UTC),
                    compiler_version="0.1.0",
                    require_complete_catchments=False,
                )
            )
