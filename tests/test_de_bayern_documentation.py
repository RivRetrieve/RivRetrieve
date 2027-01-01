"""Germany (Bavaria) LfU GKD Bayern (``de_bayern``) documentation checks over packaged catalogues and retained captures."""

from __future__ import annotations

import ast
import io
import re
import socket
from contextlib import redirect_stdout
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.recordings import RecordingTransport, ReplayTransport
from tests.test_de_bayern_recorded_public import _envelope_from_capture

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/de_bayern.md"
_SCOPE = "maintenance/observations/de_bayern/retrieval"
_REQUIRED_TABLE_HEADER = (
    "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
)


def test_de_bayern_page_selection_discovery_and_catalogue_claims_are_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("Germany (Bavaria) de_bayern offline discovery attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text("utf-8")
    assert "\u2014" not in page
    assert " -- " not in page
    for internal_token in ("product_id", "result.outcomes"):
        assert internal_token not in page
    assert _REQUIRED_TABLE_HEADER in page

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
    namespace: dict[str, object] = {}
    exec(
        compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "de_bayern.md:selection", "exec"),
        namespace,
    )
    exec(compile(blocks[1], "de_bayern.md:discovery", "exec"), namespace)

    selected_series = rr.series(namespace["selection"])  # type: ignore[arg-type]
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
        (
            "11944004",
            "discharge_daily_mean",
            "abfluss/jahreswerte/Mittelwert",
            "discharge",
            "P1D",
            "mean",
            "m3/s",
            "m3/s",
            None,
        )
    ]

    series_table = namespace["series_table"]
    assert len(series_table) == 8  # type: ignore[arg-type]

    metadata = namespace["station_info"].row(0, named=True)  # type: ignore[attr-defined]
    assert metadata["station_name"] == "Achsheim"
    assert metadata["water_body_name"] == "Schmutter"
    assert metadata["drainage_area_km2"] == pytest.approx(359.1)
    assert metadata["elevation_m"] == pytest.approx(437.85)
    assert metadata["elevation_datum"] == "m NHN (DHHN2016)"

    metadata_extra = rr.metadata(namespace["station"], extra=True).row(0, named=True)  # type: ignore[arg-type]
    assert metadata_extra["Einzugsgebiet"] == "359,10 km2"
    assert metadata_extra["Pegelnullpunktshöhe"] == "437,85 m NHN (DHHN2016)"
    assert metadata_extra["Betreiber"] == "Wasserwirtschaftsamt Donauwörth"

    policy = namespace["request_policy"]
    assert [item.service_id for item in policy.services] == ["de_bayern.gkd"]  # type: ignore[attr-defined]
    gkd_service = policy.services[0]  # type: ignore[attr-defined]
    assert gkd_service.minimum_interval_seconds == 1.0
    assert gkd_service.max_in_flight == 1

    all_de = rr.find(provider="de_bayern")
    assert len(all_de.locations) == 593
    assert sum(1 for loc in all_de.locations if loc.crs == "unknown") == 593

    all_series = rr.series(all_de)
    assert all_series.height == 4_940
    assert set(all_series["variant"].to_list()) == {None}
    assert set(all_series["time_zone"].to_list()) == {None}

    by_qty = {
        qty: all_series.filter(pl.col("quantity") == qty)["station_id"].n_unique()
        for qty in ("discharge", "stage", "temperature")
    }
    assert by_qty == {"discharge": 529, "stage": 550, "temperature": 156}

    stage_series = all_series.filter(pl.col("quantity") == "stage")
    assert set(stage_series["vertical_reference"].to_list()) == {"gauge_zero"}
    stage_datums = dict(
        stage_series.select("station_id", "vertical_datum").unique().group_by("vertical_datum").len().iter_rows()
    )
    assert stage_datums == {
        "m NHN (DHHN2016)": 430,
        "m NN (DHHN12)": 110,
        "m NN (Alt_System)": 9,
        None: 1,
    }

    table_rows = re.findall(
        r"^\|\s*`(discharge|stage|temperature)`\s*\|\s*`([^`]+)`\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|$",
        page,
        re.MULTILINE,
    )
    assert len(table_rows) == 12
    freq_map = {"`P1D`": "P1D", "Unknown": None}
    stat_map = {"Mean": "mean", "Maximum": "max", "Minimum": "min", "Unknown": None}
    covered_products: set[str] = set()
    for qty, published_id, freq_label, stat_label, src_unit, ret_unit in table_rows:
        sub = all_series.filter((pl.col("quantity") == qty) & (pl.col("published_id") == published_id))
        assert sub.height > 0, (qty, published_id)
        products_here = set(sub["product_id"].unique().to_list())
        assert len(products_here) == 1, (qty, published_id, products_here)
        covered_products.update(products_here)
        assert set(sub["frequency"].to_list()) == {freq_map[freq_label]}
        assert set(sub["statistic"].to_list()) == {stat_map[stat_label]}
        assert set(sub["source_unit"].to_list()) == {src_unit}
        assert set(sub["unit"].to_list()) == {ret_unit}
    assert covered_products == set(all_series["product_id"].unique().to_list())

    descriptor = rr.describe("de_bayern")
    assert "CC BY 4.0" in str(descriptor["license"])
    assert "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de" in str(descriptor["citation"])

    assert "providers/de_bayern.md" in (ROOT / "docs/README.md").read_text("utf-8")
    assert "providers/de_bayern.md" in (ROOT / "mkdocs.yml").read_text("utf-8")
    station_meta_doc = (ROOT / "docs/station-metadata.md").read_text("utf-8")
    assert "[`de_bayern`](providers/de_bayern.md)" in station_meta_doc
    assert "providers/de_bayern.md#terms-and-citation" in station_meta_doc
    readme_text = (ROOT / "README.md").read_text("utf-8")
    assert (
        "| Germany | [Bayerisches Landesamt für Umwelt (LfU), Gewässerkundlicher Dienst Bayern (GKD Bayern)](https://rivretrieve.github.io/providers/de_bayern/) | `de_bayern` | 593 | Open |"
        in readme_text
    )
    assert "both `de_bayern` and `de_pegelonline`" in readme_text


@pytest.mark.recorded(_SCOPE)
def test_de_bayern_page_retrieval_example_matches_recorded_response(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    page = PAGE.read_text("utf-8")
    matched = re.findall(r"```python\n(.*?)```\n\nOutput:\n\n```text\n(.*?)```", page, re.DOTALL)
    assert len(matched) == 1
    code, expected_output = matched[0]

    replay = ReplayTransport((_envelope_from_capture(retained_evidence_root, "access_web", "daily-q-11944004-2024"),))
    recorded = RecordingTransport(replay)
    monkeypatch.setattr(discovery, "HttpClient", lambda: recorded)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.chdir(tmp_path)

    namespace: dict[str, object] = {}
    output = io.StringIO()
    with redirect_stdout(output):
        exec(compile(code, "de_bayern.md:retrieval", "exec"), namespace)

    assert output.getvalue() == expected_output
    assert len(recorded.recordings) == 1
    result = namespace["result"]
    assert result.data.height == 366  # type: ignore[attr-defined]
    assert result.data["value"].null_count() == 0  # type: ignore[attr-defined]
    assert result.issues == ()  # type: ignore[attr-defined]
    assert "CC BY 4.0" in str(result.provenance.license)  # type: ignore[attr-defined]
    assert "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de" in str(
        result.provenance.citation  # type: ignore[attr-defined]
    )
    with pytest.raises(FatalContractError):
        rr.to_utc(result)  # type: ignore[arg-type]
