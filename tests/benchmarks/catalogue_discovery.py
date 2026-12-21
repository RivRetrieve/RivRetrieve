"""Reproducible Layer 2 cold-process benchmarks for catalogue discovery and provenance decoupling.

Run from the revision under test::

    uv run --frozen python tests/benchmarks/catalogue_discovery.py
    uv run --frozen python tests/benchmarks/catalogue_discovery.py --baseline-repo /path/to/main

Every timed workload runs in an isolated cold subprocess after ``import rivretrieve``.
Uninstrumented runs measure median wall-clock duration and delta peak RSS across repeated
executions; a separate instrumented run counts Python catalogue file opens and Polars Parquet
read/scan operations (including any ``provenance*`` touches).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path

WORKLOADS: tuple[tuple[str, str, str], ...] = (
    ("providers()", "rr.providers()", "print(json.dumps({}))"),
    ("policy()", "rr.policy()", "print(json.dumps({}))"),
    ("products(provider='ee_est')", "rr.products(provider='ee_est')", "print(json.dumps({}))"),
    ("find(provider='ee_est')", "rr.find(provider='ee_est')", "print(json.dumps({}))"),
    (
        "find(usgs_nwis, 07374000, discharge, P1D)",
        "rr.find(provider='usgs_nwis', station='07374000', quantity='discharge', frequency='P1D')",
        "print(json.dumps({}))",
    ),
    ("find(station='07374000')", "rr.find(station='07374000')", "print(json.dumps({}))"),
    (
        "find+metadata(usgs_nwis, 07374000)",
        "sel = rr.find(provider='usgs_nwis', station='07374000')\nrr.metadata(sel)",
        "print(json.dumps({}))",
    ),
    (
        "find+metadata(usgs_nwis, 07374000, extra=True)",
        "sel = rr.find(provider='usgs_nwis', station='07374000')\nrr.metadata(sel, extra=True)",
        "print(json.dumps({}))",
    ),
    ("metadata_fields()", "rr.metadata_fields()", "print(json.dumps({}))"),
    (
        "find(usgs_nwis, discharge, P1D)",
        "rr.find(provider='usgs_nwis', quantity='discharge', frequency='P1D')",
        "print(json.dumps({}))",
    ),
    (
        "find(discharge, P1D)->series->pick",
        "sel = rr.find(quantity='discharge', frequency='P1D')\n_ = rr.series(sel)\nrr.pick(sel, provider='usgs_nwis', station='07374000')",
        "print(json.dumps({}))",
    ),
    (
        "to_bundle+from_bundle(br_ana, default)",
        (
            "sel = rr.find(provider='br_ana', station='15400000', quantity='discharge', frequency='P1D', statistic='mean')\n"
            "bundle = rr.to_bundle(sel)\n"
            "_ = rr.from_bundle(bundle)"
        ),
        "print(json.dumps({'zip_bytes': len(bundle)}))",
    ),
)

_CHILD_TEMPLATE = """
import json
import resource
import sys
import time
from pathlib import Path

def _peak_rss_mb() -> float:
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return raw / (1024 * 1024)
    return raw / 1024

import rivretrieve as rr

instrumented = {instrumented!r}
py_catalogue_opens = []
polars_catalogue_ops = []
prov_touches = []

if instrumented:
    import polars as pl

    def _is_cat(path_str: str) -> bool:
        return "/catalogue/" in path_str or "\\\\catalogue\\\\" in path_str

    def _audit(event, args):
        if event == "open" and args:
            p = str(args[0])
            if _is_cat(p):
                py_catalogue_opens.append(Path(p).name)
                if Path(p).name.startswith("provenance"):
                    prov_touches.append(p)

    sys.addaudithook(_audit)
    orig_scan = pl.scan_parquet
    orig_read = pl.read_parquet

    def _spy_scan(source, *args, **kwargs):
        p = str(source)
        if _is_cat(p):
            polars_catalogue_ops.append(("scan", Path(p).name))
            if Path(p).name.startswith("provenance"):
                prov_touches.append(p)
        return orig_scan(source, *args, **kwargs)

    def _spy_read(source, *args, **kwargs):
        p = str(source)
        if _is_cat(p):
            polars_catalogue_ops.append(("read", Path(p).name))
            if Path(p).name.startswith("provenance"):
                prov_touches.append(p)
        return orig_read(source, *args, **kwargs)

    pl.scan_parquet = _spy_scan
    pl.read_parquet = _spy_read

rss_before = _peak_rss_mb()
t0 = time.perf_counter()
{body}
wall_ms = (time.perf_counter() - t0) * 1000.0
rss_after = _peak_rss_mb()
delta_rss_mb = max(0.0, rss_after - rss_before)
payload = dict(wall_ms=wall_ms, delta_rss_mb=delta_rss_mb, peak_rss_mb=rss_after)
if instrumented:
    payload["py_catalogue_opens"] = len(py_catalogue_opens)
    payload["polars_catalogue_ops"] = len(polars_catalogue_ops)
    payload["provenance_opens"] = len(prov_touches)
print(json.dumps(payload))
{extra_emit}
"""


def _resolve_repo_python(repo_root: Path) -> tuple[str, dict[str, str]]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root / "src")
    venv_python = repo_root / ".venv" / "bin" / "python"
    if venv_python.exists():
        return str(venv_python), env
    return sys.executable, env


def _run_child(
    python_exe: str, env: dict[str, str], body: str, extra_emit: str, *, instrumented: bool
) -> dict[str, object]:
    script = _CHILD_TEMPLATE.format(instrumented=instrumented, body=body, extra_emit=extra_emit)
    proc = subprocess.run([python_exe, "-c", script], capture_output=True, text=True, check=True, env=env)
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    merged: dict[str, object] = {}
    for line in lines:
        parsed = json.loads(line)
        if isinstance(parsed, dict):
            merged.update(parsed)
    return merged


def _catalogue_disk_bytes(repo_root: Path) -> dict[str, int]:
    providers_dir = repo_root / "src" / "rivretrieve" / "_internal" / "providers"
    manifest_text = (repo_root / "src" / "rivretrieve" / "_internal" / "provider_manifest.py").read_text(
        encoding="utf-8"
    )
    builtin_total = 0
    all_total = 0
    builtin_count = 0
    all_count = 0
    for cat_dir in sorted(providers_dir.glob("*/catalogue")):
        if not cat_dir.is_dir():
            continue
        pid = cat_dir.parent.name
        dir_bytes = sum(f.stat().st_size for f in cat_dir.iterdir() if f.is_file())
        all_total += dir_bytes
        all_count += 1
        if f'"{pid}"' in manifest_text or f"'{pid}'" in manifest_text:
            builtin_total += dir_bytes
            builtin_count += 1
    return {
        "builtin_bytes": builtin_total,
        "all_bytes": all_total,
        "builtin_count": builtin_count,
        "all_count": all_count,
    }


def measure_repo(repo_root: Path, runs: int) -> dict[str, object]:
    """Measure all 11 vision workloads in cold subprocesses against ``repo_root``."""
    python_exe, env = _resolve_repo_python(repo_root)
    workloads_out: list[dict[str, object]] = []
    for label, body, extra_emit in WORKLOADS:
        samples = [_run_child(python_exe, env, body, extra_emit, instrumented=False) for _ in range(runs)]
        opens = _run_child(python_exe, env, body, extra_emit, instrumented=True)
        entry: dict[str, object] = {
            "workload": label,
            "wall_ms": round(statistics.median(float(s["wall_ms"]) for s in samples), 2),  # type: ignore[arg-type]
            "delta_rss_mb": round(statistics.median(float(s["delta_rss_mb"]) for s in samples), 2),  # type: ignore[arg-type]
            "peak_rss_mb": round(statistics.median(float(s["peak_rss_mb"]) for s in samples), 2),  # type: ignore[arg-type]
            "py_catalogue_opens": opens["py_catalogue_opens"],
            "polars_catalogue_ops": opens["polars_catalogue_ops"],
            "provenance_opens": opens["provenance_opens"],
        }
        if "zip_bytes" in samples[0]:
            entry["zip_bytes"] = samples[0]["zip_bytes"]
        workloads_out.append(entry)
    return {
        "repo": str(repo_root),
        "runs": runs,
        "disk": _catalogue_disk_bytes(repo_root),
        "workloads": workloads_out,
    }


def _format_table(after: dict[str, object], before: dict[str, object] | None) -> str:
    after_rows = {row["workload"]: row for row in after["workloads"]}  # type: ignore[attr-defined]
    before_rows = {row["workload"]: row for row in before["workloads"]} if before else {}  # type: ignore[attr-defined]
    lines: list[str] = []
    if before is not None:
        lines.append(
            "| Workload | Baseline wall | New wall | Speedup | Baseline dRSS | New dRSS | dRSS Ratio | Py/Polars cat ops | Prov ops |"
        )
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for label, _, _ in WORKLOADS:
            a = after_rows[label]
            b = before_rows[label]
            bw, aw = float(b["wall_ms"]), float(a["wall_ms"])
            br, ar = float(b["delta_rss_mb"]), float(a["delta_rss_mb"])
            speedup = f"{bw / aw:.1f}x" if aw > 0 else "n/a"
            rss_ratio = f"{br / ar:.1f}x" if ar > 0 else ">100x"
            zip_note = f" (ZIP {a['zip_bytes']} B vs {b.get('zip_bytes')} B)" if "zip_bytes" in a else ""
            lines.append(
                f"| `{label}`{zip_note} | {bw:.1f} ms | {aw:.1f} ms | {speedup} | {br:.1f} MB | {ar:.1f} MB | {rss_ratio} | "
                f"{a['py_catalogue_opens']}/{a['polars_catalogue_ops']} | {a['provenance_opens']} |"
            )
        ad = after["disk"]  # type: ignore[index]
        bd = before["disk"]  # type: ignore[index]
        b_mb = int(bd["builtin_bytes"]) / (1024 * 1024)
        a_mb = int(ad["builtin_bytes"]) / (1024 * 1024)
        reduction = (1.0 - a_mb / b_mb) * 100.0 if b_mb > 0 else 0.0
        lines.append(
            f"| `packaged_catalogue_disk ({ad['builtin_count']} built-in)` | {b_mb:.2f} MB | {a_mb:.2f} MB | {reduction:.1f}% smaller | - | - | - | - | - |"
        )
    else:
        lines.append("| Workload | Wall (ms) | Delta RSS (MB) | Peak RSS (MB) | Py/Polars cat ops | Prov ops |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for label, _, _ in WORKLOADS:
            a = after_rows[label]
            lines.append(
                f"| `{label}` | {float(a['wall_ms']):.1f} | {float(a['delta_rss_mb']):.1f} | "
                f"{float(a['peak_rss_mb']):.1f} | {a['py_catalogue_opens']}/{a['polars_catalogue_ops']} | {a['provenance_opens']} |"
            )
        ad = after["disk"]  # type: ignore[index]
        lines.append(
            f"\nBuilt-in catalogue disk size ({ad['builtin_count']}): {int(ad['builtin_bytes']) / (1024 * 1024):.2f} MB "
            f"({ad['all_count']} total: {int(ad['all_bytes']) / (1024 * 1024):.2f} MB)"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--baseline-repo", type=Path, default=None)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    after = measure_repo(args.repo.resolve(), args.runs)
    before = measure_repo(args.baseline_repo.resolve(), args.runs) if args.baseline_repo else None
    if args.json:
        print(json.dumps({"after": after, "before": before}, indent=2))
    else:
        print(_format_table(after, before))


if __name__ == "__main__":
    main()
