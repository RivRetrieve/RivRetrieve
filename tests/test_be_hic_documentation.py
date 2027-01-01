"""Belgium (Flanders) Waterinfo HIC (``be_hic``) documentation checks over packaged catalogues and retained captures."""

from __future__ import annotations

import ast
import io
import json
import re
import socket
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.be_hic.series import PRODUCT_SPECS
from rivretrieve._internal.transport import TransportRequest, TransportResponse

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/be_hic.md"
_SCOPE = "maintenance/observations/be_hic/retrieval"


def _response_from_capture(root: Path, group: str, name: str, request: TransportRequest) -> TransportResponse:
    base = root / _SCOPE / group / name
    body = base.with_suffix(".body").read_bytes()
    receipt = json.loads(base.with_suffix(".receipt.json").read_text())
    expected = urlsplit(str(receipt["url"]))
    expected_params = {key: vals[0] for key, vals in parse_qs(expected.query, keep_blank_values=True).items()}
    actual_params = dict(request.params or {})
    assert request.url == f"{expected.scheme}://{expected.netloc}{expected.path}"
    assert actual_params == expected_params
    media_type = receipt.get("media_type")
    content_type = str(media_type) if isinstance(media_type, str) and media_type else None
    retrieved_at = datetime.fromisoformat(str(receipt["retrieved_at"]).replace("Z", "+00:00"))
    return TransportResponse(
        content=body,
        status_code=int(str(receipt["status_code"])),
        retrieved_at=retrieved_at,
        content_type=content_type,
        url=request.url,
        request_parameters=actual_params,
    )


def test_be_hic_page_selection_discovery_and_catalogue_claims_are_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("HIC offline discovery attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text()
    assert "\u2014" not in page
    for internal_token in ("product_id", "result.outcomes"):
        assert internal_token not in page

    blocks = re.findall(r"```python\n(.*?)```", page, re.DOTALL)
    assert len(blocks) == 3

    tree = ast.parse(blocks[0])
    fetch_index = next(
        index
        for index, statement in enumerate(tree.body)
        if isinstance(statement, ast.Assign)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr == "fetch"
    )
    namespace: dict[str, Any] = {}
    exec(
        compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "be_hic.md:selection", "exec"),
        namespace,
    )
    exec(compile(blocks[1], "be_hic.md:discovery", "exec"), namespace)

    selected_series = rr.series(namespace["selection"])
    assert selected_series.select(
        "station_id",
        "product_id",
        "published_id",
        "quantity",
        "frequency",
        "statistic",
        "source_unit",
        "unit",
        "time_zone",
    ).rows() == [
        ("dem02a-1066", "discharge_daily_mean", "62312010", "discharge", "P1D", "mean", "m³/s", "m3/s", "+01:00")
    ]

    candidates = namespace["candidates"]
    assert candidates.height == 3

    hourly_series = rr.series(namespace["hourly_mean"])
    assert hourly_series.select(
        "station_id", "product_id", "published_id", "frequency", "statistic", "time_zone"
    ).rows() == [("dem02a-1066", "discharge_hourly_mean", "62307010", "PT1H", "mean", "+01:00")]

    metadata = namespace["metadata"].row(0, named=True)
    assert metadata["station_name"] == "Aarschot Afwaarts/Demer"
    assert metadata["crs"] == "EPSG:4326"
    assert metadata["water_body_name"] == "Demer"
    assert metadata["drainage_area_km2"] is None
    assert metadata["elevation_m"] is None

    all_hic = rr.find(provider="be_hic")
    assert len(all_hic.locations) == 259
    all_series = rr.series(all_hic)
    assert all_series.height == 893
    assert all_series["station_id"].n_unique() == 259
    assert all_series["product_id"].n_unique() == 11

    expected_header = (
        "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
    )
    assert page.count(expected_header) == 1

    table_rows = re.findall(
        r"^\|\s*`(discharge|stage|temperature)`\s*\|\s*`([^`]+)`\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|$",
        page,
        re.MULTILINE,
    )
    assert len(table_rows) == 11

    freq_map: dict[str, str | None] = {
        "Unknown": None,
        "`PT10M`": "PT10M",
        "`PT1H`": "PT1H",
        "`P1D`": "P1D",
    }
    stat_map: dict[str, str | None] = {
        "Unknown": None,
        "Mean": "mean",
        "Minimum": "min",
        "Maximum": "max",
    }
    unit_map = {"m³/s": "m3/s", "m": "m", "°C": "degC"}

    spec_by_label = {f"{spec.parametertype_name} / {spec.native_id}": spec for spec in PRODUCT_SPECS}
    covered: set[str] = set()
    for qty, label, freq_label, stat_label, src_unit_label, ret_unit_label in table_rows:
        spec = spec_by_label[label]
        covered.add(spec.product_id)
        assert qty == spec.quantity
        assert freq_map[freq_label] == spec.frequency
        assert stat_map[stat_label] == spec.statistic
        assert spec.source_unit == src_unit_label
        assert spec.normalized_unit == unit_map[ret_unit_label]
    assert len(covered) == 11

    stage_series = all_series.filter(all_series["quantity"] == "stage")
    assert set(stage_series["vertical_reference"].to_list()) == {"above_sea_level"}
    assert set(stage_series["vertical_datum"].to_list()) == {"TAW"}

    descriptor = rr.describe("be_hic")
    assert "license" not in descriptor
    assert descriptor["citation"] == (
        "Flanders Hydraulics Research. Measurements and forecasts from the database of "
        "the Hydrological Information Centre [DATA]. [date of retrieval: dd/mm/jjjj]."
    )

    assert "providers/be_hic.md" in (ROOT / "docs/README.md").read_text()
    assert "providers/be_hic.md" in (ROOT / "mkdocs.yml").read_text()
    station_metadata_doc = (ROOT / "docs/station-metadata.md").read_text()
    assert "| [`be_hic`](providers/be_hic.md) | `station_name` | `river_name` | — | — |" in station_metadata_doc
    assert "[Waterinfo HIC's terms](providers/be_hic.md#terms-and-citation)" in station_metadata_doc
    assert (
        "| Belgium | [Flanders Hydraulics Research, Hydrological Information Centre (HIC)](https://rivretrieve.github.io/providers/be_hic/) | `be_hic` | 259 | Open |"
        in (ROOT / "README.md").read_text()
    )


@pytest.mark.recorded(_SCOPE)
def test_be_hic_page_retrieval_and_annotation_examples_match_recorded_responses(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    page = PAGE.read_text()
    matched = re.findall(
        r"```python\n((?:(?!```).)*?)```\n\nOutput:\n\n```text\n(.*?)```",
        page,
        re.DOTALL,
    )
    assert len(matched) == 2
    code_intro, expected_intro = matched[0]
    code_ann, expected_ann = matched[1]

    class _DocReplayTransport:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def send(self, request: TransportRequest) -> TransportResponse:
            self.calls.append(request.url)
            ts_id = (request.params or {}).get("ts_id")
            if ts_id == "62312010":
                return _response_from_capture(
                    retained_evidence_root, "web", "prod-dem02a-discharge-daily-mean", request
                )
            if ts_id == "53995010":
                return _response_from_capture(
                    retained_evidence_root, "web", "prod-zes21a-stage-tidal-high-low", request
                )
            raise AssertionError(f"Unexpected documentation request: {request.url} {request.params}")

    transport = _DocReplayTransport()
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.chdir(tmp_path)

    namespace: dict[str, Any] = {}
    output = io.StringIO()
    with redirect_stdout(output):
        exec(compile(code_intro, "be_hic.md:retrieval", "exec"), namespace)
    assert output.getvalue() == expected_intro

    import polars as pl

    namespace["pl"] = pl
    output_ann = io.StringIO()
    with redirect_stdout(output_ann):
        exec(compile(code_ann, "be_hic.md:annotations", "exec"), namespace)
    assert output_ann.getvalue() == expected_ann
    assert len(transport.calls) == 2
