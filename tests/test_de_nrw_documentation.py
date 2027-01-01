"""Germany (North Rhine-Westphalia) LANUK NRW OpenGeodata (``de_nrw``) documentation checks."""

from __future__ import annotations

import ast
import io
import re
import socket
import zipfile
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.de_nrw.bulk import DeNrwCompileRequest, compile_de_nrw
from rivretrieve._internal.providers.de_nrw.discovery import CANONICAL_ORIGIN, HYDRO_BASE_PATH
from rivretrieve._internal.providers.registration import DownloadedBulkArtifact
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import TransportRequest

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/de_nrw.md"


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


def _write_zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_de_nrw_page_catalogue_links_and_offline_examples(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("Germany (NRW) offline documentation test attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text(encoding="utf-8")
    assert "\u2014" not in page
    assert " -- " not in page
    assert "rather than" not in page.lower()
    for forbidden in (
        'product="',
        "product_id",
        "result.outcomes",
        "SOURCE_SILENT",
        "PUBLISHED_NULL",
        "ValueState",
        "AnnotationScope",
        "minimum_interval_seconds",
        "max_in_flight",
        "stream_read_timeout_seconds",
        "stream_chunk_bytes",
    ):
        assert forbidden not in page

    # Summary table contract: Station metadata and Request policy directly after Credentials.
    assert "| Station metadata |" in page
    assert 'rr.metadata_fields("de_nrw")' in page
    assert "../station-metadata.md#fields-by-provider" in page
    assert "| Credentials | None |\n| Request policy |" in page
    assert 'rr.policy("de_nrw")' in page
    assert "../request-policies.md#policies-by-provider" in page

    # Code blocks compile cleanly and match expected structure.
    blocks = re.findall(r"```python\n(.*?)```", page, re.DOTALL)
    assert len(blocks) == 3
    for block in blocks:
        compile(block, str(PAGE), "exec")
    assert 'rr.download("de_nrw")' in blocks[0]
    examples = _output_examples(page)
    assert len(examples) == 2
    assert examples[0][0] == blocks[1]
    assert examples[1][0] == blocks[2]

    # Canonical 6-column What you can retrieve table matches the packaged catalogue.
    expected_header = (
        "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
    )
    assert expected_header in page

    all_nrw = rr.find(provider="de_nrw")
    assert len(all_nrw.locations) == 251
    all_series = rr.series(all_nrw)
    assert all_series.height == 489
    assert all_series["station_id"].n_unique() == 251

    q_series = all_series.filter(all_series["quantity"] == "discharge")
    w_series = all_series.filter(all_series["quantity"] == "stage")
    assert q_series.height == 246
    assert w_series.height == 243
    assert set(q_series["source_unit"].to_list()) == {"m³/s", "l/s"}
    assert set(q_series["unit"].to_list()) == {"m3/s"}
    assert set(w_series["source_unit"].to_list()) == {"cm", "mm", "m"}
    assert set(w_series["unit"].to_list()) == {"m"}
    assert set(w_series["vertical_reference"].to_list()) == {"gauge_zero"}
    assert set(w_series["vertical_datum"].to_list()) == {None}
    assert set(all_series["frequency"].to_list()) == {None}
    assert set(all_series["statistic"].to_list()) == {None}

    # Execute the offline selection portion of block 1.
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
    exec(compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "de_nrw.md:selection", "exec"), sel_ns)
    selection = sel_ns["selection"]
    assert len(selection.series) == 2  # type: ignore[attr-defined]

    # Site wiring and cross-references stay aligned.
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "(https://rivretrieve.github.io/providers/de_nrw/) | `de_nrw` | 251 | Bulk download |" in readme
    assert "providers/de_nrw.md" in (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "providers/de_nrw.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "`de_nrw`" in (ROOT / "docs/usage.md").read_text(encoding="utf-8")
    assert "`de_nrw`" in (ROOT / "docs/providers/de_niwis.md").read_text(encoding="utf-8")


def test_de_nrw_documented_cache_status_and_fetch_snippets_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify the documented snippets execute offline against a compiled local store."""
    q_name = "Ahreinzugsgebiet-NRW-Q_2020-2029_EPSG25832_CSV.zip"
    w_name = "Ahreinzugsgebiet-NRW-W_2020-2029_EPSG25832_CSV.zip"
    q_zip = _write_zip(
        tmp_path / q_name,
        {
            "2718193000100_Ahrhuette-Neuhof_2020-2025_Abfluss_m3s.csv": (
                "station_name;station_no;dateTime;value[m³/s]\n"
                "Ahrhütte-Neuhof;2718193000100;2024-01-01T00:15:00+01:00;1.664\n"
                "Ahrhütte-Neuhof;2718193000100;2024-01-01T00:30:00+01:00;1.668\n"
            ).encode()
        },
    )
    w_zip = _write_zip(
        tmp_path / w_name,
        {
            "2718193000100_Ahrhuette-Neuhof_2020-2025_Wasserstand_cm.csv": (
                "station_name;station_no;dateTime;value[cm]\n"
                "Ahrhütte-Neuhof;2718193000100;2024-01-01T00:00:00+01:00;31.2\n"
                "Ahrhütte-Neuhof;2718193000100;2024-01-01T00:15:00+01:00;31.1\n"
            ).encode()
        },
    )

    cache_root = tmp_path / "cache"
    compile_de_nrw(
        DeNrwCompileRequest(
            publisher_artifacts=(
                DownloadedBulkArtifact(
                    path=q_zip,
                    url=f"{CANONICAL_ORIGIN}{HYDRO_BASE_PATH}/q/{q_name}",
                    source_vintage=None,
                ),
                DownloadedBulkArtifact(
                    path=w_zip,
                    url=f"{CANONICAL_ORIGIN}{HYDRO_BASE_PATH}/w/{w_name}",
                    source_vintage=None,
                ),
            ),
            destination=StoreRoot(cache_root / "de_nrw" / "store"),
            built_at=datetime(2026, 12, 31, 16, 0, tzinfo=UTC),
            compiler_version=rr.__version__,
            require_complete_catchments=False,
        )
    )

    class _ForbidNetwork:
        def send(self, request: TransportRequest) -> object:
            raise AssertionError(f"Offline bulk documentation check attempted network access: {request.url}")

    monkeypatch.setattr(discovery, "HttpClient", _ForbidNetwork)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(cache_root))
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text(encoding="utf-8")
    examples = _output_examples(page)

    # Snippet 1 (fetch preview + citation_not_established issue)
    ns: dict[str, object] = {"rr": rr}
    out1 = io.StringIO()
    with redirect_stdout(out1):
        exec(compile(examples[0][0], "de_nrw.md:example-0", "exec"), ns)
    expected_prefix = (
        "time,time_zone,value,unit\n"
        "2024-01-01T00:00:00.000000,+01:00,0.312,m\n"
        "2024-01-01T00:15:00.000000,+01:00,0.311,m\n"
        "2024-01-01T00:15:00.000000,+01:00,1.664,m3/s\n"
        "2024-01-01T00:30:00.000000,+01:00,1.668,m3/s\n"
    )
    assert out1.getvalue().startswith(expected_prefix)
    assert "[('info', 'provenance.citation_not_established')]\n" in out1.getvalue()

    # Snippet 2 (cache_status exact output match)
    out2 = io.StringIO()
    with redirect_stdout(out2):
        exec(compile(examples[1][0], "de_nrw.md:example-1", "exec"), ns)
    assert out2.getvalue() == examples[1][1]
