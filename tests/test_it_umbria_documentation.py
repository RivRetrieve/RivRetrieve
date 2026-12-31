"""Italy (Umbria) Regione Umbria Servizio Idrografico (``it_umbria``) documentation checks."""

from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import re
import socket
import zipfile
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_umbria.bulk import (
    IT_UMBRIA_LIVELLO_FILENAME,
    IT_UMBRIA_PORTATA_FILENAME,
    ItUmbriaCompileRequest,
    compile_it_umbria,
)
from rivretrieve._internal.providers.it_umbria.origins import VERIFIED_CITATION, VERIFIED_LICENSE
from rivretrieve._internal.providers.it_umbria.series import STORICO_HEADER
from rivretrieve._internal.providers.registration import DownloadedBulkArtifact
from rivretrieve._internal.store import StorePresence, StoreRoot
from rivretrieve._internal.transport import TransportRequest

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/it_umbria.md"
_CATALOGUE_ROOT = "maintenance/catalogue/it_umbria/official"
_HEADER = ",".join(STORICO_HEADER) + "\n"

_VERIFIED_354500_PORTATA_ROWS = (
    "70901,31204,Idrometro,Portata,mc/s,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,01,6.84,6.47,7.21\n"
    "70901,31204,Idrometro,Portata,mc/s,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,02,6.47,6.10,6.84\n"
    "70901,31204,Idrometro,Portata,mc/s,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,03,6.47,6.10,6.84\n"
    "70901,31204,Idrometro,Portata,mc/s,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,04,5.93,5.39,6.47\n"
    "70901,31204,Idrometro,Portata,mc/s,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,05,6.11,5.75,6.47\n"
    "70901,31204,Idrometro,Portata,mc/s,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,06,6.47,6.10,6.84\n"
    "70901,31204,Idrometro,Portata,mc/s,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,07,6.655,6.10,7.21\n"
)
_VERIFIED_354500_LIVELLO_ROWS = (
    "12901,30104,Idrometro,Idrometro,m,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,01,0.53,0.52,0.54\n"
    "12901,30104,Idrometro,Idrometro,m,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,02,0.52,0.51,0.53\n"
    "12901,30104,Idrometro,Idrometro,m,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,03,0.52,0.51,0.53\n"
    "12901,30104,Idrometro,Idrometro,m,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,04,0.505,0.49,0.52\n"
    "12901,30104,Idrometro,Idrometro,m,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,05,0.51,0.50,0.52\n"
    "12901,30104,Idrometro,Idrometro,m,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,06,0.52,0.51,0.53\n"
    "12901,30104,Idrometro,Idrometro,m,354500,CANNARA,Cannara,42.99583333,12.58416667,2024,01,07,0.525,0.51,0.54\n"
)


def _write_zip(path: Path, member_name: str, csv_bytes: bytes) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, csv_bytes)
    return path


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
    assert len(matched) == 2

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
            exec(compile(code, f"it_umbria.md:example-{index}", "exec"), namespace)
        assert output.getvalue() == expected_output
    return namespace


def test_it_umbria_page_catalogue_links_and_offline_examples(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("Italy (Umbria) offline documentation test attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text(encoding="utf-8")
    assert "\u2014" not in page
    assert " -- " not in page
    for forbidden in (
        'product="',
        "product_id",
        "result.outcomes",
        "discharge_daily_avgday",
        "discharge_daily_min",
        "discharge_daily_max",
        "stage_daily_avgday",
        "stage_daily_min",
        "stage_daily_max",
        "SOURCE_SILENT",
        "PUBLISHED_NULL",
        "ValueState",
        "AnnotationScope",
        "minimum_interval_seconds",
        "max_in_flight",
    ):
        assert forbidden not in page

    blocks = re.findall(r"```python\n(.*?)```", page, re.DOTALL)
    assert len(blocks) == 4
    for block in blocks:
        compile(block, str(PAGE), "exec")
    assert 'rr.download("it_umbria")' in blocks[0]
    examples = _output_examples(page)
    assert len(examples) == 2
    assert examples[0][0] == blocks[1]
    assert examples[1][0] == blocks[3]

    expected_header = (
        "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
    )
    assert expected_header in page

    table_rows = re.findall(
        r"^\|\s*`(discharge|stage)`\s*\|\s*`([^`]+)`\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|$",
        page,
        re.MULTILINE,
    )
    assert len(table_rows) == 6

    all_umb = rr.find(provider="it_umbria")
    assert len(all_umb.locations) == 52
    all_series = rr.series(all_umb)
    assert all_series.height == 285
    assert all_series["station_id"].n_unique() == 52
    assert len(rr.find(provider="it_umbria", statistic="mean").series) == 0

    freq_map = {"Daily": "P1D"}
    stat_map = {"Unknown": None, "Min": "min", "Max": "max"}
    expected_counts = {
        "portata_storico:AVGDAY": 43,
        "portata_storico:MINDAY": 43,
        "portata_storico:MAXDAY": 43,
        "livello_storico:AVGDAY": 52,
        "livello_storico:MINDAY": 52,
        "livello_storico:MAXDAY": 52,
    }
    covered_published_ids: set[str] = set()
    for qty, published_id, freq_label, stat_label, src_unit, ret_unit in table_rows:
        sub = all_series.filter((all_series["quantity"] == qty) & (all_series["published_id"] == published_id))
        assert sub.height == expected_counts[published_id]
        covered_published_ids.add(published_id)
        assert set(sub["frequency"].to_list()) == {freq_map[freq_label]}
        assert set(sub["statistic"].to_list()) == {stat_map[stat_label]}
        assert set(sub["source_unit"].to_list()) == {src_unit}
        assert set(sub["unit"].to_list()) == {ret_unit}
        assert set(sub["variant"].to_list()) == {None}
    assert covered_published_ids == set(all_series["published_id"].unique().to_list())
    assert set(all_series["time_zone"].to_list()) == {None}
    assert set(all_series["temporal_support"].to_list()) == {"calendar_day"}

    # Execute offline selection portion of block 1 and all of discovery block 2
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
        compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "it_umbria.md:selection", "exec"),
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
        ("354500", "portata_storico:AVGDAY", "discharge", "P1D", None, "mc/s", "m3/s", None),
        ("354500", "livello_storico:AVGDAY", "stage", "P1D", None, "m", "m", None),
    ]

    inspect_ns: dict[str, object] = {"rr": rr}
    exec(compile(blocks[2], "it_umbria.md:inspect", "exec"), inspect_ns)
    assert inspect_ns["series_table"].height == 6  # type: ignore[attr-defined]
    assert inspect_ns["station_info"].height == 1  # type: ignore[attr-defined]

    # Verify metadata fields and Croissant descriptor terms
    fields = rr.metadata_fields("it_umbria")
    assert fields.filter(fields["core_column"] == "station_name")["source_field"].to_list() == ["NOME_STAZIONE"]
    assert fields.filter(fields["in_extra"])["column"].to_list() == ["COMUNE", "PROVINCIA", "LOCALITA"]
    descriptor = rr.describe("it_umbria")
    assert descriptor["name"] == "rivretrieve-it_umbria-catalogue"
    assert descriptor["license"] == VERIFIED_LICENSE
    assert descriptor["citation"] == VERIFIED_CITATION

    # Cross-links across user-facing docs and navigation
    assert "providers/it_umbria.md" in (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "providers/it_umbria.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "`it_umbria`" in (ROOT / "docs/usage.md").read_text(encoding="utf-8")
    station_metadata_doc = (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")
    assert "[`it_umbria`](providers/it_umbria.md)" in station_metadata_doc
    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert (
        "| Italy | [Regione Umbria, Servizio Idrografico](https://rivretrieve.github.io/providers/it_umbria/) | `it_umbria` | 52 | Bulk download |"
        in readme_text
    )
    assert "https://rivretrieve.github.io/providers/it_umbria/" in readme_text

    # Compile local store with verified 354500 rows and assert exact output parity
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()
    portata_zip = _write_zip(
        dl_dir / IT_UMBRIA_PORTATA_FILENAME,
        "rilevazioni_idrometro_portata_storico_dati_giornalieri.csv",
        (_HEADER + _VERIFIED_354500_PORTATA_ROWS).encode("utf-8"),
    )
    livello_zip = _write_zip(
        dl_dir / IT_UMBRIA_LIVELLO_FILENAME,
        "rilevazioni_idrometro_livello_storico_dati_giornalieri.csv",
        (_HEADER + _VERIFIED_354500_LIVELLO_ROWS).encode("utf-8"),
    )
    cache_root = tmp_path / "cache"
    compile_it_umbria(
        ItUmbriaCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(
                    portata_zip, f"https://dati.regione.umbria.it/{IT_UMBRIA_PORTATA_FILENAME}", None
                ),
                DownloadedBulkArtifact(
                    livello_zip, f"https://dati.regione.umbria.it/{IT_UMBRIA_LIVELLO_FILENAME}", None
                ),
            ),
            destination=StoreRoot(cache_root / "it_umbria" / "store"),
            built_at=datetime(2026, 12, 31, 8, 0, tzinfo=UTC),
            compiler_version=rr.__version__,
        )
    )

    ns = _run_documented_examples(page, cache_root, monkeypatch, tmp_path)
    status = ns["status"]
    assert status.presence is StorePresence.PRESENT  # type: ignore[attr-defined]
    assert status.source_vintage is None  # type: ignore[attr-defined]

    result = ns["result"]
    assert result.data["time_zone"].unique().to_list() == ["unknown"]  # type: ignore[attr-defined]
    assert result.provenance.license == VERIFIED_LICENSE  # type: ignore[attr-defined]
    assert result.provenance.citation == VERIFIED_CITATION  # type: ignore[attr-defined]
    assert rr.annotations(result).is_empty()  # type: ignore[arg-type]
    assert result.to_polars(annotations=True).columns == result.data.columns  # type: ignore[attr-defined]

    with pytest.raises(FatalContractError, match="time_zone is 'unknown'"):
        rr.to_utc(result)  # type: ignore[arg-type]


@pytest.mark.governing(_CATALOGUE_ROOT, _CATALOGUE_ROOT + "/selection.json")
def test_it_umbria_page_examples_replay_retained_archives(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    page = PAGE.read_text(encoding="utf-8")
    selection = json.loads((retained_evidence_root / _CATALOGUE_ROOT / "selection.json").read_bytes())
    captures = {cap["kind"]: cap for cap in selection["captures"]}

    slice_dir = tmp_path / "slices"
    slice_dir.mkdir()
    artifacts: list[DownloadedBulkArtifact] = []

    for kind, out_name in (
        ("portata_storico_daily_zip", IT_UMBRIA_PORTATA_FILENAME),
        ("livello_storico_daily_zip", IT_UMBRIA_LIVELLO_FILENAME),
    ):
        cap = captures[kind]
        raw_bytes = (retained_evidence_root / cap["body"]).read_bytes()
        assert hashlib.sha256(raw_bytes).hexdigest() == cap["recording"]["sha256"]

        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as src_zf:
            csv_members = [m for m in src_zf.namelist() if m.lower().endswith(".csv")]
            assert len(csv_members) == 1
            member_name = csv_members[0]
            with src_zf.open(member_name) as stream:
                header = stream.readline()
                header_cols = [col.strip() for col in next(csv.reader([header.decode("utf-8-sig")]))]
                sid_idx = header_cols.index("ID_STAZIONE")
                anno_idx = header_cols.index("ANNO")
                mese_idx = header_cols.index("MESE")
                min_cols = max(sid_idx, anno_idx, mese_idx) + 1
                kept = [header]
                for line in stream:
                    row = next(csv.reader([line.decode("utf-8")]), [])
                    if (
                        len(row) >= min_cols
                        and row[sid_idx].strip() == "354500"
                        and row[anno_idx].strip() == "2024"
                        and row[mese_idx].strip() in ("1", "01")
                    ):
                        kept.append(line)

        assert len(kept) > 1
        out_zip = _write_zip(slice_dir / out_name, member_name, b"".join(kept))
        artifacts.append(DownloadedBulkArtifact(out_zip, cap["recording"]["source_url"], None))

    cache_root = tmp_path / "cache"
    compile_it_umbria(
        ItUmbriaCompileRequest(
            publisher_artifacts=tuple(artifacts),
            destination=StoreRoot(cache_root / "it_umbria" / "store"),
            built_at=datetime(2026, 12, 31, 8, 0, tzinfo=UTC),
            compiler_version=rr.__version__,
        )
    )
    _run_documented_examples(page, cache_root, monkeypatch, tmp_path)
