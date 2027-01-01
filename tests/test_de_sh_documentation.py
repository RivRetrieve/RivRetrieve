"""Documentation contracts and replayable example verification for Germany (Schleswig-Holstein) LfU SH (``de_sh``)."""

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
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.de_sh.series import PRODUCT_SPECS, ValueType, physical_facts
from rivretrieve._internal.selection import UnknownStationError
from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse

ROOT = Path(__file__).resolve().parents[1]
GUIDE_PATH = ROOT / "docs/providers/de_sh.md"
VISION_PATH = ROOT / "planning/visions/2026-12-31-de-sh-user-documentation.md"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

_EXPECTED_TABLE_PAIRS: tuple[tuple[str, ValueType], ...] = (
    ("abfluss", "mw"),
    ("abfluss", "ew"),
    ("wasserstand", "mw"),
    ("wasserstand", "ew"),
    ("wasserstand", "thw"),
    ("wasserstand", "tlw"),
)

_FREQUENCY_LABELS = {
    "P1D": "`P1D`",
    None: "Unknown",
}

_STATISTIC_LABELS = {
    "mean": "Mean",
    "max": "Maximum",
    "min": "Minimum",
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


def _load_capture(root: Path, subdir: str, slug: str) -> tuple[bytes, dict[str, object]]:
    base = root / "maintenance/observations/de_sh/retrieval" / subdir / slug
    body = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text(encoding="utf-8"))
    expected_sha = str(receipt.get("sha256") or receipt["body_sha256"])
    expected_size = int(str(receipt.get("byte_size") if "byte_size" in receipt else receipt["body_byte_size"]))
    assert hashlib.sha256(body).hexdigest() == expected_sha
    assert len(body) == expected_size
    return body, receipt


def test_de_sh_guide_is_linked_plain_and_matches_packaged_catalogue() -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    vision = VISION_PATH.read_text(encoding="utf-8")

    for label, text in (("guide", guide), ("vision", vision)):
        assert "\u2014" not in text, f"{label} must not contain em dashes"
        assert " -- " not in text, f"{label} must not contain spaced double hyphens"

    assert "Port in progress" not in guide
    assert "product_id" not in guide, "guide must avoid internal column product_id"
    assert "result.outcomes" not in guide, "guide must avoid internal attribute result.outcomes"
    assert "| Request policy |" in guide
    assert 'rr.policy("de_sh")' in guide
    assert "../request-policies.md#policies-by-provider" in guide
    assert "| Station metadata |" in guide
    assert 'rr.metadata_fields("de_sh")' in guide
    assert "../station-metadata.md#fields-by-provider" in guide
    assert "Suggested citation" in guide

    docs_index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    mkdocs_cfg = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    metadata_doc = (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")
    readme_doc = (ROOT / "README.md").read_text(encoding="utf-8")

    assert "- [Germany (Schleswig-Holstein): LfU SH Pegel](providers/de_sh.md)" in docs_index
    assert "- Germany (Schleswig-Holstein, LfU SH): providers/de_sh.md" in mkdocs_cfg
    assert (
        "| [`de_sh`](providers/de_sh.md) | `station_name` | `water_body_name` | `einzugsgebiet` (km²) |" in metadata_doc
    )
    assert "[LfU SH's terms](providers/de_sh.md#terms-and-citation)" in metadata_doc
    assert (
        "| Germany | [Landesamt für Umwelt des Landes Schleswig-Holstein (LfU SH)]"
        "(https://rivretrieve.github.io/providers/de_sh/) | `de_sh` | 514 | Open |" in readme_doc
    )
    de_niwis_doc = (ROOT / "docs/providers/de_niwis.md").read_text(encoding="utf-8")
    assert "](de_sh.md)" in de_niwis_doc
    assert "omits the `license` and `citation` keys" in guide

    selected = rr.find(provider="de_sh")
    catalogue_root = ROOT / "src/rivretrieve/_internal/providers/de_sh/catalogue"
    stations = pl.read_parquet(catalogue_root / "stations.parquet")
    station_products = pl.read_parquet(catalogue_root / "station_products.parquet")
    provider_json = json.loads((catalogue_root / "provider.json").read_text(encoding="utf-8"))
    series_frame = rr.as_frame(selected)

    assert stations.height == 514
    assert series_frame["station_id"].n_unique() == 514
    assert series_frame.height == 735
    assert station_products.filter(pl.col("product_id") == "abfluss").height == 221
    assert station_products.filter(pl.col("product_id") == "wasserstand").height == 514

    # Excluded marine-tagged gauge (Nordsee via LLUR supplement) must not appear in discovery.
    with pytest.raises(UnknownStationError):
        rr.find(provider="de_sh", station="111091")

    # Station 114511 (Bottschlotter See) carries a Null-Island sentinel masked to null coordinates.
    null_coords = stations.filter(pl.col("latitude").is_null() | pl.col("longitude").is_null())
    assert null_coords["station_id"].to_list() == ["114511"]
    assert null_coords["crs"].to_list() == ["unknown"]

    meta_extra = rr.metadata(selected, extra=True)
    assert meta_extra.filter(pl.col("source_scopes").list.contains("llur_stammdaten")).height == 465
    assert meta_extra.filter(pl.col("pnp") == 0.0).height == 136

    treia = rr.metadata(rr.find(provider="de_sh", station="114069"), extra=True).row(0, named=True)
    assert treia["station_name"] == "Treia"
    assert treia["water_body_name"] == "Treene"
    assert treia["drainage_area_km2"] == pytest.approx(480.72)
    assert treia["betriebsstatus"] == "in Betrieb"
    assert treia["elevation_m"] is None
    assert treia["elevation_datum"] is None

    descriptor = rr.describe("de_sh")
    assert descriptor.get("license") is None
    assert descriptor.get("citation") is None
    assert provider_json["license"] is None
    assert provider_json["citation"] is None


def test_de_sh_six_column_retrieval_table_matches_product_specs_and_variants() -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    rows = _parse_retrieval_table(guide)
    assert len(rows) == len(_EXPECTED_TABLE_PAIRS) == 6

    packaged = rr.as_frame(rr.find(provider="de_sh")).unique(subset=["product_id"])
    by_product = {row["product_id"]: row for row in packaged.iter_rows(named=True)}
    assert set(by_product) == {"abfluss", "wasserstand"}

    for (product_id, vt), (qty_cell, source_cell, freq_cell, stat_cell, src_unit_cell, ret_unit_cell) in zip(
        _EXPECTED_TABLE_PAIRS,
        rows,
        strict=True,
    ):
        spec = PRODUCT_SPECS[product_id]
        facts = physical_facts(product_id, vt)
        catalogue_row = by_product[product_id]

        assert qty_cell == f"`{spec.quantity}`"
        assert source_cell == f"`{spec.native_id}` / `{vt}`"
        assert freq_cell == _FREQUENCY_LABELS[facts.frequency.value]
        assert stat_cell == _STATISTIC_LABELS[facts.statistic.value]
        assert src_unit_cell == f"`{catalogue_row['source_unit']}`"
        assert ret_unit_cell == f"`{catalogue_row['unit']}`"


def test_de_sh_python_blocks_parse_and_offline_example_runs_without_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    python_blocks, output_blocks = _python_and_output_blocks(guide)
    assert len(python_blocks) == 3
    assert len(output_blocks) == 2
    for block in python_blocks:
        ast.parse(block)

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
    metadata_schema = offline_scope["metadata_schema"]
    request_policy = offline_scope["request_policy"]

    assert isinstance(series_table, pl.DataFrame) and series_table.height == 2
    assert series_table["published_id"].null_count() == 2
    assert isinstance(station_info, pl.DataFrame)
    assert station_info.row(0, named=True)["station_name"] == "Treia"
    assert isinstance(metadata_schema, pl.DataFrame) and metadata_schema.height == 10
    assert {service.service_id for service in request_policy.services} == {"de_sh.hsi", "de_sh.opendata"}


@pytest.mark.recorded("maintenance/observations/de_sh/retrieval")
def test_de_sh_documented_fetch_examples_execute_against_retained_evidence(
    retained_evidence_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    python_blocks, output_blocks = _python_and_output_blocks(guide)
    assert len(python_blocks) == 3
    assert len(output_blocks) == 2

    q_body, q_receipt = _load_capture(retained_evidence_root, "access_web", "de-sh-114069-q-csv")
    w_body, w_receipt = _load_capture(retained_evidence_root, "series_web", "de-sh-114488-w-csv")

    def _entry(body: bytes, receipt: dict[str, object]) -> tuple[str, tuple[bytes, int, datetime, str]]:
        url = str(receipt.get("request_url") or receipt["url"])
        status = int(str(receipt.get("status_code") if "status_code" in receipt else receipt["status"]))
        raw_time = str(receipt.get("acquired_at") or receipt["retrieved_at"])
        retrieved_at = datetime.fromisoformat(raw_time.replace("Z", "+00:00")).astimezone(UTC)
        content_type = str(receipt.get("content_type") or "text/csv")
        return url, (body, status, retrieved_at, content_type)

    entries = dict([_entry(q_body, q_receipt), _entry(w_body, w_receipt)])

    class _ReplayTransport:
        def __init__(self) -> None:
            self.requested_urls: list[str] = []

        def send(self, request: TransportRequest) -> TransportResponse:
            assert request.method is HttpMethod.GET
            assert request.headers.get("Accept") == "text/csv,*/*"
            assert not request.params
            self.requested_urls.append(request.url)
            body, status, retrieved_at, content_type = entries[request.url]
            return TransportResponse(
                content=body,
                status_code=status,
                retrieved_at=retrieved_at,
                content_type=content_type,
                url=request.url,
                request_parameters={},
            )

        def close(self) -> None:
            return None

    replay = _ReplayTransport()
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)

    # Example 1: opening discharge fetch on 114069 (Treia / Treene).
    scope_q: dict[str, object] = {}
    exec(compile(python_blocks[0], str(GUIDE_PATH), "exec"), scope_q)
    assert len(replay.requested_urls) == 1
    assert capsys.readouterr().out == output_blocks[0]
    with pytest.raises(FatalContractError):
        rr.to_utc(scope_q["result"])

    # Example 3: stage variants, annotations, and UTC conversion on 114488 (Poggensee).
    scope_w: dict[str, object] = {"rr": rr}
    exec(compile(python_blocks[2], str(GUIDE_PATH), "exec"), scope_w)
    assert len(replay.requested_urls) == 2
    assert capsys.readouterr().out == output_blocks[1]

    # Confirm unmeasured "null" slot preservation documented for 114488 on 2026-12-04.
    unmeasured_check = rr.fetch(
        rr.find(provider="de_sh", station="114488", quantity="stage"),
        start="2026-12-01",
        end="2026-12-04",
        cache="bypass",
    )
    summary = rr.annotations(unmeasured_check)
    assert summary.row(0, named=True)["unmeasured_count"] == 1
    slots = rr.annotations(unmeasured_check, schema="de_sh.wasserstand_observations")
    assert slots.filter(~pl.col("measured")).height == 1
