"""Focused unit tests for Bavaria LfU GKD Bayern (``de_bayern``) config, planner, and HTML table parser."""

from __future__ import annotations

from datetime import UTC, datetime
from types import MappingProxyType

import pytest

from rivretrieve._internal.engine import (
    Payload,
    RenderedWindow,
    WindowEndpoint,
    _make_fetch_window,
    narrow_payload_for_pair,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.de_bayern import config as de_config
from rivretrieve._internal.providers.de_bayern import fetch as de_fetch
from rivretrieve._internal.providers.de_bayern import parse as de_parse
from rivretrieve._internal.providers.de_bayern.parse import DeBayernStationCodeEntry
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import TransportRequest, TransportResponse

_ROUTES = MappingProxyType(
    {
        "11944004": DeBayernStationCodeEntry(
            abfluss_slug="kelheim/achsheim-11944004",
            wasserstand_slug="kelheim/achsheim-11944004",
            wassertemperatur_slug=None,
            is_virtual_gauge=False,
            operator="Wasserwirtschaftsamt Donauwörth",
            gauge_zero_raw="437,85 m NHN (DHHN2016)",
            vertical_datum="m NHN (DHHN2016)",
        ),
        "10091008": DeBayernStationCodeEntry(
            abfluss_slug=None,
            wasserstand_slug="passau/passau-10091008",
            wassertemperatur_slug="passau/passau-donau-10091008",
            is_virtual_gauge=False,
            operator="Wasserstraßen- und Schifffahrtsamt Donau MDK",
            gauge_zero_raw="286,44 m NHN (DHHN2016)",
            vertical_datum="m NHN (DHHN2016)",
        ),
        "16005703": DeBayernStationCodeEntry(
            abfluss_slug="kelheim/muenchen-virtuell-16005703",
            wasserstand_slug=None,
            wassertemperatur_slug=None,
            is_virtual_gauge=True,
            operator="Wasserwirtschaftsamt München",
            gauge_zero_raw=None,
            vertical_datum=None,
        ),
    }
)


class _RecordingTransport:
    def __init__(self, body_by_url: dict[str, bytes] | bytes) -> None:
        self._body = body_by_url
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        raw = self._body if isinstance(self._body, bytes) else self._body[request.url]
        return TransportResponse(
            content=raw,
            status_code=200,
            retrieved_at=datetime(2026, 12, 4, 10, 0, tzinfo=UTC),
            content_type="text/html; charset=UTF-8",
            url=request.url,
            request_parameters=dict(request.params or {}),
        )


def test_de_bayern_request_coalescing_and_slug_separation() -> None:
    cfg = de_config.config()
    daily_q_html = (
        '<html><body><table class="tblsort"><thead>'
        "<tr><th>Datum</th><th>Mittelwert [m³/s]</th><th>Maximum [m³/s]</th><th>Minimum [m³/s]</th></tr>"
        "</thead><tbody>"
        "<tr><td>02.01.2024</td><td>3,10</td><td>--</td><td>2,50</td></tr>"
        "<tr><td>01.01.2024</td><td>2,67</td><td>3,18</td><td>2,32</td></tr>"
        "</tbody></table></body></html>"
    ).encode()
    daily_wt_html = (
        '<html><body><table class="tblsort"><thead>'
        "<tr><th>Datum</th><th>Wassertemperatur [°C]</th><th>Maximum [°C]</th><th>Minimum [°C]</th></tr>"
        "</thead><tbody>"
        "<tr><td>01.01.2024</td><td>6,2</td><td>6,7</td><td>5,8</td></tr>"
        "</tbody></table></body></html>"
    ).encode()
    daily_w_html = (
        b'<html><body><table class="tblsort"><thead>'
        b"<tr><th>Datum</th><th>Mittelwert [cm]</th><th>Maximum [cm]</th><th>Minimum [cm]</th></tr>"
        b"</thead><tbody>"
        b"<tr><td>01.01.2024</td><td>19</td><td>29</td><td>-53</td></tr>"
        b"</tbody></table></body></html>"
    )

    transport = _RecordingTransport(
        {
            "https://www.gkd.bayern.de/de/fluesse/abfluss/kelheim/achsheim-11944004/jahreswerte/tabelle": daily_q_html,
            "https://www.gkd.bayern.de/de/fluesse/wasserstand/passau/passau-10091008/jahreswerte/tabelle": daily_w_html,
            "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/passau/passau-donau-10091008/jahreswerte/tabelle": daily_wt_html,
        }
    )

    fw = _make_fetch_window(WindowEndpoint(2024, 1, 1, 0, 0, 0, 0), WindowEndpoint(2024, 1, 2, 0, 0, 0, 0))
    rw = RenderedWindow("2024-01-01", "2024-01-02", bounds=fw)

    # Co-requesting mean, max, and min on 11944004 sends exactly ONE HTTP GET and parses all three
    q_prods = (
        ProductId("discharge_daily_mean"),
        ProductId("discharge_daily_max"),
        ProductId("discharge_daily_min"),
    )
    acq = de_fetch.fetch(
        ("11944004",),
        q_prods,
        dict.fromkeys(q_prods, (rw,)),
        fw,
        cfg,
        transport,
        station_codes=_ROUTES,
    )
    assert len(transport.requests) == 1
    assert transport.requests[0].params == {"beginn": "01.01.2024", "ende": "02.01.2024"}
    assert len(acq.value) == 1

    payload = acq.value[0]
    pair_payloads = {pair: narrow_payload_for_pair(payload, *pair) for pair in payload.station_products}
    grouped = de_parse.parse_group(payload, pair_payloads, cfg, station_codes=_ROUTES)

    mean_res = grouped[("11944004", ProductId("discharge_daily_mean"))]
    assert list(mean_res.rows.select("time", "value").iter_rows()) == [
        (datetime(2024, 1, 1), pytest.approx(2.67)),
        (datetime(2024, 1, 2), pytest.approx(3.10)),
    ]
    assert mean_res.outcomes[0].window.end == datetime(2024, 1, 2, 23, 59, 59, 999999)
    # '--' on 02.01.2024 Maximum is omitted, never coerced to 0.0
    max_res = grouped[("11944004", ProductId("discharge_daily_max"))]
    assert list(max_res.rows.select("time", "value").iter_rows()) == [
        (datetime(2024, 1, 1), pytest.approx(3.18)),
    ]
    ann_rows = mean_res.annotations.series_tables["de_bayern.series"].rows.to_dicts()
    assert ann_rows == [
        {
            "series_id": mean_res.series[0].series_id,
            "is_virtual_gauge": False,
            "operator": "Wasserwirtschaftsamt Donauwörth",
            "gauge_zero_raw": "437,85 m NHN (DHHN2016)",
        }
    ]

    # Station 10091008 uses distinct URL slugs for stage vs water temperature and preserves negative stage (-53 cm)
    transport.requests.clear()
    mix_prods = (ProductId("stage_daily_min"), ProductId("temperature_daily_mean"))
    acq_mix = de_fetch.fetch(
        ("10091008",),
        mix_prods,
        dict.fromkeys(mix_prods, (rw,)),
        fw,
        cfg,
        transport,
        station_codes=_ROUTES,
    )
    assert {req.url for req in transport.requests} == {
        "https://www.gkd.bayern.de/de/fluesse/wasserstand/passau/passau-10091008/jahreswerte/tabelle",
        "https://www.gkd.bayern.de/de/fluesse/wassertemperatur/passau/passau-donau-10091008/jahreswerte/tabelle",
    }
    by_prod = {
        p.station_products[0][1]: de_parse.parse(p, cfg, station_codes=_ROUTES) for p in acq_mix.value
    }
    assert list(by_prod[ProductId("stage_daily_min")].rows.select("time", "value").iter_rows()) == [
        (datetime(2024, 1, 1), pytest.approx(-53.0)),
    ]
    assert by_prod[ProductId("stage_daily_min")].series[0].facts[0].vertical_datum.value == "m NHN (DHHN2016)"
    assert list(by_prod[ProductId("temperature_daily_mean")].rows.select("time", "value").iter_rows()) == [
        (datetime(2024, 1, 1), pytest.approx(6.2)),
    ]


def test_de_bayern_subdaily_dst_empty_and_malformed_handling() -> None:
    cfg = de_config.config()
    fw = _make_fetch_window(WindowEndpoint(2024, 3, 31, 0, 0, 0, 0), WindowEndpoint(2024, 4, 1, 1, 0, 0, 0))
    rw = RenderedWindow("2024-03-31", "2024-03-31", bounds=fw)

    def _make_payload(raw_html: str, product: str = "discharge_subdaily", station: str = "16005703") -> Payload:
        acq = de_fetch.fetch(
            (station,),
            (ProductId(product),),
            {ProductId(product): (rw,)},
            fw,
            cfg,
            _RecordingTransport(raw_html.encode()),
            station_codes=_ROUTES,
        )
        return acq.value[0]

    # 1. Spring-forward 01:45 -> 04:00 jump + '--' cell on virtual gauge 16005703
    dst_html = (
        '<html><body><h1>Aktuelle Messwerte München (virtuell) / Isar</h1>'
        '<table class="tblsort"><thead><tr><th>Datum</th><th>Abfluss [m³/s]</th></tr></thead><tbody>'
        "<tr><td>31.03.2024 04:15 Uhr</td><td>--</td></tr>"
        "<tr><td>31.03.2024 04:00 Uhr</td><td>98,5</td></tr>"
        "<tr><td>31.03.2024 01:45 Uhr</td><td>97,2</td></tr>"
        "</tbody></table></body></html>"
    )
    parsed = de_parse.parse(_make_payload(dst_html), cfg, station_codes=_ROUTES)
    assert list(parsed.rows.select("time", "time_zone", "value").iter_rows()) == [
        (datetime(2024, 3, 31, 1, 45), "unknown", pytest.approx(97.2)),
        (datetime(2024, 3, 31, 4, 0), "unknown", pytest.approx(98.5)),
    ]
    assert parsed.annotations.series_tables["de_bayern.series"].rows["is_virtual_gauge"].to_list() == [True]

    # 2. Duplicate / non-monotonic sub-daily timestamps are rejected explicitly (never silently dropped)
    dup_html = (
        '<html><body><table class="tblsort"><thead><tr><th>Datum</th><th>Abfluss [m³/s]</th></tr></thead><tbody>'
        "<tr><td>27.10.2024 02:00 Uhr</td><td>10,1</td></tr>"
        "<tr><td>27.10.2024 02:00 Uhr</td><td>10,2</td></tr>"
        "</tbody></table></body></html>"
    )
    dup_res = de_parse.parse(_make_payload(dup_html), cfg, station_codes=_ROUTES)
    assert dup_res.rows.is_empty()
    assert dup_res.outcomes[0].status == OutcomeStatus.FAILED
    assert len(dup_res.issues) == 1

    # 3. Empty valid table (0 tbody rows) -> UNRESOLVED, no error issue
    empty_html = (
        '<html><body><table class="tblsort"><thead><tr><th>Datum</th><th>Abfluss [m³/s]</th></tr></thead>'
        "<tbody></tbody></table></body></html>"
    )
    empty_res = de_parse.parse(_make_payload(empty_html), cfg, station_codes=_ROUTES)
    assert empty_res.rows.is_empty()
    assert empty_res.outcomes[0].status == OutcomeStatus.UNRESOLVED
    assert empty_res.issues == ()

    # 4. Missing tblsort table -> FAILED with issue
    bad_res = de_parse.parse(_make_payload("<html><body><p>Error</p></body></html>"), cfg, station_codes=_ROUTES)
    assert bad_res.outcomes[0].status == OutcomeStatus.FAILED
    assert len(bad_res.issues) == 1

    # 5. Forbidden path guard in URL builder
    with pytest.raises(FatalContractError):
        de_fetch.build_table_url("abfluss", "../../downloadcenter/enqueue_download", "jahreswerte")

    # 6. Sub-day requested_window clamps leading/trailing UNRESOLVED bounds when numeric rows fall outside window
    sub_fw = _make_fetch_window(
        WindowEndpoint(2024, 6, 1, 12, 0, 0, 0),
        WindowEndpoint(2024, 6, 2, 6, 0, 0, 0),
    )
    sub_rw = RenderedWindow("2024-06-01", "2024-06-02", bounds=sub_fw)
    after_html = (
        '<html><body><table class="tblsort"><thead><tr><th>Datum</th><th>Abfluss [m³/s]</th></tr></thead><tbody>'
        "<tr><td>02.06.2024 12:00 Uhr</td><td>15,0</td></tr>"
        "</tbody></table></body></html>"
    )
    after_acq = de_fetch.fetch(
        ("16005703",),
        (ProductId("discharge_subdaily"),),
        {ProductId("discharge_subdaily"): (sub_rw,)},
        sub_fw,
        cfg,
        _RecordingTransport(after_html.encode()),
        station_codes=_ROUTES,
    )
    after_res = de_parse.parse(after_acq.value[0], cfg, station_codes=_ROUTES)
    unres_after = [o for o in after_res.outcomes if o.status == OutcomeStatus.UNRESOLVED]
    assert len(unres_after) == 1
    assert unres_after[0].window.start == datetime(2024, 6, 1, 12, 0)
    assert unres_after[0].window.end == datetime(2024, 6, 2, 6, 0)

    before_html = (
        '<html><body><table class="tblsort"><thead><tr><th>Datum</th><th>Abfluss [m³/s]</th></tr></thead><tbody>'
        "<tr><td>01.06.2024 08:00 Uhr</td><td>14,0</td></tr>"
        "</tbody></table></body></html>"
    )
    before_acq = de_fetch.fetch(
        ("16005703",),
        (ProductId("discharge_subdaily"),),
        {ProductId("discharge_subdaily"): (sub_rw,)},
        sub_fw,
        cfg,
        _RecordingTransport(before_html.encode()),
        station_codes=_ROUTES,
    )
    before_res = de_parse.parse(before_acq.value[0], cfg, station_codes=_ROUTES)
    unres_before = [o for o in before_res.outcomes if o.status == OutcomeStatus.UNRESOLVED]
    assert len(unres_before) == 1
    assert unres_before[0].window.start == datetime(2024, 6, 1, 12, 0)
    assert unres_before[0].window.end == datetime(2024, 6, 2, 6, 0)
