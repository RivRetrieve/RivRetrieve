"""Restored selections can fetch without earlier catalogue discovery."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import rivretrieve as rr
from tests._synthetic import SyntheticProviderFixture, live_hydro_spec


@pytest.mark.parametrize("method", ["fetch", "fetch_by_provider"])
@pytest.mark.parametrize("cache", ["bypass", "refresh"])
def test_restored_selection_fetches_in_fresh_process(
    tmp_path: Path,
    method: str,
    cache: str,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    spec = live_hydro_spec("zz_restored", source_unit="ft3/s")
    mounted = synthetic_provider.mount_live(spec)
    selection = rr.find(
        provider=str(mounted.provider_id),
        station="S2",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    bundle = tmp_path / "selection.zip"
    bundle.write_bytes(rr.to_bundle(selection))
    script = """
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest
import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.providers.plugin import register_plugin
from rivretrieve._internal.registry import _registry
from tests._synthetic import (
    ScriptedTransport,
    SyntheticObservationRow,
    build_live_plugin,
    live_hydro_spec,
    synthetic_json_document,
    synthetic_series_payload,
)

spec = live_hydro_spec("zz_restored", source_unit="ft3/s")
discovery._DEFAULT_PROVIDER_REGISTRATION_ENABLED = False
register_plugin(_registry, build_live_plugin(spec, Path(sys.argv[4])), lazy=True)

selection = rr.from_bundle(Path(sys.argv[1]).read_bytes())
selection = rr.pick(selection, series_id=selection.series[0].series_id)
identifier = selection.series[0].identity.published_id
transport = ScriptedTransport(
    lambda _req: synthetic_json_document(
        [
            synthetic_series_payload(
                station_id="S2",
                product_id="discharge_daily_mean",
                published_id=identifier,
                variant=identifier,
                observations=[
                    SyntheticObservationRow(time=datetime(2000, 1, 1), value=12.25, time_zone="unknown"),
                ],
            )
        ]
    )
)
with patch("rivretrieve._internal.discovery.HttpClient", return_value=transport):
    result = getattr(rr, sys.argv[2])(
        selection, start="2000-01-01", end="2000-01-01", cache=sys.argv[3], on_issue="raise"
    )
if sys.argv[2] == "fetch_by_provider":
    assert set(result) == {"zz_restored"}
    result = result["zz_restored"]
assert len(transport.calls) == 1
assert result.data.select("time", "source_unit", "unit").rows() == [
    (datetime(2000, 1, 1), "ft3/s", "m3/s")
]
assert result.data["value"].item() == pytest.approx(12.25 * 0.0283168466)
assert result.data["series_id"].item() == selection.series[0].series_id
"""
    root = Path(__file__).resolve().parents[1]
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join((str(root / "src"), str(root))),
        "RIVRETRIEVE_CACHE_DIR": str(tmp_path / "cache"),
    }
    completed = subprocess.run(
        [sys.executable, "-c", script, str(bundle), method, cache, str(mounted.catalogue_dir)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
