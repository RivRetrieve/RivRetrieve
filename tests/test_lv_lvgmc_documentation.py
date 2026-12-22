"""Latvia LVĢMC documentation checks over a retained recorded response, not live verification."""

import io
import re
from contextlib import redirect_stdout
from pathlib import Path

import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.recordings import ReplayTransport

ROOT = Path(__file__).resolve().parents[1]
RECORDING = Path("tests/test_data/lv_lvgmc_hd073548_stage_2026_12_10.recording.json")


@pytest.mark.recorded(str(RECORDING))
def test_lv_lvgmc_page_example_matches_recorded_response(retained_evidence_root, monkeypatch, tmp_path):
    page = (ROOT / "docs/providers/lv_lvgmc.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```\n\nOutput:\n\n```text\n(.*?)```", page, re.S)
    assert len(blocks) == page.count("```python") == 1
    replay = ReplayTransport([retained_evidence_root / RECORDING])
    monkeypatch.setattr(discovery, "HttpClient", lambda: replay)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    namespace: dict[str, object] = {}
    for index, (code, expected) in enumerate(blocks, 1):
        output = io.StringIO()
        with redirect_stdout(output):
            exec(compile(code, f"lv_lvgmc.md:block-{index}", "exec"), namespace)
        assert output.getvalue() == expected, index
    result = namespace["result"]
    assert result.data.height == 24
    assert result.data["value"].null_count() == 0


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_lv_lvgmc_page_catalogue_count_units_and_index():
    assert len(rr.find(provider="lv_lvgmc").locations) == 74
    candidates = rr.series(rr.find(provider="lv_lvgmc", station="HD073548"))
    rows = candidates.select("quantity", "source_unit", "unit").sort("quantity").rows()
    assert rows == [
        ("stage", "cm", "m"),
        ("temperature", "°C", "degC"),
    ]
    assert "providers/lv_lvgmc.md" in (ROOT / "docs/README.md").read_text(encoding="utf-8")
    assert "providers/lv_lvgmc.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert "providers/lv_lvgmc.md" in (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")
    assert "providers/lv_lvgmc.md" in (ROOT / "docs/request-policies.md").read_text(encoding="utf-8")
