"""Check the Environment Agency (``uk_ea``) provider page against the packaged catalogue and the code."""

from __future__ import annotations

import io
import re
import socket
from collections.abc import Mapping
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.providers.uk_ea.annotations import UK_EA_READINGS_SCHEMA
from rivretrieve._internal.transport import SenderResponse
from tests.test_uk_ea_public import _NOT_FOUND, FELSTED, STATION, _inside, _json, _measure, _readings, _row, _Source

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/providers/uk_ea.md"

# Readings the live API returned for Felsted on 22 December 2026, with the neighbours a padded request also gets.
_FELSTED_READINGS = [
    _row(f"{day}T09:00:00", value, completeness="Complete", valid="10000", invalid="0", missing="0")
    for day, value in (
        ("2020-01-01", 0.627),
        ("2020-01-02", 0.604),
        ("2020-01-03", 0.715),
        ("2020-01-04", 0.914),
        ("2020-01-05", 0.782),
    )
]
_PADDING = [_row("2019-12-31T09:00:00", 91.0), _row("2020-01-06T09:00:00", 92.0)]


@pytest.fixture(scope="module")
def page() -> str:
    return PAGE.read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def deny(*args: object, **kwargs: object) -> None:
        pytest.fail("uk_ea documentation test attempted real network access")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))


def _table(page: str, header: str) -> list[list[str]]:
    """Return the body cells of the one table that starts with ``header``."""
    [body] = re.findall(re.escape(header) + r"\n\|[-|]+\|\n((?:\|.*\|\n)+)", page)
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in body.splitlines()]


def _felsted_source() -> _Source:
    rows = sorted(_FELSTED_READINGS + _PADDING, key=lambda row: str(row["dateTime"]))
    return _Source(lambda measure, params: _readings(measure, _inside(rows, params)))


def test_page_example_prints_the_documented_output(monkeypatch: pytest.MonkeyPatch, page: str) -> None:
    source = _felsted_source()
    monkeypatch.setattr(discovery, "HttpClient", lambda: source)
    [(code, expected)] = re.findall(r"```python\n(.*?)```\n\nOutput:\n\n```text\n(.*?)```", page, re.DOTALL)
    namespace: dict[str, object] = {}
    captured = io.StringIO()
    with redirect_stdout(captured):
        exec(compile(code, "uk_ea.md:example", "exec"), namespace)

    assert captured.getvalue() == expected
    assert source.measures == [_measure("discharge_daily_mean", FELSTED)]


def test_window_bounds_select_on_the_published_timestamp(monkeypatch: pytest.MonkeyPatch, page: str) -> None:
    assert '`end` such as `"2020-01-05T08:00"`' in page
    monkeypatch.setattr(discovery, "HttpClient", _felsted_source)
    selection = rr.find(provider="uk_ea", station=FELSTED, quantity="discharge", frequency="P1D", statistic="mean")
    result = rr.fetch(selection, start="2020-01-04", end="2020-01-05T08:00", on_issue="raise")
    assert result.data["time"].to_list() == [datetime(2020, 1, 4, 9)]


def test_station_lookup_advice_matches_the_catalogue(page: str) -> None:
    stations = rr.metadata(rr.find(provider="uk_ea"), extra=True)
    named = stations.filter(pl.col("station_name").str.contains("Teddington"))
    assert dict(named.select("station_name", "water_body_name").rows()) == {
        "Teddington": "Carrant Brook",
        "Teddington Lock": "River Thames",
    }

    prose = " ".join(page.split())
    assert "`Teddington` is on Carrant Brook, while the Thames gauge is `Teddington Lock`" in prose

    numbers = stations.drop_nulls("nrfaStationID")
    [lookup] = re.findall(r"```python\n(all_stations.*?)```", page, re.DOTALL)
    namespace: dict[str, object] = {"rr": rr, "pl": pl}
    exec(compile(lookup, "uk_ea.md:nrfa-lookup", "exec"), namespace)
    assert namespace["felsted"]["station_id"].to_list() == [FELSTED]  # type: ignore[index]
    assert "Felsted is `37020`" in page and "At Wellow (NRFA number `53009`)" in prose
    assert "One number, `28007`, is given for two EA stations" in prose
    assert numbers.filter(pl.col("nrfaStationID") == "37020")["station_id"].to_list() == [FELSTED]
    assert numbers.filter(pl.col("nrfaStationID") == "53009")["station_name"].to_list() == ["Wellow"]
    assert numbers.filter(pl.col("nrfaStationID").is_duplicated())["nrfaStationID"].to_list() == ["28007", "28007"]
    assert f"{numbers.height} of the {stations.height:,} stations" in page
    assert f"| {stations.height:,} stations," in page

    assert stations["elevation_m"].null_count() == stations.height
    assert set(stations["crs"]) == {"unknown"}
    for shared, published in (("station_name", "label"), ("water_body_name", "riverName")):
        several = stations.filter(pl.col(published).list.len() > 1)
        assert several.height > 0
        assert several[shared].null_count() == several.height


def test_product_tables_match_the_catalogue(page: str) -> None:
    series = rr.series(rr.find(provider="uk_ea"))
    frequencies = {"15 minutes": "PT15M", "Daily": "P1D"}
    statistics = {"Instantaneous": "instantaneous", "Mean": "mean", "Minimum": "min", "Maximum": "max"}

    documented = set()
    header = "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
    for quantity, field, frequency, statistic, source_unit, unit in _table(page, header):
        [(parameter, product)] = re.findall(r"^`(\w+)` \(`(\w+)`\)$", field)
        assert parameter == {"discharge": "flow", "stage": "level", "temperature": "TEMPERATURE"}[quantity.strip("`")]
        documented.add(
            (product, quantity.strip("`"), frequencies[frequency], statistics[statistic], source_unit, unit, None)
        )
    columns = ("product_id", "quantity", "frequency", "statistic", "source_unit", "unit", "variant")
    assert documented == set(series.select(columns).unique().rows())
    assert len(documented) == 11

    days = {"water day, `09:00+00:00`": "09:00+00:00", "not applicable": None, "unknown": None}
    anchors = {"start of the water day": "start", "unknown": None}
    meaning = {}
    for products, support, day, anchor in _table(
        page, "| Product | Temporal support | Day | What the timestamp marks |"
    ):
        for product in re.findall(r"`(\w+)`", products):
            assert product not in meaning
            meaning[product] = (
                support.strip("`"),
                days[day],
                anchors[anchor],
            )
    facts = series.select("product_id", "temporal_support", "day_definition", "timestamp_anchor").unique().rows()
    assert meaning == {product: tuple(values) for product, *values in facts}
    assert set(series["time_zone"]) == {"+00:00"}
    assert set(series.filter(pl.col("quantity") == "stage")["vertical_datum_state"]) == {"source_silent"}


def test_station_counts_and_availability_match_the_catalogue(page: str) -> None:
    series = rr.series(rr.find(provider="uk_ea"))
    assert not series.select("station_id", "product_id").is_duplicated().any()
    counts = dict(series.group_by("quantity").agg(pl.col("station_id").n_unique()).rows())
    prose = " ".join(page.split())
    assert (
        f"discharge at {counts['discharge']:,} stations, river level at {counts['stage']:,} "
        f"and water temperature at {counts['temperature']}." in prose
    )
    per_product = series.group_by("quantity", "product_id").agg(pl.col("station_id").n_unique().alias("stations"))
    assert all(stations == counts[quantity] for quantity, _, stations in per_product.rows())


def test_missing_empty_unpublished_and_failed_appear_where_the_page_says(
    monkeypatch: pytest.MonkeyPatch, page: str
) -> None:
    missing, empty, unpublished, failed = (
        "discharge_daily_max",
        "discharge_daily_mean",
        "discharge_daily_min",
        "stage_daily_max",
    )

    def measure(identity: str) -> SenderResponse:
        absent = identity == _measure(unpublished)
        return _json(_NOT_FOUND, 404) if absent else _json({"items": [{"@id": identity}]})

    def readings(identity: str, params: Mapping[str, str]) -> SenderResponse:
        if identity == _measure(failed):
            return SenderResponse(b"busy", 400, "text/plain")
        rows = [_row("2024-05-02T22:00:00", None, "Missing")] if identity == _measure(missing) else []
        return _readings(identity, rows)

    source = _Source(readings, measure)
    monkeypatch.setattr(discovery, "HttpClient", lambda: source)
    selection = rr.find(provider="uk_ea", station=STATION, frequency="P1D")
    result = rr.fetch(selection, start="2024-05-01", end="2024-05-03", on_issue="ignore")

    observed = {}
    outcomes = dict(rr.series(result).select("product_id", "outcomes").rows())
    statuses = {outcome.product_id: outcome.status.value for outcome in result.outcomes}
    issues = {str(issue.details["product_id"]): (issue.severity, issue.code) for issue in result.issues}
    for product in (missing, empty, unpublished, failed):
        assert outcomes[product] == [statuses[product]]
        rows = result.data.filter(pl.col("product_id") == product)["value"].to_list()
        observed[product] = (rows, statuses[product], issues.get(product))
    assert observed == {
        missing: ([None], "success", None),
        empty: ([], "empty", None),
        unpublished: ([], "no_match", ("warning", "source.no_match")),
        failed: ([], "failed", ("error", "source.request_failed")),
    }

    documented = [
        (rows, outcome.strip("`"), issue)
        for _, rows, outcome, issue in _table(page, "| Result | Rows in `result.data` | Outcome | `result.issues` |")
    ]
    assert documented == [
        ("A row with a null `value` and `quality` `Missing`", "success", "None"),
        ("None", "empty", "None"),
        ("None", "no_match", "Warning `source.no_match`"),
        ("None from that request", "failed", "An error, such as `source.request_failed`"),
    ]

    nothing = rr.fetch(rr.pick(selection, quantity="discharge", statistic="mean"), start="2024-05-01", end="2024-05-03")
    assert nothing.to_polars(annotations=True).is_empty()
    with pytest.raises(ValueError, match="quality"):
        nothing.to_polars(annotations=["quality"])


def test_annotations_terms_and_public_names_match_the_code(page: str) -> None:
    assert UK_EA_READINGS_SCHEMA.schema_id in page
    fields = [
        name
        for row in _table(page, "| Field | Meaning in the Hydrology API reference |")
        for name in re.findall(r"`(\w+)`", row[0])
    ]
    assert fields == [field.name for field in UK_EA_READINGS_SCHEMA.fields]

    descriptor = rr.describe("uk_ea")
    assert f"> {descriptor['citation']}\n" in page
    assert f"licence as `{descriptor['license']}`" in page

    for name in re.findall(r"\brr\.([A-Za-z_]\w*)", page):
        assert hasattr(rr, name), f"docs/providers/uk_ea.md names missing rr.{name}"


def test_page_is_finished_and_linked_from_the_indexes(page: str) -> None:
    assert "in progress" not in page.lower()
    assert "\u2014" not in page, "docs/AGENTS.md forbids em dashes"
    assert "](../station-metadata.md#fields-by-provider)" in page
    assert re.search(r"^\| Credentials \|.*\n\| Request policy \|.*#policies-by-provider\)", page, re.MULTILINE)
    for index in ("docs/README.md", "mkdocs.yml"):
        assert "providers/uk_ea.md" in (ROOT / index).read_text(encoding="utf-8")
    for index in ("docs/station-metadata.md", "docs/request-policies.md"):
        assert "[`uk_ea`](providers/uk_ea.md)" in (ROOT / index).read_text(encoding="utf-8")
    assert "| `uk_ea` | 2,984 | Open |" in (ROOT / "README.md").read_text(encoding="utf-8")
