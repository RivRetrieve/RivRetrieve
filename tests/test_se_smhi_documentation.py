"""Sweden SMHI documentation checks over packaged catalogues and retained captures."""

from __future__ import annotations

import ast
import io
import re
import socket
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.recordings import ReplayTransport
from tests.test_se_smhi_retrieval_recorded import _envelope_from_capture

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/se_smhi.md"
_SCOPE = "maintenance/observations/se_smhi/retrieval"


def test_se_smhi_page_selection_discovery_and_catalogue_claims_are_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("Sweden SMHI offline discovery attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text(encoding="utf-8")
    assert "\u2014" not in page
    blocks = re.findall(r"```python\n(.*?)```", page, re.DOTALL)
    assert len(blocks) == 2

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
        compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "se_smhi.md:selection", "exec"),
        namespace,
    )
    exec(compile(blocks[1], "se_smhi.md:discovery", "exec"), namespace)

    selected_series = rr.series(namespace["selection"])
    assert selected_series.select(
        "station_id", "published_id", "quantity", "frequency", "statistic", "source_unit", "unit", "time_zone"
    ).rows() == [("2357", "1", "discharge", "P1D", None, "m³/s", "m3/s", "+02:00")]

    candidates = namespace["candidates"]
    assert len(candidates) == 3
    assert rr.series(namespace["daily"])["published_id"].to_list() == ["1"]
    assert rr.series(namespace["monthly"])["published_id"].to_list() == ["10"]

    metadata = namespace["metadata"].row(0, named=True)
    assert metadata["station_name"] == "ABISKO"
    assert metadata["water_body_name"] is None
    assert metadata["drainage_area_km2"] == pytest.approx(3345.5)
    assert metadata["elevation_m"] is None
    assert metadata["catchmentName"] == "TORNEÄLVEN"
    assert metadata["active"] is True
    assert namespace["fields"].height == 7

    all_smhi = rr.find(provider="se_smhi")
    assert len(all_smhi.locations) == 878
    assert {loc.crs for loc in all_smhi.locations} == {"EPSG:4326"}
    null_coords = sorted(loc.station_id for loc in all_smhi.locations if loc.latitude is None or loc.longitude is None)
    assert null_coords == ["10325", "10334", "10434", "20008", "3", "8"]
    for sid in null_coords:
        assert f"`{sid}`" in page

    all_series = rr.series(all_smhi)
    assert all_series.height == 2012
    assert all_series["station_id"].n_unique() == 878
    counts_by_param = dict(all_series.group_by("published_id").len().iter_rows())
    assert counts_by_param == {"1": 697, "2": 458, "10": 681, "4": 176}

    all_meta = rr.metadata(all_smhi, extra=True)
    assert all_meta.filter(pl.col("active")).height == 297
    assert all_meta.filter(~pl.col("active")).height == 581
    assert all_meta["drainage_area_km2"].null_count() == 0
    assert all_meta.filter(pl.col("drainage_area_km2") == -9999.0).height == 203
    assert all_meta.filter(pl.col("drainage_area_km2") == 0.0).height == 1
    assert all_meta.filter(pl.col("owner") == "-").height == 176

    expected_header = (
        "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
    )
    assert page.count(expected_header) == 1
    assert "All four products have `variant` set to `null`." in page
    for internal_token in (
        "product_id",
        "result.outcomes",
        "discharge_daily",
        "discharge_15min",
        "discharge_monthly",
        "water_temperature",
    ):
        assert internal_token not in page, internal_token

    table_rows = re.findall(
        r"^\|\s*`(discharge|temperature)`\s*\|\s*`(\d+)`\s*\(\*[^*]+\*\)\s*\|\s*`([^`]+)`\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|$",
        page,
        re.MULTILINE,
    )
    assert len(table_rows) == 4

    stat_map = {"Unknown": None}
    covered_params: set[str] = set()
    for qty, param_id, freq, stat_label, src_unit, ret_unit in table_rows:
        sub = all_series.filter(
            (pl.col("quantity") == qty) & pl.col("variant").is_null() & (pl.col("published_id") == param_id)
        )
        assert sub.height > 0, (qty, param_id)
        covered_params.add(param_id)
        assert set(sub["frequency"].to_list()) == {freq}
        assert set(sub["statistic"].to_list()) == {stat_map[stat_label]}
        assert set(sub["source_unit"].to_list()) == {src_unit}
        assert set(sub["unit"].to_list()) == {ret_unit}
    assert covered_params == {"1", "2", "10", "4"}

    tz_by_param = {
        param_id: set(all_series.filter(pl.col("published_id") == param_id)["time_zone"].to_list())
        for param_id in ("1", "2", "10", "4")
    }
    assert tz_by_param == {"1": {"+02:00"}, "2": {"+00:00"}, "10": {None}, "4": {"+02:00"}}

    descriptor = rr.describe("se_smhi")
    assert descriptor["license"] == "Creative commons Erkännande 4.0 SE"
    assert descriptor.get("citation") is None

    assert "providers/se_smhi.md" in (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "providers/se_smhi.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "[`se_smhi`](providers/se_smhi.md)" in (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")
    assert (
        "| Sweden | [Swedish Meteorological and Hydrological Institute (SMHI)](https://rivretrieve.github.io/providers/se_smhi/) | `se_smhi` | 878 | Open |"
        in (ROOT / "README.md").read_text(encoding="utf-8")
    )


@pytest.mark.recorded(_SCOPE)
def test_se_smhi_page_retrieval_example_matches_recorded_response(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    page = PAGE.read_text(encoding="utf-8")
    matched = re.findall(r"```python\n(.*?)```\n\nOutput:\n\n```text\n(.*?)```", page, re.DOTALL)
    assert len(matched) == 1
    code, expected_output = matched[0]

    replay = ReplayTransport((_envelope_from_capture(retained_evidence_root, "access", "se-smhi-p1-s2357-ca-csv"),))
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.chdir(tmp_path)

    namespace: dict[str, Any] = {}
    output = io.StringIO()
    with redirect_stdout(output):
        exec(compile(code, "se_smhi.md:retrieval", "exec"), namespace)

    assert output.getvalue() == expected_output
    result = namespace["result"]
    assert result.provenance.license == "Creative commons Erkännande 4.0 SE"
    assert result.provenance.citation is None
    assert [issue.code for issue in result.issues] == ["provenance.citation_not_established"]

    utc = rr.to_utc(result)
    assert utc.data["time_zone"].unique().to_list() == ["+00:00"]
    assert utc.data["time"][0] == datetime(2023, 12, 31, 22, 0)
