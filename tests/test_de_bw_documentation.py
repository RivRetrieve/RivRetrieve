"""Documentation contracts and replayable example verification for Germany (Baden-Württemberg) LUBW (`de_bw`)."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.de_bw.series import SERIES_SPECS
from rivretrieve._internal.selection import UnknownStationError
from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse

ROOT = Path(__file__).resolve().parents[1]
GUIDE_PATH = ROOT / "docs/providers/de_bw.md"
VISION_PATH = ROOT / "planning/visions/2026-12-31-de-bw-user-documentation.md"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

_FREQUENCY_LABELS = {
    "P1D": "`P1D`",
    "PT15M": "`PT15M`",
}
_STATISTIC_LABELS = {
    "mean": "Mean",
    None: "Unknown",
}


def _python_and_output_blocks(markdown: str) -> tuple[list[str], list[str]]:
    python_blocks = re.findall(r"```python\n(.*?)```", markdown, re.DOTALL)
    output_blocks = re.findall(r"Output:\s*\n+```text\n(.*?)```", markdown, re.DOTALL)
    return python_blocks, output_blocks


def _parse_retrieval_table(markdown: str) -> list[tuple[str, str, str, str, str, str]]:
    header = "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
    lines = markdown.splitlines()
    start = lines.index(header)
    rows: list[tuple[str, str, str, str, str, str]] = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        assert len(cells) == 6, line
        rows.append((cells[0], cells[1], cells[2], cells[3], cells[4], cells[5]))
    return rows


def test_de_bw_guide_is_linked_plain_and_matches_packaged_catalogue() -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    vision = VISION_PATH.read_text(encoding="utf-8")

    for label, text in (("guide", guide), ("vision", vision)):
        assert "\u2014" not in text, f"{label} must not contain em dashes"
        assert " -- " not in text, f"{label} must not contain spaced double hyphens"

    assert "Port in progress" not in guide
    assert "product_id" not in guide, "guide must avoid internal column product_id"
    assert "result.outcomes" not in guide, "guide must avoid internal attribute result.outcomes"
    assert "| Request policy |" in guide
    assert 'rr.policy("de_bw")' in guide
    assert "../request-policies.md#policies-by-provider" in guide
    assert "| Station metadata |" in guide
    assert 'rr.metadata_fields("de_bw")' in guide
    assert "../station-metadata.md#fields-by-provider" in guide

    docs_index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    mkdocs_cfg = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    metadata_doc = (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")

    assert "- [Germany (Baden-Württemberg): LUBW (UDO 4.0)](providers/de_bw.md)" in docs_index
    assert "- Germany (Baden-Württemberg, LUBW UDO 4.0): providers/de_bw.md" in mkdocs_cfg
    assert "| [`de_bw`](providers/de_bw.md) | `Station` | `Gewässer` | — | — | — |" in metadata_doc
    assert "[LUBW's UIS terms](providers/de_bw.md#terms-and-citation)" in metadata_doc
    assert (
        "| Germany | [LUBW Landesanstalt für Umwelt Baden-Württemberg (UDO 4.0)]"
        "(https://rivretrieve.github.io/providers/de_bw/) | `de_bw` | 255 | Open |"
        in (ROOT / "README.md").read_text(encoding="utf-8")
    )

    selected = rr.find(provider="de_bw")
    catalogue_root = ROOT / "src/rivretrieve/_internal/providers/de_bw/catalogue"
    stations = pl.read_parquet(catalogue_root / "stations.parquet")
    provider_json = json.loads((catalogue_root / "provider.json").read_text(encoding="utf-8"))
    series_frame = rr.as_frame(selected)

    assert stations.height == 255
    assert series_frame["station_id"].n_unique() == 255
    assert series_frame.height == 1_020
    assert stations.filter(pl.col("latitude").is_null() | pl.col("longitude").is_null())[
        "station_id"
    ].sort().to_list() == [
        "1118",
        "1462",
    ]

    # Excluded Bodensee lake-level gauges must not appear in discovery.
    for excluded in ("906", "913", "76171"):
        with pytest.raises(UnknownStationError):
            rr.find(provider="de_bw", station=excluded)

    meta = rr.metadata(selected)
    assert meta["station_name"].null_count() == 0
    assert meta["water_body_name"].null_count() == 0
    assert meta["drainage_area_km2"].null_count() == 255
    assert meta["elevation_m"].null_count() == 255
    assert meta["elevation_datum"].null_count() == 255

    kirchen = rr.metadata(rr.find(provider="de_bw", station="105")).row(0, named=True)
    assert kirchen["station_name"] == "Kirchen-Hausen"
    assert kirchen["water_body_name"] == "Donau"

    bleibach = rr.metadata(rr.find(provider="de_bw", station="76167")).row(0, named=True)
    assert bleibach["station_name"] == "Bleibach-WKA (Add.)"
    assert bleibach["water_body_name"] == "Elz"

    expected_citation = (
        "Bei der Weiterverwendung der Daten ist an geeigneter Stelle wie folgt auf die LUBW hinzuweisen: "
        '„Grundlage: Daten aus dem Umweltinformationssystem (UIS) der LUBW Landesanstalt für Umwelt Baden-Württemberg".'
    )
    descriptor = rr.describe("de_bw")
    assert "license" not in descriptor
    assert descriptor["citation"] == expected_citation
    assert provider_json["license"] is None
    assert provider_json["citation"] == expected_citation

    guide_text = " ".join(GUIDE_PATH.read_text(encoding="utf-8").split())
    assert "omits the `license` key" in guide_text
    niwis_guide = (GUIDE_PATH.parent / "de_niwis.md").read_text(encoding="utf-8")
    assert "`de_bw`" in niwis_guide
    assert "(de_bw.md)" in niwis_guide


def test_de_bw_six_column_retrieval_table_matches_all_4_products() -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    rows = _parse_retrieval_table(guide)
    assert len(rows) == len(SERIES_SPECS) == 4

    packaged = rr.as_frame(rr.find(provider="de_bw")).unique(subset=["product_id"])
    by_product = {row["product_id"]: row for row in packaged.iter_rows(named=True)}
    assert len(by_product) == 4

    seen_native_ids: set[str] = set()
    for qty_cell, source_cell, freq_cell, stat_cell, src_unit_cell, ret_unit_cell in rows:
        match = re.fullmatch(r"`([^`]+)`", source_cell)
        assert match is not None, source_cell
        native_id = match.group(1)
        spec = next((item for item in SERIES_SPECS if item.native_id == native_id), None)
        assert spec is not None, f"Table row does not match any SeriesSpec: {source_cell}"
        seen_native_ids.add(spec.native_id)

        row = by_product[spec.product_id]
        assert qty_cell == f"`{spec.quantity}`"
        assert freq_cell == _FREQUENCY_LABELS[row["frequency"]]
        assert stat_cell == _STATISTIC_LABELS[row["statistic"]]
        assert src_unit_cell == f"`{row['source_unit']}`"
        assert ret_unit_cell == f"`{row['unit']}`"

    assert len(seen_native_ids) == 4


@pytest.mark.recorded("maintenance/observations/de_bw/retrieval")
def test_de_bw_documented_python_examples_execute_against_retained_evidence(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    python_blocks, output_blocks = _python_and_output_blocks(guide)
    assert len(python_blocks) == 2
    assert len(output_blocks) == 1
    for block in python_blocks:
        ast.parse(block)

    web_root = retained_evidence_root / "maintenance/observations/de_bw/retrieval/verification_web"
    body = (web_root / "de-bw-ver-daily-105-q.body").read_bytes()
    receipt = json.loads((web_root / "de-bw-ver-daily-105-q.receipt.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(body).hexdigest() == receipt["sha256"]
    assert len(body) == int(receipt["byte_size"])

    expected_parts = urlsplit(str(receipt["url"]))
    expected_base = f"{expected_parts.scheme}://{expected_parts.netloc}{expected_parts.path}"
    expected_params = {k: vals[0] for k, vals in parse_qs(expected_parts.query, keep_blank_values=True).items()}

    class _ReplayTransport:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, request: TransportRequest) -> TransportResponse:
            self.calls += 1
            assert request.method is HttpMethod.GET
            assert dict(request.headers) == {"Accept": "application/json"}
            assert request.url == expected_base
            assert {str(k): str(v) for k, v in (request.params or {}).items()} == expected_params
            return TransportResponse(
                content=body,
                status_code=int(receipt["status_code"]),
                retrieved_at=datetime.fromisoformat(str(receipt["acquired_at"]).replace("Z", "+00:00")).astimezone(UTC),
                content_type=str(receipt["content_type"]),
                url=request.url,
                request_parameters=expected_params,
            )

        def close(self) -> None:
            return None

    replay = _ReplayTransport()
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
    scope: dict[str, object] = {}
    exec(compile(python_blocks[0], str(GUIDE_PATH), "exec"), scope)
    assert replay.calls == 1
    assert capsys.readouterr().out == output_blocks[0]

    class _ForbidNetwork:
        def send(self, request: TransportRequest) -> TransportResponse:
            raise AssertionError(f"Offline example attempted HTTP call: {request.url}")

        def close(self) -> None:
            return None

    monkeypatch.setattr(discovery, "HttpClient", _ForbidNetwork)
    offline_scope: dict[str, object] = {"rr": rr}
    exec(compile(python_blocks[1], str(GUIDE_PATH), "exec"), offline_scope)
    series_table = offline_scope["series_table"]
    station_info = offline_scope["station_info"]
    assert isinstance(series_table, pl.DataFrame) and series_table.height == 4
    assert (
        isinstance(station_info, pl.DataFrame) and station_info.row(0, named=True)["station_name"] == "Kirchen-Hausen"
    )
