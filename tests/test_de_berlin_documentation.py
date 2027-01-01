"""Documentation contracts and replayable example verification for Germany (Berlin) Wasserportal Berlin (`de_berlin`)."""

from __future__ import annotations

import ast
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.providers.de_berlin.origins import CKAN_PACKAGE_URL
from rivretrieve._internal.providers.de_berlin.series import PRODUCT_SPECS
from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse

ROOT = Path(__file__).resolve().parents[1]
GUIDE_PATH = ROOT / "docs/providers/de_berlin.md"
VISION_PATH = ROOT / "planning/visions/2026-12-31-de-berlin-user-documentation.md"

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")

_FREQUENCY_LABELS = {
    "P1D": "`P1D`",
    "P1M": "`P1M`",
    "PT15M": "`PT15M`",
}
_STATISTIC_LABELS = {
    "mean": "Mean",
    "min": "Min",
    "max": "Max",
}


def _python_and_output_blocks(markdown: str) -> tuple[list[str], list[str]]:
    python_blocks = re.findall(r"```python\n(.*?)```", markdown, re.DOTALL)
    output_blocks = re.findall(r"Output:\s*\n+```text\n(.*?)```", markdown, re.DOTALL)
    return python_blocks, output_blocks


def _parse_retrieval_table(markdown: str) -> list[tuple[str, str, str, str, str, str]]:
    header = "| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |"
    lines = markdown.splitlines()
    start = lines.index(header)
    rows: list[tuple[str, str, str, str, str, str]] = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        assert len(cells) == 6, line
        rows.append((cells[0], cells[1], cells[2], cells[3], cells[4], cells[5]))
    return rows


def test_de_berlin_guide_is_linked_plain_and_matches_packaged_catalogue() -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    vision = VISION_PATH.read_text(encoding="utf-8")

    assert "\u2014" not in guide, "guide must not contain em dashes"
    assert " -- " not in guide, "guide must not contain spaced double hyphens"
    assert not guide.startswith("---"), "guide must not contain YAML frontmatter"
    assert "Port in progress" not in guide
    assert "product_id" not in guide, "guide must avoid internal column product_id"
    assert "result.outcomes" not in guide, "guide must avoid internal attribute result.outcomes"
    assert "| Request policy |" in guide
    assert 'rr.policy("de_berlin")' in guide
    assert "../request-policies.md#policies-by-provider" in guide
    assert "| Station metadata |" in guide
    assert 'rr.metadata_fields("de_berlin")' in guide
    assert "../station-metadata.md#fields-by-provider" in guide
    assert "de_berlin.observation" in guide
    assert "occurrence_timestamp" in guide
    assert CKAN_PACKAGE_URL in guide
    assert "Step 6" not in guide
    assert "dl-de/by-2-0" in vision

    docs_index = (ROOT / "docs/README.md").read_text(encoding="utf-8")
    mkdocs_cfg = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    metadata_doc = (ROOT / "docs/station-metadata.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    niwis_guide = (GUIDE_PATH.parent / "de_niwis.md").read_text(encoding="utf-8")

    assert "- [Germany (Berlin): SenMVKU (Wasserportal Berlin)](providers/de_berlin.md)" in docs_index
    assert "- Germany (Berlin, Wasserportal Berlin): providers/de_berlin.md" in mkdocs_cfg
    assert "[`de_berlin`](providers/de_berlin.md)" in metadata_doc
    assert "[SenMVKU / Wasserportal Berlin's terms](providers/de_berlin.md#terms-and-citation)" in metadata_doc
    assert (
        "| Germany | [Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU), Wasserportal Berlin]"
        "(https://rivretrieve.github.io/providers/de_berlin/) | `de_berlin` | 118 | Open |" in readme
    )
    assert "`de_berlin`" in niwis_guide
    assert "(de_berlin.md)" in niwis_guide

    selected = rr.find(provider="de_berlin")
    catalogue_root = ROOT / "src/rivretrieve/_internal/providers/de_berlin/catalogue"
    stations = pl.read_parquet(catalogue_root / "stations.parquet")
    provider_json = json.loads((catalogue_root / "provider.json").read_text(encoding="utf-8"))
    series_frame = rr.as_frame(selected)

    assert stations.height == 118
    assert series_frame["station_id"].n_unique() == 118
    assert series_frame.height == 918

    meta = rr.metadata(selected, extra=True)
    assert meta["elevation_m"].null_count() == 12
    assert meta.filter(pl.col("elevation_m").is_not_null())["elevation_datum"].unique().to_list() == ["NHN"]
    assert set(rr.metadata_fields("de_berlin").filter(pl.col("in_extra"))["column"].to_list()) == {
        "Betreiber",
        "Ausprägung",
        "Flusskilometer",
        "Messstellenstatus",
    }

    descriptor = rr.describe("de_berlin")
    assert descriptor["license"] == "dl-de/by-2-0"
    assert descriptor["citation"] == "Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]"
    assert provider_json["license"] == "dl-de/by-2-0"


def test_de_berlin_six_column_retrieval_table_matches_all_15_products() -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    rows = _parse_retrieval_table(guide)
    assert len(rows) == len(PRODUCT_SPECS) == 15

    packaged = rr.as_frame(rr.find(provider="de_berlin")).unique(subset=["product_id"])
    by_product = {row["product_id"]: row for row in packaged.iter_rows(named=True)}
    assert len(by_product) == 15

    seen_native_ids: set[str] = set()
    for qty_cell, source_cell, freq_cell, stat_cell, src_unit_cell, ret_unit_cell in rows:
        match = re.fullmatch(r"`([^`]+)`", source_cell)
        assert match is not None, source_cell
        native_id = match.group(1)
        spec = next((item for item in PRODUCT_SPECS if item.native_id == native_id), None)
        assert spec is not None, f"Table row does not match any ProductSpec: {source_cell}"
        seen_native_ids.add(spec.native_id)

        row = by_product[spec.product_id]
        assert qty_cell == f"`{spec.quantity}`"
        assert freq_cell == _FREQUENCY_LABELS[row["frequency"]]
        assert stat_cell == _STATISTIC_LABELS[row["statistic"]]
        assert src_unit_cell == f"`{row['source_unit']}`"
        assert ret_unit_cell == f"`{row['unit']}`"

    assert len(seen_native_ids) == 15


def test_de_berlin_documented_python_examples_match_exact_output(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    guide = GUIDE_PATH.read_text(encoding="utf-8")
    python_blocks, output_blocks = _python_and_output_blocks(guide)
    assert len(python_blocks) == 2
    assert len(output_blocks) == 2
    for block in python_blocks:
        ast.parse(block)

    odf_5827700 = (
        'Datum;Tagesmittelwert;"Stationsnummer: 5827700";"Stationsname: Sophienwerder";'
        '"Gewässer: Spree";"Durchfluss in m³/s";"Fehlwerte: -777"\n'
        "01.01.2025;27,6\n"
        "02.01.2025;28,4\n"
        "03.01.2025;27,7\n"
        "04.01.2025;29,0\n"
        "05.01.2025;29,2\n"
    ).encode("iso-8859-15")
    owt_141 = (
        'Datum;Tagesminimum;"Zeitpunkt Minimum";Tagesmittelwert;Tagesmaximum;"Zeitpunkt Maximum";'
        '"Stationsnummer: 141";"Stationsname: MS Mühlendammschleuse";"Gewässer: Spree";'
        '"Wasssertemperatur in °C";"Fehlwerte: -777"\n'
        '01.01.2025;3,71;"01.01.2025 09:15";3,76;3,82;"01.01.2025 01:00"\n'
        '02.01.2025;3,78;"02.01.2025 23:45";3,87;3,93;"02.01.2025 07:30"\n'
        '03.01.2025;3,29;"03.01.2025 23:45";3,52;3,77;"03.01.2025 00:00"\n'
    ).encode("iso-8859-15")

    retrieved_at = datetime(2027, 1, 1, 8, 0, 0, tzinfo=UTC)

    class _StubTransport:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, str, str]] = []

        def send(self, request: TransportRequest) -> TransportResponse:
            assert request.method is HttpMethod.GET
            assert request.url == "https://wasserportal.berlin.de/station.php"
            params = {str(k): str(v) for k, v in (request.params or {}).items()}
            key = (params["station"], params["thema"], params["sreihe"], params["smode"])
            self.calls.append(key)
            if key == ("5827700", "odf", "tw", "c"):
                body = odf_5827700
            elif key == ("141", "owt", "tw", "c"):
                body = owt_141
            else:
                raise AssertionError(f"Unexpected request key: {key!r}")
            return TransportResponse(
                content=body,
                status_code=200,
                retrieved_at=retrieved_at,
                content_type="text/csv; charset=utf-8",
                url=request.url,
                request_parameters=params,
            )

        def close(self) -> None:
            return None

    transport = _StubTransport()
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport)

    for block, expected_out in zip(python_blocks, output_blocks, strict=True):
        scope: dict[str, object] = {}
        exec(compile(block, str(GUIDE_PATH), "exec"), scope)
        assert capsys.readouterr().out == expected_out

    assert transport.calls == [("5827700", "odf", "tw", "c"), ("141", "owt", "tw", "c")]
