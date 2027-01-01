"""Belgium (Flanders) Waterinfo VMM (`be_vmm`) documentation checks over packaged catalogues and retained captures."""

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
from rivretrieve._internal.providers.be_vmm.series import PRODUCT_BY_ID, PRODUCT_SPECS
from rivretrieve._internal.transport import TransportRequest, TransportResponse

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/be_vmm.md"
_SCOPE = "maintenance/observations/be_vmm/retrieval"


def _response_from_verif_capture(root: Path, stem: str, request: TransportRequest) -> TransportResponse:
    base = root / _SCOPE / "verification"
    receipt = json.loads((base / "receipts" / f"{stem}.receipt.json").read_text(encoding="utf-8"))
    hop = receipt["hops"][-1]
    body = (base / hop["body_file"]).read_bytes()
    expected = urlsplit(str(hop["executed_url"]))
    expected_params = {key: vals[0] for key, vals in parse_qs(expected.query, keep_blank_values=True).items()}
    actual_params = dict(request.params or {})
    assert request.url == f"{expected.scheme}://{expected.netloc}{expected.path}"
    assert actual_params == expected_params
    content_type = str((hop.get("headers") or {}).get("Content-Type", "application/json"))
    retrieved_at = datetime.fromisoformat(str(hop["body_received_at"]).replace("Z", "+00:00"))
    return TransportResponse(
        content=body,
        status_code=int(str(hop["status"])),
        retrieved_at=retrieved_at,
        content_type=content_type,
        url=request.url,
        request_parameters=actual_params,
    )


def test_be_vmm_page_selection_discovery_and_catalogue_claims_are_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("VMM offline discovery attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text(encoding="utf-8")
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
        compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "be_vmm.md:selection", "exec"),
        namespace,
    )
    exec(compile(blocks[1], "be_vmm.md:discovery", "exec"), namespace)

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
    ).rows() == [("L01_428", "discharge_daily_mean", "67032042", "discharge", "P1D", "mean", "m³/s", "m3/s", "+01:00")]

    hourly_series = rr.series(namespace["hourly_discharge"])
    assert hourly_series.select("station_id", "product_id", "published_id", "frequency", "time_zone").rows() == [
        ("L01_428", "discharge_hourly", "67052042", "PT1H", "+01:00")
    ]

    metadata = namespace["metadata"].row(0, named=True)
    assert metadata["station_name"] == "Gistel/Moerdijkvaart"
    assert metadata["crs"] == "EPSG:4326"
    assert metadata["water_body_name"] == "Moerdijkvaart"
    assert metadata["drainage_area_km2"] == pytest.approx(93.8)
    assert metadata["elevation_m"] is None

    all_vmm = rr.find(provider="be_vmm")
    assert len(all_vmm.locations) == 1333
    all_series = rr.series(all_vmm)
    assert all_series.height == 14_853
    assert all_series["station_id"].n_unique() == 1333
    assert all_series["product_id"].n_unique() == 73

    expected_header = (
        "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
    )
    assert page.count(expected_header) == 1

    table_rows = re.findall(
        r"^\|\s*`(discharge|stage|temperature)`\s*\|\s*`([^`]+)`\s*/\s*`([^`]+)`\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|$",
        page,
        re.MULTILINE,
    )
    assert len(table_rows) == 73

    freq_map: dict[str, str | None] = {
        "Unknown": None,
        "`PT15M`": "PT15M",
        "`PT1H`": "PT1H",
        "`P1D`": "P1D",
        "`P1M`": "P1M",
        "`P1Y`": "P1Y",
    }
    stat_map: dict[str, str | None] = {
        "Unknown": None,
        "Mean": "mean",
        "Minimum": "min",
        "Maximum": "max",
    }
    unit_map = {"m³/s": "m3/s", "m": "m", "°C": "degC"}

    spec_by_key = {(spec.stationparameter_names[0], spec.native_id): spec for spec in PRODUCT_SPECS}
    covered: set[tuple[str, str]] = set()
    for qty, param_name, native_id, freq_label, stat_label, src_unit_label, ret_unit_label in table_rows:
        spec = spec_by_key[(param_name, native_id)]
        covered.add((param_name, native_id))
        assert qty == spec.quantity
        assert freq_map[freq_label] == spec.frequency
        assert stat_map[stat_label] == spec.statistic
        assert spec.source_unit == src_unit_label
        assert spec.normalized_unit == unit_map[ret_unit_label]
    assert len(covered) == 73

    stage_series = all_series.filter(all_series["quantity"] == "stage")
    asl_products = [pid for pid, spec in PRODUCT_BY_ID.items() if spec.vertical_reference == "above_sea_level"]
    unspec_products = [
        pid for pid, spec in PRODUCT_BY_ID.items() if spec.quantity == "stage" and spec.vertical_reference is None
    ]
    assert set(stage_series.filter(stage_series["product_id"].is_in(asl_products))["vertical_reference"]) == {
        "above_sea_level"
    }
    assert set(stage_series.filter(stage_series["product_id"].is_in(unspec_products))["vertical_reference"]) == {None}

    descriptor = rr.describe("be_vmm")
    assert descriptor["license"] == "modellicentie voor gratis hergebruik Vlaanderen v1.0"
    assert (
        descriptor["citation"] == "Bij hergebruik van de data vermeld je steeds als bron de VMM-website "
        "(bv. https://vmm.vlaanderen.be,  https://waterinfo.vlaanderen.be, "
        "www.zonderisgezonder.be ...) waar je de data hebt verkregen."
    )

    assert "providers/be_vmm.md" in (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "providers/be_vmm.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    station_metadata_doc = (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")
    assert (
        "| [`be_vmm`](providers/be_vmm.md) | `station_name` | `river_name` | `CATCHMENT_SIZE` (km2) | — |"
        in station_metadata_doc
    )
    assert (
        "| Belgium | [Vlaamse Milieumaatschappij (VMM), Waterinfo.be](https://rivretrieve.github.io/providers/be_vmm/) | `be_vmm` | 1,333 | Open |"
        in (ROOT / "README.md").read_text(encoding="utf-8")
    )


@pytest.mark.recorded(_SCOPE)
def test_be_vmm_page_retrieval_and_annotation_examples_match_recorded_responses(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    page = PAGE.read_text(encoding="utf-8")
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
            if request.url == "https://download.waterinfo.be/tsmdownload/KiWIS/KiWIS":
                return _response_from_verif_capture(retained_evidence_root, "doc-L01-428-q-daggem-2024", request)
            raise AssertionError(f"Unexpected documentation request: {request.url}")

    transport = _DocReplayTransport()
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.chdir(tmp_path)

    namespace: dict[str, Any] = {}
    output = io.StringIO()
    with redirect_stdout(output):
        exec(compile(code_intro, "be_vmm.md:retrieval", "exec"), namespace)
    assert output.getvalue() == expected_intro

    output_ann = io.StringIO()
    with redirect_stdout(output_ann):
        exec(compile(code_ann, "be_vmm.md:annotations", "exec"), namespace)
    assert output_ann.getvalue().splitlines()[-1] + "\n" == expected_ann
    assert (
        "[('be_vmm.quality', 'quality_code', 'Int64'), "
        "('be_vmm.quality', 'quality_code_name', 'String'), "
        "('be_vmm.quality', 'quality_code_description', 'String')]"
    ) in output_ann.getvalue()

    assert len(transport.calls) == 2
    result = namespace["result"]
    assert result.provenance.license == "modellicentie voor gratis hergebruik Vlaanderen v1.0"
    assert rr.to_utc(result).data["time_zone"].unique().to_list() == ["+00:00"]
