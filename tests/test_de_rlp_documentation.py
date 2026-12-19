"""Documentation contracts and replayable example verification for Germany (Rhineland-Palatinate) LfU RLP (`de_rlp`)."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.de_rlp.series import PRODUCT_SPECS
from rivretrieve._internal.selection import UnknownStationError
from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse

ROOT = Path(__file__).resolve().parents[1]
GUIDE_PATH = ROOT / "docs/providers/de_rlp.md"
VISION_PATH = ROOT / "planning/visions/2026-12-19-de-rlp-user-documentation.md"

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


def test_de_rlp_guide_is_linked_plain_and_matches_packaged_catalogue() -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    vision = VISION_PATH.read_text(encoding="utf-8")

    for label, text in (("guide", guide), ("vision", vision)):
        assert "\u2014" not in text, f"{label} must not contain em dashes"
        assert " -- " not in text, f"{label} must not contain spaced double hyphens"

    assert "Port in progress" not in guide
    assert "product_id" not in guide, "guide must avoid internal column product_id"
    assert "result.outcomes" not in guide, "guide must avoid internal attribute result.outcomes"
    assert "| Request policy |" in guide
    assert 'rr.policy("de_rlp")' in guide
    assert "../request-policies.md#policies-by-provider" in guide

    docs_index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    mkdocs_cfg = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    metadata_doc = (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")

    assert "- [Germany (Rhineland-Palatinate): LfU RLP Wasserportal](providers/de_rlp.md)" in docs_index
    assert "- Germany (Rhineland-Palatinate, LfU RLP): providers/de_rlp.md" in mkdocs_cfg
    assert "| [`de_rlp`](providers/de_rlp.md) | `messstelle` | `gewaesser` | — | `pnp_value_m` (m) |" in metadata_doc
    assert "[LfU RLP's terms](providers/de_rlp.md#terms-and-citation)" in metadata_doc

    selected = rr.find(provider="de_rlp")
    catalogue_root = ROOT / "src/rivretrieve/_internal/providers/de_rlp/catalogue"
    stations = pl.read_parquet(catalogue_root / "stations.parquet")
    station_products = pl.read_parquet(catalogue_root / "station_products.parquet")
    provider_json = json.loads((catalogue_root / "provider.json").read_text(encoding="utf-8"))
    series_frame = rr.as_frame(selected)

    assert stations.height == 138
    assert series_frame["station_id"].n_unique() == 138
    assert series_frame.height == 552
    assert station_products.filter(pl.col("availability") == "available").height == 501
    assert station_products.filter(pl.col("availability") == "unknown").height == 51
    assert station_products.filter(pl.col("availability") == "unavailable").height == 0

    # Excluded uncatalogued P15-only station IDs must not appear in discovery.
    for excluded in ("2628036600", "2660012800"):
        with pytest.raises(UnknownStationError):
            rr.find(provider="de_rlp", station=excluded)

    meta_source = rr.metadata(selected, view="source")
    counts = dict(
        meta_source.group_by("attribute_role", "state")
        .len()
        .select(pl.concat_str(["attribute_role", "state"], separator=":"), "len")
        .iter_rows()
    )
    assert counts["station_name:value"] == 138
    assert counts["water_body_name:value"] == 138
    assert counts["drainage_area:no_metadata"] == 138
    assert counts["elevation:value"] == 136
    assert counts["elevation:source_null"] == 2

    altenahr = rr.metadata(rr.find(provider="de_rlp", station="2718040300")).row(0, named=True)
    assert altenahr["station_name"] == "Altenahr"
    assert altenahr["water_body_name_value"] == ["Ahr"]
    assert altenahr["elevation_value"] == ["160.522"]
    assert altenahr["elevation_unit"] == ["m"]
    assert altenahr["elevation_datum"] == ["DHHN2016"]

    burgen = rr.metadata(rr.find(provider="de_rlp", station="2698070000")).row(0, named=True)
    assert burgen["station_name"] == "Burgen 2"
    assert burgen["water_body_name_value"] == ["Baybach"]
    assert burgen["elevation_value"] == ["88977.0"]
    assert burgen["elevation_datum"] == ["DHHN2016"]

    descriptor = rr.describe("de_rlp")
    assert descriptor["license"] == "CC BY 4.0"
    assert descriptor.get("citation") is None
    assert provider_json["license"] == "CC BY 4.0"
    assert provider_json["citation"] is None


def test_de_rlp_six_column_retrieval_table_matches_all_4_products() -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    rows = _parse_retrieval_table(guide)
    assert len(rows) == len(PRODUCT_SPECS) == 4

    packaged = rr.as_frame(rr.find(provider="de_rlp")).unique(subset=["product_id"])
    by_product = {row["product_id"]: row for row in packaged.iter_rows(named=True)}
    assert len(by_product) == 4

    seen_native_ids: set[str] = set()
    for qty_cell, source_cell, freq_cell, stat_cell, src_unit_cell, ret_unit_cell in rows:
        match = re.fullmatch(r"`([^`]+)`", source_cell)
        assert match is not None, source_cell
        native_id = match.group(1)
        spec = next((item for item in PRODUCT_SPECS if item.native_id == native_id), None)
        assert spec is not None, f"Table row does not match any DeRlpProductSpec: {source_cell}"
        seen_native_ids.add(spec.native_id)

        row = by_product[spec.product_id]
        assert qty_cell == f"`{spec.quantity}`"
        assert freq_cell == _FREQUENCY_LABELS[row["frequency"]]
        assert stat_cell == _STATISTIC_LABELS[row["statistic"]]
        assert src_unit_cell == f"`{row['source_unit']}`"
        assert ret_unit_cell == f"`{row['unit']}`"

    assert len(seen_native_ids) == 4


@pytest.mark.recorded("maintenance/observations/de_rlp/retrieval")
def test_de_rlp_documented_python_examples_execute_against_retained_evidence(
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

    web_root = retained_evidence_root / "maintenance/observations/de_rlp/retrieval/retrieval_web"
    body = (web_root / "de-rlp-ret-ptm-q-2718040300.body").read_bytes()
    receipt = json.loads((web_root / "de-rlp-ret-ptm-q-2718040300.receipt.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(body).hexdigest() == receipt["sha256"]
    assert len(body) == int(receipt["byte_size"])

    class _ReplayTransport:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, request: TransportRequest) -> TransportResponse:
            self.calls += 1
            assert request.method is HttpMethod.GET
            assert request.params is None
            assert request.url == receipt["request_url"]
            return TransportResponse(
                content=body,
                status_code=int(receipt["status_code"]),
                retrieved_at=datetime.fromisoformat(str(receipt["acquired_at"]).replace("Z", "+00:00")).astimezone(UTC),
                content_type=str(receipt["content_type"]),
                url=request.url,
                request_parameters={},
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
    assert isinstance(station_info, pl.DataFrame) and station_info.row(0, named=True)["station_name"] == "Altenahr"
