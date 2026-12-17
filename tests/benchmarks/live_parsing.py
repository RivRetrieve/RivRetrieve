"""Reproducible before/after benchmarks for live-provider columnar parsing.

Run from the revision under test::

    uv run --frozen python tests/benchmarks/live_parsing.py
    uv run --frozen python tests/benchmarks/live_parsing.py --baseline-repo /path/to/main

Each workload builds deterministic synthetic provider response bytes (no network
access, no controlled evidence) and invokes the provider's stable stage entrypoint
(``parse`` / ``parse_group`` / ``interpret_page``). Median wall-clock latency is
measured uninstrumented; peak Python heap is measured via ``tracemalloc`` in a
separate pass; exact output equivalence (rows, annotations, series, inventories,
outcomes, and issues) is verified in a separate untimed pass.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import statistics
import subprocess
import sys
import time
import tracemalloc
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ALL_WORKLOADS: tuple[str, ...] = (
    "usgs_nwis",
    "nl_rws",
    "ch_foen",
    "fr_hubeau",
    "br_ana_telemetry",
    "br_ana_daily",
    "au_bom",
    "dk_vanda",
    "no_nve",
    "ar_ina",
    "fr_hydroportail",
    "cz_chmi",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _frame_digest(df: Any) -> str:
    schema_repr = json.dumps([[name, str(dtype)] for name, dtype in df.schema.items()]).encode("utf-8")
    body = df.write_ndjson().encode("utf-8")
    return _sha256_bytes(schema_repr + b"\x00" + body)


def _parsed_series_digest(parsed: Any) -> dict[str, str]:
    obs_tables = {}
    for schema_id in sorted(parsed.annotations.observation_tables):
        table = parsed.annotations.observation_tables[schema_id]
        obs_tables[schema_id] = {
            "rows": _frame_digest(table.rows),
            "measurement_indices": list(table.measurement_indices),
        }
    ser_tables = {}
    for schema_id in sorted(parsed.annotations.series_tables):
        table = parsed.annotations.series_tables[schema_id]
        ser_tables[schema_id] = {
            "rows": _frame_digest(table.rows),
        }
    ann_payload = json.dumps({"obs": obs_tables, "ser": ser_tables}, sort_keys=True).encode("utf-8")
    series_payload = json.dumps([s.model_dump(mode="json") for s in parsed.series], sort_keys=True).encode("utf-8")
    inv_payload = json.dumps([inv.model_dump(mode="json") for inv in parsed.inventories], sort_keys=True).encode(
        "utf-8"
    )
    out_payload = json.dumps([o.model_dump(mode="json") for o in parsed.outcomes], sort_keys=True).encode("utf-8")
    iss_payload = json.dumps([i.model_dump(mode="json") for i in parsed.issues], sort_keys=True).encode("utf-8")
    return {
        "rows": _frame_digest(parsed.rows),
        "annotations": _sha256_bytes(ann_payload),
        "series": _sha256_bytes(series_payload),
        "inventories": _sha256_bytes(inv_payload),
        "outcomes": _sha256_bytes(out_payload),
        "issues": _sha256_bytes(iss_payload),
    }


def _build_workload_runner(name: str, row_count: int) -> Callable[[], Any]:
    from rivretrieve._internal.engine import (
        Payload,
        SourceCallOrigin,
        SourceCoordinates,
        UnknownOriginFact,
        WindowEndpoint,
        _make_fetch_window,
    )
    from rivretrieve._internal.primitives import ProductId
    from rivretrieve._internal.time_axis import TimeAxis

    origin = SourceCallOrigin(
        url="https://benchmark.invalid/data",
        request_parameters={},
        status_code=200,
        retrieved_at=datetime(2026, 11, 1, 12, 0, tzinfo=UTC),
        content_type="application/json",
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
    )
    base = datetime(2024, 1, 1, 0, 0, 0)
    window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2020, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2026, 12, 31)),
    )

    if name == "usgs_nwis":
        from rivretrieve._internal.providers.usgs_nwis.config import config as usgs_config
        from rivretrieve._internal.providers.usgs_nwis.parse import interpret_page

        cfg = usgs_config()
        product = ProductId("discharge_instantaneous")
        coords = replace(cfg.products[product].coordinates.value, monitoring_location_id="USGS-07374000")
        features = [
            {
                "type": "Feature",
                "id": f"f-{i}",
                "properties": {
                    "time_series_id": "ts-bench-1",
                    "monitoring_location_id": "USGS-07374000",
                    "parameter_code": "00060",
                    "statistic_id": "00011",
                    "unit_of_measure": "ft^3/s",
                    "time": (base + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%S")
                    + ("-05:00" if i % 2 == 0 else "-04:00"),
                    "value": f"{100.0 + (i % 50) * 0.25:.2f}",
                    "qualifier": ["A"] if i % 5 == 0 else None,
                    "approval_status": "Approved",
                    "method_category": "sensor",
                },
            }
            for i in range(row_count)
        ]
        p = Payload(
            SourceCoordinates(coords),
            (("07374000", product),),
            window,
            json.dumps({"type": "FeatureCollection", "features": features, "links": []}).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
            acquisition_axis=TimeAxis.UTC,
        )
        return lambda: interpret_page(p, cfg, collect_acquisition_details=False).parsed

    if name == "nl_rws":
        from rivretrieve._internal.providers.nl_rws.config import config as nl_config
        from rivretrieve._internal.providers.nl_rws.parse import parse as nl_parse

        cfg = nl_config()
        product = ProductId("stage_nap_nvt")
        half = row_count // 2
        metingen = [
            {
                "Tijdstip": (
                    base + timedelta(minutes=10 * i) + (timedelta(hours=1) if i >= half else timedelta(0))
                ).strftime("%Y-%m-%dT%H:%M:%S.000")
                + ("+01:00" if i < half else "+02:00"),
                "Meetwaarde": {"Waarde_Numeriek": 9.99999e37 if i % 100 == 0 else float(i % 200) * 0.5},
                "WaarnemingMetadata": {
                    "StatuswaardeLijst": ["Ongecontroleerd"],
                    "KwaliteitswaardecodeLijst": ["99" if i % 100 == 0 else "00"],
                },
            }
            for i in range(row_count)
        ]
        doc = {
            "Succesvol": True,
            "WaarnemingenLijst": [
                {
                    "AquoMetadata": {
                        "Compartiment": {"Code": "OW"},
                        "ProcesType": "meting",
                        "Groepering": {"Code": ""},
                        "Grootheid": {"Code": "WATHTE"},
                        "Eenheid": {"Code": "cm"},
                        "Hoedanigheid": {"Code": "NAP"},
                        "WaardeBewerkingsMethode": {"Code": "NVT"},
                        "WaardeBepalingsMethode": {"Code": "other:F007"},
                    },
                    "MetingenLijst": metingen,
                }
            ],
        }
        p = Payload(
            cfg.products[product].coordinates,
            (("LOBH", product),),
            window,
            json.dumps(doc).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: nl_parse(p, cfg)

    if name == "ch_foen":
        from rivretrieve._internal.providers.ch_foen.official_config import config as ch_config
        from rivretrieve._internal.providers.ch_foen.official_parse import parse as ch_parse

        cfg = ch_config()
        product = ProductId("discharge_10min_mean")
        coords = cfg.products[product].coordinates.value
        records = [
            {
                "station": {"no": "2018"},
                "parameterName": coords.parameter,
                "tsName": "10MinMean",
                "unitSymbol": "m3/s",
                "timestamp": (base + timedelta(minutes=10 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "value": float(i % 100) + 1.5,
                "releaseState": "validated",
            }
            for i in range(row_count)
        ]
        doc = {"data": {"water": {"observations": {coords.route: records}}}}
        p = Payload(
            cfg.products[product].coordinates,
            (("2018", product),),
            window,
            json.dumps(doc).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: ch_parse(p, cfg)

    if name == "fr_hubeau":
        from rivretrieve._internal.providers.fr_hubeau.config import config as hb_config
        from rivretrieve._internal.providers.fr_hubeau.parse import interpret_page as hb_interpret

        cfg = hb_config()
        product = ProductId("discharge_daily_mean")
        start_day = datetime(1970, 1, 1)
        data = [
            {
                "code_station": "H010001001",
                "grandeur_hydro_elab": "QmnJ",
                "date_obs_elab": (start_day + timedelta(days=row_count - 1 - i)).strftime("%Y-%m-%d"),
                "resultat_obs_elab": float(i % 500) + 0.5,
                "code_statut": 16,
                "libelle_statut": "Donnée validée",
                "code_qualification": 20,
                "libelle_qualification": "Bonne",
                "code_methode": 0,
                "libelle_methode": "Mesurée",
            }
            for i in range(row_count)
        ]
        doc = {"count": row_count, "next": None, "data": data}
        p = Payload(
            cfg.products[product].coordinates,
            (("H010001001", product),),
            window,
            json.dumps(doc).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: hb_interpret(p, cfg).parsed

    if name == "br_ana_telemetry":
        from rivretrieve._internal.providers.br_ana.config import config as ana_config
        from rivretrieve._internal.providers.br_ana.parse import parse as ana_parse

        cfg = ana_config()
        product = ProductId("discharge_instantaneous")
        items = [
            {
                "codigoestacao": "15400000",
                "Data_Hora_Medicao": (base + timedelta(minutes=15 * (row_count - 1 - i))).strftime("%Y-%m-%d %H:%M:%S"),
                "Vazao_Adotada": f"{50.0 + (i % 100) * 0.1:.2f}",
                "Vazao_Adotada_Status": "1",
            }
            for i in range(row_count)
        ]
        doc = {"status": "OK", "code": 200, "items": items}
        p = Payload(
            cfg.products[product].coordinates,
            (("15400000", product),),
            window,
            json.dumps(doc).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: ana_parse(p, cfg)

    if name == "br_ana_daily":
        from calendar import monthrange

        from rivretrieve._internal.providers.br_ana.config import config as ana_config
        from rivretrieve._internal.providers.br_ana.parse import parse as ana_parse

        cfg = ana_config()
        product = ProductId("discharge_daily_mean_bruto")
        months = max(1, row_count // 60)
        items = []
        year = 1970
        month = 1
        for m_idx in range(months):
            last_day = monthrange(year, month)[1]
            for consistency in ("1", "2"):
                entry: dict[str, object] = {
                    "codigoestacao": "15400000",
                    "Mediadiaria": "1",
                    "Nivel_Consistencia": consistency,
                    "Data_Hora_Dado": f"{year:04d}-{month:02d}-01 00:00:00",
                    "Metodo_Obtencao_Vazoes": "1",
                }
                for day in range(1, 32):
                    if day <= last_day:
                        entry[f"Vazao_{day:02d}"] = f"{100.0 + ((m_idx + day) % 50):.2f}"
                        entry[f"Vazao_{day:02d}_Status"] = consistency
                    else:
                        entry[f"Vazao_{day:02d}"] = None
                        entry[f"Vazao_{day:02d}_Status"] = "0"
                items.append(entry)
            month += 1
            if month > 12:
                month = 1
                year += 1
        doc = {"status": "OK", "code": 200, "items": items}
        p = Payload(
            cfg.products[product].coordinates,
            (("15400000", product),),
            window,
            json.dumps(doc).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: ana_parse(p, cfg)

    if name == "au_bom":
        from rivretrieve._internal.providers.au_bom.config import config as bom_config
        from rivretrieve._internal.providers.au_bom.parse import parse as bom_parse

        cfg = bom_config()
        product = ProductId("discharge_daily_mean_24hr")
        start_day = datetime(1970, 1, 1)
        data = [
            [
                (start_day + timedelta(days=i)).strftime("%Y-%m-%dT00:00:00.000+10:00"),
                float(i % 200) + 0.5,
                10,
                "Good",
            ]
            for i in range(row_count)
        ]
        blocks = [
            {
                "ts_id": "1573010",
                "rows": str(row_count),
                "columns": "Timestamp,Value,Quality Code,Quality Code Name",
                "data": data,
            }
        ]
        p = Payload(
            cfg.products[product].coordinates,
            (("410730", product),),
            window,
            json.dumps(blocks).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: bom_parse(p, cfg)

    if name == "dk_vanda":
        from rivretrieve._internal.providers.dk_vanda.config import config as dk_config
        from rivretrieve._internal.providers.dk_vanda.parse import parse as dk_parse

        cfg = dk_config()
        product = ProductId("stage")
        results = [
            {
                "examinationTypeSc": 25,
                "measurementDateTime": (base + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "result": float(i % 100) * 0.01 + 1.0,
                "resultElevationCorrected": float(i % 100) * 0.01 + 2.0,
            }
            for i in range(row_count)
        ]
        doc = [{"stationId": "1234", "results": results}]
        p = Payload(
            cfg.products[product].coordinates,
            (("1234", product),),
            window,
            json.dumps(doc).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: dk_parse(p, cfg)

    if name == "no_nve":
        from rivretrieve._internal.providers.no_nve.config import config as nve_config
        from rivretrieve._internal.providers.no_nve.parse import parse as nve_parse

        cfg = nve_config()
        product = ProductId("discharge_hourly_mean")
        coords = cfg.products[product].coordinates.value
        observations = [
            {
                "time": (base + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "value": float(i % 150) + 0.25,
                "quality": 3,
                "correction": 0,
            }
            for i in range(row_count)
        ]
        doc = {
            "data": [
                {
                    "stationId": "2.11.0",
                    "parameter": int(coords.parameter),
                    "serieVersionNo": 1,
                    "method": "Mean",
                    "unit": "m³/s",
                    "observationCount": row_count,
                    "observations": observations,
                }
            ]
        }
        p = Payload(
            cfg.products[product].coordinates,
            (("2.11.0", product),),
            window,
            json.dumps(doc).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: nve_parse(p, cfg)

    if name == "ar_ina":
        from rivretrieve._internal.providers.ar_ina.config import ArInaSourceCoordinates
        from rivretrieve._internal.providers.ar_ina.config import config as ina_config
        from rivretrieve._internal.providers.ar_ina.parse import parse as ina_parse

        cfg = ina_config()
        product = ProductId("stage_hourly")
        base_coords = cfg.products[product].coordinates.value
        coords = ArInaSourceCoordinates(
            var_id=base_coords.var_id,
            proc_id=base_coords.proc_id,
            published_series_id=999,
        )
        items = []
        for i in range(row_count):
            t0 = (base + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
            t1 = (base + timedelta(hours=i + 1)).strftime("%Y-%m-%dT%H:%M:%SZ")
            if i % 50 == 0:
                items.append(
                    {
                        "id": None,
                        "series_id": 999,
                        "tipo": "puntual",
                        "timestart": t0,
                        "timeend": t1,
                        "valor": None,
                    }
                )
            else:
                items.append(
                    {
                        "id": i + 1,
                        "series_id": 999,
                        "tipo": "puntual",
                        "timestart": t0,
                        "timeend": t1,
                        "valor": float(i % 100) * 0.05,
                    }
                )
        p = Payload(
            SourceCoordinates(coords),
            (("42", product),),
            window,
            json.dumps(items).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: ina_parse(p, cfg)

    if name == "fr_hydroportail":
        from rivretrieve._internal.providers.fr_hydroportail.config import FrHydroportailSourceCoordinates
        from rivretrieve._internal.providers.fr_hydroportail.config import config as hp_config
        from rivretrieve._internal.providers.fr_hydroportail.parse import parse as hp_parse

        cfg = hp_config()
        product = ProductId("discharge_instantaneous")
        coords = FrHydroportailSourceCoordinates(field="Q", variant="validated")
        data = [
            {
                "t": (base + timedelta(minutes=10 * (row_count - 1 - i))).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "v": float(i % 200) + 1.0,
                "s": 16,
                "q": 20,
                "m": 0,
                "c": 0,
            }
            for i in range(row_count)
        ]
        doc = {
            "timezone": "UTC",
            "series": {
                "code": "H010001001",
                "metric": "Q",
                "title": "Débit instantané - bench",
                "unit": "l",
                "statuses": "validated",
                "data": data,
            },
        }
        p = Payload(
            SourceCoordinates(coords),
            (("H010001001", product),),
            window,
            json.dumps(doc).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: hp_parse(p, cfg)

    if name == "cz_chmi":
        from rivretrieve._internal.providers.cz_chmi.config import CzChmiRequestCoordinates
        from rivretrieve._internal.providers.cz_chmi.config import config as cz_config
        from rivretrieve._internal.providers.cz_chmi.parse import parse_group as cz_parse_group

        cfg = cz_config()
        product = ProductId("discharge_hourly_mean")
        src_coords = cfg.products[product].coordinates.value
        req_coords = CzChmiRequestCoordinates(file_code=src_coords.file_code, ts_con_ids=(src_coords.ts_con_id,))
        values = [
            [(base + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"), float(i % 100) + 0.5] for i in range(row_count)
        ]
        doc = {
            "objID": "010000",
            "tsList": [
                {
                    "tsConID": src_coords.ts_con_id,
                    "unit": "M3_S",
                    "tsData": {
                        "type": "DataCollection",
                        "data": {"header": "DT,VAL", "values": values},
                    },
                }
            ],
        }
        pair_key = ("010000", product)
        p = Payload(
            SourceCoordinates(req_coords),
            (pair_key,),
            window,
            json.dumps(doc).encode("utf-8"),
            origin,
            (),
            acquisition_id=f"bench-{name}",
        )
        return lambda: cz_parse_group(p, {pair_key: p}, cfg)[pair_key]

    raise ValueError(f"Unknown workload: {name!r}")


def _measure_in_process(workloads: list[str], runs: int, row_count: int) -> dict[str, object]:
    results: list[dict[str, object]] = []
    for name in workloads:
        runner = _build_workload_runner(name, row_count)
        sample_result = runner()
        digest = _parsed_series_digest(sample_result)
        row_height = int(sample_result.rows.height)
        del sample_result

        timings_ms: list[float] = []
        for _ in range(runs):
            t0 = time.perf_counter()
            out = runner()
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            timings_ms.append(elapsed_ms)
            del out

        gc.collect()
        tracemalloc.start()
        out = runner()
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        del out

        results.append(
            {
                "workload": name,
                "rows": row_height,
                "wall_ms": round(statistics.median(timings_ms), 2),
                "peak_mib": round(peak_bytes / (1024 * 1024), 2),
                "digest": digest,
            }
        )
    return {"workloads": results}


def _resolve_repo_python(repo_root: Path) -> tuple[str, dict[str, str]]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root / "src")
    venv_python = repo_root / ".venv" / "bin" / "python"
    if venv_python.exists():
        return str(venv_python), env
    return sys.executable, env


def _measure_repo_subprocess(
    repo_root: Path,
    workloads: list[str],
    runs: int,
    row_count: int,
) -> dict[str, object]:
    python_exe, env = _resolve_repo_python(repo_root)
    cmd = [
        python_exe,
        str(Path(__file__).resolve()),
        "--_worker",
        "--runs",
        str(runs),
        "--rows",
        str(row_count),
        "--providers",
        ",".join(workloads),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"Benchmark worker failed for {repo_root}:\n{proc.stderr}")
    return json.loads(proc.stdout)


def _format_table(
    after: dict[str, object],
    before: dict[str, object] | None,
    workloads: list[str],
) -> tuple[str, list[str]]:
    after_rows = {row["workload"]: row for row in after["workloads"]}  # type: ignore[attr-defined]
    before_rows = {row["workload"]: row for row in before["workloads"]} if before else {}  # type: ignore[attr-defined]
    mismatches: list[str] = []
    lines: list[str] = []
    if before is not None:
        lines.append(
            "| Provider | Rows | Baseline (ms) | New (ms) | Speedup | Baseline Peak (MiB) | New Peak (MiB) | Heap Ratio | Equivalence |"
        )
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---|")
        for name in workloads:
            a = after_rows[name]
            b = before_rows[name]
            bw, aw = float(b["wall_ms"]), float(a["wall_ms"])
            bm, am = float(b["peak_mib"]), float(a["peak_mib"])
            speedup = f"{bw / aw:.2f}x" if aw > 0 else "n/a"
            mem_ratio = f"{bm / am:.2f}x" if am > 0 else "n/a"
            a_dig = a["digest"]
            b_dig = b["digest"]
            diff_keys = [k for k in a_dig if a_dig[k] != b_dig.get(k)]
            if diff_keys:
                equiv = f"FAIL ({','.join(diff_keys)})"
                mismatches.append(f"{name}: {','.join(diff_keys)}")
            else:
                equiv = "PASS"
            lines.append(
                f"| `{name}` | {a['rows']} | {bw:.2f} | {aw:.2f} | {speedup} | {bm:.2f} | {am:.2f} | {mem_ratio} | {equiv} |"
            )
    else:
        lines.append("| Provider | Rows | Median Wall (ms) | Peak Python Heap (MiB) |")
        lines.append("|---|---:|---:|---:|")
        for name in workloads:
            a = after_rows[name]
            lines.append(f"| `{name}` | {a['rows']} | {float(a['wall_ms']):.2f} | {float(a['peak_mib']):.2f} |")
    return "\n".join(lines), mismatches


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline-repo", type=Path, default=None)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--rows", type=int, default=20000)
    parser.add_argument("--providers", type=str, default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    workloads = (
        [item.strip() for item in args.providers.split(",") if item.strip()] if args.providers else list(ALL_WORKLOADS)
    )

    if args._worker:
        print(json.dumps(_measure_in_process(workloads, args.runs, args.rows)))
        return

    after = _measure_repo_subprocess(args.repo.resolve(), workloads, args.runs, args.rows)
    before = (
        _measure_repo_subprocess(args.baseline_repo.resolve(), workloads, args.runs, args.rows)
        if args.baseline_repo
        else None
    )
    table, mismatches = _format_table(after, before, workloads)
    if args.json:
        print(json.dumps({"after": after, "before": before, "mismatches": mismatches}, indent=2))
    else:
        print(table)
    if mismatches:
        sys.exit(1)


if __name__ == "__main__":
    main()
