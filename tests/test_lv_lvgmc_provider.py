"""Source-independent unit tests for Latvia LVĢMC (``lv_lvgmc``)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from rivretrieve._internal import window_planning
from rivretrieve._internal.catalogues.native import RetrievedAt
from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.lv_lvgmc.config import (
    ARCHIVE_RESOURCE_ID,
    DATASTORE_SQL_ROW_CAP,
    DATASTORE_SQL_URL,
    SERVICE_ID,
    STATIONS_RESOURCE_URL,
    LvLvgmcArchiveRoute,
    config,
    window_declarations,
)
from rivretrieve._internal.providers.lv_lvgmc.fetch import LvLvgmcRequestPlanner, build_archive_sql
from rivretrieve._internal.providers.lv_lvgmc.generate_catalogue import (
    station_native_table,
    verify_parameters_csv,
)
from rivretrieve._internal.providers.lv_lvgmc.origins import STATION_METADATA_FIELDS
from rivretrieve._internal.providers.lv_lvgmc.parse import parse, parse_group
from rivretrieve._internal.providers.lv_lvgmc.series import SERIES_MAPPINGS, source_series, validate_station_id
from rivretrieve._internal.request_planning import ConsumerNeed
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus, SeriesScope, SeriesWindow

_ROOT = Path(__file__).resolve().parents[1]
_STATION = "HD073548"
_STAGE = ProductId("stage_hourly_mean")
_TEMP = ProductId("water_temperature_hourly_mean")
_RETRIEVED = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)


def _ckan_bytes(records: list[dict[str, Any]], *, success: bool = True) -> bytes:
    return json.dumps({"success": success, "result": {"records": records}}).encode("utf-8")


def _payload(
    *,
    station: str = _STATION,
    products: tuple[ProductId, ...] = (_STAGE,),
    start: datetime = datetime(2026, 12, 10, 0, 0),
    end: datetime = datetime(2026, 12, 10, 23, 59, 59, 999999),
    content: bytes | None = None,
    retrieved_at: datetime | UnknownOriginFact = _RETRIEVED,
    known_series: tuple[Any, ...] = (),
) -> Payload:
    window = _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))
    return Payload(
        SourceCoordinates(LvLvgmcArchiveRoute()),
        tuple((station, product) for product in products),
        window,
        content if content is not None else _ckan_bytes([]),
        SourceCallOrigin(
            UnknownOriginFact(),
            UnknownOriginFact(),
            UnknownOriginFact(),
            retrieved_at,
            UnknownOriginFact(),
            UnknownOriginFact(),
            UnknownOriginFact(),
        ),
        (),
        None,
        known_series,
    )


def test_declaration_import_stays_lazy() -> None:
    env = {**os.environ, "PYTHONPATH": str(_ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    script = (
        "import json, sys; "
        "import rivretrieve._internal.providers.lv_lvgmc.declaration as d; "
        "assert d.declaration.required_credentials == (); "
        "loaded = sorted(m for m in sys.modules if m.startswith('rivretrieve._internal.providers.lv_lvgmc')); "
        "print(json.dumps(loaded))"
    )
    proc = subprocess.run([sys.executable, "-c", script], check=True, capture_output=True, text=True, env=env)
    loaded = json.loads(proc.stdout)
    assert loaded == [
        "rivretrieve._internal.providers.lv_lvgmc",
        "rivretrieve._internal.providers.lv_lvgmc.declaration",
    ]


def test_validate_station_id_and_sql_builder() -> None:
    assert validate_station_id("HD073548") == "HD073548"
    for bad in ("", "HD073548' OR '1'='1", "HD;DROP", "HD 123", "A" * 33, "HD/1"):
        with pytest.raises(FatalContractError):
            validate_station_id(bad)

    single = build_archive_sql("HD073548", ("LIMEN",), "2026-12-10T00:00:00+00:00", "2026-12-10T23:59:59+00:00")
    assert f'FROM "{ARCHIVE_RESOURCE_ID}"' in single
    assert "\"ABBREVIATION\" = 'LIMEN'" in single
    assert f"LIMIT {DATASTORE_SQL_ROW_CAP}" in single

    both = build_archive_sql(
        "HD073548", ("WTEMD", "LIMEN", "WTEMD"), "2026-12-10T00:00:00+00:00", "2026-12-10T23:59:59+00:00"
    )
    assert "\"ABBREVIATION\" IN ('LIMEN', 'WTEMD')" in both

    with pytest.raises(FatalContractError):
        build_archive_sql("HD073548", (), "2026-12-10T00:00:00+00:00", "2026-12-10T23:59:59+00:00")
    with pytest.raises(FatalContractError):
        build_archive_sql("HD073548", ("SEHL",), "2026-12-10T00:00:00+00:00", "2026-12-10T23:59:59+00:00")
    for bad_bound in ("2026-12-10'", "2026-12-10;"):
        with pytest.raises(FatalContractError):
            build_archive_sql("HD073548", ("LIMEN",), bad_bound, "2026-12-10T23:59:59+00:00")
        with pytest.raises(FatalContractError):
            build_archive_sql("HD073548", ("LIMEN",), "2026-12-10T00:00:00+00:00", bad_bound)


def test_planner_coalesces_products_for_shared_station_and_window() -> None:
    cfg = config()
    decls = window_declarations().products
    start_dt = datetime(2026, 12, 10, 0, 0)
    end_dt = datetime(2026, 12, 10, 23, 59, 59, 999999)
    bounds = _make_fetch_window(WindowEndpoint.from_datetime(start_dt), WindowEndpoint.from_datetime(end_dt))
    interval = RequestedInterval(start=start_dt, end=end_dt)
    window = SeriesWindow(start=start_dt, end=end_dt)
    rendered_stage = window_planning.plan_windows(bounds, decls[_STAGE])
    rendered_temp = window_planning.plan_windows(bounds, decls[_TEMP])
    planner = LvLvgmcRequestPlanner()

    stage_need = ConsumerNeed(
        station=_STATION,
        product=_STAGE,
        scope=SeriesScope(provider_ids=("lv_lvgmc",), station_ids=(_STATION,), product_ids=(str(_STAGE),)),
        known_series=(),
        interval=interval,
        window=window,
        fetch_window=bounds,
        rendered=rendered_stage,
    )
    temp_need = ConsumerNeed(
        station=_STATION,
        product=_TEMP,
        scope=SeriesScope(provider_ids=("lv_lvgmc",), station_ids=(_STATION,), product_ids=(str(_TEMP),)),
        known_series=(),
        interval=interval,
        window=window,
        fetch_window=bounds,
        rendered=rendered_temp,
    )

    single_need = (stage_need,)
    assert planner.plan_lookups(single_need, cfg) == ()
    single_plan = planner.plan_observations(single_need, {}, cfg)
    assert len(single_plan.requests) == 1
    req = single_plan.requests[0]
    assert req.service_id == SERVICE_ID
    assert req.request.url == DATASTORE_SQL_URL
    assert req.interpret_payload is parse
    assert req.interpret_group is None

    both_needs = (stage_need, temp_need)
    both_plan = planner.plan_observations(both_needs, {}, cfg)
    assert len(both_plan.requests) == 1
    breq = both_plan.requests[0]
    assert breq.interpret_payload is None
    assert breq.interpret_group is parse_group
    assert "IN ('LIMEN', 'WTEMD')" in str(dict(breq.request.params or {})["sql"])


def test_parse_group_coalesces_and_isolates_partial_availability() -> None:
    content = _ckan_bytes(
        [
            {"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T00:00:00", "VALUE": -15},
            {"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T01:00:00Z", "VALUE": None},
            {"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T02:00:00+00:00", "VALUE": 108},
        ]
    )
    p_all = _payload(products=(_STAGE, _TEMP), content=content)
    p_stage = _payload(products=(_STAGE,), content=content)
    p_temp = _payload(products=(_TEMP,), content=content)
    results = parse_group(p_all, {(_STATION, _STAGE): p_stage, (_STATION, _TEMP): p_temp}, config())

    stage = results[(_STATION, _STAGE)]
    assert stage.rows["value"].to_list() == [-15.0, None, 108.0]
    assert stage.rows["time_zone"].to_list() == ["+00:00"] * 3
    assert [o.status for o in stage.outcomes] == [OutcomeStatus.SUCCESS]
    assert stage.inventories[0].completeness is InventoryCompleteness.COMPLETE

    temp = results[(_STATION, _TEMP)]
    assert temp.rows.height == 0
    assert [o.status for o in temp.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert temp.inventories[0].completeness is InventoryCompleteness.INCOMPLETE


def test_parse_fails_closed_at_row_cap() -> None:
    records = [
        {"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T00:00:00", "VALUE": 1}
        for _ in range(DATASTORE_SQL_ROW_CAP)
    ]
    payload = _payload(content=_ckan_bytes(records))
    parsed = parse(payload, config())
    assert parsed.rows.height == 0
    assert [o.status for o in parsed.outcomes] == [OutcomeStatus.FAILED]
    assert parsed.issues[0].code == "source.response_truncated"


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"[]",
        b'{"success": false, "result": {"records": []}}',
        b'{"success": true}',
        b'{"success": true, "result": {"records": "nope"}}',
        b'{"success": true, "result": {"records": [123]}}',
        _ckan_bytes(
            [{"STATION_ID": "HD999999", "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T00:00:00", "VALUE": 1}]
        ),
        _ckan_bytes([{"STATION_ID": _STATION, "ABBREVIATION": 42, "DATETIME": "2026-12-10T00:00:00", "VALUE": 1}]),
        _ckan_bytes([{"STATION_ID": _STATION, "ABBREVIATION": "SEHL", "DATETIME": "2026-12-10T00:00:00", "VALUE": 1}]),
        _ckan_bytes([{"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": 123, "VALUE": 1}]),
        _ckan_bytes([{"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "bad-ts", "VALUE": 1}]),
        _ckan_bytes(
            [{"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T00:00:00+02:00", "VALUE": 1}]
        ),
        _ckan_bytes([{"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T00:00:00"}]),
        _ckan_bytes(
            [{"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T00:00:00", "VALUE": True}]
        ),
        _ckan_bytes(
            [{"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T00:00:00", "VALUE": "10"}]
        ),
        b'{"success": true, "result": {"records": [{"STATION_ID": "HD073548", "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T00:00:00", "VALUE": NaN}]}}',
    ],
)
def test_parse_rejects_malformed_or_unexpected_payloads(raw: bytes) -> None:
    parsed = parse(_payload(content=raw), config())
    assert parsed.rows.height == 0
    assert [o.status for o in parsed.outcomes] == [OutcomeStatus.FAILED]
    assert parsed.issues[0].code == "source.unsupported_structure"


def test_parse_rolling_window_edges_and_unknown_retrieved_at() -> None:
    # Straddles old retention cutoff (2026-12-18 - 360d = 2025-12-23)
    old_content = _ckan_bytes(
        [
            {"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2025-12-18T00:00:00", "VALUE": 145},
            {"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2025-12-19T23:00:00", "VALUE": 148},
        ]
    )
    old_parsed = parse(
        _payload(start=datetime(2025, 12, 15, 0, 0), end=datetime(2025, 12, 19, 23, 59, 59), content=old_content),
        config(),
    )
    statuses = sorted((o.window.start, o.window.end, o.status) for o in old_parsed.outcomes)
    assert statuses == [
        (datetime(2025, 12, 15, 0, 0), datetime(2025, 12, 17, 23, 59, 59, 999999), OutcomeStatus.UNRESOLVED),
        (datetime(2025, 12, 18, 0, 0), datetime(2025, 12, 19, 23, 59, 59), OutcomeStatus.SUCCESS),
    ]

    # Straddles trailing refresh margin (2026-12-18T09:00 - 2d = 2026-12-16T09:00)
    recent_content = _ckan_bytes(
        [
            {"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-16T00:00:00", "VALUE": 105},
            {"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-17T22:00:00", "VALUE": 111},
        ]
    )
    recent_parsed = parse(
        _payload(start=datetime(2026, 12, 16, 0, 0), end=datetime(2026, 12, 18, 23, 59, 59), content=recent_content),
        config(),
    )
    r_statuses = sorted((o.window.start, o.window.end, o.status) for o in recent_parsed.outcomes)
    assert r_statuses == [
        (datetime(2026, 12, 16, 0, 0), datetime(2026, 12, 17, 22, 0), OutcomeStatus.SUCCESS),
        (datetime(2026, 12, 17, 22, 0, 0, 1), datetime(2026, 12, 18, 23, 59, 59), OutcomeStatus.UNRESOLVED),
    ]

    # Unknown retrieved_at narrows covered bounds to observed span
    unknown_parsed = parse(
        _payload(
            start=datetime(2026, 12, 10, 0, 0),
            end=datetime(2026, 12, 10, 23, 59, 59),
            content=_ckan_bytes(
                [{"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T12:00:00", "VALUE": 100}]
            ),
            retrieved_at=UnknownOriginFact(),
        ),
        config(),
    )
    assert sorted(o.status for o in unknown_parsed.outcomes) == [
        OutcomeStatus.SUCCESS,
        OutcomeStatus.UNRESOLVED,
        OutcomeStatus.UNRESOLVED,
    ]

    # All rows outside requested window -> UNRESOLVED + INCOMPLETE
    outside = parse(
        _payload(
            start=datetime(2026, 12, 10, 0, 0),
            end=datetime(2026, 12, 10, 23, 59, 59),
            content=_ckan_bytes(
                [{"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-12T00:00:00", "VALUE": 100}]
            ),
        ),
        config(),
    )
    assert [o.status for o in outside.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert outside.inventories[0].completeness is InventoryCompleteness.INCOMPLETE


def test_parse_reuses_known_series() -> None:
    known = source_series(_STATION, "stage_hourly_mean")
    parsed = parse(
        _payload(
            content=_ckan_bytes(
                [{"STATION_ID": _STATION, "ABBREVIATION": "LIMEN", "DATETIME": "2026-12-10T00:00:00", "VALUE": 100}]
            ),
            known_series=(known,),
        ),
        config(),
    )
    assert parsed.series[0] == known
    assert parsed.series[0].identity is known.identity
    assert parsed.series[0].facts[0] is known.facts[0]
    assert set(SERIES_MAPPINGS) == {"stage_hourly_mean", "water_temperature_hourly_mean"}


def test_catalogue_builder_validation_and_metadata_withholding() -> None:
    assert [(f.source_field, f.dtype, f.core_column, f.reference_url) for f in STATION_METADATA_FIELDS] == [
        ("NAME", "String", "station_name", STATIONS_RESOURCE_URL),
        ("BEGIN_DATE", "String", None, STATIONS_RESOURCE_URL),
    ]
    assert all(f.description is not None and f.description.strip() for f in STATION_METADATA_FIELDS)

    good_params = (
        "\ufeffABBREVIATION,EN_DESCRIPTION,LV_DESCRIPTION,SCALE,LOWER_LIMIT,UPPER_LIMIT,MEASUREMENT_UNIT\n"
        "LIMEN,Water level,Līmenis,1,-300,2000,cm\n"
        "WTEMD,Water temp,Temp,0.1,0,32,°C\n"
    ).encode()
    verify_parameters_csv(good_params)

    with pytest.raises(FatalContractError):
        verify_parameters_csv(good_params.replace(b",cm\n", b",m\n"))
    with pytest.raises(FatalContractError):
        verify_parameters_csv(good_params.splitlines(keepends=True)[0] + good_params.splitlines(keepends=True)[1])

    header = "STATION_ID,NAME,BEGIN_DATE,END_DATE,LATITUDE,LONGITUDE,GAUSS1,GAUSS2,GEOGR1,GEOGR2,ELEVATION\n"
    stations_csv = (
        "\ufeff"
        + header
        + "HD073548,Bramberģe,2000,3999,56,23, , ,23.5681,56.5836,1.26\n"
        + "SEDA99MS,Daugavgrīva,2000,3999,57,24,500,300,24.0,57.05,0.0\n"
    ).encode("utf-8")
    assoc = _ckan_bytes(
        [
            {"STATION_ID": "HD073548", "ABBREVIATION": "LIMEN"},
            {"STATION_ID": "SEDA99MS", "ABBREVIATION": "SEHL"},
        ]
    )
    native = station_native_table(stations_csv, assoc, retrieved_at=RetrievedAt(_RETRIEVED))
    assert native.data["STATION_ID"].to_list() == ["HD073548"]
    assert native.data["GAUSS1"].to_list() == [None]
    assert native.data["GAUSS2"].to_list() == [None]
    assert native.data["ELEVATION"].to_list() == [1.26]

    # Non-HD* station with in-scope abbreviation is rejected
    bad_assoc = _ckan_bytes([{"STATION_ID": "SEDA99MS", "ABBREVIATION": "LIMEN"}])
    with pytest.raises(FatalContractError):
        station_native_table(stations_csv, bad_assoc, retrieved_at=RetrievedAt(_RETRIEVED))

    # Unknown station in associations is rejected
    with pytest.raises(FatalContractError):
        station_native_table(
            stations_csv,
            _ckan_bytes([{"STATION_ID": "HD999999", "ABBREVIATION": "LIMEN"}]),
            retrieved_at=RetrievedAt(_RETRIEVED),
        )

    # Duplicate station ID is rejected
    dup_csv = stations_csv + b"HD073548,Dup,2000,3999,56,23,1,1,23.5,56.5,1.0\n"
    with pytest.raises(FatalContractError):
        station_native_table(dup_csv, assoc, retrieved_at=RetrievedAt(_RETRIEVED))


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_packaged_station_metadata_v4_fields_and_values() -> None:
    import rivretrieve as rr

    selection = rr.find(provider="lv_lvgmc")
    core = rr.metadata(selection)
    assert core.height == 74
    assert core["station_name"].null_count() == 0
    assert core["water_body_name"].null_count() == 74
    assert core["drainage_area_km2"].null_count() == 74
    assert core["elevation_m"].null_count() == 74
    assert core["elevation_datum"].null_count() == 74

    extra = rr.metadata(selection, extra=True)
    assert "BEGIN_DATE" in extra.columns
    assert "END_DATE" not in extra.columns
    assert "ELEVATION" not in extra.columns
    assert extra["BEGIN_DATE"].null_count() == 0
    assert extra.filter(extra["station_id"] == "HD073151")["BEGIN_DATE"].to_list() == ["1906.08.02 00:00:00"]

    fields = rr.metadata_fields("lv_lvgmc")
    assert fields.select("column", "source_field", "core_column", "in_extra", "dtype").rows() == [
        ("NAME", "NAME", "station_name", False, "String"),
        ("BEGIN_DATE", "BEGIN_DATE", None, True, "String"),
    ]
    assert fields["reference_url"].to_list() == [STATIONS_RESOURCE_URL, STATIONS_RESOURCE_URL]
    assert fields["description"].null_count() == 0


def test_read_catalogue_sources_uses_fixed_native_table_revision(tmp_path: Path) -> None:
    import hashlib

    from rivretrieve._internal.acquisition_provenance import RetainedInputReceipt, RetainedInputReference
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.providers.lv_lvgmc.generate_catalogue import (
        ATTESTED_LICENSE_TEXT,
        ATTESTED_STATIONS_RETRIEVED_AT,
        read_catalogue_sources,
    )
    from rivretrieve._internal.providers.lv_lvgmc.origins import NATIVE_TABLE_REVISION

    evidence_root = tmp_path / "evidence"
    official = evidence_root / "maintenance/catalogue/lv_lvgmc/official"
    official.mkdir(parents=True)

    stations_csv = (
        "\ufeffSTATION_ID,NAME,BEGIN_DATE,END_DATE,LATITUDE,LONGITUDE,GAUSS1,GAUSS2,GEOGR1,GEOGR2,ELEVATION\n"
        "HD073548,Bramberģe,2000,3999,56,23, , ,23.5681,56.5836,1.26\n"
    ).encode()
    params_csv = (
        "\ufeffABBREVIATION,EN_DESCRIPTION,LV_DESCRIPTION,SCALE,LOWER_LIMIT,UPPER_LIMIT,MEASUREMENT_UNIT\n"
        "LIMEN,Water level,Līmenis,1,-300,2000,cm\n"
        "WTEMD,Water temp,Temp,0.1,0,32,°C\n"
    ).encode()
    package_json = json.dumps({"result": {"license_id": ATTESTED_LICENSE_TEXT}}).encode("utf-8")
    assoc_json = _ckan_bytes([{"STATION_ID": "HD073548", "ABBREVIATION": "LIMEN"}])

    native = station_native_table(stations_csv, assoc_json, retrieved_at=RetrievedAt(ATTESTED_STATIONS_RETRIEVED_AT))
    write_native_table(native, official / "native.parquet")
    (official / "hidro_stacijas.csv").write_bytes(stations_csv)
    (official / "hidro_parametri.csv").write_bytes(params_csv)
    (official / "package_show.json").write_bytes(package_json)
    (official / "archive_associations.json").write_bytes(assoc_json)

    members = (
        ("maintenance/catalogue/lv_lvgmc/official/native.parquet", "derived_input", "native"),
        ("maintenance/catalogue/lv_lvgmc/official/hidro_stacijas.csv", "publisher_original", "stations"),
        ("maintenance/catalogue/lv_lvgmc/official/hidro_parametri.csv", "publisher_original", "params"),
        ("maintenance/catalogue/lv_lvgmc/official/package_show.json", "publisher_original", "package"),
        ("maintenance/catalogue/lv_lvgmc/official/archive_associations.json", "response_recording", "assoc"),
    )

    for archive_rev in ("a" * 40, "b" * 40):
        receipt = RetainedInputReceipt(
            schema_version=3,
            archive_code_revision=archive_rev,
            code_revision="c" * 40,
            declaration_revision=archive_rev,
            inputs=tuple(
                RetainedInputReference(
                    consumer_path=rel,
                    archive_repository="https://github.com/RivRetrieve/verification-evidence",
                    archive_revision=archive_rev,
                    collection_id="lv_lvgmc-catalogue-2026-12-18-v1",
                    manifest_sha256="d" * 64,
                    artifact_id=art_id,
                    sha256=hashlib.sha256((evidence_root / rel).read_bytes()).hexdigest(),
                    byte_size=(evidence_root / rel).stat().st_size,
                    role=role,
                )
                for rel, role, art_id in members
            ),
            declaration_inputs=(),
        )
        sources = read_catalogue_sources(evidence_root, input_receipt=receipt)
        assert sources.provenance.native_table is not None
        assert sources.provenance.native_table.revision == NATIVE_TABLE_REVISION
