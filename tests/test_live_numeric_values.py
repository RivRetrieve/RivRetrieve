"""Live publisher numeric cells must fit finite native Float64 observations."""

import json
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime
from functools import lru_cache
from importlib import import_module
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import openpyxl
import pytest
from polars.testing import assert_frame_equal

from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.recordings import read_recording

BAD = ("huge_integer", "large_exponent", "nan", "infinity", "negative_infinity")
TOKENS = {
    "huge_integer": "9" * 401,
    "large_exponent": "1e400",
    "nan": "NaN",
    "infinity": "Infinity",
    "negative_infinity": "-Infinity",
    "zero": "0",
    "finite": "1.25",
    "null": "null",
}


@lru_cache
def _source(retained_evidence_root: Path, provider):
    config = import_module(f"rivretrieve._internal.providers.{provider}.config").config()
    parse = import_module(f"rivretrieve._internal.providers.{provider}.parse").parse
    cases = {
        "fr_hubeau": ("fr_hubeau_1011000101_QmnJ_padded.recording.json", "1011000101", "discharge_daily_mean"),
        "no_nve": (
            "no_nve_109.42.0_1001_1440_version-2_2024-01-01_2024-01-03.recording.json",
            "109.42.0",
            "discharge_daily_mean",
        ),
        "lt_lhmt": ("lt_lhmt_anyksciu-vms_2023-06.recording.json", "anyksciu-vms", "stage_daily_mean"),
        "th_thaiwater": ("th_thaiwater_1373273_2026-08-01_2026-08-02.recording.json", "1373273", "stage_reported"),
        "cz_chmi": ("cz_chmi_0-203-1-000400_DQ_2023.recording.json", "0-203-1-000400", "stage_daily_mean"),
        "ba_fhmzbih": ("ba_fhmzbih_4024_H_1Y.recording.json", "4024", "stage_reported"),
    }
    filename, station, product = cases[provider]
    recording = read_recording(retained_evidence_root / "tests/test_data" / filename)
    source = Payload(
        config.products[ProductId(product)].coordinates,
        ((station, ProductId(product)),),
        _make_fetch_window(
            WindowEndpoint.from_datetime(datetime(2000, 1, 1)), WindowEndpoint.from_datetime(datetime(2030, 1, 1))
        ),
        recording.content,
        SourceCallOrigin(
            recording.request.url,
            recording.request.parameters or {},
            recording.status_code,
            recording.retrieved_at,
            recording.content_type,
            UnknownOriginFact(),
            UnknownOriginFact(),
        ),
        recording.prerequisite_calls,
    )
    if provider in ("lt_lhmt", "th_thaiwater", "cz_chmi"):
        sibling = {
            "lt_lhmt": "discharge_daily_mean",
            "th_thaiwater": "discharge_reported",
            "cz_chmi": "discharge_daily_mean",
        }[provider]
        source = replace(source, station_products=(*source.station_products, (station, ProductId(sibling))))
    if provider == "cz_chmi":
        from rivretrieve._internal.providers.cz_chmi.fetch import CzChmiRequestCoordinates

        source = replace(source, source_coordinates=SourceCoordinates(CzChmiRequestCoordinates("DQ", ("HD", "QD"))))
    if provider == "no_nve":
        document = json.loads(source.content)
        sibling = read_recording(
            retained_evidence_root
            / "tests/test_data"
            / "no_nve_109.42.0_1001_1440_version-1_2024-01-01_2024-01-03.recording.json"
        )
        document["data"].extend(json.loads(sibling.content)["data"])
        source = replace(source, content=json.dumps(document).encode())
    baseline = parse(source, config)
    target = next(
        s
        for s in baseline.series
        if s.product_id == product and (provider != "no_nve" or s.identity.published_id == "2")
    )
    return config, parse, source, baseline, target.series_id


def _mutated(provider, source, mutation):
    if provider == "ba_fhmzbih":
        if mutation == "huge_integer":
            # Preserve the real workbook structure and publish an integer numeric cell,
            # rather than forcing the XLSX writer to coerce a Python integer to float.
            output = BytesIO()
            with ZipFile(BytesIO(source.content)) as original, ZipFile(output, "w") as changed:
                for item in original.infolist():
                    content = original.read(item.filename)
                    if item.filename == "xl/worksheets/sheet1.xml":
                        root = ET.fromstring(content)
                        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                        cell = root.find(".//s:c[@r='B9']", ns)
                        assert cell is not None
                        cell.set("t", "n")
                        value = cell.find("s:v", ns)
                        assert value is not None
                        value.text = TOKENS[mutation]
                        content = ET.tostring(root)
                    changed.writestr(item, content)
            return output.getvalue()
        workbook = openpyxl.load_workbook(BytesIO(source.content))
        sheet = workbook.worksheets[0]
        sheet["B9"] = None if mutation == "null" else (True if mutation == "boolean" else TOKENS[mutation])
        output = BytesIO()
        workbook.save(output)
        workbook.close()
        return output.getvalue()
    document = json.loads(source.content)
    marker = "__NUMERIC_TEST_CELL__"
    if provider == "fr_hubeau":
        document["data"][0]["resultat_obs_elab"] = marker
    elif provider == "no_nve":
        document["data"][0]["observations"][0]["value"] = marker
    elif provider == "lt_lhmt":
        document["observations"][0]["waterLevel"] = marker
    elif provider == "th_thaiwater":
        document["data"]["graph_data"][0]["value"] = marker
    elif provider == "cz_chmi":
        document["tsList"][0]["tsData"]["data"]["values"][0][1] = marker
    return json.dumps(document).encode().replace(json.dumps(marker).encode(), TOKENS[mutation].encode())


@pytest.mark.parametrize(
    ("provider", "mutation"),
    [
        pytest.param(provider, mutation, marks=pytest.mark.recorded(*requirements))
        for provider, requirements in (
            (
                "fr_hubeau",
                ("tests/test_data/fr_hubeau_1011000101_QmnJ_padded.recording.json",),
            ),
            (
                "no_nve",
                (
                    "tests/test_data/no_nve_109.42.0_1001_1440_version-2_2024-01-01_2024-01-03.recording.json",
                    "tests/test_data/no_nve_109.42.0_1001_1440_version-1_2024-01-01_2024-01-03.recording.json",
                ),
            ),
            (
                "lt_lhmt",
                ("tests/test_data/lt_lhmt_anyksciu-vms_2023-06.recording.json",),
            ),
            (
                "th_thaiwater",
                ("tests/test_data/th_thaiwater_1373273_2026-08-01_2026-08-02.recording.json",),
            ),
            (
                "cz_chmi",
                ("tests/test_data/cz_chmi_0-203-1-000400_DQ_2023.recording.json",),
            ),
            (
                "ba_fhmzbih",
                ("tests/test_data/ba_fhmzbih_4024_H_1Y.recording.json",),
            ),
        )
        for mutation in (*BAD, "zero", "finite", "null")
    ],
)
def test_actual_live_parser_isolates_unrepresentable_numeric_cells(retained_evidence_root: Path, provider, mutation):
    config, parse, source, baseline, target = _source(retained_evidence_root, provider)
    changed = parse(replace(source, content=_mutated(provider, source, mutation)), config)
    outcome = next(item for item in changed.outcomes if item.series_id == target)
    if mutation in BAD:
        assert outcome.status == "unsupported", (provider, mutation, outcome)
        assert outcome.reason
        assert changed.rows.filter(changed.rows["series_id"] == target).is_empty()
    else:
        assert outcome.status == "success"
        assert changed.rows.height == baseline.rows.height
        changed_value = changed.rows.filter(changed.rows["series_id"] == target)["value"][0]
        assert changed_value == {"zero": 0.0, "finite": 1.25, "null": None}[mutation]
    assert_frame_equal(
        changed.rows.filter(changed.rows["series_id"] != target),
        baseline.rows.filter(baseline.rows["series_id"] != target),
    )


@pytest.mark.recorded("tests/test_data/ba_fhmzbih_4024_H_1Y.recording.json")
def test_workbook_boolean_is_not_a_numeric_observation(retained_evidence_root: Path):
    config, parse, source, _, target = _source(retained_evidence_root, "ba_fhmzbih")
    changed = parse(replace(source, content=_mutated("ba_fhmzbih", source, "boolean")), config)
    assert next(item for item in changed.outcomes if item.series_id == target).status == "unsupported"


@pytest.mark.parametrize("mutation", [*BAD, "zero", "finite", "null"])
@pytest.mark.recorded("tests/recordings/br_ana/HidroSerieCotas_15400000_2020-01-01_2020-01-31.recording.json")
def test_ana_decimal_string_guard_preserves_consistency_sibling(retained_evidence_root: Path, mutation):
    from rivretrieve._internal.providers.br_ana.config import config
    from rivretrieve._internal.providers.br_ana.parse import parse
    from tests.test_representative_source_series import payload

    source = payload(
        retained_evidence_root,
        "tests/recordings/br_ana/HidroSerieCotas_15400000_2020-01-01_2020-01-31.recording.json",
        "15400000",
        "stage_daily_mean_bruto",
        config(),
        "2020-01-01",
        "2020-01-31",
    )
    baseline = parse(source, config())
    document = json.loads(source.content)
    for row in document["items"]:
        if row["Mediadiaria"] == "1" and row["nivelconsistencia"] == "1":
            row["Cota_01"] = None if mutation == "null" else TOKENS[mutation]
    changed = parse(replace(source, content=json.dumps(document).encode()), config())
    target = next(series.series_id for series in changed.series if series.variant == "bruto")
    assert next(outcome for outcome in changed.outcomes if outcome.series_id == target).status == (
        "unsupported" if mutation in BAD else "success"
    )
    assert_frame_equal(
        changed.rows.filter(changed.rows["series_id"] != target),
        baseline.rows.filter(baseline.rows["series_id"] != target),
    )


@pytest.mark.parametrize("wire_format", ["owf_csv", "pegel_bgis_json", "pegel_longterm_json"])
@pytest.mark.parametrize("mutation", [*BAD, "boolean", "zero", "finite", "null"])
@pytest.mark.recorded("maintenance/observations/at_ehyd/retrieval")
def test_at_ehyd_numeric_guards_reject_unrepresentable_cells_across_wire_formats(
    retained_evidence_root: Path, wire_format: str, mutation: str
) -> None:
    from rivretrieve._internal.providers.at_ehyd.config import AtEhydPegelEndpointCoordinates
    from rivretrieve._internal.providers.at_ehyd.config import config as at_config
    from rivretrieve._internal.providers.at_ehyd.parse import parse as at_parse
    from rivretrieve._internal.source_series import OutcomeStatus
    from tests.test_at_ehyd_retrieval_recorded import _capture, _origin_from_receipt

    cfg = at_config()
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2000, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2030, 1, 1)),
    )

    if wire_format == "owf_csv":
        body, rcpt = _capture(retained_evidence_root, "access", "owf-209486-file5-q-tagesmittel")
        prod = ProductId("owf_abfl_tagesmittel")
        source = Payload(cfg.products[prod].coordinates, (("209486", prod),), win, body, _origin_from_receipt(rcpt), ())
        baseline = at_parse(source, cfg)
        header, sep, values = body.partition(b"Werte:")
        lines = values.decode("cp1252").splitlines(keepends=True)
        first_idx = next(i for i, line in enumerate(lines) if ";" in line and "Lücke" not in line)
        ts_part = lines[first_idx].split(";", 1)[0]
        token_map = {
            **TOKENS,
            "boolean": "true",
            "finite": "1,25",
            "null": "Lücke",
        }
        lines[first_idx] = f"{ts_part}; {token_map[mutation]}\r\n"
        mutated_bytes = header + sep + "".join(lines).encode("cp1252")
    else:
        capture_name, subsystem, prod, sibling_prod = (
            (
                "pegel-bgis-209486",
                "pegel_bgis",
                ProductId("pegel_bgis_abfluss"),
                ProductId("pegel_bgis_wasserstand"),
            )
            if wire_format == "pegel_bgis_json"
            else (
                "pegel-longterm-209486",
                "pegel_longterm",
                ProductId("pegel_longterm_abfluss"),
                ProductId("pegel_longterm_wasserstand"),
            )
        )
        body, rcpt = _capture(retained_evidence_root, "access", capture_name)
        source = Payload(
            SourceCoordinates(AtEhydPegelEndpointCoordinates(subsystem)),
            (("209486", prod), ("209486", sibling_prod)),
            win,
            body,
            _origin_from_receipt(rcpt),
            (),
        )
        baseline = at_parse(source, cfg)
        doc = json.loads(body)
        field = "data" if wire_format == "pegel_bgis_json" else "current_value"
        marker = "__AT_EHYD_NUMERIC_CELL__"
        doc[field][0] = marker
        raw_token = "true" if mutation == "boolean" else TOKENS[mutation]
        mutated_bytes = json.dumps(doc).encode().replace(json.dumps(marker).encode(), raw_token.encode())

    changed = at_parse(replace(source, content=mutated_bytes), cfg)
    if mutation in (*BAD, "boolean"):
        prod_outcomes = [item for item in changed.outcomes if item.product_id == str(prod)]
        assert [item.status for item in prod_outcomes] == [OutcomeStatus.FAILED], (wire_format, mutation)
        assert prod_outcomes[0].reason
        assert changed.rows.is_empty()
        if wire_format != "owf_csv":
            sibling_outcomes = [item for item in changed.outcomes if item.product_id != str(prod)]
            assert [item.status for item in sibling_outcomes] == [OutcomeStatus.NO_MATCH]
    elif wire_format == "owf_csv" and mutation == "null":
        # In owf CSVs, Lücke is an omitted gap-transition marker rather than a numeric row.
        assert any(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height - 1
        assert_frame_equal(changed.rows, baseline.rows.slice(1))
    else:
        assert any(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25, "null": None}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("mutation", [*BAD, "boolean", "zero", "finite", "null"])
@pytest.mark.recorded("maintenance/observations/ar_ina/retrieval")
def test_ar_ina_numeric_guards_reject_unrepresentable_cells(retained_evidence_root: Path, mutation: str) -> None:
    from urllib.parse import parse_qs, urlsplit  # noqa: TID251 - URL parsing for retained receipt replay only

    from rivretrieve._internal.providers.ar_ina.config import ArInaSourceCoordinates
    from rivretrieve._internal.providers.ar_ina.config import config as ar_config
    from rivretrieve._internal.providers.ar_ina.parse import parse as ar_parse
    from rivretrieve._internal.source_series import OutcomeStatus
    from tests.test_ar_ina_recorded_public import _load_capture

    cfg = ar_config()
    body, rcpt = _load_capture(retained_evidence_root, "retrieval", "a5-obs-26605-var40-planned-20240101-20240105")
    parsed_url = urlsplit(str(rcpt["url"]))
    params = {k: vals[0] for k, vals in parse_qs(parsed_url.query, keep_blank_values=True).items()}
    origin = SourceCallOrigin(
        url=f"{parsed_url.scheme}://{parsed_url.netloc}{parsed_url.path}",
        request_parameters=params,
        status_code=int(str(rcpt["status"])),
        retrieved_at=datetime.fromisoformat(str(rcpt["acquired_at"]).replace("Z", "+00:00")),
        content_type="application/json",
        source_path=UnknownOriginFact(),
        query=UnknownOriginFact(),
    )
    prod = ProductId("discharge_daily_mean")
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2024, 1, 5)),
    )
    source = Payload(
        SourceCoordinates(ArInaSourceCoordinates(var_id=40, proc_id=1, published_series_id=26605)),
        (("8", prod),),
        win,
        body,
        origin,
        (),
    )
    baseline = ar_parse(source, cfg)
    doc = json.loads(body)
    target_idx = next(
        idx
        for idx, entry in enumerate(doc)
        if datetime(2024, 1, 1)
        <= datetime.fromisoformat(str(entry["timestart"]).replace("Z", "+00:00")).replace(tzinfo=None)
        <= datetime(2024, 1, 5)
    )
    marker = "__AR_INA_NUMERIC_CELL__"
    doc[target_idx]["valor"] = marker
    raw_token = "true" if mutation == "boolean" else TOKENS[mutation]
    mutated_bytes = json.dumps(doc).encode().replace(json.dumps(marker).encode(), raw_token.encode())

    changed = ar_parse(replace(source, content=mutated_bytes), cfg)
    if mutation in (*BAD, "boolean"):
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.FAILED], mutation
        assert changed.outcomes[0].reason
        assert changed.rows.is_empty()
    else:
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25, "null": None}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.recorded("maintenance/observations/co_ideam/retrieval")
def test_co_ideam_numeric_guards_reject_unrepresentable_cells(retained_evidence_root: Path, mutation: str) -> None:
    from rivretrieve._internal.providers.co_ideam.config import config as co_config
    from rivretrieve._internal.providers.co_ideam.parse import parse as co_parse
    from rivretrieve._internal.source_series import OutcomeStatus
    from tests.test_co_ideam_retrieval_recorded import _capture

    cfg = co_config()
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(1970, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2030, 1, 1)),
    )
    body, rcpt = _capture(retained_evidence_root, "access", "s3-0011017010-q-media-d")
    prod = ProductId("q_media_d")
    origin = SourceCallOrigin(
        str(rcpt["url"]),
        {},
        int(str(rcpt["http_status"])),
        datetime.fromisoformat(str(rcpt["retrieved_at"]).replace("Z", "+00:00")),
        str(rcpt.get("media_type") or "text/csv"),
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    source = Payload(cfg.products[prod].coordinates, (("0011017010", prod),), win, body, origin, ())
    baseline = co_parse(source, cfg)

    lines = body.decode("utf-8").splitlines(keepends=True)
    ts_part, _, approval_part = lines[1].rstrip("\r\n").split(",")
    token_map = {
        **TOKENS,
        "boolean": "true",
        "null": "",
    }
    lines[1] = f"{ts_part},{token_map[mutation]},{approval_part}\n"
    mutated_bytes = "".join(lines).encode("utf-8")

    changed = co_parse(replace(source, content=mutated_bytes), cfg)
    if mutation in (*BAD, "boolean", "null"):
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.FAILED], mutation
        assert changed.outcomes[0].reason
        assert changed.rows.is_empty()
    else:
        assert any(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("mutation", [*BAD, "boolean", "zero", "finite", "null"])
@pytest.mark.recorded("maintenance/observations/se_smhi/retrieval")
def test_se_smhi_numeric_guards_reject_unrepresentable_cells(retained_evidence_root: Path, mutation: str) -> None:
    from rivretrieve._internal.providers.se_smhi.config import config as smhi_config
    from rivretrieve._internal.providers.se_smhi.parse import parse as smhi_parse
    from rivretrieve._internal.source_series import OutcomeStatus
    from tests.test_se_smhi_retrieval_recorded import _capture

    cfg = smhi_config()
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(1980, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2030, 1, 1)),
    )
    body, rcpt = _capture(retained_evidence_root, "access", "se-smhi-p1-s2357-ca-csv")
    prod = ProductId("discharge_daily")
    origin = SourceCallOrigin(
        str(rcpt["request_url"]),
        {},
        int(str(rcpt["status"])),
        datetime.fromisoformat(str(rcpt["acquired_at"]).replace("Z", "+00:00")),
        "text/plain;charset=UTF-8",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    source = Payload(cfg.products[prod].coordinates, (("2357", prod),), win, body, origin, ())
    baseline = smhi_parse(source, cfg)

    lines = body.decode("utf-8-sig").splitlines(keepends=True)
    header_idx = next(i for i, line in enumerate(lines) if line.startswith("Datum (svensk sommartid);"))
    data_idx = header_idx + 1
    parts = lines[data_idx].rstrip("\r\n").split(";")
    token_map = {
        **TOKENS,
        "boolean": "true",
        "null": "",
    }
    parts[1] = token_map[mutation]
    lines[data_idx] = ";".join(parts) + "\n"
    mutated_bytes = "".join(lines).encode("utf-8")

    changed = smhi_parse(replace(source, content=mutated_bytes), cfg)
    if mutation in (*BAD, "boolean", "null"):
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.FAILED], mutation
        assert changed.outcomes[0].reason
        assert changed.rows.is_empty()
    else:
        assert any(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("route_kind", ["archive", "recent"])
@pytest.mark.parametrize("mutation", [*BAD, "boolean", "zero", "finite", "null"])
@pytest.mark.recorded("maintenance/observations/ch_foen/official-retrieval")
def test_ch_foen_official_numeric_guards_reject_unrepresentable_cells(
    retained_evidence_root: Path, route_kind: str, mutation: str
) -> None:
    from rivretrieve._internal.engine import SourceQuery
    from rivretrieve._internal.providers.ch_foen.official_config import OfficialRoute
    from rivretrieve._internal.providers.ch_foen.official_config import config as ch_config
    from rivretrieve._internal.providers.ch_foen.official_parse import parse as ch_parse
    from rivretrieve._internal.providers.ch_foen.official_series import product_id, source_series
    from rivretrieve._internal.source_series import OutcomeStatus

    root = retained_evidence_root / "maintenance/observations/ch_foen/official-retrieval"
    capture_name, station, route, parameter = (
        ("daily-min", "2602", "data_1day_min", "Q")
        if route_kind == "archive"
        else ("recent-single-parameter", "2018", "data_live", "Q")
    )
    body = (root / f"{capture_name}.body").read_bytes()
    receipt = json.loads((root / f"{capture_name}.receipt.json").read_text())
    acquired = receipt["acquired_at"] if "request_json" in receipt else receipt["acquired"]
    query = receipt["request_json"]["query"] if "request_json" in receipt else receipt["query"]
    cfg = ch_config()
    prod = ProductId(product_id(route, parameter))
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2000, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2030, 1, 1)),
    )
    origin = SourceCallOrigin(
        str(receipt["url"]),
        {},
        int(receipt["status"]),
        datetime.fromisoformat(str(acquired)),
        "application/json",
        UnknownOriginFact(),
        SourceQuery(str(query), ()),
    )
    known = (
        ()
        if route_kind == "archive"
        else (
            source_series(
                station,
                route,
                parameter,
                None,
                units=("m3/s",),
                evidence="catalogue:ch_foen:source.product.native_physics",
                temporal_evidence="catalogue:ch_foen:source.product.temporal_meaning",
                origin="catalogue",
            ),
        )
    )
    source = Payload(
        SourceCoordinates(OfficialRoute(route, parameter)),
        ((station, prod),),
        win,
        body,
        origin,
        (),
        known_series=known,
    )
    baseline = ch_parse(source, cfg)
    assert baseline.rows.height > 0

    doc = json.loads(body)
    marker = "__CH_FOEN_NUMERIC_CELL__"
    doc["data"]["water"]["observations"][route][0]["value"] = marker
    raw_token = "true" if mutation == "boolean" else TOKENS[mutation]
    mutated_bytes = json.dumps(doc).encode().replace(json.dumps(marker).encode(), raw_token.encode())

    changed = ch_parse(replace(source, content=mutated_bytes), cfg)
    if mutation in (*BAD, "boolean"):
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.FAILED], (route_kind, mutation)
        assert changed.outcomes[0].reason
        assert changed.rows.is_empty()
    else:
        assert [item.status for item in changed.outcomes] == [item.status for item in baseline.outcomes]
        assert all(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25, "null": None}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("route_kind", ["estmodel", "f_hydroseire"])
@pytest.mark.parametrize("mutation", [*BAD, "boolean", "zero", "finite", "null"])
@pytest.mark.recorded("maintenance/observations/ee_est/retrieval")
def test_ee_est_numeric_guards_reject_unrepresentable_cells(
    retained_evidence_root: Path, route_kind: str, mutation: str
) -> None:
    from rivretrieve._internal.providers.ee_est.config import FHydroseireCoordinates
    from rivretrieve._internal.providers.ee_est.config import config as ee_config
    from rivretrieve._internal.providers.ee_est.parse import parse as ee_parse
    from rivretrieve._internal.providers.ee_est.series import source_series as ee_source_series
    from rivretrieve._internal.source_series import OutcomeStatus

    root = retained_evidence_root / "maintenance/observations/ee_est/retrieval/web"
    if route_kind == "estmodel":
        slug, prod_id, field_name, jaam_kood = "em-sja8821000-q-mean-2026", "discharge_daily_mean", "value", None
    else:
        slug, prod_id, field_name, jaam_kood = (
            "fh-41061-q-avg-dst-spring-2024",
            "discharge_hourly_mean",
            "vaartus",
            41061,
        )
    body = (root / f"{slug}.body").read_bytes()
    receipt = json.loads((root / f"{slug}.receipt.json").read_text())
    cfg = ee_config()
    prod = ProductId(prod_id)
    coords = (
        cfg.products[prod].coordinates
        if jaam_kood is None
        else SourceCoordinates(FHydroseireCoordinates("Äravool avg", prod_id, jaam_kood))
    )
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2027, 1, 1)),
    )
    origin = SourceCallOrigin(
        str(receipt["url"]),
        {},
        int(receipt["http_status"]),
        datetime.fromisoformat(str(receipt["retrieved_at"])),
        "application/json",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    source = Payload(
        coords,
        (("SJA8821000", prod),),
        win,
        body,
        origin,
        (),
        known_series=(ee_source_series("SJA8821000", prod_id, jaam_kood=jaam_kood),),
    )
    baseline = ee_parse(source, cfg)
    assert baseline.rows.height > 0

    doc = json.loads(body)
    marker = "__EE_EST_NUMERIC_CELL__"
    doc[0][field_name] = marker
    raw_token = "true" if mutation == "boolean" else TOKENS[mutation]
    mutated_bytes = json.dumps(doc).encode().replace(json.dumps(marker).encode(), raw_token.encode())

    changed = ee_parse(replace(source, content=mutated_bytes), cfg)
    if mutation in (*BAD, "boolean"):
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.FAILED], (route_kind, mutation)
        assert changed.outcomes[0].reason
        assert changed.rows.is_empty()
    else:
        assert [item.status for item in changed.outcomes] == [item.status for item in baseline.outcomes]
        assert all(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25, "null": None}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("cell_shape", ["scalar", "flagged"])
@pytest.mark.parametrize(
    "mutation",
    [*BAD, "very_huge_integer", "boolean", "zero", "finite", "null"],
)
@pytest.mark.recorded("maintenance/observations/uk_nrfa/retrieval")
def test_uk_nrfa_live_numeric_cell_validation(
    retained_evidence_root: Path,
    cell_shape: str,
    mutation: str,
) -> None:
    from urllib.parse import parse_qsl, urlsplit

    from rivretrieve._internal.providers.uk_nrfa.config import UkNrfaSourceCoordinates, config
    from rivretrieve._internal.providers.uk_nrfa.parse import parse
    from rivretrieve._internal.source_series import OutcomeStatus

    root = retained_evidence_root / "maintenance/observations/uk_nrfa/retrieval"
    if cell_shape == "scalar":
        filename, product, start_dt, end_dt = (
            "ndf-39001-1995-01.json",
            ProductId("ndf"),
            datetime(1995, 1, 1),
            datetime(1995, 1, 10, 23, 59, 59),
        )
    else:
        filename, product, start_dt, end_dt = (
            "gdf-39001-2020-01.json",
            ProductId("gdf"),
            datetime(2020, 1, 1),
            datetime(2020, 1, 5, 23, 59, 59),
        )

    body = (root / filename).read_bytes()
    receipt = json.loads((root / f"{filename}.receipt.json").read_bytes())
    parts = urlsplit(str(receipt["url"]))
    cfg = config()
    source = Payload(
        SourceCoordinates(UkNrfaSourceCoordinates(data_type=str(product))),
        (("39001", product),),
        _make_fetch_window(WindowEndpoint.from_datetime(start_dt), WindowEndpoint.from_datetime(end_dt)),
        body,
        SourceCallOrigin(
            f"{parts.scheme}://{parts.netloc}{parts.path}",
            dict(parse_qsl(parts.query, keep_blank_values=True)),
            int(receipt["status"]),
            datetime.fromisoformat(str(receipt["retrieved_at"])),
            "application/json",
            UnknownOriginFact(),
            UnknownOriginFact(),
        ),
        (),
    )
    baseline = parse(source, cfg)

    doc = json.loads(body)
    marker = "__NRFA_NUMERIC_CELL__"
    if cell_shape == "scalar":
        doc["data-stream"][1] = marker
    else:
        doc["data-stream"][1][0] = marker

    token_map = {**TOKENS, "very_huge_integer": "9" * 5000, "boolean": "true"}
    mutated_bytes = json.dumps(doc).encode().replace(json.dumps(marker).encode(), token_map[mutation].encode())
    changed = parse(replace(source, content=mutated_bytes), cfg)

    invalid_mutations = {*BAD, "very_huge_integer", "boolean"}
    if mutation in invalid_mutations:
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.FAILED]
        assert changed.rows.is_empty()
        assert changed.issues and changed.issues[0].code == "source.unsupported_structure"
    else:
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25, "null": None}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize(
    ("slug", "station_id", "prod_id"),
    [
        ("prod-1046-discharge-daily-mean", "1046", "discharge_daily_mean"),
        ("prod-7102-water-temperature-daily-mean", "7102", "water_temperature_daily_mean"),
    ],
)
@pytest.mark.parametrize("mutation", [*BAD, "boolean", "zero", "finite", "null"])
@pytest.mark.recorded("maintenance/observations/be_wal/retrieval")
def test_be_wal_numeric_guards_reject_unrepresentable_cells(
    retained_evidence_root: Path, slug: str, station_id: str, prod_id: str, mutation: str
) -> None:
    from rivretrieve._internal.catalogues.source_series import catalogue_series
    from rivretrieve._internal.providers.be_wal.config import config as be_wal_config
    from rivretrieve._internal.providers.be_wal.parse import parse as be_wal_parse
    from rivretrieve._internal.source_series import OutcomeStatus
    from tests._catalogue import catalogue_reader

    root = retained_evidence_root / "maintenance/observations/be_wal/retrieval/web"
    body = (root / f"{slug}.body").read_bytes()
    receipt = json.loads((root / f"{slug}.receipt.json").read_text())
    cfg = be_wal_config()
    prod = ProductId(prod_id)
    pkg_series, _ = catalogue_series(catalogue_reader("be_wal").artifact)
    known = next(s for s in pkg_series if s.station_id == station_id and s.product_id == prod_id)
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
    )
    origin = SourceCallOrigin(
        str(receipt["url"]),
        {},
        int(receipt["http_status"]),
        datetime.fromisoformat(str(receipt["retrieved_at"])),
        "application/json",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    source = Payload(
        cfg.products[prod].coordinates,
        ((station_id, prod),),
        win,
        body,
        origin,
        (),
        known_series=(known,),
    )
    baseline = be_wal_parse(source, cfg)
    assert baseline.rows.height > 0

    doc = json.loads(body)
    marker = "__BE_WAL_NUMERIC_CELL__"
    doc[0]["data"][0][1] = marker
    raw_token = "true" if mutation == "boolean" else TOKENS[mutation]
    mutated_bytes = json.dumps(doc).encode().replace(json.dumps(marker).encode(), raw_token.encode())

    changed = be_wal_parse(replace(source, content=mutated_bytes), cfg)
    if mutation in (*BAD, "boolean"):
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.FAILED], (slug, mutation)
        assert changed.outcomes[0].reason
        assert changed.rows.is_empty()
    else:
        assert [item.status for item in changed.outcomes] == [item.status for item in baseline.outcomes]
        assert all(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25, "null": None}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("route_kind", ["q_year_json", "s_year_json", "complete_zip"])
@pytest.mark.parametrize("mutation", [*BAD, "boolean", "zero", "finite", "null"])
@pytest.mark.recorded("maintenance/observations/ie_opw/retrieval")
def test_ie_opw_numeric_guards_reject_unrepresentable_cells(
    retained_evidence_root: Path, route_kind: str, mutation: str
) -> None:
    from rivretrieve._internal.providers.ie_opw.config import config as ie_config
    from rivretrieve._internal.providers.ie_opw.parse import parse as ie_parse
    from rivretrieve._internal.providers.ie_opw.series import source_series as ie_source_series
    from rivretrieve._internal.source_series import OutcomeStatus

    root = retained_evidence_root / "maintenance/observations/ie_opw/retrieval/web"
    if route_kind == "q_year_json":
        slug, station_id, prod_id = "opw-01041-q-year-json", "01041", "discharge_daily_mean"
        media_type = "application/json"
    elif route_kind == "s_year_json":
        slug, station_id, prod_id = "opw-01041-s-year-json", "01041", "stage_daily_mean"
        media_type = "application/json"
    else:
        slug, station_id, prod_id = "opw-14124-twater-complete-zip", "14124", "water_temperature_instantaneous"
        media_type = "application/zip"

    body = (root / f"{slug}.body").read_bytes()
    receipt = json.loads((root / f"{slug}.receipt.json").read_text())
    cfg = ie_config()
    prod = ProductId(prod_id)
    coords = cfg.products[prod].coordinates
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(1970, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2027, 1, 1)),
    )
    origin = SourceCallOrigin(
        str(receipt["url"]),
        {},
        int(receipt["http_status"]),
        datetime.fromisoformat(str(receipt["retrieved_at"])),
        media_type,
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    source = Payload(
        coords,
        ((station_id, prod),),
        win,
        body,
        origin,
        (),
        known_series=(ie_source_series(station_id, prod_id),),
    )
    baseline = ie_parse(source, cfg)
    assert baseline.rows.height > 0

    if route_kind in ("q_year_json", "s_year_json"):
        doc = json.loads(body)
        marker = "__IE_OPW_NUMERIC_CELL__"
        target_block = next(block for block in doc if block["ts_shortname"] == "WEB.Day.Mean")
        target_block["data"][0][1] = marker
        raw_token = "true" if mutation == "boolean" else TOKENS[mutation]
        mutated_bytes = json.dumps(doc).encode().replace(json.dumps(marker).encode(), raw_token.encode())
    else:
        with ZipFile(BytesIO(body)) as src_zf:
            csv_text = src_zf.read("tsvalues.csv").decode("utf-8")
        lines = csv_text.splitlines()
        first_data_idx = next(
            i for i, line in enumerate(lines) if not line.startswith("#") and line.split(";")[1] != ""
        )
        parts = lines[first_data_idx].split(";")
        parts[1] = "true" if mutation == "boolean" else "" if mutation == "null" else TOKENS[mutation]
        lines[first_data_idx] = ";".join(parts)
        buf = BytesIO()
        with ZipFile(buf, mode="w") as out_zf:
            out_zf.writestr("tsvalues.csv", ("\n".join(lines) + "\n").encode("utf-8"))
        mutated_bytes = buf.getvalue()

    changed = ie_parse(replace(source, content=mutated_bytes), cfg)
    if mutation in (*BAD, "boolean"):
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.FAILED], (route_kind, mutation)
        assert changed.outcomes[0].reason
        assert changed.rows.is_empty()
    elif mutation == "null":
        assert [item.status for item in changed.outcomes] == [item.status for item in baseline.outcomes]
        assert any(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height - 1
        assert_frame_equal(changed.rows, baseline.rows.slice(1))
    else:
        assert [item.status for item in changed.outcomes] == [item.status for item in baseline.outcomes]
        assert any(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("route_kind", ["eve", "rt_data", "portata"])
@pytest.mark.parametrize("mutation", [*BAD, "boolean", "zero", "finite", "null"])
@pytest.mark.recorded("maintenance/observations/it_arpae/retrieval")
def test_it_arpae_numeric_guards_reject_unrepresentable_cells(
    retained_evidence_root: Path, route_kind: str, mutation: str
) -> None:
    from rivretrieve._internal.providers.it_arpae import plugin as it_arpae_plugin
    from rivretrieve._internal.providers.it_arpae.config import config as it_arpae_config
    from rivretrieve._internal.providers.it_arpae.parse import parse as it_arpae_parse
    from rivretrieve._internal.source_series import OutcomeStatus

    root = retained_evidence_root / "maintenance/observations/it_arpae/retrieval/web"
    if route_kind == "eve":
        slug, station_id, prod_id = "eve-11255-q-daily-2024", "11255", "discharge_daily_mean"
        win = _make_fetch_window(
            WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2024, 12, 31, 23, 59, 59, 999999)),
        )
    elif route_kind == "rt_data":
        slug, station_id, prod_id = "rt-11255-q-daily-2026-11", "11255", "discharge_daily_mean_realtime"
        win = _make_fetch_window(
            WindowEndpoint.from_datetime(datetime(2026, 11, 20)),
            WindowEndpoint.from_datetime(datetime(2026, 11, 30, 23, 59, 59, 999999)),
        )
    else:
        slug, station_id, prod_id = "portata-istantanea-retrieval", "3028", "discharge_subdaily_realtime"
        win = _make_fetch_window(
            WindowEndpoint.from_datetime(datetime(2026, 11, 20)),
            WindowEndpoint.from_datetime(datetime(2026, 11, 30, 23, 59, 59, 999999)),
        )

    body = (root / f"{slug}.body").read_bytes()
    receipt = json.loads((root / f"{slug}.receipt.json").read_text())
    cfg = it_arpae_config()
    prod = ProductId(prod_id)
    coords = cfg.products[prod].coordinates
    station_codes = it_arpae_plugin._load_station_codes(it_arpae_plugin._CATALOGUE_DIR)
    origin = SourceCallOrigin(
        str(receipt["url"]),
        {},
        int(receipt["http_status"]),
        datetime.fromisoformat(str(receipt["retrieved_at"]).replace("Z", "+00:00")),
        str(receipt["media_type"]),
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    source = Payload(
        coords,
        ((station_id, prod),),
        win,
        body,
        origin,
        (),
    )
    baseline = it_arpae_parse(source, cfg, station_codes=station_codes)
    assert baseline.rows.height > 0

    marker = "__IT_ARPAE_NUMERIC_CELL__"
    raw_token = "true" if mutation == "boolean" else TOKENS[mutation]
    if route_kind == "eve":
        doc = json.loads(body)
        doc["_items"][0]["value"] = marker
        mutated_bytes = json.dumps(doc).encode().replace(json.dumps(marker).encode(), raw_token.encode())
    elif route_kind == "rt_data":
        rows = json.loads(body)
        rows[0]["v"] = marker
        mutated_bytes = json.dumps(rows).encode().replace(json.dumps(marker).encode(), raw_token.encode())
    else:
        lines = body.decode("utf-8").splitlines()
        replaced = False
        out_lines = []
        for line in lines:
            if not replaced and line.strip():
                obj = json.loads(line)
                if obj.get("network") == "simnpr" and obj.get("lon") == 1055893 and obj.get("lat") == 4490633:
                    for block in obj.get("data", ()):
                        vars_map = block.get("vars") or {}
                        if "B13226" in vars_map:
                            vars_map["B13226"]["v"] = marker
                            replaced = True
                            break
                out_lines.append(json.dumps(obj).replace(json.dumps(marker), raw_token))
            else:
                out_lines.append(line)
        assert replaced
        mutated_bytes = ("\n".join(out_lines) + "\n").encode("utf-8")

    changed = it_arpae_parse(replace(source, content=mutated_bytes), cfg, station_codes=station_codes)
    if mutation in (*BAD, "boolean"):
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.FAILED], (route_kind, mutation)
        assert changed.outcomes[0].reason
        assert changed.rows.is_empty()
    else:
        assert [item.status for item in changed.outcomes] == [item.status for item in baseline.outcomes]
        assert any(item.status is OutcomeStatus.SUCCESS for item in changed.outcomes)
        assert changed.rows.height == baseline.rows.height
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25, "null": None}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.recorded("maintenance/observations/is_imo/retrieval")
@pytest.mark.parametrize("mutation", ("zero", "finite", "nan", "infinity", "negative_infinity"))
def test_is_imo_numeric_guards_handle_binary_zarr_floats(
    retained_evidence_root: Path,
    mutation: str,
) -> None:
    """Verify binary IEEE-754 ``<f8`` Zarr handling for ``is_imo``.

    Unlike textual CSV/JSON providers, ``is_imo`` decodes paired binary Zarr v2
    chunks via ``parse_zarr_chunk`` (direct single-payload ``parse()`` raises
    ``FatalContractError``): finite floats succeed, IEEE ``NaN`` becomes a valid
    unmeasured slot in ``is_imo.quality``, and ``±Inf`` is rejected.
    """
    from array import array
    from datetime import UTC

    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
    from rivretrieve._internal.providers.is_imo.config import IsImoZarrCoordinates
    from rivretrieve._internal.providers.is_imo.config import config as is_imo_config
    from rivretrieve._internal.providers.is_imo.parse import (
        decode_data_chunk,
        decode_time_chunk,
        decode_zarr_array_meta,
        parse_zarr_chunk,
    )
    from rivretrieve._internal.providers.is_imo.parse import parse as is_imo_parse
    from rivretrieve._internal.source_series import OutcomeStatus, SeriesWindow, TimeAxis

    ver_dir = retained_evidence_root / "maintenance/observations/is_imo/retrieval/verification_web"
    prefix = "is-imo-ver-vhm10-v10-q-u-cmd-u-full-station"
    t_meta = decode_zarr_array_meta(
        (ver_dir / f"{prefix}-time-zarray.body").read_bytes(),
        content_type="binary/octet-stream",
        expected_dtype="<i8",
        expected_ndim=1,
    )
    d_meta = decode_zarr_array_meta(
        (ver_dir / f"{prefix}-data-zarray.body").read_bytes(),
        content_type="binary/octet-stream",
        expected_dtype="<f8",
        expected_ndim=2,
        expected_cols=2,
    )
    valid_rows = min(t_meta.chunks[0], t_meta.shape[0])
    times = decode_time_chunk(
        (ver_dir / f"{prefix}-time-0.body").read_bytes(),
        chunk_rows=t_meta.chunks[0],
        valid_rows=valid_rows,
        content_type="binary/octet-stream",
    )
    data_values = decode_data_chunk(
        (ver_dir / f"{prefix}-data-0-0.body").read_bytes(),
        chunk_rows=d_meta.chunks[0],
        valid_rows=valid_rows,
        content_type="binary/octet-stream",
    )
    receipt = json.loads((ver_dir / f"{prefix}-data-0-0.receipt.json").read_text("utf-8"))
    start_dt = datetime(1932, 9, 1, 0, 0)
    end_dt = datetime(1932, 9, 5, 23, 59, 59)
    win = _make_fetch_window(WindowEndpoint.from_datetime(start_dt), WindowEndpoint.from_datetime(end_dt))
    origin = SourceCallOrigin(
        str(receipt["url"]),
        {},
        int(receipt["status_code"]),
        datetime.fromisoformat(str(receipt["acquired_at"]).replace("Z", "+00:00")),
        "binary/octet-stream",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    payload = Payload(
        SourceCoordinates(IsImoZarrCoordinates("Q_U_FULL_STATION", "vhm10")),
        (("V10", ProductId("Q_U_FULL_STATION")),),
        win,
        b"",
        origin,
        (),
    )
    with pytest.raises(FatalContractError):
        is_imo_parse(payload, is_imo_config())

    req_start_epoch = int((start_dt.replace(tzinfo=UTC) - datetime(1970, 1, 1, tzinfo=UTC)).total_seconds())
    req_end_epoch = int((end_dt.replace(tzinfo=UTC) - datetime(1970, 1, 1, tzinfo=UTC)).total_seconds())
    series_window = SeriesWindow(start=start_dt, end=end_dt, axis=TimeAxis.NATIVE)

    baseline = parse_zarr_chunk(
        payload,
        station_id="V10",
        product_id=ProductId("Q_U_FULL_STATION"),
        times=times,
        data_values=data_values,
        req_start_epoch=req_start_epoch,
        req_end_epoch=req_end_epoch,
        window=series_window,
        emit_outcome=True,
    )
    assert baseline.rows.height == 5

    mutated = array("d", data_values)
    mutated[0] = {
        "zero": 0.0,
        "finite": 1.25,
        "nan": float("nan"),
        "infinity": float("inf"),
        "negative_infinity": float("-inf"),
    }[mutation]

    if mutation in {"infinity", "negative_infinity"}:
        with pytest.raises(UnsupportedSourceStructureError):
            parse_zarr_chunk(
                payload,
                station_id="V10",
                product_id=ProductId("Q_U_FULL_STATION"),
                times=times,
                data_values=mutated,
                req_start_epoch=req_start_epoch,
                req_end_epoch=req_end_epoch,
                window=series_window,
                emit_outcome=True,
            )
    else:
        changed = parse_zarr_chunk(
            payload,
            station_id="V10",
            product_id=ProductId("Q_U_FULL_STATION"),
            times=times,
            data_values=mutated,
            req_start_epoch=req_start_epoch,
            req_end_epoch=req_end_epoch,
            window=series_window,
            emit_outcome=True,
        )
        assert [item.status for item in changed.outcomes] == [OutcomeStatus.SUCCESS]
        if mutation == "nan":
            assert changed.rows.height == baseline.rows.height - 1
            assert changed.rows["value"].is_nan().sum() == 0
            ann = changed.annotations.observation_tables["is_imo.quality"]
            assert ann.rows.filter(~ann.rows["measured"]).height == 1
            assert_frame_equal(changed.rows, baseline.rows.slice(1))
        else:
            assert changed.rows.height == baseline.rows.height
            assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25}[mutation]
            assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("mutation", (*BAD, "huge_5000_integer", "null", "boolean", "zero", "finite"))
def test_es_aca_numeric_values_fail_closed_and_accept_finite_values(mutation: str) -> None:
    from datetime import UTC

    from rivretrieve._internal.providers.es_aca.config import EsAcaRequestCoordinates
    from rivretrieve._internal.providers.es_aca.config import config as es_aca_config
    from rivretrieve._internal.providers.es_aca.parse import parse as es_aca_parse
    from rivretrieve._internal.source_series import OutcomeStatus

    cfg = es_aca_config()
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2018, 5, 15, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2018, 5, 16, 23, 59, 59, 999999)),
    )
    origin = SourceCallOrigin(
        "https://analisi.transparenciacatalunya.cat/resource/hprm-xuw7.json",
        {},
        200,
        datetime(2026, 12, 22, 0, 0, tzinfo=UTC),
        "application/json",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    coords = SourceCoordinates(EsAcaRequestCoordinates("hprm-xuw7", "daily", ("Cabal riu",)))

    def _payload(raw_token: str) -> Payload:
        body = (
            '[{"dia":"2018-05-15T00:00:00.000","codi_estacio":"EA089","tipus_variable":"Cabal riu",'
            '"codi_variable":"4343824","descripcio_variable":"EA089_Cabal riu","nivell_qualitat":"NQ_REV1",'
            f'"valor":{raw_token},"unitat_mesura":"m³/s"}},'
            '{"dia":"2018-05-16T00:00:00.000","codi_estacio":"EA089","tipus_variable":"Cabal riu",'
            '"codi_variable":"4343824","descripcio_variable":"EA089_Cabal riu","nivell_qualitat":"NQ_REV1",'
            '"valor":"6.653","unitat_mesura":"m³/s"}]'
        ).encode()
        return Payload(coords, (("EA089", ProductId("daily_discharge")),), win, body, origin, ())

    baseline = es_aca_parse(_payload('"8.846"'), cfg)
    assert baseline.rows.height == 2

    token = {**TOKENS, "huge_5000_integer": "9" * 5000, "boolean": "true"}[mutation]
    changed = es_aca_parse(_payload(token), cfg)

    if mutation in (*BAD, "huge_5000_integer", "null", "boolean"):
        assert changed.rows.height == 0
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.FAILED]
        assert any(issue.code == "source.unsupported_structure" for issue in changed.issues)
    else:
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 2
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("mutation", (*BAD, "huge_5000_integer", "null", "boolean", "zero", "finite"))
def test_za_iucma_numeric_values_fail_closed_and_preserve_nulls_and_finite_values(mutation: str) -> None:
    from datetime import UTC

    from rivretrieve._internal.providers.za_iucma.config import ZaIucmaCoordinates
    from rivretrieve._internal.providers.za_iucma.config import config as za_iucma_config
    from rivretrieve._internal.providers.za_iucma.parse import parse as za_iucma_parse
    from rivretrieve._internal.source_series import OutcomeStatus

    cfg = za_iucma_config()
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2020, 1, 1, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2020, 1, 2, 23, 59, 59, 999999)),
    )
    ts_uuid = "81b46c3f-a3fe-4dca-91cf-694b8512020f"
    origin = SourceCallOrigin(
        "https://riverops.iucma.co.za/Dashboard/ApiGet/DashboardDataTable",
        {"timeseries_id": ts_uuid},
        200,
        datetime(2026, 12, 30, 20, 0, tzinfo=UTC),
        "application/json",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    coords = SourceCoordinates(ZaIucmaCoordinates(product_id="discharge_daily_merged", variant="merged_daily"))
    uuids = {("X1H001", "discharge_daily_merged"): ts_uuid}

    def _payload(raw_token: str) -> Payload:
        body = (
            '[{"id":"1","date_time":"2020-01-01T00:00:00",'
            f'"value":{raw_token},"comment":"","measurement_unit":"m^3/s","measurement_type":"Discharge",'
            '"measurement_name":"X1H001","group_name":"Inkomati","datasource_name":"X1H001",'
            '"timeseries_value_status":0,"timeseries_value_validated":false,"timeseries_value_approved":false,'
            '"timeseries_value_committed":true,"timeseries_value_locked":true},'
            '{"id":"2","date_time":"2020-01-02T00:00:00",'
            '"value":1.227,"comment":"","measurement_unit":"m^3/s","measurement_type":"Discharge",'
            '"measurement_name":"X1H001","group_name":"Inkomati","datasource_name":"X1H001",'
            '"timeseries_value_status":0,"timeseries_value_validated":false,"timeseries_value_approved":false,'
            '"timeseries_value_committed":true,"timeseries_value_locked":true}]'
        ).encode()
        return Payload(coords, (("X1H001", ProductId("discharge_daily_merged")),), win, body, origin, ())

    baseline = za_iucma_parse(_payload("1.257"), cfg, series_uuids=uuids)
    assert baseline.rows.height == 2

    token = {**TOKENS, "huge_5000_integer": "9" * 5000, "boolean": "true"}[mutation]
    changed = za_iucma_parse(_payload(token), cfg, series_uuids=uuids)

    if mutation in (*BAD, "huge_5000_integer", "boolean"):
        assert changed.rows.height == 0
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.FAILED]
        assert any(issue.code == "source.unsupported_structure" for issue in changed.issues)
    elif mutation == "null":
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 2
        assert changed.rows["value"][0] is None
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))
    else:
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 2
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize(
    "mutation",
    (*BAD, "huge_5000_integer", "raw_json_null", "boolean", "sentinel_null", "zero", "finite"),
)
def test_de_bw_numeric_values_fail_closed_and_preserve_sentinels_and_finite_values(mutation: str) -> None:
    from datetime import UTC

    from rivretrieve._internal.providers.de_bw.config import DeBwSeriesRoute
    from rivretrieve._internal.providers.de_bw.config import config as de_bw_config
    from rivretrieve._internal.providers.de_bw.parse import parse as de_bw_parse
    from rivretrieve._internal.providers.de_bw.series import source_series as de_bw_source_series
    from rivretrieve._internal.source_series import OutcomeStatus

    cfg = de_bw_config()
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2026, 12, 23, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2026, 12, 24, 23, 59, 59, 999999)),
    )
    origin = SourceCallOrigin(
        "https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel-bw-tagesmittelwert",
        {"filter.messstellen-id": "105", "filter.parameter-id": "1", "dataType": "json"},
        200,
        datetime(2026, 12, 31, 10, 0, tzinfo=UTC),
        "application/json",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    coords = SourceCoordinates(DeBwSeriesRoute("landespegel-bw-tagesmittelwert", 1))
    known = (de_bw_source_series("105", "daily_discharge"),)

    def _payload(raw_value_json: str) -> Payload:
        body = (
            '{"columns":["messstellen_id","messzeitpunkt","messwert","dimension"],'
            f'"values":[[105,"23.12.2026 00:00",{raw_value_json},"m³/s"],'
            '[105,"24.12.2026 00:00","7,8","m³/s"]]}'
        ).encode()
        return Payload(coords, (("105", ProductId("daily_discharge")),), win, body, origin, (), known_series=known)

    baseline = de_bw_parse(_payload('"1,25"'), cfg)
    assert baseline.rows.height == 2

    raw_tokens = {
        "huge_integer": f'"{TOKENS["huge_integer"]}"',
        "large_exponent": f'"{TOKENS["large_exponent"]}"',
        "nan": f'"{TOKENS["nan"]}"',
        "infinity": f'"{TOKENS["infinity"]}"',
        "negative_infinity": f'"{TOKENS["negative_infinity"]}"',
        "huge_5000_integer": "9" * 5000,
        "raw_json_null": "null",
        "boolean": "true",
        "sentinel_null": '"-999"',
        "zero": '"0"',
        "finite": '"1,25"',
    }
    changed = de_bw_parse(_payload(raw_tokens[mutation]), cfg)

    if mutation in (*BAD, "huge_5000_integer", "raw_json_null", "boolean"):
        assert changed.rows.height == 0
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.FAILED]
        assert any(issue.code == "source.unsupported_structure" for issue in changed.issues)
    elif mutation == "sentinel_null":
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 2
        assert changed.rows["value"][0] is None
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))
    else:
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 2
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("product_id", ("stage_validated", "discharge_live"))
@pytest.mark.parametrize("mutation", (*BAD, "huge_5000_integer", "null", "boolean", "zero", "finite"))
def test_it_lombardia_numeric_values_fail_closed_and_preserve_nulls_and_finite_values(
    product_id: str,
    mutation: str,
) -> None:
    from datetime import UTC

    from rivretrieve._internal.providers.it_lombardia.config import config as lombardia_config
    from rivretrieve._internal.providers.it_lombardia.fetch import load_sensor_ids
    from rivretrieve._internal.providers.it_lombardia.parse import parse as lombardia_parse
    from rivretrieve._internal.source_series import OutcomeStatus

    cfg = lombardia_config()
    sensor_ids = load_sensor_ids()
    station = "871"
    is_live = product_id.endswith("_live")
    sensor_id = sensor_ids[station]["discharge" if product_id.startswith("discharge_") else "stage"]
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2024, 1, 1, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2024, 1, 1, 23, 59, 59, 999999)),
    )
    origin = SourceCallOrigin(
        "https://www.dati.lombardia.it/resource/647i-nhxk.json"
        if is_live
        else "https://www.dati.lombardia.it/resource/3e8b-w7ay.json",
        {},
        200,
        datetime(2026, 12, 31, 0, 0, tzinfo=UTC),
        "application/json",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    coords = cfg.products[ProductId(product_id)].coordinates

    def _payload(raw_token: str) -> Payload:
        extra = ',"stato":"VA","idoperatore":"1"' if is_live else ',"stato":"1"'
        body = (
            f'[{{"idsensore":"{sensor_id}","data":"2024-01-01T00:00:00.000","valore":{raw_token}{extra}}},'
            f'{{"idsensore":"{sensor_id}","data":"2024-01-01T00:10:00.000","valore":"50"{extra}}}]'
        ).encode()
        return Payload(coords, ((station, ProductId(product_id)),), win, body, origin, ())

    baseline = lombardia_parse(_payload("100"), cfg, sensor_ids=sensor_ids)
    assert baseline.rows.height == 2

    token = {**TOKENS, "huge_5000_integer": "9" * 5000, "boolean": "true"}[mutation]
    changed = lombardia_parse(_payload(token), cfg, sensor_ids=sensor_ids)

    if mutation in (*BAD, "huge_5000_integer", "boolean"):
        assert changed.rows.height == 0
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.FAILED]
        assert any(issue.code == "source.unsupported_structure" for issue in changed.issues)
    elif mutation == "null":
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 1
        assert_frame_equal(changed.rows, baseline.rows.slice(1))
    else:
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 2
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("product_id", ("discharge_daily_mean", "stage_daily_mean"))
@pytest.mark.parametrize(
    "mutation",
    (*BAD, "huge_5000_integer", "underscore", "sentinel_null", "zero", "finite"),
)
def test_de_berlin_numeric_values_fail_closed_and_preserve_sentinels_and_finite_values(
    product_id: str,
    mutation: str,
) -> None:
    from datetime import UTC

    from rivretrieve._internal.providers.de_berlin.config import config as de_berlin_config
    from rivretrieve._internal.providers.de_berlin.parse import parse as de_berlin_parse
    from rivretrieve._internal.providers.de_berlin.series import resolve_source_series
    from rivretrieve._internal.source_series import OutcomeStatus

    cfg = de_berlin_config()
    station = "5827700"  # PNP = 28.00 -> stage sentinel = 20.23
    pid = ProductId(product_id)
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 1, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 2, 23, 59, 59, 999999)),
    )
    origin = SourceCallOrigin(
        "https://wasserportal.berlin.de/station.php",
        {"station": station},
        200,
        datetime(2026, 12, 31, 18, 0, tzinfo=UTC),
        "text/xml; charset=utf-8" if product_id == "stage_daily_mean" else "text/csv; charset=utf-8",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    coords = cfg.products[pid].coordinates
    known = (resolve_source_series(station, product_id),)

    def _payload(raw_token: str) -> Payload:
        if product_id == "stage_daily_mean":
            body = (
                "<?xml version='1.0' encoding='UTF-8'?>"
                "<wml2:MeasurementTimeseries xmlns:wml2='http://www.opengis.net/waterml/2.0'>"
                "<wml2:defaultPointMetadata><wml2:DefaultTVPMeasurementMetadata>"
                "<wml2:uom uom='m+NHN'/></wml2:DefaultTVPMeasurementMetadata></wml2:defaultPointMetadata>"
                f"<wml2:point><wml2:MeasurementTVP><wml2:time>2025-01-01T00:00:00+00:00</wml2:time>"
                f"<wml2:value>{raw_token}</wml2:value></wml2:MeasurementTVP></wml2:point>"
                "<wml2:point><wml2:MeasurementTVP><wml2:time>2025-01-02T00:00:00+00:00</wml2:time>"
                "<wml2:value>29.50</wml2:value></wml2:MeasurementTVP></wml2:point>"
                "</wml2:MeasurementTimeseries>"
            ).encode("iso-8859-15")
        else:
            body = (
                'Datum;Tagesmittelwert;"Stationsnummer: 5827700";"Stationsname: Sophienwerder";'
                '"Gewässer: Spree";"Durchfluss in m³/s";"Fehlwerte: -777"\n'
                f"01.01.2025;{raw_token}\n"
                "02.01.2025;29,50\n"
            ).encode("iso-8859-15")
        return Payload(coords, ((station, pid),), win, body, origin, (), known_series=known)

    baseline = de_berlin_parse(_payload("1,25" if product_id == "discharge_daily_mean" else "1.25"), cfg)
    assert baseline.rows.height == 2

    raw_tokens = {
        "huge_integer": TOKENS["huge_integer"],
        "large_exponent": TOKENS["large_exponent"],
        "nan": TOKENS["nan"],
        "infinity": TOKENS["infinity"],
        "negative_infinity": TOKENS["negative_infinity"],
        "huge_5000_integer": "9" * 5000,
        "underscore": "1_000",
        "sentinel_null": "20.23" if product_id == "stage_daily_mean" else "-777,00",
        "zero": "0",
        "finite": "1.25" if product_id == "stage_daily_mean" else "1,25",
    }
    changed = de_berlin_parse(_payload(raw_tokens[mutation]), cfg)

    if mutation in (*BAD, "huge_5000_integer", "underscore"):
        assert changed.rows.height == 0
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.FAILED]
        assert any(issue.code == "source.unsupported_structure" for issue in changed.issues)
    elif mutation == "sentinel_null":
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 2
        assert changed.rows["value"][0] is None
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))
    else:
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 2
        assert changed.rows["value"][0] == {"zero": 0.0, "finite": 1.25}[mutation]
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))


@pytest.mark.parametrize("product_id", ["abfluss", "wasserstand"])
@pytest.mark.parametrize("mutation", (*BAD, "huge_5000_integer", "null", "zero", "finite"))
def test_de_sh_numeric_values_fail_closed_and_preserve_nulls_and_finite_values(
    product_id: str,
    mutation: str,
) -> None:
    from datetime import UTC
    from typing import Literal

    from rivretrieve._internal.providers.de_sh.config import DeShRouteCoordinates
    from rivretrieve._internal.providers.de_sh.config import config as de_sh_config
    from rivretrieve._internal.providers.de_sh.parse import parse as de_sh_parse
    from rivretrieve._internal.source_series import OutcomeStatus

    cfg = de_sh_config()
    win = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2020, 5, 1, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2020, 5, 2, 23, 59, 59, 999999)),
    )
    suffix: Literal["q", "w"] = "q" if product_id == "abfluss" else "w"
    header = (
        "Zeit;abfluss;abfluss_status;valueType"
        if product_id == "abfluss"
        else "Zeit[MEZ];wasserstand;wasserstand_status;valueType"
    )
    origin = SourceCallOrigin(
        f"https://hsi-sh.de/pegel/download/114069_{suffix}_messwerte.csv",
        {},
        200,
        datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
        "text/csv",
        UnknownOriginFact(),
        UnknownOriginFact(),
    )
    coords = SourceCoordinates(DeShRouteCoordinates(product_id=product_id, suffix=suffix))
    second_val = "7.125" if product_id == "abfluss" else "2675"

    def _payload(raw_token: str) -> Payload:
        body = (f"{header}\n2020-05-01 00:00:00;{raw_token};1;mw\n2020-05-02 00:00:00;{second_val};0;mw\n").encode(
            "iso-8859-1"
        )
        return Payload(coords, (("114069", ProductId(product_id)),), win, body, origin, ())

    baseline_token = "6.933" if product_id == "abfluss" else "686"
    baseline = de_sh_parse(_payload(baseline_token), cfg)
    assert baseline.rows.height == 2

    token = {
        **TOKENS,
        "huge_5000_integer": "9" * 5000,
        "null": "null",
        "zero": "0",
        "finite": "1.25" if product_id == "abfluss" else "2675",
    }[mutation]
    changed = de_sh_parse(_payload(token), cfg)

    if mutation in (*BAD, "huge_5000_integer"):
        assert changed.rows.height == 0
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.FAILED]
        assert any(issue.code == "source.unsupported_structure" for issue in changed.issues)
    elif mutation == "null":
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 1
        assert_frame_equal(changed.rows, baseline.rows.slice(1))
        assert changed.annotations is not None
        ann = changed.annotations.observation_tables[f"de_sh.{product_id}_observations"]
        assert ann.rows.height == 2
        assert sum(1 for idx in ann.measurement_indices if idx is None) == 1
    else:
        assert [o.status for o in changed.outcomes] == [OutcomeStatus.SUCCESS]
        assert changed.rows.height == 2
        expected = 0.0 if mutation == "zero" else (1.25 if product_id == "abfluss" else 2675.0)
        assert changed.rows["value"][0] == expected
        assert_frame_equal(changed.rows.slice(1), baseline.rows.slice(1))
