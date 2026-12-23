"""Step 1 Layer 1 invariants for lazy declarations, pushdown, and decoupled provenance."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import FrozenInstanceError, replace
from importlib.resources import files
from pathlib import Path

import polars.testing as pl_testing
import pytest

import rivretrieve as rr
from rivretrieve._internal.discovery import _selection_routes
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.selection import _is_lazy_field, _series_frame
from rivretrieve._internal.source_series import InventoryCompleteness, InventorySnapshot

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


def test_selection_exposes_provenance_sha256_and_lazy_properties() -> None:
    sel = rr.find(provider="br_ana", station="15400000", quantity="discharge", frequency="P1D", statistic="mean")
    assert not hasattr(sel, "acquisition_provenance")
    prov_bytes = (
        files("rivretrieve._internal.providers").joinpath("br_ana", "catalogue", "provenance.json").read_bytes()
    )
    expected_sha = hashlib.sha256(prov_bytes).hexdigest()
    assert sel.catalogue_provenance_sha256 == {"br_ana": expected_sha}

    assert _is_lazy_field(sel, "known_series")
    assert _is_lazy_field(sel, "inventories")
    assert _is_lazy_field(sel, "locations")

    series_frame = rr.series(sel)
    assert series_frame.height == 2
    assert _is_lazy_field(sel, "known_series")
    assert _is_lazy_field(sel, "inventories")

    with pytest.raises(FrozenInstanceError):
        sel.known_series = ()  # type: ignore[misc]

    complete = InventorySnapshot(
        snapshot_id="test-complete",
        scope=sel.scope,
        members=tuple(item.series_id for item in sel.series),
        completeness=InventoryCompleteness.COMPLETE,
        access="test",
        origin="response",
        evidence=("test",),
    )
    replaced = replace(sel, inventories=(complete,))
    assert replaced.inventories == (complete,)


def test_find_unfiltered_provider_retains_all_stations_in_locations() -> None:
    sel = rr.find(provider="ee_est")
    assert sel.locations
    ee_cat = Path(str(files("rivretrieve._internal.providers").joinpath("ee_est", "catalogue")))
    import polars as pl

    all_stations = pl.read_parquet(ee_cat / "stations.parquet")["station_id"].to_list()
    assert {loc.station_id for loc in sel.locations} == set(all_stations)


def test_narrowed_pushdown_prunes_unmatched_facts_and_stations() -> None:
    sel = rr.find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D")
    assert {item.product_id for item in sel.known_series} == {"discharge_daily_mean"}
    assert {loc.station_id for loc in sel.locations} == {"07374000"}
    pl_testing.assert_frame_equal(
        rr.series(sel),
        _series_frame(sel.known_series, sel.scope, sel.inventories),
    )


def test_find_by_series_id_on_product_wide_and_station_scoped_providers() -> None:
    ana = rr.find(provider="br_ana", station="15400000", quantity="discharge", frequency="P1D", variant="consistido")
    ana_sid = ana.series[0].series_id
    found_ana = rr.find(series_id=ana_sid)
    assert [item.series_id for item in found_ana.series] == [ana_sid]

    usgs = rr.find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D", statistic="mean")
    usgs_sid = usgs.series[0].series_id
    found_usgs = rr.find(series_id=usgs_sid)
    assert [item.series_id for item in found_usgs.series] == [usgs_sid]


def test_unresolved_explicit_variant_retains_physical_coordinate_routes() -> None:
    with pytest.warns(RuntimeWarning, match="cannot settle"):
        sel = rr.find(provider="br_ana", station="15400000", quantity="discharge", frequency="P1D", variant="unseen")
    assert sel.series == ()
    routes = _selection_routes(sel)
    assert "br_ana" in routes
    assert len(routes["br_ana"]) == 2


@pytest.mark.parametrize("provider_id", ["au_bom", "br_ana", "ch_foen", "cz_chmi", "no_nve", "uk_nrfa", "usgs_nwis"])
def test_polars_series_frame_matches_object_materialized_frame(provider_id: str) -> None:
    station = {
        "au_bom": "001101A",
        "br_ana": "15400000",
        "ch_foen": "2135",
        "cz_chmi": "0-203-1-000400",
        "no_nve": "1.46.0",
        "uk_nrfa": "39001",
        "usgs_nwis": "07374000",
    }[provider_id]
    sel = rr.find(provider=provider_id, station=station)
    fast = rr.series(sel)
    slow = _series_frame(sel.known_series, sel.scope, sel.inventories)
    pl_testing.assert_frame_equal(fast, slow)


def test_provenance_api_and_v6_bundle_with_opt_in_provenance(monkeypatch: pytest.MonkeyPatch) -> None:
    from io import BytesIO
    from zipfile import ZipFile

    from rivretrieve._internal.catalogues.evidence import CatalogueEvidence
    from rivretrieve._internal.registry import UnknownProviderError
    from rivretrieve._internal.selection import StationLocation, _Selection
    from rivretrieve._internal.source_series import SeriesScope

    ev = rr.provenance("br_ana")
    assert isinstance(ev, CatalogueEvidence)
    assert ev.header.provider_id == "br_ana"

    with pytest.raises(UnknownProviderError):
        rr.provenance("not_a_provider")

    sel = rr.find(provider="br_ana", station="15400000", quantity="discharge", frequency="P1D", statistic="mean")
    default_bundle = rr.to_bundle(sel)
    assert len(default_bundle) < 20_000
    with ZipFile(BytesIO(default_bundle)) as zf:
        names = set(zf.namelist())
        assert {
            "manifest.json",
            "physical_facts.parquet",
            "series.parquet",
            "inventories.parquet",
            "locations.parquet",
        }.issubset(names)
        assert not any(n.startswith("provenance/") for n in names)
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["version"] == 6
    assert rr.bundle_provenance(default_bundle) == {}

    archival_bundle = rr.to_bundle(sel, include_provenance=True)
    with ZipFile(BytesIO(archival_bundle)) as zf:
        prov_entries = [n for n in zf.namelist() if n.startswith("provenance/br_ana/")]
        assert len(prov_entries) == 6
    extracted = rr.bundle_provenance(archival_bundle)
    assert list(extracted) == ["br_ana"]
    assert extracted["br_ana"].header == ev.header
    for table_name in ("facts", "acquisitions", "bindings", "binding_facts", "external_inputs"):
        pl_testing.assert_frame_equal(getattr(extracted["br_ana"], table_name), getattr(ev, table_name))

    from rivretrieve._internal.catalogues import evidence_encoding

    def _forbid_decode(*args, **kwargs):
        raise AssertionError("from_bundle must not decode archival provenance")

    monkeypatch.setattr(evidence_encoding, "parse_catalogue_evidence", _forbid_decode)
    restored = rr.from_bundle(archival_bundle)
    assert restored == sel

    synthetic = _Selection(
        scope=SeriesScope(provider_ids=("synthetic",), station_ids=("s1",)),
        locations=(StationLocation("synthetic", "s1", None, None, "unknown"),),
    )
    with pytest.raises(Exception, match="(?i)provenance"):
        rr.to_bundle(synthetic, include_provenance=True)

    with pytest.raises(TypeError, match="include_provenance"):
        rr.to_bundle(sel, include_provenance="yes")  # type: ignore[arg-type]


def _copy_catalogue_without(
    provider_id: str,
    dst_dir: Path,
    *,
    keep: set[str] | None = None,
    drop_prefixes: tuple[str, ...] = (),
    drop_names: set[str] = frozenset(),
) -> Path:
    src_dir = Path(str(files("rivretrieve._internal.providers").joinpath(provider_id, "catalogue")))
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in src_dir.iterdir():
        if not item.is_file():
            continue
        if keep is not None and item.name not in keep:
            continue
        if any(item.name.startswith(prefix) for prefix in drop_prefixes):
            continue
        if item.name in drop_names:
            continue
        shutil.copy2(item, dst_dir / item.name)
    return dst_dir


def _run_cold_subprocess(script: str, env_overrides: dict[str, str] | None = None) -> dict[str, object]:
    import os
    import subprocess
    import sys

    env = dict(os.environ)
    if env_overrides:
        env.update(env_overrides)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert proc.returncode == 0, f"Subprocess failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(proc.stdout.strip())


def _patch_provider_catalogue_store(monkeypatch: pytest.MonkeyPatch, provider_id: str, store: object) -> None:
    from rivretrieve._internal.discovery import _ensure_default_providers_registered, _registry

    _ensure_default_providers_registered()
    record = _registry._providers[provider_id]
    new_handle = replace(record.handle, _catalogue_store=store)  # type: ignore[arg-type]
    new_record = replace(record, catalogue_store=store, handle=new_handle)  # type: ignore[arg-type]
    monkeypatch.setitem(_registry._providers, provider_id, new_record)


def test_zero_catalogue_load_and_lazy_imports_subprocess(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    script = """
import json
import sys

opened_catalogue = []
def _audit(event, args):
    if event == "open" and args:
        path = str(args[0])
        if "/catalogue/" in path or "\\\\catalogue\\\\" in path:
            opened_catalogue.append(path)

sys.addaudithook(_audit)

import rivretrieve as rr
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS

heavy_forbidden = sorted(
    m for m in ("scipy", "matplotlib", "folium", "rdflib", "xarray")
    if m in sys.modules
)
provider_submodules = sorted(
    m for m in sys.modules
    if m.startswith("rivretrieve._internal.providers.")
    and m.endswith((".fetch", ".parse", ".config", ".bulk", ".declaration", ".stage"))
)
imports_after_import = {
    "heavy": heavy_forbidden,
    "provider_submodules": provider_submodules,
    "opens_after_import": list(opened_catalogue),
}

_ = rr.providers()
_ = rr.policy()
_ = rr.cache_status("ca_eccc")
try:
    rr.audit_cache("ca_eccc")
except Exception as exc:
    audit_err = type(exc).__name__
else:
    audit_err = None
_ = rr.clear_cache("ca_eccc")
_ = rr.recover_cache("ca_eccc")
try:
    rr.download("br_ana")
except Exception as exc:
    download_err = type(exc).__name__
else:
    download_err = None

provider_submodules_after_ops = sorted(
    m for m in sys.modules
    if m.startswith("rivretrieve._internal.providers.")
    and m.endswith((".fetch", ".parse", ".bulk"))
)
print(json.dumps({
    **imports_after_import,
    "opens_after_zero_load_ops": list(opened_catalogue),
    "provider_submodules_after_ops": provider_submodules_after_ops,
    "audit_err": audit_err,
    "download_err": download_err,
    "builtin_count": len(BUILTIN_PROVIDER_IDS),
}))
"""
    data = _run_cold_subprocess(script, env_overrides={"RIVRETRIEVE_CACHE_DIR": str(cache_dir)})
    assert data["heavy"] == []
    assert data["provider_submodules"] == []
    assert data["opens_after_import"] == []
    assert data["opens_after_zero_load_ops"] == []
    assert data["provider_submodules_after_ops"] == []
    assert data["audit_err"] == "ObservationStoreRefusedError"
    assert data["download_err"] == "BulkOperationsUnavailableError"
    assert data["builtin_count"] == 43


def test_products_opens_only_products_parquet(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import polars as pl

    from rivretrieve._internal.catalogues.store import DiskCatalogueStore

    isolated_cat = _copy_catalogue_without("ee_est", tmp_path / "ee_cat", keep={"products.parquet"})
    _patch_provider_catalogue_store(monkeypatch, "ee_est", DiskCatalogueStore("ee_est", isolated_cat))

    scan_calls: list[str] = []
    read_calls: list[str] = []
    orig_scan = pl.scan_parquet
    orig_read = pl.read_parquet

    def _spy_scan(source, *args, **kwargs):
        scan_calls.append(Path(str(source)).name)
        return orig_scan(source, *args, **kwargs)

    def _spy_read(source, *args, **kwargs):
        read_calls.append(Path(str(source)).name)
        return orig_read(source, *args, **kwargs)

    monkeypatch.setattr(pl, "scan_parquet", _spy_scan)
    monkeypatch.setattr(pl, "read_parquet", _spy_read)

    prods = rr.products("ee_est")
    assert len(prods) > 0
    assert scan_calls == []
    assert read_calls == ["products.parquet"]


def test_find_single_provider_ignores_provenance_and_metadata_and_stays_lazy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import polars as pl

    from rivretrieve._internal.catalogues.store import DiskCatalogueStore

    isolated_cat = _copy_catalogue_without(
        "usgs_nwis",
        tmp_path / "usgs_cat",
        drop_prefixes=("provenance",),
        drop_names={"station_metadata.parquet", "croissant.json"},
    )
    _patch_provider_catalogue_store(monkeypatch, "usgs_nwis", DiskCatalogueStore("usgs_nwis", isolated_cat))

    scan_paths: list[Path] = []
    orig_scan = pl.scan_parquet

    def _spy_scan(source, *args, **kwargs):
        scan_paths.append(Path(str(source)))
        return orig_scan(source, *args, **kwargs)

    monkeypatch.setattr(pl, "scan_parquet", _spy_scan)

    sel = rr.find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D")
    assert bool(sel)
    assert scan_paths
    assert all(p.is_relative_to(isolated_cat) for p in scan_paths)
    assert all(p.name != "station_metadata.parquet" for p in scan_paths)
    assert all(not p.name.startswith("provenance") for p in scan_paths)

    prov_bytes = (
        files("rivretrieve._internal.providers").joinpath("usgs_nwis", "catalogue", "provenance.json").read_bytes()
    )
    assert sel.catalogue_provenance_sha256 == {"usgs_nwis": hashlib.sha256(prov_bytes).hexdigest()}

    assert _is_lazy_field(sel, "known_series")
    assert _is_lazy_field(sel, "inventories")
    assert _is_lazy_field(sel, "locations")

    series_df = rr.series(sel)
    assert series_df.height >= 1
    assert set(series_df["quantity"]) == {"discharge"}
    assert _is_lazy_field(sel, "known_series")
    assert _is_lazy_field(sel, "inventories")

    # On-demand hydration still works cleanly and retains no unmatched stage rows.
    assert len(sel.known_series) == series_df.height
    assert all(f.quantity.value == "discharge" for s in sel.known_series for f in s.facts)
    assert len(sel.locations) == 1


def test_cross_provider_physical_facts_prunes_non_matching_providers() -> None:
    script = """
import json
from pathlib import Path
import polars as pl
import rivretrieve as rr

scanned = []
read_files = []
orig_scan = pl.scan_parquet
orig_read = pl.read_parquet

def _spy_scan(source, *args, **kwargs):
    p = Path(str(source))
    scanned.append((p.parent.parent.name, p.name))
    return orig_scan(source, *args, **kwargs)

def _spy_read(source, *args, **kwargs):
    p = Path(str(source))
    read_files.append((p.parent.parent.name, p.name))
    return orig_read(source, *args, **kwargs)

pl.scan_parquet = _spy_scan
pl.read_parquet = _spy_read

opened = []
import sys
def _audit(event, args):
    if event == "open" and args:
        s = str(args[0])
        if "provenance" in Path(s).name and "catalogue" in s:
            opened.append(s)
sys.addaudithook(_audit)

sel = rr.find(quantity="temperature")
print(json.dumps({
    "providers": sorted(rr.series(sel)["provider_id"].unique().to_list()),
    "scanned": scanned,
    "read_files": read_files,
    "prov_opened": opened,
}))
"""
    data = _run_cold_subprocess(script)
    matching_providers = set(data["providers"])
    assert 0 < len(matching_providers) < len(BUILTIN_PROVIDER_IDS)
    assert data["prov_opened"] == []

    # Providers without matching physical_facts must NOT scan source_series/stations/station_products.
    heavy_scans_by_non_matching = [
        (pid, name)
        for pid, name in data["scanned"]
        if pid not in matching_providers
        and name in {"source_series.parquet", "station_products.parquet", "stations.parquet"}
    ]
    assert heavy_scans_by_non_matching == []


def test_metadata_pushes_station_id_into_scan_parquet(monkeypatch: pytest.MonkeyPatch) -> None:
    import polars as pl

    sel = rr.find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D")
    scan_sources: list[str] = []
    read_sources: list[str] = []
    orig_scan = pl.scan_parquet
    orig_read = pl.read_parquet

    def _spy_scan(source, *args, **kwargs):
        scan_sources.append(Path(str(source)).name)
        return orig_scan(source, *args, **kwargs)

    def _spy_read(source, *args, **kwargs):
        read_sources.append(Path(str(source)).name)
        return orig_read(source, *args, **kwargs)

    monkeypatch.setattr(pl, "scan_parquet", _spy_scan)
    monkeypatch.setattr(pl, "read_parquet", _spy_read)

    meta = rr.metadata(sel)
    assert meta.height == 1
    assert meta["station_id"].to_list() == ["07374000"]
    assert "station_metadata.parquet" in scan_sources
    assert "station_metadata.parquet" not in read_sources


def test_fetch_opens_zero_provenance_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from datetime import UTC, datetime

    import polars as pl

    from rivretrieve._internal import discovery
    from rivretrieve._internal.catalogues import evidence_encoding
    from rivretrieve._internal.catalogues.store import DiskCatalogueStore
    from rivretrieve._internal.observations import ObservationProvenance
    from rivretrieve._internal.transport import TransportResponse

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    isolated_cat = _copy_catalogue_without(
        "usgs_nwis",
        tmp_path / "usgs_cat_no_prov",
        drop_prefixes=("provenance",),
    )
    _patch_provider_catalogue_store(monkeypatch, "usgs_nwis", DiskCatalogueStore("usgs_nwis", isolated_cat))

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def send(self, request) -> TransportResponse:
            return TransportResponse(
                content=b'{"type": "FeatureCollection", "features": []}',
                status_code=200,
                retrieved_at=datetime(2020, 1, 2, tzinfo=UTC),
                content_type="application/json",
                url=request.url,
                request_parameters={},
            )

        def close(self) -> None:
            pass

    monkeypatch.setattr(discovery, "HttpClient", _StubClient)

    def _forbid_provenance(*args, **kwargs):
        raise AssertionError("fetch must not parse provenance during normal execution")

    monkeypatch.setattr(evidence_encoding, "parse_catalogue_evidence", _forbid_provenance)

    sel = rr.find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D")
    prov_bytes = (
        files("rivretrieve._internal.providers").joinpath("usgs_nwis", "catalogue", "provenance.json").read_bytes()
    )
    expected_sha = hashlib.sha256(prov_bytes).hexdigest()

    scanned: list[Path] = []
    read_files: list[Path] = []
    orig_scan = pl.scan_parquet
    orig_read = pl.read_parquet
    monkeypatch.setattr(
        pl, "scan_parquet", lambda src, *a, **kw: (scanned.append(Path(str(src))), orig_scan(src, *a, **kw))[1]
    )
    monkeypatch.setattr(
        pl, "read_parquet", lambda src, *a, **kw: (read_files.append(Path(str(src))), orig_read(src, *a, **kw))[1]
    )

    opened_during_fetch: list[str] = []
    import sys

    orig_hooks_len = None

    def _audit(event: str, args: tuple[object, ...]) -> None:
        if event == "open" and args and orig_hooks_len is not None:
            opened_during_fetch.append(str(args[0]))

    sys.addaudithook(_audit)
    orig_hooks_len = 0
    picked = rr.pick(sel, series_id=sel.known_series[0].series_id)
    res = rr.fetch(
        picked,
        start="2020-01-01",
        end="2020-01-01",
        cache="bypass",
        on_issue="ignore",
    )
    orig_hooks_len = None
    assert not any("provenance" in Path(p).name and "catalogue" in p for p in opened_during_fetch)
    assert not any(
        "/catalogue/" in p and "/usgs_nwis/" not in p and "usgs_cat_no_prov" not in p for p in opened_during_fetch
    )
    assert all(not p.name.startswith("provenance") for p in (*scanned, *read_files))
    assert all(
        not p.is_relative_to(Path(str(files("rivretrieve._internal.providers")))) for p in (*scanned, *read_files)
    )
    assert isinstance(res.provenance, ObservationProvenance)
    assert res.provenance.catalogue_provenance_sha256 == expected_sha
    assert res.provenance.license is not None
    assert res.provenance.citation is not None
    assert rr.bundle_provenance(rr.to_bundle(res)) == {}


def test_bundle_provenance_fails_explicitly_on_missing_or_corrupt_entries() -> None:
    from io import BytesIO
    from zipfile import ZipFile

    sel = rr.find(provider="br_ana", station="15400000", quantity="discharge", frequency="P1D", statistic="mean")
    default_bundle = rr.to_bundle(sel)
    assert rr.bundle_provenance(default_bundle) == {}

    archival_bundle = rr.to_bundle(sel, include_provenance=True)

    # Remove an archival provenance file while keeping manifest["provenance_files"] -> explicit error.
    buf_missing = BytesIO()
    with ZipFile(BytesIO(archival_bundle), "r") as zin, ZipFile(buf_missing, "w") as zout:
        for info in zin.infolist():
            if info.filename != "provenance/br_ana/provenance_facts.parquet":
                zout.writestr(info, zin.read(info.filename))
    with pytest.raises(ValueError, match="(?i)provenance"):
        rr.bundle_provenance(buf_missing.getvalue())

    # Corrupt provenance.json bytes inside the zip -> SHA/parse failure.
    buf = BytesIO()
    with ZipFile(BytesIO(archival_bundle), "r") as zin, ZipFile(buf, "w") as zout:
        for info in zin.infolist():
            payload = zin.read(info.filename)
            if info.filename == "provenance/br_ana/provenance.json":
                payload = b"{corrupt"
            zout.writestr(info, payload)
    with pytest.raises(ValueError):
        rr.bundle_provenance(buf.getvalue())

    # Valid JSON but SHA mismatch against manifest["provenance_files"].
    buf2 = BytesIO()
    with ZipFile(BytesIO(archival_bundle), "r") as zin, ZipFile(buf2, "w") as zout:
        for info in zin.infolist():
            payload = zin.read(info.filename)
            if info.filename == "provenance/br_ana/provenance.json":
                doc = json.loads(payload.decode("utf-8"))
                doc["notes"] = list(doc.get("notes", ())) + ["tampered"]
                payload = json.dumps(doc).encode("utf-8")
            zout.writestr(info, payload)
    with pytest.raises(ValueError, match="(?i)sha256|checksum|mismatch|corrupt"):
        rr.bundle_provenance(buf2.getvalue())


def test_all_packaged_catalogues_v3_and_terms_parity() -> None:
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
    from rivretrieve._internal.catalogues.terms import verified_catalogue_terms

    provider_dirs = list(BUILTIN_PROVIDER_IDS)
    assert len(provider_dirs) == 43

    providers_traversable = files("rivretrieve._internal.providers")
    for pid in provider_dirs:
        cat_dir = Path(str(providers_traversable.joinpath(pid, "catalogue")))
        assert cat_dir.is_dir(), f"Missing catalogue dir for {pid}"
        assert not (cat_dir / "source_series.json").exists(), f"Legacy source_series.json still exists for {pid}"
        assert (cat_dir / "physical_facts.parquet").is_file(), f"Missing physical_facts.parquet for {pid}"
        assert (cat_dir / "source_series.parquet").is_file(), f"Missing source_series.parquet for {pid}"

        fmt = json.loads((cat_dir / "format.json").read_text(encoding="utf-8"))
        assert fmt["catalogue_format_version"] == 4, f"Unexpected format version for {pid}: {fmt}"
        assert (cat_dir / "metadata_fields.json").is_file(), f"Missing metadata_fields.json for {pid}"
        expected_sha = hashlib.sha256((cat_dir / "provenance.json").read_bytes()).hexdigest()
        assert fmt["provenance_sha256"] == expected_sha, f"provenance_sha256 mismatch for {pid}"

        artifact = load_packaged_catalogue_artifact(cat_dir, on_issue="raise")
        assert artifact.provider_info["provider_id"] == pid
        assert artifact.provenance_sha256 == expected_sha

        provider_json = json.loads((cat_dir / "provider.json").read_text(encoding="utf-8"))
        terms = verified_catalogue_terms(artifact.acquisition_provenance)
        assert provider_json.get("license") == terms.get("license"), f"license parity mismatch for {pid}"
        assert provider_json.get("citation") == terms.get("citation"), f"citation parity mismatch for {pid}"

    for pid in BUILTIN_PROVIDER_IDS:
        ev = rr.provenance(pid)
        assert ev.header.provider_id == pid


def test_load_packaged_catalogue_artifact_rejects_provenance_sha256_mismatch(tmp_path: Path) -> None:
    from rivretrieve._internal.catalogues.artifact import (
        CorruptCatalogArtifactError,
        load_packaged_catalogue_artifact,
    )

    cat_dir = _copy_catalogue_without("ee_est", tmp_path / "ee_cat_bad_sha")
    fmt_path = cat_dir / "format.json"
    fmt = json.loads(fmt_path.read_text(encoding="utf-8"))
    fmt["provenance_sha256"] = "0" * 64
    fmt_path.write_text(json.dumps(fmt), encoding="utf-8")

    with pytest.raises(CorruptCatalogArtifactError, match="provenance_sha256"):
        load_packaged_catalogue_artifact(cat_dir, on_issue="raise")


def test_result_bundle_include_provenance_records_sha_and_rejects_tampering() -> None:
    from datetime import UTC, datetime
    from io import BytesIO
    from zipfile import ZipFile

    import polars as pl

    from rivretrieve._internal.engine import WindowEndpoint
    from rivretrieve._internal.observations import (
        ObservationDataSchema,
        ObservationProvenance,
        ObservationResult,
        Receipts,
    )
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.source_series import SeriesScope

    result = ObservationResult(
        data=pl.DataFrame(schema=ObservationDataSchema.polars_schema),
        provenance=ObservationProvenance(
            source="live",
            provider_id=ProviderId("br_ana"),
            requested_at=datetime(2026, 1, 1, tzinfo=UTC),
            catalogue_provenance_sha256=None,
        ),
        issues=(),
        receipts=Receipts(provider_id=ProviderId("br_ana"), entries=()),
        source_series=(),
        inventories=(),
        outcomes=(),
        scope=SeriesScope(provider_ids=("br_ana",), station_ids=("15400000",)),
        request_start=WindowEndpoint.from_datetime(datetime(2026, 1, 1)),
        request_end=WindowEndpoint.from_datetime(datetime(2026, 1, 2)),
    )
    archival = rr.to_bundle(result, include_provenance=True)
    with ZipFile(BytesIO(archival), "r") as zin:
        manifest = json.loads(zin.read("manifest.json"))
        assert manifest["provenance"]["catalogue_provenance_sha256"] is not None

    extracted = rr.bundle_provenance(archival)
    assert list(extracted) == ["br_ana"]

    # Tampering provenance.json with valid JSON must still be caught via SHA-256 check.
    buf_json = BytesIO()
    with ZipFile(BytesIO(archival), "r") as zin, ZipFile(buf_json, "w") as zout:
        for info in zin.infolist():
            payload = zin.read(info.filename)
            if info.filename == "provenance/br_ana/provenance.json":
                doc = json.loads(payload.decode("utf-8"))
                doc["notes"] = list(doc.get("notes", ())) + ["tampered"]
                payload = json.dumps(doc).encode("utf-8")
            zout.writestr(info, payload)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        rr.bundle_provenance(buf_json.getvalue())

    # Tampering provenance_facts.parquet must be caught by table digest check.
    buf_pq = BytesIO()
    with ZipFile(BytesIO(archival), "r") as zin, ZipFile(buf_pq, "w") as zout:
        for info in zin.infolist():
            payload = zin.read(info.filename)
            if info.filename == "provenance/br_ana/provenance_facts.parquet":
                payload = b"PAR1tampered"
            zout.writestr(info, payload)
    with pytest.raises(ValueError, match="digest or byte count mismatch"):
        rr.bundle_provenance(buf_pq.getvalue())

    # Retired v5 bundles must be refused by bundle_provenance as well as from_bundle.
    buf_v5 = BytesIO()
    with ZipFile(BytesIO(archival), "r") as zin, ZipFile(buf_v5, "w") as zout:
        for info in zin.infolist():
            payload = zin.read(info.filename)
            if info.filename == "manifest.json":
                doc = json.loads(payload.decode("utf-8"))
                doc["version"] = 5
                payload = json.dumps(doc).encode("utf-8")
            zout.writestr(info, payload)
    with pytest.raises(ValueError, match="version"):
        rr.bundle_provenance(buf_v5.getvalue())


def test_catalogue_content_without_build_identity_strips_format_and_provenance_digests() -> None:
    from tests._catalogue import catalogue_content_without_build_identity

    raw = (
        Path(str(files("rivretrieve._internal.providers").joinpath("ar_ina", "catalogue"))) / "croissant.json"
    ).read_bytes()
    doc = json.loads(raw)
    rebuilt = json.loads(raw)
    for dist in rebuilt["distribution"]:
        if dist["@id"] in {"provenance.json", "format.json"} or dist["@id"].endswith(".parquet"):
            dist["sha256"] = "0" * 64
            dist["contentSize"] = "999 B"
    assert catalogue_content_without_build_identity("croissant.json", json.dumps(doc).encode()) == (
        catalogue_content_without_build_identity("croissant.json", json.dumps(rebuilt).encode())
    )

    changed_provider = json.loads(raw)
    for dist in changed_provider["distribution"]:
        if dist["@id"] == "provider.json":
            dist["sha256"] = "f" * 64
    assert catalogue_content_without_build_identity("croissant.json", json.dumps(doc).encode()) != (
        catalogue_content_without_build_identity("croissant.json", json.dumps(changed_provider).encode())
    )

    for field, mutated_value in (
        ("@id", "renamed_source_series.parquet"),
        ("contentUrl", "other_source_series.parquet"),
        ("encodingFormat", "application/json"),
    ):
        changed_parquet_meta = json.loads(raw)
        for dist in changed_parquet_meta["distribution"]:
            if dist["@id"] == "source_series.parquet":
                dist[field] = mutated_value
        assert catalogue_content_without_build_identity("croissant.json", json.dumps(doc).encode()) != (
            catalogue_content_without_build_identity("croissant.json", json.dumps(changed_parquet_meta).encode())
        )


def test_catalogue_certification_helpers_compare_parquet_frames_and_verify_own_croissant_digests(
    tmp_path: Path,
) -> None:
    import polars as pl

    from tests._catalogue import assert_catalogue_file_equivalent, verify_croissant_distribution_digests

    committed_dir = Path(str(files("rivretrieve._internal.providers").joinpath("ar_ina", "catalogue")))
    committed_parquet = committed_dir / "source_series.parquet"
    rebuilt_parquet = tmp_path / "source_series.parquet"
    frame = pl.read_parquet(committed_parquet)
    assert frame.height > 1
    frame.write_parquet(rebuilt_parquet, compression="uncompressed")
    assert rebuilt_parquet.read_bytes() != committed_parquet.read_bytes()
    assert_catalogue_file_equivalent("source_series.parquet", rebuilt_parquet, committed_parquet)

    reordered_cols = tmp_path / "reordered_cols.parquet"
    frame.select(list(reversed(frame.columns))).write_parquet(reordered_cols)
    with pytest.raises(AssertionError):
        assert_catalogue_file_equivalent("source_series.parquet", reordered_cols, committed_parquet)

    reordered_rows = tmp_path / "reordered_rows.parquet"
    frame.reverse().write_parquet(reordered_rows)
    with pytest.raises(AssertionError):
        assert_catalogue_file_equivalent("source_series.parquet", reordered_rows, committed_parquet)

    changed_value = tmp_path / "changed_value.parquet"
    first_col = frame.columns[0]
    frame.with_columns(pl.lit("mutated-value").alias(first_col)).write_parquet(changed_value)
    with pytest.raises(AssertionError):
        assert_catalogue_file_equivalent("source_series.parquet", changed_value, committed_parquet)

    changed_dtype = tmp_path / "changed_dtype.parquet"
    pl.DataFrame({"val": pl.Series([1.0], dtype=pl.Float64)}).write_parquet(tmp_path / "f64.parquet")
    pl.DataFrame({"val": pl.Series([1.0], dtype=pl.Float32)}).write_parquet(changed_dtype)
    with pytest.raises(AssertionError):
        assert_catalogue_file_equivalent("val.parquet", changed_dtype, tmp_path / "f64.parquet")

    verify_croissant_distribution_digests(committed_dir)

    copied_dir = tmp_path / "copied_catalogue"
    shutil.copytree(committed_dir, copied_dir)
    frame.write_parquet(copied_dir / "source_series.parquet", compression="uncompressed")
    with pytest.raises(AssertionError):
        verify_croissant_distribution_digests(copied_dir)


def test_assert_catalogue_file_equivalent_scopes_float_tolerance_to_designated_columns(tmp_path: Path) -> None:
    import math

    import polars as pl

    from rivretrieve._internal.catalogues.native import PYPROJ_COORDINATE_ABS_TOL
    from tests._catalogue import assert_catalogue_file_equivalent

    committed = pl.DataFrame(
        {
            "provider_id": ["ee_est", "ee_est"],
            "station_id": ["s1", "s2"],
            "latitude": [59.123456789012, None],
            "longitude": [24.987654321098, None],
            "crs": ["EPSG:4326", "unknown"],
            "other_float": [1.0, 2.0],
        }
    )
    committed_path = tmp_path / "committed.parquet"
    committed.write_parquet(committed_path)

    within = committed.with_columns(
        pl.when(pl.col("station_id") == "s1")
        .then(pl.col("latitude") + 1.4e-14)
        .otherwise(pl.col("latitude"))
        .alias("latitude"),
        pl.when(pl.col("station_id") == "s1")
        .then(pl.col("longitude") - 1.4e-14)
        .otherwise(pl.col("longitude"))
        .alias("longitude"),
    )
    within_path = tmp_path / "within.parquet"
    within.write_parquet(within_path)

    assert_catalogue_file_equivalent(
        "stations.parquet",
        within_path,
        committed_path,
        approx_float_columns=("latitude", "longitude"),
        abs_tol=PYPROJ_COORDINATE_ABS_TOL,
    )
    with pytest.raises(AssertionError):
        assert_catalogue_file_equivalent("stations.parquet", within_path, committed_path)

    beyond = committed.with_columns(
        pl.when(pl.col("station_id") == "s1")
        .then(pl.col("latitude") + 2e-12)
        .otherwise(pl.col("latitude"))
        .alias("latitude")
    )
    beyond_path = tmp_path / "beyond.parquet"
    beyond.write_parquet(beyond_path)
    with pytest.raises(AssertionError):
        assert_catalogue_file_equivalent(
            "stations.parquet",
            beyond_path,
            committed_path,
            approx_float_columns=("latitude", "longitude"),
            abs_tol=PYPROJ_COORDINATE_ABS_TOL,
        )

    other_ulp = committed.with_columns(
        pl.when(pl.col("station_id") == "s1")
        .then(math.nextafter(1.0, math.inf))
        .otherwise(pl.col("other_float"))
        .alias("other_float")
    )
    other_ulp_path = tmp_path / "other_ulp.parquet"
    other_ulp.write_parquet(other_ulp_path)
    with pytest.raises(AssertionError):
        assert_catalogue_file_equivalent(
            "stations.parquet",
            other_ulp_path,
            committed_path,
            approx_float_columns=("latitude", "longitude"),
            abs_tol=PYPROJ_COORDINATE_ABS_TOL,
        )


def _rewrite_zip_bundle(
    bundle_bytes: bytes,
    *,
    manifest_mutator=None,
    parquet_mutators: dict[str, object] | None = None,
    json_mutators: dict[str, object] | None = None,
    extra_entries: dict[str, bytes] | None = None,
) -> bytes:
    from io import BytesIO
    from zipfile import ZipFile

    import polars as pl

    buf = BytesIO()
    with ZipFile(BytesIO(bundle_bytes), "r") as zin, ZipFile(buf, "w") as zout:
        for info in zin.infolist():
            payload = zin.read(info.filename)
            if info.filename == "manifest.json" and manifest_mutator is not None:
                doc = json.loads(payload.decode("utf-8"))
                manifest_mutator(doc)
                payload = json.dumps(doc).encode("utf-8")
            elif parquet_mutators and info.filename in parquet_mutators:
                df = pl.read_parquet(BytesIO(payload))
                df = parquet_mutators[info.filename](df)
                out_df = BytesIO()
                df.write_parquet(out_df)
                payload = out_df.getvalue()
            elif json_mutators and info.filename in json_mutators:
                doc = json.loads(payload.decode("utf-8"))
                json_mutators[info.filename](doc)
                payload = json.dumps(doc).encode("utf-8")
            zout.writestr(info, payload)
        for name, data in (extra_entries or {}).items():
            zout.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("table_name", "mutator", "match"),
    [
        (
            "locations.parquet",
            lambda df: __import__("polars").DataFrame.with_columns(
                df, __import__("polars").lit(None, dtype=__import__("polars").String).alias("crs")
            ),
            "crs|null",
        ),
        (
            "locations.parquet",
            lambda df: __import__("polars").concat([df, df], how="vertical"),
            "duplicate",
        ),
        (
            "series.parquet",
            lambda df: df.with_columns(__import__("polars").lit("").alias("identity_namespace")),
            "namespace|series",
        ),
        (
            "series.parquet",
            lambda df: df.with_columns(__import__("polars").lit("bogus").alias("identity_origin")),
            "origin|series",
        ),
        (
            "series.parquet",
            lambda df: df.with_columns(
                __import__("polars")
                .lit([], dtype=__import__("polars").List(__import__("polars").String))
                .alias("identity_evidence")
            ),
            "evidence|series",
        ),
        (
            "series.parquet",
            lambda df: df.with_columns(__import__("polars").lit("").alias("provider_id")),
            "provider|identity|series",
        ),
        (
            "inventories.parquet",
            lambda df: df.with_columns(__import__("polars").lit("bogus").alias("completeness")),
            "completeness|inventory",
        ),
        (
            "inventories.parquet",
            lambda df: df.with_columns(__import__("polars").lit("bogus").alias("scope_state")),
            "scope_state|scope|inventory",
        ),
        (
            "inventories.parquet",
            lambda df: df.with_columns(__import__("polars").lit("bogus").alias("scope_restriction")),
            "restriction|scope|inventory",
        ),
        (
            "inventories.parquet",
            lambda df: df.with_columns(__import__("polars").lit("bogus").alias("origin")),
            "origin|inventory",
        ),
        (
            "inventories.parquet",
            lambda df: df.with_columns(__import__("polars").lit("").alias("snapshot_id")),
            "snapshot_id|inventory",
        ),
        (
            "inventories.parquet",
            lambda df: df.with_columns(
                __import__("polars").lit(None, dtype=__import__("polars").String).alias("member_facts_json")
            ),
            "member_facts|null|inventory",
        ),
        (
            "inventories.parquet",
            lambda df: df.with_columns(__import__("polars").lit("{bad").alias("member_facts_json")),
            "member_facts|inventory",
        ),
    ],
)
def test_selection_bundle_v6_rejects_tampered_domain_invariants(table_name: str, mutator, match: str) -> None:
    sel = rr.find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D")
    tampered = _rewrite_zip_bundle(rr.to_bundle(sel), parquet_mutators={table_name: mutator})
    with pytest.raises(ValueError, match=match):
        rr.from_bundle(tampered)


def test_extract_bundle_provenance_enforces_non_null_sha256_provider_scope_and_zip_structure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from datetime import UTC, datetime

    from rivretrieve._internal import discovery
    from rivretrieve._internal.transport import TransportResponse

    sel = rr.find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D")
    sel_bundle = rr.to_bundle(sel, include_provenance=True)

    # 1. Null digest must NOT bypass provenance.json SHA-256 verification on selection bundles.
    def _tamper_prov_desc(doc: dict) -> None:
        doc["descriptions"][0] = "tampered provenance text"

    null_hash_sel = _rewrite_zip_bundle(
        sel_bundle,
        manifest_mutator=lambda d: d["catalogue_provenance_sha256"].update({"usgs_nwis": None}),
        json_mutators={"provenance/usgs_nwis/provenance.json": _tamper_prov_desc},
    )
    with pytest.raises(ValueError, match="SHA-256|digest"):
        rr.bundle_provenance(null_hash_sel)
    with pytest.raises(ValueError, match="SHA-256|digest"):
        rr.from_bundle(null_hash_sel)

    # 2. Extra ZIP entries or tampered publication identity must be rejected by bundle_provenance, even without prov files.
    default_sel = rr.to_bundle(sel, include_provenance=False)
    extra_zip = _rewrite_zip_bundle(default_sel, extra_entries={"rogue.txt": b"evil"})
    with pytest.raises(ValueError, match="unexpected|missing"):
        rr.bundle_provenance(extra_zip)
    bad_pub_id = _rewrite_zip_bundle(
        default_sel,
        manifest_mutator=lambda d: d.update({"usgs_publication_service": "wrong"}),
    )
    with pytest.raises(ValueError, match="publication_service"):
        rr.bundle_provenance(bad_pub_id)

    # 3. Result bundles must enforce non-null SHA-256, provider containment, and ZIP/publication checks.
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def send(self, request) -> TransportResponse:
            return TransportResponse(
                content=b'{"type": "FeatureCollection", "features": []}',
                status_code=200,
                retrieved_at=datetime(2020, 1, 2, tzinfo=UTC),
                content_type="application/json",
                url=request.url,
                request_parameters={},
            )

        def close(self) -> None:
            pass

    monkeypatch.setattr(discovery, "HttpClient", _StubClient)
    result = rr.fetch(sel, start="2020-01-01", end="2020-01-02", on_issue="ignore")
    res_bundle = rr.to_bundle(result, include_provenance=True)

    null_hash_res = _rewrite_zip_bundle(
        res_bundle,
        manifest_mutator=lambda d: d["provenance"].update({"catalogue_provenance_sha256": None}),
        json_mutators={"provenance/usgs_nwis/provenance.json": _tamper_prov_desc},
    )
    with pytest.raises(ValueError, match="SHA-256|digest"):
        rr.bundle_provenance(null_hash_res)

    from rivretrieve._internal.catalogues.evidence import EVIDENCE_FILENAMES

    ee_prefix = "provenance/ee_est"
    ee_cat = Path(str(files("rivretrieve._internal.providers").joinpath("ee_est", "catalogue")))
    ee_entries = {
        f"{ee_prefix}/{name}": (ee_cat / name).read_bytes()
        for name in ("provenance.json", *EVIDENCE_FILENAMES.values())
    }

    def _inject_extra_prov_provider(doc: dict) -> None:
        doc["provenance_files"]["ee_est"] = list(ee_entries)

    extra_provider_res = _rewrite_zip_bundle(
        res_bundle,
        manifest_mutator=_inject_extra_prov_provider,
        extra_entries=ee_entries,
    )
    with pytest.raises(ValueError, match="unexpected provider"):
        rr.bundle_provenance(extra_provider_res)
    with pytest.raises(ValueError, match="unexpected provider"):
        rr.from_bundle(extra_provider_res)


def test_to_bundle_validates_on_disk_provenance_symlinks_and_raises_fatal_contract_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rivretrieve._internal.catalogues.artifact import CorruptCatalogArtifactError
    from rivretrieve._internal.catalogues.store import DiskCatalogueStore
    from rivretrieve._internal.issues import FatalContractError

    sel = rr.find(provider="usgs_nwis", station="07374000", quantity="discharge", frequency="P1D")

    # 1. Corrupt provenance parquet must fail immediately inside to_bundle(..., include_provenance=True).
    corrupt_cat = _copy_catalogue_without("usgs_nwis", tmp_path / "corrupt_cat")
    (corrupt_cat / "provenance_facts.parquet").write_bytes(b"not valid parquet")
    _patch_provider_catalogue_store(monkeypatch, "usgs_nwis", DiskCatalogueStore("usgs_nwis", corrupt_cat))
    with pytest.raises(CorruptCatalogArtifactError):
        rr.to_bundle(sel, include_provenance=True)

    # 2. Symlink in provenance directory must be rejected.
    symlink_cat = _copy_catalogue_without("usgs_nwis", tmp_path / "symlink_cat")
    facts_file = symlink_cat / "provenance_facts.parquet"
    real_copy = tmp_path / "real_facts.parquet"
    shutil.copy2(facts_file, real_copy)
    facts_file.unlink()
    facts_file.symlink_to(real_copy)
    _patch_provider_catalogue_store(monkeypatch, "usgs_nwis", DiskCatalogueStore("usgs_nwis", symlink_cat))
    with pytest.raises(CorruptCatalogArtifactError, match="symlink"):
        rr.to_bundle(sel, include_provenance=True)

    # 3. Digest mismatch between selection and packaged provenance must raise FatalContractError.
    clean_cat = _copy_catalogue_without("usgs_nwis", tmp_path / "clean_cat")
    _patch_provider_catalogue_store(monkeypatch, "usgs_nwis", DiskCatalogueStore("usgs_nwis", clean_cat))
    bad_sel = replace(sel, catalogue_provenance_sha256={"usgs_nwis": "0" * 64})
    with pytest.raises(FatalContractError, match="SHA-256"):
        rr.to_bundle(bad_sel, include_provenance=True)


def test_explicit_queries_preserve_unmatched_station_products_when_unresolved() -> None:
    unfiltered_0058 = rr.find(provider="ch_foen", station="0058")
    unresolved_0058 = rr.find(provider="ch_foen", station="0058", variant="nonexistent")
    assert len(unresolved_0058.inventories) == len(unfiltered_0058.inventories) == 36
    assert len(unresolved_0058.locations) == len(unfiltered_0058.locations) == 1

    unfiltered_0085 = rr.find(provider="ch_foen", station="0085")
    unresolved_0085 = rr.find(provider="ch_foen", station="0085", variant="nonexistent")
    assert len(unresolved_0085.inventories) == len(unfiltered_0085.inventories) == 36
    assert len(unresolved_0085.locations) == len(unfiltered_0085.locations) == 1

    # When an explicit selector resolves in the catalogue, only that matched series is retained.
    first_sid = rr.series(unfiltered_0058)["series_id"][0]
    resolved_0058 = rr.find(provider="ch_foen", station="0058", series_id=first_sid)
    assert rr.series(resolved_0058)["series_id"].to_list() == [first_sid]
    assert len(resolved_0058.inventories) < len(unfiltered_0058.inventories)


def test_concurrent_ensure_default_providers_registered_is_thread_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from rivretrieve._internal import discovery
    from rivretrieve._internal.registry import _registry

    monkeypatch.setattr(discovery, "_DEFAULT_REGISTRATION_GENERATION", None)
    _registry.clear()
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(discovery._ensure_default_providers_registered) for _ in range(16)]
            for fut in futures:
                fut.result()
        assert len(_registry.list_provider_ids()) == len(BUILTIN_PROVIDER_IDS)
    finally:
        if _registry.list_provider_ids() != sorted(BUILTIN_PROVIDER_IDS):
            _registry.clear()
            discovery._DEFAULT_REGISTRATION_GENERATION = None
            discovery._ensure_default_providers_registered()


def test_store_and_artifact_error_boundaries_and_empty_stations_filter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import polars as pl

    from rivretrieve._internal.catalogues.artifact import (
        CorruptCatalogArtifactError,
        load_packaged_catalogue_artifact,
    )
    from rivretrieve._internal.catalogues.store import DiskCatalogueStore, MemoryCatalogueStore
    from rivretrieve._internal.issues import FatalContractError

    # 1. Missing products.parquet raises CorruptCatalogArtifactError, not FileNotFoundError.
    cat_no_prod = _copy_catalogue_without("ee_est", tmp_path / "no_prod")
    (cat_no_prod / "products.parquet").unlink()
    with pytest.raises(CorruptCatalogArtifactError):
        DiskCatalogueStore("ee_est", cat_no_prod).read_products()

    # 2. Invalid EvidenceState in physical_facts.parquet raises CorruptCatalogArtifactError, not ValueError.
    cat_bad_state = _copy_catalogue_without("ee_est", tmp_path / "bad_state")
    bad_facts = pl.read_parquet(cat_bad_state / "physical_facts.parquet").with_columns(
        pl.lit("not_an_evidence_state").alias("quantity_state")
    )
    bad_facts.write_parquet(cat_bad_state / "physical_facts.parquet")
    with pytest.raises(CorruptCatalogArtifactError):
        DiskCatalogueStore("ee_est", cat_bad_state).read_physical_facts()

    # 3. Symlinked provider.json is rejected by DiskCatalogueStore.provider_info().
    cat_sym_prov = _copy_catalogue_without("ee_est", tmp_path / "sym_prov")
    pj = cat_sym_prov / "provider.json"
    pj_real = tmp_path / "real_provider.json"
    shutil.copy2(pj, pj_real)
    pj.unlink()
    pj.symlink_to(pj_real)
    with pytest.raises(CorruptCatalogArtifactError, match="symlink"):
        DiskCatalogueStore("ee_est", cat_sym_prov).provider_info()

    # 4. format.json omitting provenance_sha256 when provenance.json exists must fail load_packaged_catalogue_artifact.
    cat_omit_sha = _copy_catalogue_without("ee_est", tmp_path / "omit_sha")
    fmt_doc = json.loads((cat_omit_sha / "format.json").read_text(encoding="utf-8"))
    fmt_doc.pop("provenance_sha256", None)
    (cat_omit_sha / "format.json").write_text(json.dumps(fmt_doc), encoding="utf-8")
    with pytest.raises(CorruptCatalogArtifactError, match="provenance_sha256"):
        load_packaged_catalogue_artifact(cat_omit_sha, on_issue="raise")

    # 5. rr.provenance() raises FatalContractError (not FileNotFoundError) if provenance.json is missing.
    from rivretrieve._internal import discovery

    cat_no_prov = _copy_catalogue_without("ee_est", tmp_path / "no_prov", drop_prefixes=("provenance",))
    cat_files_orig = discovery.files

    class _FakeCatResource:
        def __init__(self, target: Path) -> None:
            self._target = target

        def joinpath(self, *parts: str) -> Path:
            if parts == ("ee_est", "catalogue"):
                return self._target
            return Path(str(cat_files_orig("rivretrieve._internal.providers").joinpath(*parts)))

    monkeypatch.setattr(
        discovery,
        "files",
        lambda pkg: _FakeCatResource(cat_no_prov) if pkg == "rivretrieve._internal.providers" else cat_files_orig(pkg),
    )
    with pytest.raises(FatalContractError):
        rr.provenance("ee_est")

    # 6. read_station_products(stations=[]) preserves parity with stations=None on Disk and Memory stores.
    ee_dir = Path(str(cat_files_orig("rivretrieve._internal.providers").joinpath("ee_est", "catalogue")))
    disk_store = DiskCatalogueStore("ee_est", ee_dir)
    pl_testing.assert_frame_equal(
        disk_store.read_station_products(stations=[]).data,
        disk_store.read_station_products(stations=None).data,
        check_exact=True,
    )
    mem_store = MemoryCatalogueStore(disk_store.load_full_artifact())
    pl_testing.assert_frame_equal(
        mem_store.read_station_products(stations=[]).data,
        mem_store.read_station_products(stations=None).data,
        check_exact=True,
    )

    # 7. rr.providers.__doc__ reflects that providers() loads declarations without loading catalogues.
    assert "catalogue cannot be loaded" not in (rr.providers.__doc__ or "")
