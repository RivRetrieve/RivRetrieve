"""Italy ARPAE-SIMC documentation checks over packaged catalogues and retained captures."""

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
from rivretrieve._internal.transport import TransportRequest, TransportResponse
from tests.test_it_arpae_recorded_public import _response_matching_request

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/it_arpae.md"
_SCOPE = "maintenance/observations/it_arpae/retrieval"


def test_it_arpae_page_selection_discovery_and_catalogue_claims_are_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("Italy ARPAE offline discovery attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text()
    assert "\u2014" not in page
    assert " -- " not in page
    for private_anomaly_term in ("26 stations", "26-station", "stage-in-discharge"):
        assert private_anomaly_term not in page.lower()
    for internal_token in ("product_id", "result.outcomes"):
        assert internal_token not in page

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
        compile(ast.Module(body=tree.body[:fetch_index], type_ignores=[]), "it_arpae.md:selection", "exec"),
        namespace,
    )
    exec(compile(blocks[1], "it_arpae.md:discovery", "exec"), namespace)

    selected_series = rr.series(namespace["selection"])  # type: ignore[arg-type]
    assert selected_series.select(
        "station_id", "product_id", "quantity", "frequency", "statistic", "source_unit", "unit", "time_zone"
    ).rows() == [("11255", "discharge_daily_mean", "discharge", "P1D", "mean", "M**3/S", "m3/s", "+00:00")]

    series_table = namespace["series_table"]
    assert len(series_table) == 3  # type: ignore[arg-type]
    metadata = namespace["station_info"].row(0, named=True)  # type: ignore[attr-defined]
    assert metadata["station_name"] == "Bobbio"
    assert metadata["water_body_name"] == "TREBBIA"
    assert metadata["drainage_area_km2"] is None
    assert metadata["elevation_m"] == pytest.approx(272.0)
    elev_field = rr.metadata_fields("it_arpae").filter(pl.col("core_column") == "elevation_m").row(0, named=True)
    assert elev_field["source_field"] == "height"
    assert elev_field["source_unit"] == "m"

    policy = namespace["request_policy"]
    assert {item.service_id for item in policy.services} == {  # type: ignore[attr-defined]
        "it_arpae.eve_rest",
        "it_arpae.dati_simc",
        "it_arpae.rt_data",
    }

    all_it = rr.find(provider="it_arpae")
    assert len(all_it.locations) == 380
    assert sum(1 for loc in all_it.locations if loc.crs == "EPSG:4326") == 380
    fidupo_count = sum(1 for loc in all_it.locations if loc.station_id.endswith("/fidupo"))
    assert fidupo_count == 4
    colocated_sites = (
        pl.DataFrame(
            {"station_id": loc.station_id, "latitude": loc.latitude, "longitude": loc.longitude}
            for loc in all_it.locations
        )
        .group_by("latitude", "longitude")
        .len()
        .filter(pl.col("len") > 1)
    )
    assert colocated_sites.height == 123

    all_series = rr.series(all_it)
    assert all_series.height == 525
    counts = dict(all_series.group_by("product_id").len().iter_rows())
    assert counts == {
        "discharge_daily_mean": 133,
        "discharge_daily_mean_realtime": 18,
        "discharge_subdaily_realtime": 7,
        "stage_daily_noon": 130,
        "stage_subdaily_telemetry": 233,
        "water_temperature_subdaily_realtime": 4,
    }

    table_rows = re.findall(
        r"^\|\s*`(discharge|stage|temperature)`\s*\|\s*`([^`]+)`(?:\s*\(`([^`]+)`\))?\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|$",
        page,
        re.MULTILINE,
    )
    assert len(table_rows) == 6
    freq_map = {"`P1D`": "P1D", "Unknown": None}
    stat_map = {"Mean": "mean", "Instantaneous": "instantaneous"}
    covered: set[str] = set()
    for qty, variant_name, _detail, freq_label, stat_label, src_unit, ret_unit in table_rows:
        sub = all_series.filter((pl.col("quantity") == qty) & (pl.col("variant") == variant_name))
        assert sub.height > 0, (qty, variant_name)
        covered.add(variant_name)
        assert set(sub["frequency"].to_list()) == {freq_map[freq_label]}
        assert set(sub["statistic"].to_list()) == {stat_map[stat_label]}
        assert set(sub["source_unit"].to_list()) == {src_unit}
        assert set(sub["unit"].to_list()) == {ret_unit}
    assert covered == set(all_series["product_id"].unique().to_list())

    assert set(all_series["time_zone"].to_list()) == {"+00:00"}
    stage_series = all_series.filter(pl.col("quantity") == "stage")
    assert set(stage_series["vertical_reference"].to_list()) == {"gauge_zero"}
    assert set(stage_series["vertical_datum"].to_list()) == {None}

    descriptor = rr.describe("it_arpae")
    assert "CC BY 4.0" in str(descriptor["license"])
    assert "Arpae Emilia-Romagna" in str(descriptor["citation"])

    assert "providers/it_arpae.md" in (ROOT / "docs/README.md").read_text()
    assert "providers/it_arpae.md" in (ROOT / "mkdocs.yml").read_text()
    assert "[`it_arpae`](providers/it_arpae.md)" in (ROOT / "docs/station-metadata.md").read_text()
    assert (
        "| Italy | [Arpae Emilia-Romagna, Struttura Idro-Meteo-Clima (SIMC)](https://rivretrieve.github.io/providers/it_arpae/) | `it_arpae` | 380 | Open |"
        in (ROOT / "README.md").read_text()
    )


@pytest.mark.recorded(_SCOPE)
def test_it_arpae_page_retrieval_example_matches_recorded_responses(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    page = PAGE.read_text()
    matched = re.findall(r"```python\n(.*?)```\n\nOutput:\n\n```text\n(.*?)```", page, re.DOTALL)
    assert len(matched) == 1
    code, expected_output = matched[0]

    class _DocReplayTransport:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def send(self, request: TransportRequest) -> TransportResponse:
            self.calls.append(request.url)
            if request.url.endswith("/meteo_opendata_stazioni_annali_portata_media_giornaliera"):
                return _response_matching_request(retained_evidence_root, "eve-11255-q-daily-2024", request)
            raise AssertionError(f"Unexpected documentation request: {request.url} {request.params}")

    transport = _DocReplayTransport()
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.chdir(tmp_path)

    namespace: dict[str, object] = {}
    output = io.StringIO()
    with redirect_stdout(output):
        exec(compile(code, "it_arpae.md:retrieval", "exec"), namespace)

    assert output.getvalue() == expected_output
    assert len(transport.calls) == 1
    result = namespace["result"]
    assert "CC BY 4.0" in str(result.provenance.license)  # type: ignore[attr-defined]
    assert "Arpae Emilia-Romagna" in str(result.provenance.citation)  # type: ignore[attr-defined]
