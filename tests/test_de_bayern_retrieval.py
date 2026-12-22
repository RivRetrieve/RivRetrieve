"""Unit and replay tests for Germany (Bavaria) LfU GKD Bayern (``de_bayern``) Step 4 retrieval behavior."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType

import polars as pl
import pytest

from rivretrieve._internal import conversion, engine, window_planning
from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_bayern import declaration as de_bayern_declaration
from rivretrieve._internal.providers.de_bayern import series as de_bayern_series
from rivretrieve._internal.providers.de_bayern.config import DeBayernStationCodeEntry
from rivretrieve._internal.providers.de_bayern.fetch import DeBayernRequestPlanner
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
from rivretrieve._internal.source_series import (
    EvidenceState,
    InventoryCompleteness,
    OutcomeStatus,
    RestrictionKind,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
)
from rivretrieve._internal.transport import Transport, TransportRequest, TransportResponse

_SAMPLE_DAILY_Q_HTML = """<!doctype html><html lang="de"><body>
<table class="tblsort">
<caption>Abfluss vom 01.01.2024 bis zum 03.01.2024</caption>
<thead><tr>
  <th data-sorter="shortDate">Datum</th>
  <th class="center sorter-numberSorter">Mittelwert [m³/s]</th>
  <th class="center sorter-numberSorter">Maximum [m³/s]</th>
  <th class="center sorter-numberSorter">Minimum [m³/s]</th>
</tr></thead>
<tbody>
  <tr><td>03.01.2024</td><td>1.234,50</td><td>1.300,00</td><td>--</td></tr>
  <tr><td>02.01.2024</td><td>12,4</td><td>--</td><td>--</td></tr>
  <tr><td>01.01.2024</td><td>10,25</td><td>11,50</td><td>9,75</td></tr>
</tbody>
</table></body></html>
""".encode()

_SAMPLE_DAILY_WT_HTML = """<!doctype html><html lang="de"><body>
<table class="tblsort">
<thead><tr>
  <th>Datum</th>
  <th>Wassertemperatur [°C]</th>
  <th>Maximum [°C]</th>
  <th>Minimum [°C]</th>
</tr></thead>
<tbody>
  <tr><td>02.01.2024</td><td>4,8</td><td>5,1</td><td>4,5</td></tr>
  <tr><td>01.01.2024</td><td>5,0</td><td>5,2</td><td>4,9</td></tr>
</tbody>
</table></body></html>
""".encode()

_SAMPLE_DAILY_W_NEG_HTML = b"""<!doctype html><html lang="de"><body>
<table class="tblsort">
<thead><tr>
  <th>Datum</th>
  <th>Mittelwert [cm]</th>
  <th>Maximum [cm]</th>
  <th>Minimum [cm]</th>
</tr></thead>
<tbody>
  <tr><td>04.12.2026</td><td>19</td><td>29</td><td>-53</td></tr>
  <tr><td>03.12.2026</td><td>-12,5</td><td>-5</td><td>-20</td></tr>
</tbody>
</table></body></html>
"""

_SAMPLE_EMPTY_DAILY_Q_HTML = """<!doctype html><html lang="de"><body>
<table  class="tblsort"><caption>Abfluss vom  01.01.1850 bis zum  10.01.1850</caption><thead><tr><th  data-sorter="shortDate">Datum</th><th  class="center sorter-numberSorter">Mittelwert [m³/s]</th><th  class="center sorter-numberSorter">Maximum [m³/s]</th><th  class="center sorter-numberSorter">Minimum [m³/s]</th></tr></thead><tbody></tbody></table>
</body></html>
""".encode()

_SAMPLE_EMPTY_SUBDAILY_Q_HTML = """<!doctype html><html lang="de"><body>
<table  class="tblsort"><caption>Abfluss vom  31.03.2024 bis zum  31.03.2024</caption><thead><tr><th  data-sorter="shortDate">Datum</th><th  class="center sorter-numberSorter">Abfluss [m³/s]</th></tr></thead><tbody></tbody></table>
</body></html>
""".encode()

_SAMPLE_WAF_REJECTED_HTML = (
    b"<html><head><title>Request Rejected</title></head><body>"
    b"The requested URL was rejected. Please consult with your administrator."
    b"<br><br>Your support ID is: <11857901922504158645><br><br>"
    b"<a href='javascript:history.back();'>[Go Back]</body></html>"
)

_SAMPLE_SUBDAILY_DUPLICATES_AND_NULL_HTML = """<!doctype html><html lang="de"><body>
<table class="tblsort">
<thead><tr><th>Datum</th><th>Wassertemperatur [°C]</th></tr></thead>
<tbody>
  <tr><td>27.10.2024 03:00 Uhr</td><td>9,2</td></tr>
  <tr><td>27.10.2024 02:30 Uhr</td><td>9,3</td></tr>
  <tr><td>27.10.2024 02:30 Uhr</td><td>9,4</td></tr>
  <tr><td>27.10.2024 02:00 Uhr</td><td>--</td></tr>
  <tr><td>27.10.2024 01:00 Uhr</td><td>9,5</td></tr>
</tbody>
</table></body></html>
""".encode()

_SAMPLE_SUBDAILY_DST_SPRING_HTML = """<!doctype html><html lang="de"><body>
<table class="tblsort">
<thead><tr><th>Datum</th><th>Abfluss [m³/s]</th></tr></thead>
<tbody>
  <tr><td>01.04.2024 00:45 Uhr</td><td>3,10</td></tr>
  <tr><td>31.03.2024 04:00 Uhr</td><td>3,20</td></tr>
  <tr><td>31.03.2024 01:45 Uhr</td><td>3,30</td></tr>
  <tr><td>31.03.2024 00:00 Uhr</td><td>3,40</td></tr>
</tbody>
</table></body></html>
""".encode()

_SAMPLE_SUBDAILY_SUMMER_SEAM_CHUNK1_HTML = """<!doctype html><html lang="de"><body>
<table class="tblsort">
<thead><tr><th>Datum</th><th>Abfluss [m³/s]</th></tr></thead>
<tbody>
  <tr><td>01.06.2024 00:45 Uhr</td><td>20,4</td></tr>
  <tr><td>01.06.2024 00:00 Uhr</td><td>20,3</td></tr>
  <tr><td>31.05.2024 23:45 Uhr</td><td>20,2</td></tr>
  <tr><td>01.05.2024 00:45 Uhr</td><td>10,2</td></tr>
  <tr><td>01.05.2024 00:00 Uhr</td><td>10,1</td></tr>
  <tr><td>30.04.2024 23:45 Uhr</td><td>10,0</td></tr>
</tbody>
</table></body></html>
""".encode()

_SAMPLE_SUBDAILY_SUMMER_SEAM_CHUNK2_HTML = """<!doctype html><html lang="de"><body>
<table class="tblsort">
<thead><tr><th>Datum</th><th>Abfluss [m³/s]</th></tr></thead>
<tbody>
  <tr><td>02.07.2024 00:45 Uhr</td><td>30,4</td></tr>
  <tr><td>01.07.2024 23:45 Uhr</td><td>30,2</td></tr>
  <tr><td>01.06.2024 01:00 Uhr</td><td>20,5</td></tr>
  <tr><td>01.06.2024 00:45 Uhr</td><td>20,4</td></tr>
  <tr><td>01.06.2024 00:00 Uhr</td><td>20,3</td></tr>
  <tr><td>31.05.2024 23:45 Uhr</td><td>20,2</td></tr>
</tbody>
</table></body></html>
""".encode()


def _sample_codes():
    from rivretrieve._internal.providers.de_bayern.config import DeBayernStationCodeEntry

    return MappingProxyType(
        {
            "11944004": DeBayernStationCodeEntry(
                abfluss_slug="kelheim/achsheim-11944004",
                wasserstand_slug="kelheim/achsheim-11944004",
                wassertemperatur_slug=None,
                is_virtual_gauge=False,
                operator="Wasserwirtschaftsamt Donauwörth",
            ),
            "10091008": DeBayernStationCodeEntry(
                abfluss_slug=None,
                wasserstand_slug="passau/passau-10091008",
                wassertemperatur_slug="passau/passau-donau-10091008",
                is_virtual_gauge=False,
                operator="Wasserstraßen- und Schifffahrtsamt Donau MDK",
            ),
            "10039802": DeBayernStationCodeEntry(
                abfluss_slug="kelheim/donauwoerth-10039802",
                wasserstand_slug="kelheim/donauwoerth-10039802",
                wassertemperatur_slug=None,
                is_virtual_gauge=False,
                operator="Wasserwirtschaftsamt Donauwörth",
            ),
            "16005703": DeBayernStationCodeEntry(
                abfluss_slug="kelheim/muenchen-virtuell-16005703",
                wasserstand_slug=None,
                wassertemperatur_slug=None,
                is_virtual_gauge=True,
                operator="Wasserwirtschaftsamt München",
            ),
            "24118355": DeBayernStationCodeEntry(
                abfluss_slug=None,
                wasserstand_slug="elbe/grossrehmuehle-24118355",
                wassertemperatur_slug=None,
                is_virtual_gauge=False,
                operator="Wasserwirtschaftsamt Hof",
            ),
            "24569000": DeBayernStationCodeEntry(
                abfluss_slug="main_unten/bischbrunn-24569000",
                wasserstand_slug=None,
                wassertemperatur_slug=None,
                is_virtual_gauge=False,
                operator="Wasserwirtschaftsamt Aschaffenburg",
            ),
        }
    )


class _RecordingTransport:
    def __init__(self, responses: dict[tuple[str, tuple[tuple[str, str], ...]], bytes]) -> None:
        self._responses = responses
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        key = (request.url, tuple(sorted((request.params or {}).items())))
        body = self._responses[key]
        return TransportResponse(
            content=body,
            status_code=200,
            retrieved_at=datetime(2026, 12, 7, 12, 0, tzinfo=UTC),
            content_type="text/html; charset=UTF-8",
            url=request.url,
            request_parameters=dict(request.params or {}),
        )


def _endpoint_to_datetime(ep: engine.WindowEndpoint | datetime) -> datetime:
    if isinstance(ep, datetime):
        return ep.replace(tzinfo=None)
    return datetime(ep.year, ep.month, ep.day, ep.hour, ep.minute, ep.second, ep.microsecond)


def _acquire_de_bayern(
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    rendered_windows: Mapping[ProductId, tuple[engine.RenderedWindow, ...]],
    fetch_window: engine.FetchWindow,
    config: engine.ProviderConfig,
    transport: Transport,
    *,
    scope: SeriesScope | None = None,
    known_series: tuple[SourceSeries, ...] = (),
    station_codes: Mapping[str, DeBayernStationCodeEntry] = MappingProxyType({}),
) -> engine.SourceAcquisition:
    needs = tuple(
        ConsumerNeed(
            station=station,
            product=product,
            scope=scope
            if scope is not None
            else SeriesScope(
                station_ids=(station,),
                product_ids=(str(product),),
                restriction=RestrictionKind.ALL,
            ),
            known_series=tuple(
                item for item in known_series if item.station_id == station and item.product_id == str(product)
            ),
            interval=RequestedInterval(
                start=_endpoint_to_datetime(fetch_window.start),
                end=_endpoint_to_datetime(fetch_window.end),
            ),
            window=SeriesWindow(
                start=_endpoint_to_datetime(fetch_window.start),
                end=_endpoint_to_datetime(fetch_window.end),
            ),
            fetch_window=fetch_window,
            rendered=rendered_windows.get(product, ()),
        )
        for station in stations
        for product in products
    )
    return execute_planned_acquisition(
        DeBayernRequestPlanner(station_codes=station_codes),
        needs,
        config,
        transport,
    )


def test_declaration_registers_live_stages_and_unified_policy() -> None:
    assert isinstance(de_bayern_declaration.declaration.observations, LiveStages)
    assert len(de_bayern_declaration.declaration.service_policies) == 1
    policy = de_bayern_declaration.declaration.service_policies[0]
    assert policy.service_id == "de_bayern.gkd"
    assert policy.host_origins == ("https://www.gkd.bayern.de",)
    assert policy.operations == ("observations", "catalogue_capture")
    assert policy.recommendations.minimum_interval_seconds == 1.0
    assert policy.recommendations.max_in_flight == 1
    assert policy.recommendations.timeout_seconds == 60.0
    stages = de_bayern_declaration.declaration.observations.stages
    assert stages.observation_source == "live"


def test_config_and_window_declarations_match_step4_contract() -> None:
    from rivretrieve._internal.providers.de_bayern import config as cfg_mod

    cfg = cfg_mod.config()
    decls = cfg_mod.window_declarations()
    assert cfg.zone == engine.ZoneValue("unknown")
    assert len(cfg.products) == 12
    assert set(cfg.products) == {ProductId(spec.product_id) for spec in de_bayern_series.PRODUCT_SPECS}

    for spec in de_bayern_series.PRODUCT_SPECS:
        pid = ProductId(spec.product_id)
        decl = decls.products[pid]
        if spec.resolution == "daily":
            assert decl.granularity == engine.WindowGranularity("n-year-chunk")
            assert decl.size == 5
            assert decl.rendering is engine.WindowRenderingVocabulary.YEAR
            assert decl.stop_convention is engine.StopConvention.INCLUSIVE
            assert decl.fetch_padding == timedelta(0)
            assert decl.start_extension is None
            assert isinstance(cfg.products[pid].semantics, engine.Daily)
        else:
            assert decl.granularity == engine.WindowGranularity("capped-span")
            assert decl.size == 31
            assert decl.rendering is engine.WindowRenderingVocabulary.DATE
            assert decl.stop_convention is engine.StopConvention.INCLUSIVE
            assert decl.start_extension == timedelta(days=1)
            assert decl.fetch_padding == timedelta(0)
            assert isinstance(cfg.products[pid].semantics, engine.UnknownTemporalSupport)


def test_load_station_codes_validates_digest_and_schema(tmp_path: Path) -> None:
    from rivretrieve._internal.providers.de_bayern.config import load_station_codes

    raw_codes = {
        "11944004": {
            "abfluss_slug": "kelheim/achsheim-11944004",
            "wasserstand_slug": "kelheim/achsheim-11944004",
            "wassertemperatur_slug": None,
            "is_virtual_gauge": False,
            "operator": "Wasserwirtschaftsamt Donauwörth",
        }
    }
    encoded = (json.dumps(raw_codes, sort_keys=True) + "\n").encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    (tmp_path / "station_codes.json").write_bytes(encoded)
    (tmp_path / "croissant.json").write_text(
        json.dumps({"distribution": [{"contentUrl": "station_codes.json", "sha256": digest}]}),
        encoding="utf-8",
    )

    loaded = load_station_codes(tmp_path)
    assert loaded["11944004"].abfluss_slug == "kelheim/achsheim-11944004"
    assert loaded["11944004"].wassertemperatur_slug is None
    assert loaded["11944004"].is_virtual_gauge is False

    # Tampered digest must raise FatalContractError
    (tmp_path / "station_codes.json").write_bytes(encoded + b" ")
    with pytest.raises(FatalContractError, match="checksum mismatch"):
        load_station_codes(tmp_path)


def test_planner_coacquires_daily_stats_and_isolates_ineligible_or_unknown_pairs() -> None:
    from rivretrieve._internal.providers.de_bayern import config as cfg_mod

    cfg = cfg_mod.config()
    decls = cfg_mod.window_declarations()
    planner = DeBayernRequestPlanner(station_codes=_sample_codes())

    fw = engine._make_fetch_window(
        engine.WindowEndpoint(2020, 1, 1, 0, 0, 0, 0),
        engine.WindowEndpoint(2024, 12, 31, 23, 59, 59, 999999),
    )
    rendered_daily = window_planning.plan_windows(fw, decls.products[ProductId("discharge_daily_mean")])
    assert len(rendered_daily) == 1

    def _need(station: str, product: str) -> ConsumerNeed:
        return ConsumerNeed(
            station=station,
            product=ProductId(product),
            scope=SeriesScope(station_ids=(station,), product_ids=(product,), restriction=RestrictionKind.ALL),
            known_series=(),
            interval=RequestedInterval(start=datetime(2020, 1, 1), end=datetime(2024, 12, 31, 23, 59, 59, 999999)),
            window=SeriesWindow(start=datetime(2020, 1, 1), end=datetime(2024, 12, 31, 23, 59, 59, 999999)),
            fetch_window=fw,
            rendered=rendered_daily,
        )

    plan = planner.plan_observations(
        (
            _need("11944004", "discharge_daily_mean"),
            _need("11944004", "discharge_daily_max"),
            _need("11944004", "discharge_daily_min"),
            _need("24569000", "stage_daily_mean"),  # admitted station, ineligible stage (v=None)
            _need("99999999", "discharge_daily_mean"),  # valid 8-digit syntax, uncatalogued
        ),
        {},
        cfg,
    )

    # All 3 daily discharge stats share ONE HTTP request
    assert len(plan.requests) == 1
    req = plan.requests[0]
    assert len(req.consumers) == 3
    assert (
        req.request.url == "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/achsheim-11944004/jahreswerte/tabelle"
    )
    assert dict(req.request.params or {}) == {"beginn": "01.01.2020", "ende": "31.12.2024"}
    assert req.fetch_window == rendered_daily[0].bounds
    assert req.interpret_group == planner._parse_group

    # Ineligible stage + uncatalogued station are isolated per-pair UNRESOLVED without HTTP requests
    assert len(plan.outcomes) == 2
    assert all(out.status is OutcomeStatus.UNRESOLVED for out in plan.outcomes)
    assert {out.station_id for out in plan.outcomes} == {"24569000", "99999999"}
    assert len(plan.inventories) == 2
    assert all(inv.completeness is InventoryCompleteness.INCOMPLETE for inv in plan.inventories)
    assert len(plan.issues) == 2
    assert {issue.code for issue in plan.issues} == {"source.inventory_unresolved"}

    # Malformed station_id (including non-ASCII digits) or unconfigured product raises FatalContractError
    with pytest.raises(FatalContractError):
        planner.plan_observations((_need("bad-id", "discharge_daily_mean"),), {}, cfg)
    with pytest.raises(FatalContractError):
        planner.plan_observations(
            (_need("\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668", "discharge_daily_mean"),), {}, cfg
        )
    with pytest.raises(FatalContractError):
        planner.plan_observations((_need("11944004", "unknown_product"),), {}, cfg)


def test_subdaily_multi_chunk_summer_boundary_continuity_preserves_seam_hour() -> None:
    from rivretrieve._internal.providers.de_bayern import config as cfg_mod
    from rivretrieve._internal.providers.de_bayern import parse as parse_mod

    cfg = cfg_mod.config()
    decls = cfg_mod.window_declarations()
    pid = ProductId("discharge_subdaily")
    fw = engine._make_fetch_window(
        engine.WindowEndpoint(2024, 5, 1, 0, 0, 0, 0),
        engine.WindowEndpoint(2024, 7, 1, 23, 59, 59, 999999),
    )
    rendered = window_planning.plan_windows(fw, decls.products[pid])
    assert [(r.start, r.stop) for r in rendered] == [
        ("2024-04-30", "2024-05-31"),
        ("2024-05-31", "2024-07-01"),
    ]

    url = "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/achsheim-11944004/messwerte/tabelle"
    transport = _RecordingTransport(
        {
            (url, (("beginn", "30.04.2024"), ("ende", "31.05.2024"))): _SAMPLE_SUBDAILY_SUMMER_SEAM_CHUNK1_HTML,
            (url, (("beginn", "31.05.2024"), ("ende", "01.07.2024"))): _SAMPLE_SUBDAILY_SUMMER_SEAM_CHUNK2_HTML,
        }
    )
    acq = _acquire_de_bayern(
        ("11944004",),
        (pid,),
        {pid: rendered},
        fw,
        cfg,
        transport,
        station_codes=_sample_codes(),
    )
    assert len(acq.value) == 2

    clipped_frames = []
    for payload in acq.value:
        parsed = parse_mod.parse(payload, cfg, station_codes=_sample_codes())
        start_dt = datetime(
            payload.fetch_window.start.year,
            payload.fetch_window.start.month,
            payload.fetch_window.start.day,
            payload.fetch_window.start.hour,
            payload.fetch_window.start.minute,
            payload.fetch_window.start.second,
            payload.fetch_window.start.microsecond,
        )
        end_dt = datetime(
            payload.fetch_window.end.year,
            payload.fetch_window.end.month,
            payload.fetch_window.end.day,
            payload.fetch_window.end.hour,
            payload.fetch_window.end.minute,
            payload.fetch_window.end.second,
            payload.fetch_window.end.microsecond,
        )
        clipped_frames.append(parsed.rows.filter(pl.col("time").is_between(start_dt, end_dt, closed="both")))

    combined = pl.concat(clipped_frames)
    times = combined["time"].to_list()
    # Both initial 01.05 00:00..00:45 AND seam 01.06 00:00..00:45 are preserved with zero duplicates!
    assert times == [
        datetime(2024, 5, 1, 0, 0),
        datetime(2024, 5, 1, 0, 45),
        datetime(2024, 5, 31, 23, 45),
        datetime(2024, 6, 1, 0, 0),
        datetime(2024, 6, 1, 0, 45),
        datetime(2024, 6, 1, 1, 0),
        datetime(2024, 7, 1, 23, 45),
    ]


def test_parse_group_daily_nulls_wt_header_and_virtual_annotations() -> None:
    from rivretrieve._internal.providers.de_bayern import config as cfg_mod
    from rivretrieve._internal.providers.de_bayern import parse as parse_mod

    cfg = cfg_mod.config()
    fw = engine._make_fetch_window(
        engine.WindowEndpoint(2024, 1, 1, 0, 0, 0, 0),
        engine.WindowEndpoint(2024, 1, 3, 23, 59, 59, 999999),
    )
    rw = engine.RenderedWindow("2024", "2024", bounds=fw)
    prods = tuple(ProductId(p) for p in ("discharge_daily_mean", "discharge_daily_max", "discharge_daily_min"))
    url_q = "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/muenchen-virtuell-16005703/jahreswerte/tabelle"
    acq = _acquire_de_bayern(
        ("16005703",),
        prods,
        dict.fromkeys(prods, (rw,)),
        fw,
        cfg,
        _RecordingTransport({(url_q, (("beginn", "01.01.2024"), ("ende", "31.12.2024"))): _SAMPLE_DAILY_Q_HTML}),
        station_codes=_sample_codes(),
    )
    assert len(acq.interpretations) == 3
    payload = acq.value[0]
    grouped = parse_mod.parse_group(
        payload,
        {pair: engine.narrow_payload_for_pair(payload, *pair) for pair in payload.station_products},
        cfg,
        station_codes=_sample_codes(),
    )

    mean_res = grouped[("16005703", ProductId("discharge_daily_mean"))]
    assert mean_res.rows["time"].to_list() == [datetime(2024, 1, 1), datetime(2024, 1, 2), datetime(2024, 1, 3)]
    assert mean_res.rows["value"].to_list() == [10.25, 12.4, 1234.5]
    assert mean_res.rows["time_zone"].unique().to_list() == ["unknown"]
    ann_rows = mean_res.annotations.series_tables["de_bayern.series"].rows.to_dicts()
    assert ann_rows == [
        {
            "series_id": mean_res.series[0].series_id,
            "is_virtual_gauge": True,
            "operator": "Wasserwirtschaftsamt München",
        }
    ]

    min_res = grouped[("16005703", ProductId("discharge_daily_min"))]
    assert min_res.rows["value"].to_list() == [9.75, None, None]
    assert min_res.outcomes[0].status is OutcomeStatus.SUCCESS

    # Water temperature daily uses "Wassertemperatur [°C]" for column 2 (daily mean)
    wt_prods = tuple(ProductId(p) for p in ("temperature_daily_mean", "temperature_daily_max", "temperature_daily_min"))
    url_wt = "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/passau/passau-donau-10091008/jahreswerte/tabelle"
    wt_acq = _acquire_de_bayern(
        ("10091008",),
        wt_prods,
        dict.fromkeys(wt_prods, (rw,)),
        fw,
        cfg,
        _RecordingTransport({(url_wt, (("beginn", "01.01.2024"), ("ende", "31.12.2024"))): _SAMPLE_DAILY_WT_HTML}),
        station_codes=_sample_codes(),
    )
    wt_payload = wt_acq.value[0]
    wt_grp = parse_mod.parse_group(
        wt_payload,
        {pair: engine.narrow_payload_for_pair(wt_payload, *pair) for pair in wt_payload.station_products},
        cfg,
        station_codes=_sample_codes(),
    )
    assert wt_grp[("10091008", ProductId("temperature_daily_mean"))].rows["value"].to_list() == [5.0, 4.8]
    assert wt_grp[("10091008", ProductId("temperature_daily_max"))].rows["value"].to_list() == [5.2, 5.1]
    assert wt_grp[("10091008", ProductId("temperature_daily_min"))].rows["value"].to_list() == [4.9, 4.5]


def test_negative_stage_native_cm_and_known_series_datum_reuse_and_engine_conversion() -> None:
    from rivretrieve._internal.providers.de_bayern import config as cfg_mod
    from rivretrieve._internal.providers.de_bayern import parse as parse_mod

    cfg = cfg_mod.config()
    fw = engine._make_fetch_window(
        engine.WindowEndpoint(2026, 12, 3, 0, 0, 0, 0),
        engine.WindowEndpoint(2026, 12, 4, 23, 59, 59, 999999),
    )
    rw = engine.RenderedWindow("2026", "2026", bounds=fw)
    known_10039802 = (de_bayern_series.source_series("10039802", "stage_daily_min", gauge_zero_unit="m NN (DHHN12)"),)
    url = "https://www.gkd.bayern.de/de/fluesse/wasserstand/kelheim/donauwoerth-10039802/jahreswerte/tabelle"
    acq = _acquire_de_bayern(
        ("10039802",),
        (ProductId("stage_daily_min"),),
        {ProductId("stage_daily_min"): (rw,)},
        fw,
        cfg,
        _RecordingTransport({(url, (("beginn", "01.01.2026"), ("ende", "31.12.2026"))): _SAMPLE_DAILY_W_NEG_HTML}),
        known_series=known_10039802,
        station_codes=_sample_codes(),
    )
    parsed = parse_mod.parse(acq.value[0], cfg, known_series=known_10039802, station_codes=_sample_codes())
    assert parsed.rows["value"].to_list() == [-20.0, -53.0]
    assert parsed.rows["source_unit"].unique().to_list() == ["cm"]
    assert parsed.series[0].facts[0].vertical_datum.value == "m NN (DHHN12)"
    assert parsed.series[0].facts[0].facts_id == known_10039802[0].facts[0].facts_id

    known_10039802_group = (
        de_bayern_series.source_series("10039802", "stage_daily_mean", gauge_zero_unit="m NN (DHHN12)"),
        de_bayern_series.source_series("10039802", "stage_daily_min", gauge_zero_unit="m NN (DHHN12)"),
    )
    group_prods = (ProductId("stage_daily_mean"), ProductId("stage_daily_min"))
    acq_group = _acquire_de_bayern(
        ("10039802",),
        group_prods,
        dict.fromkeys(group_prods, (rw,)),
        fw,
        cfg,
        _RecordingTransport({(url, (("beginn", "01.01.2026"), ("ende", "31.12.2026"))): _SAMPLE_DAILY_W_NEG_HTML}),
        known_series=known_10039802_group,
        station_codes=_sample_codes(),
    )
    grouped_by_product = {item.context.station_products[0][1]: item.parsed for item in acq_group.interpretations}
    for expected in known_10039802_group:
        resolved = grouped_by_product[ProductId(expected.product_id)].series[0]
        assert resolved.facts[0].vertical_datum.value == "m NN (DHHN12)"
        assert resolved.facts[0].facts_id == expected.facts[0].facts_id

    # Shared engine converts native cm -> canonical m via * 0.01 preserving negative values
    req_win = engine.RequestedWindow(
        engine.WindowEndpoint(2026, 12, 3, 0, 0, 0, 0),
        engine.WindowEndpoint(2026, 12, 4, 23, 59, 59, 999999),
    )
    canonical = conversion.convert(parsed.rows, cfg, req_win, series=parsed.series).value
    assert canonical["unit"].unique().to_list() == ["m"]
    assert canonical["value"].to_list() == pytest.approx([-0.20, -0.53])

    # Station 24118355 preserves SOURCE_SILENT vertical_datum via known_series
    known_24118355 = (de_bayern_series.source_series("24118355", "stage_daily_mean", gauge_zero_unit=None),)
    url_24 = "https://www.gkd.bayern.de/de/fluesse/wasserstand/elbe/grossrehmuehle-24118355/jahreswerte/tabelle"
    acq_24 = _acquire_de_bayern(
        ("24118355",),
        (ProductId("stage_daily_mean"),),
        {ProductId("stage_daily_mean"): (rw,)},
        fw,
        cfg,
        _RecordingTransport({(url_24, (("beginn", "01.01.2026"), ("ende", "31.12.2026"))): _SAMPLE_DAILY_W_NEG_HTML}),
        known_series=known_24118355,
        station_codes=_sample_codes(),
    )
    parsed_24 = parse_mod.parse(acq_24.value[0], cfg, known_series=known_24118355, station_codes=_sample_codes())
    assert parsed_24.series[0].facts[0].vertical_datum.state is EvidenceState.SOURCE_SILENT


def test_duplicate_timestamps_dst_and_empty_vs_waf_error_classification() -> None:
    from rivretrieve._internal.providers.de_bayern import config as cfg_mod
    from rivretrieve._internal.providers.de_bayern import parse as parse_mod

    cfg = cfg_mod.config()
    # Duplicate sub-daily timestamps and '--' preserved in chronological source order
    fw_dup = engine._make_fetch_window(
        engine.WindowEndpoint(2024, 10, 27, 0, 0, 0, 0),
        engine.WindowEndpoint(2024, 10, 27, 23, 59, 59, 999999),
    )
    rw_dup = engine.RenderedWindow("2024-10-26", "2024-10-27", bounds=fw_dup)
    url_wt = "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/passau/passau-donau-10091008/messwerte/tabelle"
    acq_dup = _acquire_de_bayern(
        ("10091008",),
        (ProductId("temperature_subdaily"),),
        {ProductId("temperature_subdaily"): (rw_dup,)},
        fw_dup,
        cfg,
        _RecordingTransport(
            {(url_wt, (("beginn", "26.10.2024"), ("ende", "27.10.2024"))): _SAMPLE_SUBDAILY_DUPLICATES_AND_NULL_HTML}
        ),
        station_codes=_sample_codes(),
    )
    parsed_dup = parse_mod.parse(acq_dup.value[0], cfg, station_codes=_sample_codes())
    assert parsed_dup.rows["time"].to_list() == [
        datetime(2024, 10, 27, 1, 0),
        datetime(2024, 10, 27, 2, 0),
        datetime(2024, 10, 27, 2, 30),
        datetime(2024, 10, 27, 2, 30),
        datetime(2024, 10, 27, 3, 0),
    ]
    assert parsed_dup.rows["value"].to_list() == [9.5, None, 9.4, 9.3, 9.2]
    assert parsed_dup.issues == ()

    # Spring DST 2-hour jump -> verbatim SUCCESS, coverage="interval", zero warnings
    fw_dst = engine._make_fetch_window(
        engine.WindowEndpoint(2024, 3, 31, 0, 0, 0, 0),
        engine.WindowEndpoint(2024, 3, 31, 23, 59, 59, 999999),
    )
    rw_dst = engine.RenderedWindow("2024-03-30", "2024-03-31", bounds=fw_dst)
    url_sub = "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/achsheim-11944004/messwerte/tabelle"
    acq_dst = _acquire_de_bayern(
        ("11944004",),
        (ProductId("discharge_subdaily"),),
        {ProductId("discharge_subdaily"): (rw_dst,)},
        fw_dst,
        cfg,
        _RecordingTransport(
            {(url_sub, (("beginn", "30.03.2024"), ("ende", "31.03.2024"))): _SAMPLE_SUBDAILY_DST_SPRING_HTML}
        ),
        station_codes=_sample_codes(),
    )
    parsed_dst = parse_mod.parse(acq_dst.value[0], cfg, station_codes=_sample_codes())
    assert parsed_dst.rows.height == 4
    assert parsed_dst.outcomes[0].status is OutcomeStatus.SUCCESS
    assert parsed_dst.outcomes[0].coverage == "interval"
    assert parsed_dst.issues == ()

    # Empty daily & sub-daily tables -> OutcomeStatus.EMPTY
    fw_empty = engine._make_fetch_window(
        engine.WindowEndpoint(1850, 1, 1, 0, 0, 0, 0),
        engine.WindowEndpoint(1850, 12, 31, 23, 59, 59, 999999),
    )
    rw_empty = engine.RenderedWindow("1850", "1850", bounds=fw_empty)
    url_daily = "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/achsheim-11944004/jahreswerte/tabelle"
    acq_empty = _acquire_de_bayern(
        ("11944004",),
        (ProductId("discharge_daily_mean"),),
        {ProductId("discharge_daily_mean"): (rw_empty,)},
        fw_empty,
        cfg,
        _RecordingTransport(
            {(url_daily, (("beginn", "01.01.1850"), ("ende", "31.12.1850"))): _SAMPLE_EMPTY_DAILY_Q_HTML}
        ),
        station_codes=_sample_codes(),
    )
    parsed_empty = parse_mod.parse(acq_empty.value[0], cfg, station_codes=_sample_codes())
    assert parsed_empty.rows.height == 0
    assert parsed_empty.outcomes[0].status is OutcomeStatus.EMPTY
    assert parsed_empty.issues == ()

    acq_empty_sub = _acquire_de_bayern(
        ("11944004",),
        (ProductId("discharge_subdaily"),),
        {ProductId("discharge_subdaily"): (rw_dst,)},
        fw_dst,
        cfg,
        _RecordingTransport(
            {(url_sub, (("beginn", "30.03.2024"), ("ende", "31.03.2024"))): _SAMPLE_EMPTY_SUBDAILY_Q_HTML}
        ),
        station_codes=_sample_codes(),
    )
    parsed_empty_sub = parse_mod.parse(acq_empty_sub.value[0], cfg, station_codes=_sample_codes())
    assert parsed_empty_sub.rows.height == 0
    assert parsed_empty_sub.outcomes[0].status is OutcomeStatus.EMPTY
    assert parsed_empty_sub.issues == ()

    # HTTP 200 F5 WAF Request Rejected -> OutcomeStatus.FAILED + source.unsupported_structure (never EMPTY)
    acq_waf = _acquire_de_bayern(
        ("11944004",),
        (ProductId("discharge_daily_mean"),),
        {ProductId("discharge_daily_mean"): (rw_empty,)},
        fw_empty,
        cfg,
        _RecordingTransport(
            {(url_daily, (("beginn", "01.01.1850"), ("ende", "31.12.1850"))): _SAMPLE_WAF_REJECTED_HTML}
        ),
        station_codes=_sample_codes(),
    )
    parsed_waf = parse_mod.parse(acq_waf.value[0], cfg, station_codes=_sample_codes())
    assert parsed_waf.rows.height == 0
    assert parsed_waf.outcomes[0].status is OutcomeStatus.FAILED
    assert parsed_waf.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert any(issue.code == "source.unsupported_structure" for issue in parsed_waf.issues)


def test_parse_group_isolates_corrupt_column_rejects_malformed_german_decimals_and_header_mismatch() -> None:
    from rivretrieve._internal.providers.de_bayern import config as cfg_mod
    from rivretrieve._internal.providers.de_bayern import parse as parse_mod

    cfg = cfg_mod.config()
    fw = engine._make_fetch_window(
        engine.WindowEndpoint(2024, 1, 1, 0, 0, 0, 0),
        engine.WindowEndpoint(2024, 1, 2, 23, 59, 59, 999999),
    )
    rw = engine.RenderedWindow("2024", "2024", bounds=fw)
    prods = tuple(ProductId(p) for p in ("discharge_daily_mean", "discharge_daily_max", "discharge_daily_min"))
    url_q = "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/achsheim-11944004/jahreswerte/tabelle"

    # Malformed German decimal ("1.2" — invalid thousands grouping) in Maximum column only:
    # discharge_daily_max fails cleanly while mean and min from the same HTML table still succeed.
    corrupt_max_html = (
        b'<table class="tblsort"><thead><tr>'
        b"<th>Datum</th><th>Mittelwert [m\xc2\xb3/s]</th><th>Maximum [m\xc2\xb3/s]</th><th>Minimum [m\xc2\xb3/s]</th>"
        b"</tr></thead><tbody>"
        b"<tr><td>02.01.2024</td><td>1.234,50</td><td>1.2</td><td>980,00</td></tr>"
        b"<tr><td>01.01.2024</td><td>10,25</td><td>15,00</td><td>9,75</td></tr>"
        b"</tbody></table>"
    )
    acq_iso = _acquire_de_bayern(
        ("11944004",),
        prods,
        dict.fromkeys(prods, (rw,)),
        fw,
        cfg,
        _RecordingTransport({(url_q, (("beginn", "01.01.2024"), ("ende", "31.12.2024"))): corrupt_max_html}),
        station_codes=_sample_codes(),
    )
    assert len(acq_iso.interpretations) == 3
    by_product = {item.context.station_products[0][1]: item.parsed for item in acq_iso.interpretations}
    assert by_product[ProductId("discharge_daily_mean")].outcomes[0].status is OutcomeStatus.SUCCESS
    assert by_product[ProductId("discharge_daily_mean")].rows["value"].to_list() == [10.25, 1234.5]
    assert by_product[ProductId("discharge_daily_min")].outcomes[0].status is OutcomeStatus.SUCCESS
    assert by_product[ProductId("discharge_daily_min")].rows["value"].to_list() == [9.75, 980.0]
    max_res = by_product[ProductId("discharge_daily_max")]
    assert max_res.rows.height == 0
    assert max_res.outcomes[0].status is OutcomeStatus.FAILED
    assert max_res.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert [issue.code for issue in max_res.issues] == ["source.unsupported_structure"]

    # Non-ASCII digits and double commas must also fail with source.unsupported_structure
    for bad_cell in ("12,3,4", "\u0661\u0662,\u0663", "1.23,4"):
        bad_html = (
            '<table class="tblsort"><thead><tr>'
            "<th>Datum</th><th>Mittelwert [m³/s]</th><th>Maximum [m³/s]</th><th>Minimum [m³/s]</th>"
            f"</tr></thead><tbody><tr><td>01.01.2024</td><td>{bad_cell}</td><td>15,0</td><td>9,0</td></tr>"
            "</tbody></table>"
        ).encode()
        acq_bad = _acquire_de_bayern(
            ("11944004",),
            (ProductId("discharge_daily_mean"),),
            {ProductId("discharge_daily_mean"): (rw,)},
            fw,
            cfg,
            _RecordingTransport({(url_q, (("beginn", "01.01.2024"), ("ende", "31.12.2024"))): bad_html}),
            station_codes=_sample_codes(),
        )
        parsed_bad = parse_mod.parse(acq_bad.value[0], cfg, station_codes=_sample_codes())
        assert parsed_bad.outcomes[0].status is OutcomeStatus.FAILED
        assert [issue.code for issue in parsed_bad.issues] == ["source.unsupported_structure"]

    # Table header mismatch -> all consumer pairs fail with OutcomeStatus.FAILED + source.unsupported_structure
    wrong_header_html = (
        b'<table class="tblsort"><thead><tr>'
        b"<th>Datum</th><th>Abfluss [m\xc2\xb3/s]</th><th>Maximum [m\xc2\xb3/s]</th><th>Minimum [m\xc2\xb3/s]</th>"
        b"</tr></thead><tbody><tr><td>01.01.2024</td><td>10,25</td><td>15,00</td><td>9,75</td></tr></tbody></table>"
    )
    acq_hdr = _acquire_de_bayern(
        ("11944004",),
        prods,
        dict.fromkeys(prods, (rw,)),
        fw,
        cfg,
        _RecordingTransport({(url_q, (("beginn", "01.01.2024"), ("ende", "31.12.2024"))): wrong_header_html}),
        station_codes=_sample_codes(),
    )
    assert len(acq_hdr.interpretations) == 3
    for item in acq_hdr.interpretations:
        res = item.parsed
        assert res.rows.height == 0
        assert res.outcomes[0].status is OutcomeStatus.FAILED
        assert res.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
        assert [issue.code for issue in res.issues] == ["source.unsupported_structure"]


@pytest.mark.governing("maintenance/observations/de_bayern/retrieval")
def test_retained_de_bayern_retrieval_witnesses_replay_cleanly(retained_evidence_root: Path) -> None:
    from rivretrieve._internal.providers.de_bayern import config as cfg_mod
    from rivretrieve._internal.providers.de_bayern import parse as parse_mod

    root = retained_evidence_root / "maintenance/observations/de_bayern/retrieval"
    codes = cfg_mod.load_station_codes(de_bayern_declaration.declaration.catalogue)
    cfg = cfg_mod.config()

    # 1. Retained 5-year historical daily witness (Kempten 11402001, 1901-1905, 1,826 rows with '--' max/min)
    hist_body = (root / "verification_web/hist-daily-q-11402001-1901-1905.body").read_bytes()
    fw_hist = engine._make_fetch_window(
        engine.WindowEndpoint(1901, 1, 1, 0, 0, 0, 0),
        engine.WindowEndpoint(1905, 12, 31, 23, 59, 59, 999999),
    )
    rw_hist = engine.RenderedWindow("1901", "1905", bounds=fw_hist)
    prods = tuple(ProductId(p) for p in ("discharge_daily_mean", "discharge_daily_max", "discharge_daily_min"))
    url_hist = "https://www.gkd.bayern.de/de/fluesse/abfluss/iller_lech/kempten-11402001/jahreswerte/tabelle"
    acq_hist = _acquire_de_bayern(
        ("11402001",),
        prods,
        dict.fromkeys(prods, (rw_hist,)),
        fw_hist,
        cfg,
        _RecordingTransport({(url_hist, (("beginn", "01.01.1901"), ("ende", "31.12.1905"))): hist_body}),
        station_codes=codes,
    )
    payload_hist = acq_hist.value[0]
    grp_hist = parse_mod.parse_group(
        payload_hist,
        {pair: engine.narrow_payload_for_pair(payload_hist, *pair) for pair in payload_hist.station_products},
        cfg,
        station_codes=codes,
    )
    assert grp_hist[("11402001", ProductId("discharge_daily_mean"))].rows.height == 1826
    assert grp_hist[("11402001", ProductId("discharge_daily_max"))].rows.height == 1826
    assert grp_hist[("11402001", ProductId("discharge_daily_max"))].rows["value"].null_count() == 1826

    # 2. Retained 1-day start-extended summer sub-daily witness (München 16005701, 31.05.2024-08.06.2024)
    sum_body = (root / "verification_web/docs-subdaily-q-16005701-202406.body").read_bytes()
    fw_sum = engine._make_fetch_window(
        engine.WindowEndpoint(2024, 6, 1, 0, 0, 0, 0),
        engine.WindowEndpoint(2024, 6, 8, 23, 59, 59, 999999),
    )
    rw_sum = engine.RenderedWindow("2024-05-31", "2024-06-08", bounds=fw_sum)
    url_sum = "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/muenchen-16005701/messwerte/tabelle"
    acq_sum = _acquire_de_bayern(
        ("16005701",),
        (ProductId("discharge_subdaily"),),
        {ProductId("discharge_subdaily"): (rw_sum,)},
        fw_sum,
        cfg,
        _RecordingTransport({(url_sum, (("beginn", "31.05.2024"), ("ende", "08.06.2024"))): sum_body}),
        station_codes=codes,
    )
    parsed_sum = parse_mod.parse(acq_sum.value[0], cfg, station_codes=codes)
    assert parsed_sum.rows.height == 864
    ts_sum = parsed_sum.rows["time"].to_list()
    assert datetime(2024, 6, 1, 0, 0) in ts_sum
    assert datetime(2024, 6, 1, 0, 45) in ts_sum
