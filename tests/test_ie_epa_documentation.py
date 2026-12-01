"""Ireland EPA HydroNet (`ie_epa`) documentation checks over the packaged catalogue and retained example captures.

The recorded test replays the genuine HydroNet files captured on 2026-12-01 when the two page
examples were run live through the public API. Each download is served with the retrieval time
its receipt records.
"""

from __future__ import annotations

import ast
import io
import json
import re
import socket
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.transport import TransportRequest, TransportResponse

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/ie_epa.md"
VISION = ROOT / "planning/visions/2026-12-01-ireland-epa-hydronet-user-documentation.md"
CATALOGUE = ROOT / "src/rivretrieve/_internal/providers/ie_epa/catalogue"
SCOPE = "maintenance/observations/ie_epa/documentation"
BASE = "https://epawebapp.epa.ie/Hydronet/output/internet/stations"
TABLE_HEADER = "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"


def _examples(page: str) -> list[tuple[str, str]]:
    return re.findall(r"```python\n((?:(?!```).)*?)```\n\nOutput:\n\n```text\n(.*?)```", page, re.DOTALL)


def _selection_part(code: str) -> str:
    """The statements before ``rr.fetch``: catalogue search only."""
    tree = ast.parse(code)
    index = next(
        i
        for i, statement in enumerate(tree.body)
        if isinstance(statement, ast.Assign)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Attribute)
        and statement.value.func.attr == "fetch"
    )
    return ast.unparse(ast.Module(body=tree.body[:index], type_ignores=[]))


def test_ie_epa_page_selection_table_and_catalogue_claims_are_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        pytest.fail("Ireland EPA offline discovery attempted network access")

    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.chdir(tmp_path)

    page = PAGE.read_text()
    assert "—" not in page
    assert "—" not in VISION.read_text()
    assert "still in development" not in page
    assert "## Shared gauges with ie_opw" in page
    assert page.count("(#shared-gauges-with-ie_opw)") >= 1
    # The two Irish provider pages link each other's shared-gauge sections.
    assert "(ie_opw.md#shared-gauges-with-ie_epa)" in page
    opw_page = (ROOT / "docs/providers/ie_opw.md").read_text()
    assert "## Shared gauges with ie_epa" in opw_page
    assert "(ie_epa.md#shared-gauges-with-ie_opw)" in opw_page
    assert "still in development" not in opw_page

    examples = _examples(page)
    assert len(examples) == 2

    # Main example: one daily discharge series at 26029.
    namespace: dict[str, object] = {}
    exec(compile(_selection_part(examples[0][0]), "ie_epa.md:daily", "exec"), namespace)
    daily = rr.series(namespace["selection"]).select("station_id", "product_id", "variant", "frequency", "statistic")  # type: ignore[arg-type]
    assert daily.unique().rows() == [("26029", "discharge_daily", None, "P1D", "mean")]

    # Second example: both 15-minute stage variants at 16121, and nothing else.
    namespace = {}
    exec(compile(_selection_part(examples[1][0]), "ie_epa.md:autumn", "exec"), namespace)
    fifteen = rr.series(namespace["stage"]).select("station_id", "product_id", "variant")  # type: ignore[arg-type]
    assert sorted(fifteen.unique().rows()) == [
        ("16121", "stage_15min", "absolute"),
        ("16121", "stage_15min", "relative"),
    ]

    # The 15-minute products have unknown frequency, so PT15M selects nothing.
    assert rr.series(rr.find(provider="ie_epa", frequency="PT15M", on_issue="ignore")).height == 0

    # Catalogue counts and station scope.
    everything = rr.find(provider="ie_epa")
    assert len(everything.locations) == 385
    stations = pl.read_parquet(CATALOGUE / "stations.parquet")
    assert stations.height == 385
    assert stations["crs"].unique().to_list() == ["unknown"]
    station_ids = set(stations["station_id"])
    assert {"34109A", "10047", "10048", "10049", "10050", "19019", "31002", "32004", "37016", "33008"} <= station_ids
    assert not {"26243", "06036", "38010", "30111", "18027", "14049", "09045"} & station_ids
    pairs = pl.read_parquet(CATALOGUE / "station_products.parquet")
    assert dict(pairs.group_by("availability").len().iter_rows()) == {"available": 1352, "unknown": 188}
    assert "1,352 station-products were available and 188 unknown" in page
    assert "385 river and stream gauges" in page
    assert "| Stations in the catalogue | 385 EPA river and stream gauges." in page
    # Codes without a published meaning, including one seen only in the rolling files so far.
    assert "`Uncertain`, `Pumping` or plain `Extrapolated`, so those codes have no" in page
    assert "2026-11-27" in json.loads((CATALOGUE / "provider.json").read_text())["catalogue_version"]

    # The retrieval table against the packaged series.
    assert page.count(TABLE_HEADER) == 1
    table_rows = re.findall(
        r"^\| `(stage|discharge)` \| `([SQ]/complete_\w+\.zip)`: `([^`]+)` \(([^)]*)\) \| ([^|]+?) \| ([^|]+?) \| ([^|]+?) \| ([^|]+?) \|$",
        page,
        re.MULTILINE,
    )
    assert len(table_rows) == 5
    series = rr.series(everything)
    frequencies = {"`P1D`": "P1D", "Unknown": None}
    statistics = {"Mean": "mean", "Instantaneous": "instantaneous"}
    units = {"m": "m", "m³/s": "m3/s"}
    covered = set()
    for quantity, file_name, field, names, frequency, statistic, source_unit, unit in table_rows:
        labels = [name.strip(" `") for name in names.split(",")]
        product = labels[-1]
        variant = labels[0] if len(labels) == 2 else None
        assert file_name.startswith("S/" if quantity == "stage" else "Q/")
        assert ("15min" in file_name) == product.endswith("_15min")
        rows = series.filter(pl.col("product_id") == product)
        rows = rows.filter(pl.col("variant").is_null() if variant is None else pl.col("variant") == variant)
        assert rows["station_id"].n_unique() == 385
        assert set(rows["quantity"]) == {quantity}
        assert set(rows["published_id"]) == {field}
        assert set(rows["frequency"].to_list()) == {frequencies[frequency]}
        assert set(rows["statistic"]) == {statistics[statistic]}
        assert set(rows["source_unit"]) == {source_unit}
        assert set(rows["unit"]) == {units[unit]}
        assert set(rows["time_zone"]) == {"+00:00", "+01:00", "+02:00"}
        covered.add((product, variant))
    assert covered == set(series.select("product_id", "variant").unique().rows())

    # Vertical facts stated on the page.
    stage = series.filter(pl.col("quantity") == "stage")
    relative = stage.filter(pl.col("variant") == "relative")
    others = stage.filter(pl.col("variant").is_null() | (pl.col("variant") == "absolute"))
    assert set(relative["vertical_reference"]) == {"gauge_zero"}
    assert set(stage["vertical_datum"].to_list()) == {None}
    # HydroNet is silent on what the gauge zero refers to; the other stage datums are not established.
    assert set(relative["vertical_datum_state"]) == {"source_silent"}
    assert set(others["vertical_datum_state"]) == {"not_established"}
    assert "so `vertical_datum` is `source_silent`" in page
    assert set(others["vertical_reference"].to_list()) == {None}
    assert rr.series(rr.find(provider="ie_epa", vertical_reference="above_sea_level", on_issue="ignore")).height == 0

    # Station metadata and terms.
    metadata = rr.metadata(rr.find(provider="ie_epa", station="26029")).row(0, named=True)
    assert metadata["station_name"] == "DOWRA"
    assert metadata["water_body_name_field"] == ["WTO_OBJECT"]
    assert metadata["water_body_name_value"] == ["SHANNON"]
    assert metadata["drainage_area_field"] == ["CATCHMENT_SIZE"]
    assert metadata["elevation_field"] is None
    assert rr.metadata(rr.find(provider="ie_epa", station="16121")).row(0, named=True)["water_body_name_value"] == [
        "ANNER"
    ]
    descriptor = rr.describe("ie_epa")
    assert descriptor["license"] == "CC BY 4.0"
    assert "citation" not in descriptor or descriptor["citation"] is None
    assert json.loads((CATALOGUE / "provider.json").read_text())["citation"] is None

    # Links from the rest of the documentation.
    assert "providers/ie_epa.md" in (ROOT / "docs/README.md").read_text()
    assert "providers/ie_epa.md" in (ROOT / "mkdocs.yml").read_text()
    assert (
        "| Ireland | Environmental Protection Agency (EPA), HydroNet | `ie_epa` | 385 | Open |"
        in (ROOT / "README.md").read_text()
    )
    station_metadata = (ROOT / "docs/station-metadata.md").read_text()
    assert "| [`ie_epa`](providers/ie_epa.md) | `station_name` | `WTO_OBJECT` | `CATCHMENT_SIZE` (km²) | — |" in (
        station_metadata
    )
    assert "[The EPA's terms](providers/ie_epa.md#terms-and-citation)" in station_metadata


class _ExampleReplay:
    """Serve the retained example captures by URL with their recorded retrieval time."""

    def __init__(self, root: Path) -> None:
        self.captures: dict[str, Path] = {}
        for receipt in (root / SCOPE / "web").glob("*.receipt.json"):
            url = json.loads(receipt.read_text())["url"]
            assert url not in self.captures, url
            self.captures[url] = receipt
        self.urls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        assert not request.params
        self.urls.append(request.url)
        receipt_path = self.captures[request.url]
        receipt = json.loads(receipt_path.read_text())
        assert receipt["http_status"] == 200
        return TransportResponse(
            content=receipt_path.with_name(receipt["recording_id"] + ".body").read_bytes(),
            status_code=receipt["http_status"],
            retrieved_at=datetime.fromisoformat(receipt["retrieved_at"]).astimezone(UTC),
            content_type=receipt["media_type"],
            url=request.url,
            request_parameters={},
        )


@pytest.mark.recorded(SCOPE)
def test_ie_epa_page_examples_match_the_live_captures(
    retained_evidence_root: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    transport = _ExampleReplay(retained_evidence_root)
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)
    monkeypatch.chdir(tmp_path)

    examples = _examples(PAGE.read_text())
    assert len(examples) == 2
    expected_urls = [f"{BASE}/MON/26029/Q/complete_daymean.zip", f"{BASE}/KIK/16121/S/complete_15min.zip"]
    for index, ((code, expected), url) in enumerate(zip(examples, expected_urls, strict=True)):
        monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / f"cache-{index}"))
        transport.urls.clear()
        output = io.StringIO()
        with redirect_stdout(output):
            exec(compile(code, f"ie_epa.md:example-{index}", "exec"), {})
        assert output.getvalue() == expected
        # The whole file is downloaded once; both stage variants come from that one download.
        assert transport.urls == [url]
