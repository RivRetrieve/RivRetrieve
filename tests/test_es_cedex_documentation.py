"""Spain MITECO & CEDEX (``es_cedex``) documentation checks over packaged catalogues and retained archives."""

from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import re
import socket
from contextlib import redirect_stdout
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.es_cedex.bulk import (
    EsCedexCompileRequest,
    compile_es_cedex,
    download_es_cedex_history,
)
from rivretrieve._internal.providers.es_cedex.origins import MITECO_CITATION_TEXT
from rivretrieve._internal.providers.registration import DownloadedBulkArtifact
from rivretrieve._internal.store import StorePresence, StoreRoot
from rivretrieve._internal.transport import TransportRequest
from tests.test_es_cedex_bulk import _estaf_row, _sample_portal_payloads

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/es_cedex.md"
_CATALOGUE_ROOT = "maintenance/catalogue/es_cedex/official"

_BASIN_URL_FOLDER: dict[str, str] = {
    "cantabrico": "CANTABRICO",
    "duero": "DUERO",
    "ebro": "EBRO",
    "galicia-costa": "GALICIA%20COSTA",
    "guadalquivir": "GUADALQUIVIR",
    "guadiana": "GUADIANA",
    "jucar": "JUCAR",
    "mino-sil": "MI%C3%91O-SIL",
    "segura": "SEGURA",
    "tajo": "TAJO",
}


def _output_examples(page: str) -> list[tuple[str, str]]:
    blocks = list(re.finditer(r"```(python|text)\n(.*?)```", page, re.DOTALL))
    matched: list[tuple[str, str]] = []
    for index, block in enumerate(blocks[:-1]):
        if block.group(1) != "python":
            continue
        following = blocks[index + 1]
        between = page[block.end() : following.start()]
        if following.group(1) == "text" and between in ("\n\nOutput:\n\n", "\n\nOutput for the verified copy:\n\n"):
            matched.append((block.group(2), following.group(2)))
    return matched


def _run_documented_examples(
    page: str,
    cache_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> dict[str, object]:
    matched = _output_examples(page)
    assert len(matched) == 3

    class _ForbidNetwork:
        def send(self, request: TransportRequest) -> object:
            raise AssertionError(f"Offline bulk documentation check attempted network access: {request.url}")

    monkeypatch.setattr(discovery, "HttpClient", _ForbidNetwork)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_root))
    monkeypatch.chdir(tmp_path)

    namespace: dict[str, object] = {"rr": rr}
    for index, (code, expected_output) in enumerate(matched):
        output = io.StringIO()
        with redirect_stdout(output):
            exec(compile(code, f"es_cedex.md:example-{index}", "exec"), namespace)
        assert output.getvalue() == expected_output
    return namespace


def test_es_cedex_page_catalogue_links_and_offline_examples(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("Spain CEDEX offline documentation test attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text(encoding="utf-8")
    assert "\u2014" not in page
    for internal_token in (
        'product="',
        "product_id",
        "result.outcomes",
        "ValueState",
        "SOURCE_SILENT",
        "AnnotationScope",
    ):
        assert internal_token not in page

    blocks = re.findall(r"```python\n(.*?)```", page, re.DOTALL)
    assert len(blocks) == 4
    for block in blocks:
        compile(block, str(PAGE), "exec")
    assert 'rr.download("es_cedex")' in blocks[0]
    examples = _output_examples(page)
    assert len(examples) == 3
    assert examples[0][0] == blocks[1]
    assert examples[1][0] == blocks[2]
    assert examples[2][0] == blocks[3]

    expected_header = (
        "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
    )
    assert expected_header in page

    table_rows = re.findall(
        r"^\|\s*`(discharge|stage)`\s*\|\s*`([^`]+)`[^|\n]*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|$",
        page,
        re.MULTILINE,
    )
    assert len(table_rows) == 2

    all_es = rr.find(provider="es_cedex")
    assert len(all_es.locations) == 1_508
    all_series = rr.series(all_es)
    assert all_series["station_id"].n_unique() == 1_479

    freq_map = {"Daily": "P1D"}
    stat_map = {"Mean": "mean"}
    unit_map = {"m³/s": "m3/s", "m": "m"}
    expected_counts = {"caudal": 1_428, "altura": 1_404}
    covered_published_ids: set[str] = set()
    for qty, published_id, freq_label, stat_label, src_unit_label, ret_unit_label in table_rows:
        sub = all_series.filter((all_series["quantity"] == qty) & (all_series["published_id"] == published_id))
        assert sub.height == expected_counts[published_id]
        covered_published_ids.add(published_id)
        assert set(sub["frequency"].to_list()) == {freq_map[freq_label]}
        assert set(sub["statistic"].to_list()) == {stat_map[stat_label]}
        assert set(sub["source_unit"].to_list()) == {unit_map[src_unit_label]}
        assert set(sub["unit"].to_list()) == {unit_map[ret_unit_label]}
        assert set(sub["variant"].to_list()) == {None}
    assert covered_published_ids == set(all_series["published_id"].unique().to_list())
    assert set(all_series["time_zone"].to_list()) == {None}
    assert set(all_series["temporal_support"].to_list()) == {None}

    # Verify offline selection block before fetch
    tree = ast.parse(blocks[1])
    fetch_index = next(
        index
        for index, statement in enumerate(tree.body)
        if isinstance(statement, ast.Assign)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr == "fetch"
    )
    sel_ns: dict[str, object] = {"rr": rr}
    exec(
        compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "es_cedex.md:selection", "exec"),
        sel_ns,
    )
    selected_series = rr.series(sel_ns["selection"]).sort("quantity")  # type: ignore[arg-type]
    assert selected_series.select(
        "station_id",
        "published_id",
        "quantity",
        "frequency",
        "statistic",
        "source_unit",
        "unit",
        "time_zone",
    ).rows() == [
        ("9002", "caudal", "discharge", "P1D", "mean", "m3/s", "m3/s", None),
        ("9002", "altura", "stage", "P1D", "mean", "m", "m", None),
    ]

    # Verify metadata roles and descriptor terms
    fields = rr.metadata_fields("es_cedex")
    role_fields = {
        core: sorted(fields.filter(fields["core_column"] == core)["source_field"].to_list())
        for core in ("station_name", "water_body_name", "drainage_area_km2", "elevation_m")
    }
    assert role_fields == {
        "station_name": ["lugar"],
        "water_body_name": ["corriente"],
        "drainage_area_km2": ["suprest"],
        "elevation_m": ["alti"],
    }
    descriptor = rr.describe("es_cedex")
    assert descriptor["name"] == "rivretrieve-es_cedex-catalogue"
    assert "license" not in descriptor
    assert descriptor["citation"] == MITECO_CITATION_TEXT

    # Cross-links across user-facing docs and navigation
    assert "providers/es_cedex.md" in (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "providers/es_cedex.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "`es_cedex`" in (ROOT / "docs/usage.md").read_text(encoding="utf-8")
    station_metadata_doc = (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")
    assert "| [`es_cedex`](providers/es_cedex.md) | `lugar` | `corriente` | `suprest` (km²) | `alti` (m) |" in (
        station_metadata_doc
    )
    assert "<summary><code>es_cedex</code> (13 fields)</summary>" in station_metadata_doc
    assert "(providers/es_cedex.md#terms-and-citation)" in station_metadata_doc
    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert (
        "| Spain | [MITECO & CEDEX (Anuario de Aforos)](https://rivretrieve.github.io/providers/es_cedex/) | `es_cedex` | 1,479 | Bulk download |"
        in readme_text
    )
    assert "https://rivretrieve.github.io/providers/es_cedex/" in readme_text

    # Replay all 3 documented output blocks offline against a compiled local store with exact verified 9002 rows
    payloads = _sample_portal_payloads(
        afliq_rows_by_basin={
            "ebro": [
                "9002;01/10/2021;1.49;36\r\n",
                "9002;02/10/2021;1.49;36\r\n",
                "9002;03/10/2021;1.48;36\r\n",
                "9002;04/10/2021;1.57;42\r\n",
                "9002;05/10/2021;1.52;38\r\n",
                "9002;06/10/2021;1.55;41\r\n",
                "9002;07/10/2021;1.52;39\r\n",
            ]
        }
    )
    ebro_estaf_url = next(u for u in payloads if u.endswith("/EBRO/estaf.csv"))
    header = payloads[ebro_estaf_url].decode("iso-8859-1").splitlines(keepends=True)[0]
    payloads[ebro_estaf_url] = (
        header + _estaf_row("9002", observ1="DATOS MODIFICADOS DE 1996-97 A 2006-07 (ANUARIO 15-16)")
    ).encode("iso-8859-1")

    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()
    arts = download_es_cedex_history(
        dl_dir / "publisher-artifact.download",
        today=date(2026, 12, 21),
        transfer=lambda url, target: target.write_bytes(payloads[url]),
    )
    cache_root = tmp_path / "cache"
    compile_es_cedex(
        EsCedexCompileRequest(
            publisher_artifacts=arts,
            destination=StoreRoot(cache_root / "es_cedex" / "store"),
            built_at=datetime(2026, 12, 21, 18, 0, tzinfo=UTC),
            compiler_version=rr.__version__,
        )
    )

    ns = _run_documented_examples(page, cache_root, monkeypatch, tmp_path)
    status = ns["status"]
    assert status.presence is StorePresence.PRESENT  # type: ignore[attr-defined]
    assert status.source_vintage is None  # type: ignore[attr-defined]

    result = ns["result"]
    assert result.data["time_zone"].unique().to_list() == ["unknown"]  # type: ignore[attr-defined]
    assert result.provenance.license is None  # type: ignore[attr-defined]
    assert result.provenance.citation == MITECO_CITATION_TEXT  # type: ignore[attr-defined]

    # Series-scope annotations present via rr.annotations(result); observation-scope absent
    ann_catalog = rr.annotations(result)  # type: ignore[arg-type]
    assert ann_catalog.height == 3
    assert set(ann_catalog["scope"].to_list()) == {"series"}
    assert set(ann_catalog["schema"].to_list()) == {"es_cedex.series"}
    assert set(ann_catalog["name"].to_list()) == {"anuario_edition", "observ1", "comentario"}
    assert ann_catalog.filter(pl.col("scope") == "observation").is_empty()
    assert result.to_polars(annotations=True).columns == result.data.columns  # type: ignore[attr-defined]

    with pytest.raises(FatalContractError, match="time_zone is 'unknown'"):
        rr.to_utc(result)  # type: ignore[arg-type]


@pytest.mark.governing(_CATALOGUE_ROOT, _CATALOGUE_ROOT + "/selection.json")
def test_es_cedex_page_examples_replay_retained_archives(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    page = PAGE.read_text(encoding="utf-8")
    selection = json.loads((retained_evidence_root / _CATALOGUE_ROOT / "selection.json").read_bytes())

    slice_dir = tmp_path / "slices"
    slice_dir.mkdir()
    artifacts: list[DownloadedBulkArtifact] = []

    for slug in sorted(_BASIN_URL_FOLDER):
        estaf_rel = selection["basin_csvs"][slug]["estaf"]
        estaf_raw = (retained_evidence_root / estaf_rel).read_bytes()
        estaf_rcpt = json.loads(
            (retained_evidence_root / (estaf_rel.removesuffix(".body") + ".receipt.json")).read_bytes()
        )
        assert len(estaf_raw) == estaf_rcpt["body_byte_size"]
        assert hashlib.sha256(estaf_raw).hexdigest() == estaf_rcpt["body_sha256"]

        afliq_rel = selection["afliq_csvs"][slug]
        afliq_raw = (retained_evidence_root / afliq_rel).read_bytes()
        afliq_rcpt = json.loads(
            (retained_evidence_root / (afliq_rel.removesuffix(".body") + ".receipt.json")).read_bytes()
        )
        assert len(afliq_raw) == afliq_rcpt["body_byte_size"]
        assert hashlib.sha256(afliq_raw).hexdigest() == afliq_rcpt["body_sha256"]

        estaf_lines = estaf_raw.splitlines(keepends=True)
        if slug == "ebro":
            estaf_header = next(csv.reader([estaf_lines[0].decode("iso-8859-1").rstrip("\r\n")], delimiter=";"))
            sid_idx = estaf_header.index("indroea")
            estaf_keep = [estaf_lines[0]] + [
                line
                for line in estaf_lines[1:]
                if next(csv.reader([line.decode("iso-8859-1").rstrip("\r\n")], delimiter=";"))[sid_idx].strip()
                == "9002"
            ]
            afliq_keep = []
            with io.BytesIO(afliq_raw) as buf:
                afliq_keep.append(buf.readline())
                for line in buf:
                    if line.startswith(b"9002;") and b"/10/2021;" in line:
                        afliq_keep.append(line)
        else:
            # Keep one genuine station and its first genuine afliq row so all 10 basins validate cleanly
            with io.BytesIO(afliq_raw) as buf:
                hdr = buf.readline()
                first_row = buf.readline()
            first_sid = first_row.split(b";", 1)[0].decode("iso-8859-1").strip()
            estaf_header = next(csv.reader([estaf_lines[0].decode("iso-8859-1").rstrip("\r\n")], delimiter=";"))
            sid_idx = estaf_header.index("indroea")
            estaf_keep = [estaf_lines[0]] + [
                line
                for line in estaf_lines[1:]
                if next(csv.reader([line.decode("iso-8859-1").rstrip("\r\n")], delimiter=";"))[sid_idx].strip()
                == first_sid
            ]
            afliq_keep = [hdr, first_row]

        estaf_path = slice_dir / f"{slug}-estaf.csv"
        afliq_path = slice_dir / f"{slug}-afliq.csv"
        estaf_path.write_bytes(b"".join(estaf_keep))
        afliq_path.write_bytes(b"".join(afliq_keep))

        base_url = f"https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/{_BASIN_URL_FOLDER[slug]}"
        artifacts.append(DownloadedBulkArtifact(afliq_path, f"{base_url}/afliq.csv", None))
        artifacts.append(DownloadedBulkArtifact(estaf_path, f"{base_url}/estaf.csv", None))

    cache_root = tmp_path / "cache"
    compile_es_cedex(
        EsCedexCompileRequest(
            publisher_artifacts=tuple(artifacts),
            destination=StoreRoot(cache_root / "es_cedex" / "store"),
            built_at=datetime(2026, 12, 21, 18, 0, tzinfo=UTC),
            compiler_version=rr.__version__,
        )
    )
    _run_documented_examples(page, cache_root, monkeypatch, tmp_path)
