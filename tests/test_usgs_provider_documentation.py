"""USGS provider introduction, replayed from its dated live public-API receipts."""

import re
from pathlib import Path

import polars as pl
import polars.testing as pt
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from tests.usgs_modern_recordings import ModernReplay

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/us_usgs.md"


@pytest.mark.recorded("tests/test_data/usgs_modern_skip_geometry")
def test_usgs_provider_page_exact_snippets_and_displayed_outputs(retained_evidence_root, monkeypatch, capsys):
    replay = ModernReplay(
        "daily-07374000-discharge-mean",
        "daily-02196000-2000-all",
        "daily-02196000-2000-current",
        evidence_root=retained_evidence_root,
    )
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
    namespace = {}
    examples = re.findall(r"```python\n(.*?)```\s+Output:\s+```text\n(.*?)```", PAGE.read_text(), re.S)
    assert len(examples) == 4
    for code, output in examples:
        exec(compile(code, str(PAGE), "exec"), namespace)
        assert capsys.readouterr().out == output
    assert len(replay.calls) == 3
    all_result = namespace["all_result"]
    chosen_result = namespace["chosen_result"]
    chosen_id = chosen_result.data["series_id"].unique().item()
    pt.assert_frame_equal(all_result.data.filter(pl.col("series_id") == chosen_id), chosen_result.data)
    for name in ("result", "all_result", "chosen_result"):
        result = namespace[name]
        assert result.data["unit"].unique().to_list() == ["m3/s"]
        assert result.data["time_zone"].unique().to_list() == ["unknown"]
        assert result.to_polars(annotations="approval_status")["approval_status"].is_not_null().all()
        assert not result.receipts.entries
        assert not result.issues


def test_usgs_provider_offline_prevalence_and_singleton(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Packaged inspection must remain offline")

    monkeypatch.setattr(discovery, "HttpClient", forbidden)
    frame = rr.series(rr.find(provider="us_usgs"))
    groups = frame.group_by("station_id", "quantity", "frequency", "statistic").agg(
        pl.col("variant").n_unique().alias("series_count")
    )
    assert frame["station_id"].n_unique() == 29370
    assert groups.filter(pl.col("series_count") > 1)["station_id"].n_unique() == 717
    daily = groups.filter(
        (pl.col("quantity") == "discharge") & (pl.col("frequency") == "P1D") & (pl.col("statistic") == "mean")
    )
    assert daily.height == 25335
    assert daily.filter(pl.col("series_count") > 1).height == 147
    singleton = rr.find(provider="us_usgs", station="07374000", quantity="discharge", frequency="P1D", statistic="mean")
    assert rr.series(singleton)["variant"].to_list() == ["c9d823a2491f4b639656a11b35a7625d"]
