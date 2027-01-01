"""Unit and recorded retrieval-behavior tests for Germany (Schleswig-Holstein) LfU SH Pegel (``de_sh``)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import polars as pl
import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    StopConvention,
    Unit,
    UnknownOriginFact,
    UnknownOriginReason,
    UnknownTemporalSupport,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.request_planning import ConsumerNeed
from rivretrieve._internal.source_acquisition import SourceRequestTarget
from rivretrieve._internal.source_annotations import validate_bundle_for_result
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    OutcomeStatus,
    RestrictionKind,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    TimeAxis,
    stable_id,
)
from rivretrieve._internal.transport import HttpMethod, ReplaySafety


def _csv_bytes(header: str, rows: list[str], *, newline: str = "\n") -> bytes:
    return (newline.join([header, *rows]) + newline).encode("iso-8859-1")


def _make_payload(
    *,
    station_id: str,
    product_id: Literal["abfluss", "wasserstand"],
    content: bytes,
    start: datetime,
    end: datetime,
    known_series: tuple[SourceSeries, ...] = (),
    scope: SeriesScope | None = None,
    acquisition_id: str = "acq-test-1",
    retrieved_at: datetime | None = None,
) -> Payload:
    from rivretrieve._internal.providers.de_sh.config import DeShRouteCoordinates

    suffix: Literal["q", "w"] = "q" if product_id == "abfluss" else "w"
    route = DeShRouteCoordinates(product_id=product_id, suffix=suffix)
    na = UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE)
    return Payload(
        acquisition_id=acquisition_id,
        station_products=((station_id, ProductId(product_id)),),
        source_coordinates=SourceCoordinates(route),
        fetch_window=_make_fetch_window(
            WindowEndpoint.from_datetime(start),
            WindowEndpoint.from_datetime(end),
        ),
        content=content,
        origin=SourceCallOrigin(
            url=f"https://hsi-sh.de/pegel/download/{station_id}_{suffix}_messwerte.csv",
            request_parameters={},
            status_code=200,
            retrieved_at=retrieved_at or datetime(2026, 12, 31, 12, 0, tzinfo=UTC),
            content_type="text/csv",
            source_path=na,
            query=na,
            acquisition_id=acquisition_id,
        ),
        prerequisite_calls=(),
        known_series=known_series,
        scope=scope,
    )


def test_config_window_declarations_routes_policy_and_station_id_validation() -> None:
    from rivretrieve._internal.providers.de_sh.config import (
        DeShRouteCoordinates,
        config,
        validate_station_id,
        window_declarations,
    )
    from rivretrieve._internal.providers.de_sh.plugin import OPENDATA_SERVICE_ID, PLUGIN, SERVICE_ID

    cfg = config()
    assert cfg.zone == ZoneValue("unknown")
    assert cfg.cache is None
    assert set(cfg.products) == {ProductId("abfluss"), ProductId("wasserstand")}
    assert cfg.products[ProductId("abfluss")].unit is Unit.M3_S
    assert cfg.products[ProductId("wasserstand")].unit is Unit.CM
    assert cfg.products[ProductId("abfluss")].coordinates.value == DeShRouteCoordinates("abfluss", "q")
    assert cfg.products[ProductId("wasserstand")].coordinates.value == DeShRouteCoordinates("wasserstand", "w")
    assert isinstance(cfg.products[ProductId("abfluss")].semantics, UnknownTemporalSupport)
    assert isinstance(cfg.products[ProductId("wasserstand")].semantics, UnknownTemporalSupport)

    decls = window_declarations()
    for pid in (ProductId("abfluss"), ProductId("wasserstand")):
        decl = decls.products[pid]
        assert decl.granularity == WindowGranularity("none")
        assert decl.rendering is WindowRenderingVocabulary.NONE
        assert decl.stop_convention is StopConvention.INCLUSIVE
        assert decl.fetch_padding is None

    assert SERVICE_ID == "de_sh.hsi"
    assert OPENDATA_SERVICE_ID == "de_sh.opendata"
    policies_by_id = {policy.service_id: policy for policy in PLUGIN.service_policies}
    assert set(policies_by_id) == {SERVICE_ID, OPENDATA_SERVICE_ID}
    hsi_policy = policies_by_id[SERVICE_ID]
    assert hsi_policy.host_origins == ("https://hsi-sh.de",)
    assert hsi_policy.recommendations is not None
    assert hsi_policy.recommendations.minimum_interval_seconds == 1.0
    assert hsi_policy.recommendations.max_in_flight == 1
    assert hsi_policy.recommendations.timeout_seconds == 60.0

    assert validate_station_id("114069") == "114069"
    assert validate_station_id("000123") == "000123"
    for bad in ("", "11406", "1140699", "11406a", " 11406", "١١٤٠٦٩"):
        with pytest.raises(FatalContractError):
            validate_station_id(bad)

    with pytest.raises(FatalContractError):
        DeShRouteCoordinates("abfluss", "w")
    with pytest.raises(FatalContractError):
        DeShRouteCoordinates("wasserstand", "q")


def test_request_planner_plans_unwindowed_gets_filters_placeholders_and_keeps_404_failed() -> None:
    from rivretrieve._internal.engine import RenderedWindow
    from rivretrieve._internal.providers.de_sh.config import config
    from rivretrieve._internal.providers.de_sh.fetch import DeShRequestPlanner
    from rivretrieve._internal.providers.de_sh.parse import parse
    from rivretrieve._internal.providers.de_sh.plugin import SERVICE_ID
    from rivretrieve._internal.providers.de_sh.series import (
        placeholder_identity,
        placeholder_physical_facts,
        source_series,
    )

    cfg = config()
    planner = DeShRequestPlanner()
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2020, 1, 1, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2020, 12, 31, 23, 59, 59)),
    )

    placeholder = SourceSeries(
        series_id=stable_id("de_sh", "114069", "de_sh.abfluss", None),
        provider_id="de_sh",
        station_id="114069",
        product_id="abfluss",
        identity=placeholder_identity("abfluss"),
        variant=None,
        facts=(placeholder_physical_facts("abfluss"),),
    )
    concrete = source_series("114488", "wasserstand", "mw")

    interval = RequestedInterval(datetime(2020, 1, 1, 0, 0), datetime(2020, 12, 31, 23, 59, 59))
    sw = SeriesWindow(start=interval.start, end=interval.end, axis=TimeAxis.NATIVE)
    need_placeholder = ConsumerNeed(
        station="114069",
        product=ProductId("abfluss"),
        interval=interval,
        window=sw,
        fetch_window=fw,
        rendered=(),
        known_series=(placeholder,),
        scope=SeriesScope(provider_ids=("de_sh",), station_ids=("114069",), product_ids=("abfluss",)),
    )
    need_concrete = ConsumerNeed(
        station="114488",
        product=ProductId("wasserstand"),
        interval=interval,
        window=sw,
        fetch_window=fw,
        rendered=(),
        known_series=(
            SourceSeries(
                series_id=stable_id("de_sh", "114488", "de_sh.wasserstand", None),
                provider_id="de_sh",
                station_id="114488",
                product_id="wasserstand",
                identity=placeholder_identity("wasserstand"),
                variant=None,
                facts=(placeholder_physical_facts("wasserstand"),),
            ),
            concrete,
        ),
        scope=SeriesScope(provider_ids=("de_sh",), station_ids=("114488",), product_ids=("wasserstand",)),
    )

    assert planner.plan_lookups((need_placeholder, need_concrete), cfg) == ()
    plan = planner.plan_observations((need_placeholder, need_concrete), {}, cfg)
    assert len(plan.requests) == 2

    req_q, req_w = plan.requests
    assert req_q.request.method is HttpMethod.GET
    assert req_q.request.url == "https://hsi-sh.de/pegel/download/114069_q_messwerte.csv"
    assert req_q.request.params is None
    assert req_q.request.replay_safety is ReplaySafety.SAFE
    assert req_q.service_id == SERVICE_ID
    assert req_q.response_meanings is None
    assert req_q.interpret_payload is parse
    # Offline placeholder must NOT leak as failure target; must fall back to SourceRequestTarget
    assert req_q.failure_targets == (SourceRequestTarget("114069", "abfluss"),)
    assert req_q.failure_targets[0].series_id is None

    assert req_w.request.url == "https://hsi-sh.de/pegel/download/114488_w_messwerte.csv"
    assert req_w.response_meanings is None
    # Concrete response-discovered series must be preserved as failure target
    assert req_w.failure_targets == (concrete,)

    # Unexpected non-empty rendered windows fail closed with FatalContractError
    bad_need = ConsumerNeed(
        station="114069",
        product=ProductId("abfluss"),
        interval=interval,
        window=sw,
        fetch_window=fw,
        rendered=(RenderedWindow(start="2020-01-01", stop="2020-12-31"),),
        known_series=(),
        scope=need_placeholder.scope,
    )
    with pytest.raises(FatalContractError, match="unwindowed"):
        planner.plan_observations((bad_need,), {}, cfg)


def test_default_fetch_padding_covers_intraday_mw_midnight_start() -> None:
    from rivretrieve._internal.driver.windows import _padded_interval
    from rivretrieve._internal.providers.de_sh.config import window_declarations
    from rivretrieve._internal.window_planning import plan_windows

    decl = window_declarations().products[ProductId("abfluss")]
    interval = RequestedInterval(datetime(2020, 6, 15, 12, 0), datetime(2020, 6, 17, 12, 0))
    fetch_window = _padded_interval(interval, padding=decl.fetch_padding)
    rendered = plan_windows(fetch_window, decl)
    assert rendered == ()
    fw_start = datetime.fromisoformat(fetch_window.start.isoformat())
    fw_end = datetime.fromisoformat(fetch_window.end.isoformat())
    assert fw_start <= datetime(2020, 6, 15, 0, 0)
    assert fw_end >= datetime(2020, 6, 17, 23, 59, 59)


def test_parse_mixed_ew_mw_archive_coverage_clipping_annotations_and_post_tail() -> None:
    from rivretrieve._internal.providers.de_sh.config import config
    from rivretrieve._internal.providers.de_sh.parse import parse

    cfg = config()
    csv_raw = _csv_bytes(
        "Zeit[MEZ];wasserstand;wasserstand_status;valueType",
        [
            "1994-12-11 01:00:00;172;0;ew",
            "1994-12-12 01:00:00;null;0;ew",
            "2016-01-13 00:00:00;195;1;mw",
            "2020-05-01 00:00:00;210;1;mw",
            "2020-05-02 00:00:00;null;1;mw",
            "2026-12-29 00:00:00;204;0;mw",
            "2026-12-30 00:00:00;null;0;mw",
        ],
    )

    # 1. Mid-archive query (2020-05-01..2025-12-31) with narrowed payload.scope:
    #    mw -> SUCCESS, ew -> EMPTY (no spurious UNRESOLVED), InventorySnapshot has unrestricted pair scope
    narrow_scope = SeriesScope(
        provider_ids=("de_sh",),
        station_ids=("114488",),
        product_ids=("wasserstand",),
        restriction=RestrictionKind.EXPLICIT,
        variants=("mw",),
    )
    parsed = parse(
        _make_payload(
            station_id="114488",
            product_id="wasserstand",
            content=csv_raw,
            start=datetime(2020, 5, 1, 0, 0),
            end=datetime(2025, 12, 31, 23, 59, 59),
            scope=narrow_scope,
        ),
        cfg,
    )
    assert [s.variant for s in parsed.series] == ["mw", "ew"]
    assert parsed.rows.height == 1
    assert parsed.rows["value"].to_list() == [210.0]
    assert parsed.rows["source_unit"].to_list() == ["cm"]
    assert parsed.rows["time_zone"].to_list() == ["+01:00"]

    assert len(parsed.inventories) == 1
    inv = parsed.inventories[0]
    assert inv.completeness is InventoryCompleteness.COMPLETE
    assert inv.scope == SeriesScope(provider_ids=("de_sh",), station_ids=("114488",), product_ids=("wasserstand",))
    assert inv.members == tuple(s.series_id for s in parsed.series)
    assert inv.window == SeriesWindow(
        start=datetime(1994, 12, 11, 1, 0),
        end=datetime(2026, 12, 30, 23, 59, 59, 999999),
        axis=TimeAxis.NATIVE,
    )

    outcomes_by_var = {next(s.variant for s in parsed.series if s.series_id == o.series_id): o for o in parsed.outcomes}
    assert len(parsed.outcomes) == 2
    assert outcomes_by_var["mw"].status is OutcomeStatus.SUCCESS
    assert outcomes_by_var["mw"].coverage == "interval"
    assert outcomes_by_var["ew"].status is OutcomeStatus.EMPTY
    assert outcomes_by_var["ew"].coverage == "interval"

    # Clipped slot annotations contain only the 2 slots inside [2020-05-01, 2025-12-31] (1 measured + 1 null)
    ann_table = parsed.annotations.observation_tables["de_sh.wasserstand_observations"]
    assert ann_table.rows.height == 2
    assert ann_table.rows["measured"].to_list() == [True, False]
    assert ann_table.measurement_indices == (0, None)
    validate_bundle_for_result(
        parsed.annotations,
        parsed.rows.with_columns(pl.lit("de_sh").alias("provider_id")),
        source_series=parsed.series,
    )

    # 2. Pre-record covered (EMPTY/COMPLETE) + internal gap + post-tail UNRESOLVED
    post_parsed = parse(
        _make_payload(
            station_id="114488",
            product_id="wasserstand",
            content=csv_raw,
            start=datetime(1980, 1, 1, 0, 0),
            end=datetime(2027, 1, 5, 23, 59, 59),
        ),
        cfg,
    )
    assert post_parsed.inventories[0].window == SeriesWindow(
        start=datetime(1980, 1, 1, 0, 0),
        end=datetime(2026, 12, 30, 23, 59, 59, 999999),
        axis=TimeAxis.NATIVE,
    )
    assert len(post_parsed.outcomes) == 4  # 2 covered + 2 post-tail UNRESOLVED
    post_unresolved = [o for o in post_parsed.outcomes if o.status is OutcomeStatus.UNRESOLVED]
    assert len(post_unresolved) == 2
    for o in post_unresolved:
        assert o.window == SeriesWindow(
            start=datetime(2026, 12, 31, 0, 0),
            end=datetime(2027, 1, 5, 23, 59, 59),
            axis=TimeAxis.NATIVE,
        )
    validate_bundle_for_result(
        post_parsed.annotations,
        post_parsed.rows.with_columns(pl.lit("de_sh").alias("provider_id")),
        source_series=post_parsed.series,
    )

    # 3. Unmeasured-only window preserves slot annotations while emitting EMPTY + COMPLETE
    null_only = parse(
        _make_payload(
            station_id="114488",
            product_id="wasserstand",
            content=csv_raw,
            start=datetime(2020, 5, 2, 0, 0),
            end=datetime(2020, 5, 2, 23, 59, 59),
        ),
        cfg,
    )
    assert null_only.rows.is_empty()
    assert all(o.status is OutcomeStatus.EMPTY for o in null_only.outcomes)
    assert null_only.inventories[0].completeness is InventoryCompleteness.COMPLETE
    null_ann = null_only.annotations.observation_tables["de_sh.wasserstand_observations"]
    assert null_ann.rows.height == 1
    assert null_ann.rows["measured"].to_list() == [False]
    assert null_ann.measurement_indices == (None,)
    validate_bundle_for_result(
        null_only.annotations,
        null_only.rows.with_columns(pl.lit("de_sh").alias("provider_id")),
        source_series=null_only.series,
    )


def test_parse_post_archive_only_header_only_and_tidal_source_timestamp_post_tail() -> None:
    from rivretrieve._internal.providers.de_sh.config import config
    from rivretrieve._internal.providers.de_sh.parse import parse

    cfg = config()

    # 1. Retired post-archive-only query -> UNRESOLVED + INCOMPLETE (never EMPTY)
    retired_csv = _csv_bytes(
        "Zeit;abfluss;abfluss_status;valueType",
        [
            "1996-06-01 00:00:00;0.009;0;mw",
            "1997-10-31 00:00:00;null;0;mw",
        ],
    )
    post_only = parse(
        _make_payload(
            station_id="114396",
            product_id="abfluss",
            content=retired_csv,
            start=datetime(2020, 1, 1, 0, 0),
            end=datetime(2025, 12, 31, 23, 59, 59),
        ),
        cfg,
    )
    assert post_only.rows.is_empty()
    assert post_only.annotations.is_empty
    assert len(post_only.inventories) == 1
    assert post_only.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert len(post_only.outcomes) == 1
    assert post_only.outcomes[0].status is OutcomeStatus.UNRESOLVED

    # 2. Header-only (0-row) CSV -> UNRESOLVED + INCOMPLETE (never EMPTY + COMPLETE)
    header_only = parse(
        _make_payload(
            station_id="114396",
            product_id="abfluss",
            content=_csv_bytes("Zeit;abfluss;abfluss_status;valueType", []),
            start=datetime(2020, 1, 1, 0, 0),
            end=datetime(2020, 12, 31, 23, 59, 59),
        ),
        cfg,
    )
    assert header_only.rows.is_empty()
    assert header_only.series == ()
    assert header_only.annotations.is_empty
    assert len(header_only.inventories) == 1
    assert header_only.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert len(header_only.outcomes) == 1
    assert header_only.outcomes[0].status is OutcomeStatus.UNRESOLVED

    # 3. Tidal thw+tlw SOURCE_TIMESTAMP file_last_end + 1us post-tail
    tidal_csv = _csv_bytes(
        "Zeit[MEZ];wasserstand;wasserstand_status;valueType",
        [
            "2026-01-11 15:10:00;410;0;tlw",
            "2026-01-11 21:16:00;561;0;thw",
        ],
    )
    tidal = parse(
        _make_payload(
            station_id="110046",
            product_id="wasserstand",
            content=tidal_csv,
            start=datetime(2026, 1, 11, 0, 0),
            end=datetime(2026, 1, 12, 0, 0),
        ),
        cfg,
    )
    assert [s.variant for s in tidal.series] == ["thw", "tlw"]
    assert tidal.inventories[0].window == SeriesWindow(
        start=datetime(2026, 1, 11, 0, 0),
        end=datetime(2026, 1, 11, 21, 16),
        axis=TimeAxis.NATIVE,
    )
    post_outcomes = [o for o in tidal.outcomes if o.status is OutcomeStatus.UNRESOLVED]
    assert len(post_outcomes) == 2
    for o in post_outcomes:
        assert o.window == SeriesWindow(
            start=datetime(2026, 1, 11, 21, 16) + timedelta(microseconds=1),
            end=datetime(2026, 1, 12, 0, 0),
            axis=TimeAxis.NATIVE,
        )
    validate_bundle_for_result(
        tidal.annotations,
        tidal.rows.with_columns(pl.lit("de_sh").alias("provider_id")),
        source_series=tidal.series,
    )

    # 4. Populated abfluss CSV verifies m3/s, time_zone="unknown", and placeholder filtering in parse()
    from rivretrieve._internal.providers.de_sh.series import placeholder_identity, placeholder_physical_facts

    q_placeholder = SourceSeries(
        series_id=stable_id("de_sh", "114396", "de_sh.abfluss", None),
        provider_id="de_sh",
        station_id="114396",
        product_id="abfluss",
        identity=placeholder_identity("abfluss"),
        variant=None,
        facts=(placeholder_physical_facts("abfluss"),),
    )
    q_parsed = parse(
        _make_payload(
            station_id="114396",
            product_id="abfluss",
            content=retired_csv,
            start=datetime(1996, 1, 1, 0, 0),
            end=datetime(1997, 10, 31, 23, 59, 59),
            known_series=(q_placeholder,),
        ),
        cfg,
    )
    assert len(q_parsed.series) == 1
    assert q_parsed.series[0].identity.published_id == "mw"
    assert q_parsed.rows["source_unit"].to_list() == ["m3/s"]
    assert q_parsed.rows["time_zone"].to_list() == ["unknown"]
    validate_bundle_for_result(
        q_parsed.annotations,
        q_parsed.rows.with_columns(pl.lit("de_sh").alias("provider_id")),
        source_series=q_parsed.series,
    )


def test_parse_structural_failure_bounded_and_contract_errors_fatal() -> None:
    from rivretrieve._internal.providers.de_sh.config import DeShRouteCoordinates, config
    from rivretrieve._internal.providers.de_sh.parse import parse

    cfg = config()

    # 1. Malformed / Apache 404 HTML body maps to bounded FAILED + source.unsupported_structure
    html_404 = (
        b'<!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN"><html><head><title>404 Not Found</title></head></html>'
    )
    failed = parse(
        _make_payload(
            station_id="114551",
            product_id="abfluss",
            content=html_404,
            start=datetime(2020, 1, 1, 0, 0),
            end=datetime(2020, 12, 31, 23, 59, 59),
        ),
        cfg,
    )
    assert failed.rows.is_empty()
    assert failed.series == ()
    assert failed.inventories == ()
    assert len(failed.outcomes) == 1
    assert failed.outcomes[0].status is OutcomeStatus.FAILED
    assert failed.outcomes[0].series_id is None
    assert len(failed.issues) == 1
    assert failed.issues[0].code == "source.unsupported_structure"
    assert failed.issues[0].provider_id == ProviderId("de_sh")

    # 2. Caller/payload contract violations raise FatalContractError
    base = _make_payload(
        station_id="114069",
        product_id="abfluss",
        content=_csv_bytes("Zeit;abfluss;abfluss_status;valueType", []),
        start=datetime(2020, 1, 1, 0, 0),
        end=datetime(2020, 1, 2, 0, 0),
    )
    multi_pair = Payload(
        acquisition_id=base.acquisition_id,
        station_products=(("114069", ProductId("abfluss")), ("114069", ProductId("wasserstand"))),
        source_coordinates=base.source_coordinates,
        fetch_window=base.fetch_window,
        content=base.content,
        origin=base.origin,
        prerequisite_calls=(),
    )
    with pytest.raises(FatalContractError):
        parse(multi_pair, cfg)

    mismatched_coords = Payload(
        acquisition_id=base.acquisition_id,
        station_products=(("114069", ProductId("abfluss")),),
        source_coordinates=SourceCoordinates(DeShRouteCoordinates("wasserstand", "w")),
        fetch_window=base.fetch_window,
        content=base.content,
        origin=base.origin,
        prerequisite_calls=(),
    )
    with pytest.raises(FatalContractError):
        parse(mismatched_coords, cfg)

    bad_station = Payload(
        acquisition_id=base.acquisition_id,
        station_products=(("BAD_ID", ProductId("abfluss")),),
        source_coordinates=base.source_coordinates,
        fetch_window=base.fetch_window,
        content=base.content,
        origin=base.origin,
        prerequisite_calls=(),
    )
    with pytest.raises(FatalContractError):
        parse(bad_station, cfg)


@pytest.mark.recorded("maintenance/observations/de_sh/retrieval")
def test_recorded_de_sh_retrieval_boundary_and_multi_office_replay(
    retained_evidence_root: Path,
) -> None:
    from rivretrieve._internal.providers.de_sh.config import config
    from rivretrieve._internal.providers.de_sh.fetch import DeShRequestPlanner
    from rivretrieve._internal.providers.de_sh.parse import parse

    cfg = config()
    planner = DeShRequestPlanner()
    base = retained_evidence_root / "maintenance/observations/de_sh/retrieval"
    access_web = base / "access_web"
    series_web = base / "series_web"
    retrieval_web = base / "retrieval_web"

    # 1. Query-parameter invariance: 114396_q?start=...&end=... is byte-identical to 114396_q
    raw_114396 = (access_web / "de-sh-114396-q-csv.body").read_bytes()
    params_114396 = (retrieval_web / "de-sh-114396-q-params-csv.body").read_bytes()
    assert hashlib.sha256(raw_114396).hexdigest() == hashlib.sha256(params_114396).hexdigest()

    # 2. HTTP 404 witnesses: identical 272 B Apache HTML on catalogued W-only station & nonexistent station
    receipt_114551 = json.loads((retrieval_web / "de-sh-114551-q-404.receipt.json").read_text(encoding="utf-8"))
    receipt_999999 = json.loads((retrieval_web / "de-sh-999999-q-404.receipt.json").read_text(encoding="utf-8"))
    assert receipt_114551["status_code"] == 404
    assert receipt_999999["status_code"] == 404
    body_114551 = (retrieval_web / "de-sh-114551-q-404.body").read_bytes()
    body_999999 = (retrieval_web / "de-sh-999999-q-404.body").read_bytes()
    assert body_114551 == body_999999
    parsed_404 = parse(
        _make_payload(
            station_id="114551",
            product_id="abfluss",
            content=body_114551,
            start=datetime(2020, 1, 1, 0, 0),
            end=datetime(2020, 12, 31, 23, 59, 59),
        ),
        cfg,
    )
    assert parsed_404.outcomes[0].status is OutcomeStatus.FAILED
    assert parsed_404.issues[0].code == "source.unsupported_structure"

    # 3. Null-Island-coordinate station 114511 (Bottschlotter See) parses cleanly as ew stage
    raw_114511 = (retrieval_web / "de-sh-114511-w-csv.body").read_bytes()
    parsed_114511 = parse(
        _make_payload(
            station_id="114511",
            product_id="wasserstand",
            content=raw_114511,
            start=datetime(2000, 1, 1, 0, 0),
            end=datetime(2002, 12, 31, 23, 59, 59),
        ),
        cfg,
    )
    assert [s.variant for s in parsed_114511.series] == ["ew"]
    assert parsed_114511.rows.height > 0
    assert parsed_114511.inventories[0].completeness is InventoryCompleteness.COMPLETE
    assert any(o.status is OutcomeStatus.SUCCESS for o in parsed_114511.outcomes)
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in parsed_114511.outcomes)
    validate_bundle_for_result(
        parsed_114511.annotations,
        parsed_114511.rows.with_columns(pl.lit("de_sh").alias("provider_id")),
        source_series=parsed_114511.series,
    )

    # 4. Multi-office & mixed-stream replay across retained CSVs
    witnesses: list[tuple[Path, str, Literal["abfluss", "wasserstand"], tuple[str, ...], datetime, datetime]] = [
        (
            access_web / "de-sh-114069-q-csv.body",
            "114069",
            "abfluss",
            ("mw",),
            datetime(2020, 1, 1),
            datetime(2020, 12, 31, 23, 59, 59),
        ),
        (
            access_web / "de-sh-114200-w-csv.body",
            "114200",
            "wasserstand",
            ("mw",),
            datetime(2020, 1, 1),
            datetime(2020, 12, 31, 23, 59, 59),
        ),
        (
            series_web / "de-sh-114488-w-csv.body",
            "114488",
            "wasserstand",
            ("mw", "ew"),
            datetime(2020, 1, 1),
            datetime(2025, 12, 31, 23, 59, 59),
        ),
        (
            series_web / "de-sh-114535-q-csv.body",
            "114535",
            "abfluss",
            ("mw",),
            datetime(2004, 1, 1),
            datetime(2005, 12, 31, 23, 59, 59),
        ),
        (
            series_web / "de-sh-110046-w-csv.body",
            "110046",
            "wasserstand",
            ("thw", "tlw"),
            datetime(1984, 1, 1),
            datetime(2026, 12, 31, 23, 59, 59),
        ),
        (
            series_web / "de-sh-114546-w-csv.body",
            "114546",
            "wasserstand",
            ("thw", "tlw"),
            datetime(2020, 3, 1),
            datetime(2020, 4, 1),
        ),
    ]
    for path, station_id, product_id, expected_variants, start, end in witnesses:
        fw = _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))
        need = ConsumerNeed(
            station=station_id,
            product=ProductId(product_id),
            interval=RequestedInterval(start, end),
            window=SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE),
            fetch_window=fw,
            rendered=(),
            known_series=(),
            scope=SeriesScope(provider_ids=("de_sh",), station_ids=(station_id,), product_ids=(product_id,)),
        )
        plan = planner.plan_observations((need,), {}, cfg)
        assert len(plan.requests) == 1
        assert plan.requests[0].response_meanings is None

        parsed = parse(
            _make_payload(
                station_id=station_id,
                product_id=product_id,
                content=path.read_bytes(),
                start=start,
                end=end,
            ),
            cfg,
        )
        assert tuple(s.variant for s in parsed.series) == expected_variants
        assert parsed.rows.height > 0, (station_id, product_id)
        assert parsed.inventories[0].completeness is InventoryCompleteness.COMPLETE
        validate_bundle_for_result(
            parsed.annotations,
            parsed.rows.with_columns(pl.lit("de_sh").alias("provider_id")),
            source_series=parsed.series,
        )


def test_parse_max_date_mw_row_does_not_overflow_post_tail() -> None:
    from rivretrieve._internal.providers.de_sh.config import config as de_sh_config
    from rivretrieve._internal.providers.de_sh.parse import parse

    cfg = de_sh_config()
    csv_bytes = (
        "Zeit;abfluss;abfluss_status;valueType\n2020-01-02 00:00:00;4.5;1;mw\n9999-12-31 00:00:00;1.5;1;mw\n"
    ).encode("iso-8859-1")
    parsed = parse(
        _make_payload(
            station_id="114069",
            product_id="abfluss",
            content=csv_bytes,
            start=datetime(2020, 1, 1, 0, 0),
            end=datetime(2020, 1, 5, 23, 59, 59),
        ),
        cfg,
    )
    assert parsed.rows.height == 1
    assert parsed.rows["value"].to_list() == [4.5]
    assert [o.status for o in parsed.outcomes] == [OutcomeStatus.SUCCESS]
    assert parsed.issues == ()
