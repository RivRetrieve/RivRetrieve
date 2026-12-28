"""Source-independent tests for Italy (Emilia-Romagna) ARPAE-SIMC (``it_arpae``)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np
import pytest

import rivretrieve as rr
from rivretrieve._internal.engine import (
    FetchWindow,
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    UnknownOriginReason,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.it_arpae import declaration as it_arpae_declaration
from rivretrieve._internal.providers.it_arpae.config import (
    ItArpaeEveCoordinates,
    ItArpaeRtDataCoordinates,
    config,
)
from rivretrieve._internal.providers.it_arpae.fetch import (
    PORTATA_ISTANTANEA_URL,
    format_rfc1123_gmt,
)
from rivretrieve._internal.providers.it_arpae.generate_catalogue import (
    EXCLUDED_DETENTION_BASIN_STATIONS,
    EXCLUDED_RESERVOIR_STATIONS,
    EXCLUDED_STATIONS,
)
from rivretrieve._internal.providers.it_arpae.parse import ItArpaeStationCodeEntry, parse
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.transport import TransportRequest, TransportResponse


class _StubTransport:
    def __init__(self, responses: dict[str, bytes]) -> None:
        self._responses = responses
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        key = request.url
        if request.params:
            page = request.params.get("page")
            if page is not None and f"{key}#page={page}" in self._responses:
                key = f"{key}#page={page}"
        body = self._responses[key]
        return TransportResponse(
            status_code=200,
            content=body,
            content_type="application/json",
            retrieved_at=datetime(2026, 11, 30, 8, 0, tzinfo=UTC),
            url=request.url,
            request_parameters=dict(request.params or {}),
        )


def _fetch_window(start: datetime, end: datetime) -> FetchWindow:
    return _make_fetch_window(
        WindowEndpoint(start.year, start.month, start.day, start.hour, start.minute, start.second, 0),
        WindowEndpoint(end.year, end.month, end.day, end.hour, end.minute, end.second, 0),
    )


def _payload(
    station_id: str,
    product_id: str,
    coords: object,
    body: bytes,
    start: datetime,
    end: datetime,
) -> Payload:
    return Payload(
        source_coordinates=SourceCoordinates(coords),
        station_products=((station_id, ProductId(product_id)),),
        fetch_window=_fetch_window(start, end),
        content=body,
        origin=SourceCallOrigin(
            url="https://apps.arpae.it/REST/test",
            request_parameters={},
            status_code=200,
            content_type="application/json",
            source_path=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            retrieved_at=datetime(2026, 11, 30, 8, 0, tzinfo=UTC),
        ),
        prerequisite_calls=(),
    )


def test_it_arpae_discovery_catalogue_and_exclusions():
    sel = rr.find(provider="it_arpae")
    station_ids = {loc.station_id for loc in sel.locations}
    assert len(station_ids) == 380
    assert station_ids.isdisjoint(EXCLUDED_STATIONS)
    assert len(EXCLUDED_RESERVOIR_STATIONS) == 4
    assert len(EXCLUDED_DETENTION_BASIN_STATIONS) == 7

    # Cross-border Po & Apennine gauges retained.
    for cross_border_id in ("11283", "11263", "12522", "-/999503,4512860/fidupo"):
        assert cross_border_id in station_ids

    # Co-located Annali (idrtl9) and Telemetry (simnpr) _ids kept separate.
    assert "11272" in station_ids  # Boretto Annali
    assert "3028" in station_ids  # Boretto Telemetry

    series_df = rr.series(sel)
    assert series_df.height == 525
    product_ids = set(series_df["product_id"].unique().to_list())
    assert product_ids == {
        "discharge_daily_mean",
        "discharge_daily_mean_realtime",
        "discharge_subdaily_realtime",
        "stage_daily_noon",
        "stage_subdaily_telemetry",
        "water_temperature_subdaily_realtime",
    }

    meta = rr.metadata(sel)
    assert meta.height == 380
    assert meta["station_name"].null_count() == 0
    assert meta["water_body_name"].null_count() == 0


def test_it_arpae_station_codes_verified_and_policies_declared():
    codes = it_arpae_declaration._load_station_codes(it_arpae_declaration._CATALOGUE_DIR)
    assert len(codes) == 380
    assert codes["3028"].dballe_id == "-/1055893,4490633/simnpr"
    assert codes["-/999503,4512860/fidupo"].portata_istantanea_network == "fidupo"
    policy_ids = {p.service_id for p in it_arpae_declaration.declaration.service_policies}
    assert policy_ids == {"it_arpae.eve_rest", "it_arpae.dati_simc", "it_arpae.rt_data"}


def test_format_rfc1123_gmt_uses_c_locale():
    assert format_rfc1123_gmt(datetime(2006, 1, 2, 0, 0, 0)) == "Mon, 02 Jan 2006 00:00:00 GMT"
    assert format_rfc1123_gmt(datetime(2026, 11, 30, 11, 15, 0)) == "Mon, 30 Nov 2026 11:15:00 GMT"


def test_parse_eve_daily_q_preserves_verbatim_reftime_and_null_slots():
    body = json.dumps(
        {
            "_items": [
                {
                    "_id": "11265_199007310000",
                    "station_id": "11265",
                    "reftime": "Tue, 31 Jul 1990 00:00:00 GMT",
                    "value": None,
                },
                {
                    "_id": "11265_199008010000",
                    "station_id": "11265",
                    "reftime": "Wed, 01 Aug 1990 00:00:00 GMT",
                    "value": 412.5,
                },
            ],
            "_meta": {"page": 1, "max_results": 50000},
        }
    ).encode("utf-8")
    entry = ItArpaeStationCodeEntry(
        dballe_id="-/934609,4510179/idrtl9", dballe_network="idrtl9", lon_e5=934609, lat_e5=4510179
    )
    parsed = parse(
        _payload(
            "11265",
            "discharge_daily_mean",
            ItArpaeEveCoordinates("meteo_opendata_stazioni_annali_portata_media_giornaliera", "B13226", True),
            body,
            datetime(1990, 7, 31),
            datetime(1990, 8, 1),
        ),
        config(),
        station_codes={"11265": entry},
    )
    assert parsed.rows.height == 2
    assert parsed.rows["time"].to_list() == [datetime(1990, 7, 31, 0, 0), datetime(1990, 8, 1, 0, 0)]
    assert parsed.rows["value"].to_list() == [None, 412.5]
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS
    ann = parsed.annotations.series_tables["it_arpae.series"].rows
    assert ann["validation_status"].to_list() == ["annali_validated"]
    assert ann["dballe_network"].to_list() == ["idrtl9"]


def test_parse_stage_preserves_negative_values_and_noon_utc():
    body = json.dumps(
        {
            "_items": [
                {"station_id": "11283", "reftime": "Sun, 01 Jan 2023 11:00:00 GMT", "value": -6.95},
                {"station_id": "11283", "reftime": "Sat, 01 Jul 2023 11:00:00 GMT", "value": -6.72},
            ]
        }
    ).encode("utf-8")
    parsed = parse(
        _payload(
            "11283",
            "stage_daily_noon",
            ItArpaeEveCoordinates("meteo_opendata_stazioni_annali_livello_idrometrico_giornaliero", "B13215", True),
            body,
            datetime(2023, 1, 1),
            datetime(2023, 7, 1, 23, 59),
        ),
        config(),
    )
    assert parsed.rows["time"].to_list() == [datetime(2023, 1, 1, 11, 0), datetime(2023, 7, 1, 11, 0)]
    np.testing.assert_allclose(parsed.rows["value"].to_numpy(), [-6.95, -6.72])
    assert parsed.series[0].facts[0].statistic.value == "instantaneous"
    assert parsed.series[0].facts[0].vertical_reference.value == "gauge_zero"


def test_parse_rt_data_water_temperature_kelvin_converts_via_engine():
    body = json.dumps(
        [
            {"t": "2026-11-29T00:00:00Z", "v": 283.5},
            {"t": "2026-11-29T00:30:00Z", "v": 283.4},
        ]
    ).encode("utf-8")
    entry = ItArpaeStationCodeEntry(
        dballe_id="-/1055893,4490633/simnpr",
        dballe_network="simnpr",
        lon_e5=1055893,
        lat_e5=4490633,
        water_temperature_dballe_id="-/1055893,4490633/simnpr",
    )
    parsed = parse(
        _payload(
            "3028",
            "water_temperature_subdaily_realtime",
            ItArpaeRtDataCoordinates("254,0,0/1,-,-,-/B13082", "B13082"),
            body,
            datetime(2026, 11, 29, 0, 0),
            datetime(2026, 11, 29, 1, 0),
        ),
        config(),
        station_codes={"3028": entry},
    )
    # Native rows retain Kelvin; conversion stage shifts K -> degC.
    assert parsed.rows["source_unit"].to_list() == ["K", "K"]
    np.testing.assert_allclose(parsed.rows["value"].to_numpy(), [283.5, 283.4])
    from rivretrieve._internal.conversion import convert
    from rivretrieve._internal.engine import RequestedWindow

    req_window = RequestedWindow(
        start=WindowEndpoint(2026, 11, 29, 0, 0, 0, 0),
        end=WindowEndpoint(2026, 11, 29, 1, 0, 0, 0),
    )
    converted = convert(parsed.rows, config(), req_window, series=parsed.series)
    assert converted.value["unit"].to_list() == ["degC", "degC"]
    np.testing.assert_allclose(converted.value["value"].to_numpy(), [10.35, 10.25])


def test_portata_istantanea_coalesces_multiple_stations_into_one_request():
    ndjson = "\n".join(
        [
            json.dumps(
                {
                    "network": "simnpr",
                    "lon": 1055893,
                    "lat": 4490633,
                    "date": "2026-11-29T00:00:00Z",
                    "data": [{"vars": {"B13226": {"v": 950.25}}}],
                }
            ),
            json.dumps(
                {
                    "network": "fidupo",
                    "lon": 999503,
                    "lat": 4512860,
                    "date": "2026-11-29T00:00:00Z",
                    "data": [{"vars": {"B13226": {"v": 895.88}}}],
                }
            ),
        ]
    ).encode("utf-8")
    codes = {
        "3028": ItArpaeStationCodeEntry(
            dballe_id="-/1055893,4490633/simnpr",
            dballe_network="simnpr",
            lon_e5=1055893,
            lat_e5=4490633,
            portata_istantanea_network="simnpr",
        ),
        "-/999503,4512860/fidupo": ItArpaeStationCodeEntry(
            dballe_id="-/999503,4512860/fidupo",
            dballe_network="fidupo",
            lon_e5=999503,
            lat_e5=4512860,
            portata_istantanea_network="fidupo",
        ),
    }
    transport = _StubTransport({PORTATA_ISTANTANEA_URL: ndjson})
    from rivretrieve._internal.providers.it_arpae.fetch import ItArpaeRequestPlanner
    from tests._planner_helpers import execute_planner_fetch

    acq = execute_planner_fetch(
        ItArpaeRequestPlanner(station_codes=codes),
        "it_arpae",
        ("3028", "-/999503,4512860/fidupo"),
        (ProductId("discharge_subdaily_realtime"),),
        {ProductId("discharge_subdaily_realtime"): ()},
        _fetch_window(datetime(2026, 11, 29, 0, 0), datetime(2026, 11, 29, 1, 0)),
        config(),
        transport,
    )
    assert len(transport.requests) == 1
    assert len(acq.interpretations) == 2
    by_station = {interp.parsed.series[0].station_id: interp.parsed for interp in acq.interpretations}
    np.testing.assert_allclose(by_station["3028"].rows["value"].to_numpy(), [950.25])
    np.testing.assert_allclose(by_station["-/999503,4512860/fidupo"].rows["value"].to_numpy(), [895.88])


def test_eve_pagination_continues_without_hateoas_links(monkeypatch):
    monkeypatch.setattr("rivretrieve._internal.providers.it_arpae.fetch.EVE_MAX_RESULTS", 2)
    url = "https://apps.arpae.it/REST/meteo_opendata_stazioni_annali_portata_media_giornaliera"
    p1 = json.dumps(
        {
            "_items": [
                {"station_id": "11255", "reftime": "Sun, 01 Jan 2006 00:00:00 GMT", "value": 4.62},
                {"station_id": "11255", "reftime": "Mon, 02 Jan 2006 00:00:00 GMT", "value": 9.03},
            ],
            "_meta": {"page": 1, "max_results": 2},
        }
    ).encode("utf-8")
    p2 = json.dumps(
        {
            "_items": [
                {"station_id": "11255", "reftime": "Tue, 03 Jan 2006 00:00:00 GMT", "value": 11.18},
            ],
            "_meta": {"page": 2, "max_results": 2},
        }
    ).encode("utf-8")
    transport = _StubTransport({f"{url}#page=1": p1, f"{url}#page=2": p2})
    from rivretrieve._internal.engine import RenderedWindow
    from rivretrieve._internal.providers.it_arpae.fetch import ItArpaeRequestPlanner
    from tests._planner_helpers import execute_planner_fetch

    fw = _fetch_window(datetime(2006, 1, 1), datetime(2006, 1, 3))
    acq = execute_planner_fetch(
        ItArpaeRequestPlanner(),
        "it_arpae",
        ("11255",),
        (ProductId("discharge_daily_mean"),),
        {ProductId("discharge_daily_mean"): (RenderedWindow(start="2006-01-01", stop="2006-01-03", bounds=fw),)},
        fw,
        config(),
        transport,
    )
    assert [req.params["page"] for req in transport.requests] == ["1", "2"]
    assert sum(interp.parsed.rows.height for interp in acq.interpretations) == 3


def test_parse_rejects_malformed_eve_json():
    from rivretrieve._internal.source_series import InventoryCompleteness

    parsed = parse(
        _payload(
            "11255",
            "discharge_daily_mean",
            ItArpaeEveCoordinates("meteo_opendata_stazioni_annali_portata_media_giornaliera", "B13226", True),
            b'{"unexpected": []}',
            datetime(2006, 1, 1),
            datetime(2006, 1, 2),
        ),
        config(),
    )
    definition = parsed.series[0]
    facts = definition.facts[0]
    assert parsed.rows.is_empty()
    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.FAILED
    assert parsed.outcomes[0].series_id == definition.series_id
    assert parsed.outcomes[0].facts_ids == (facts.facts_id,)
    assert parsed.inventories[0].completeness is InventoryCompleteness.INCOMPLETE
    assert parsed.inventories[0].member_facts == ((definition.series_id, (facts.facts_id,)),)
    assert len(parsed.issues) == 1
    assert parsed.issues[0].severity == "error"
    assert parsed.issues[0].code == "source.unsupported_structure"
    assert parsed.issues[0].provider_id == ProviderId("it_arpae")


def test_runtime_series_id_matches_packaged_catalogue_for_all_series():
    from rivretrieve._internal.providers.it_arpae.series import source_series

    all_series = rr.series(rr.find(provider="it_arpae"))
    assert all_series.height == 525
    for row in all_series.iter_rows(named=True):
        runtime = source_series(row["station_id"], row["product_id"], origin="response")
        assert runtime.series_id == row["series_id"]
        assert runtime.identity.published_id == row["published_id"]


def test_config_semantics_and_subdaily_capped_span_windowing():
    from datetime import timedelta

    from rivretrieve._internal.engine import (
        Daily,
        DailyLabelTime,
        DayDefinition,
        Instant,
        StopConvention,
        WindowGranularity,
        WindowRenderingVocabulary,
    )
    from rivretrieve._internal.providers.it_arpae.config import window_declarations
    from rivretrieve._internal.window_planning import plan_windows

    cfg = config()
    for pid in ("discharge_daily_mean", "discharge_daily_mean_realtime"):
        assert cfg.products[ProductId(pid)].semantics == Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))
    for pid in (
        "stage_daily_noon",
        "stage_subdaily_telemetry",
        "discharge_subdaily_realtime",
        "water_temperature_subdaily_realtime",
    ):
        assert cfg.products[ProductId(pid)].semantics == Instant()

    decl = window_declarations().products[ProductId("stage_subdaily_telemetry")]
    assert decl.granularity == WindowGranularity("capped-span")
    assert decl.rendering == WindowRenderingVocabulary.DATE
    assert decl.stop_convention == StopConvention.INCLUSIVE
    assert decl.size == 60
    assert decl.fetch_padding == timedelta(0)

    short_fw = _fetch_window(datetime(2026, 5, 1), datetime(2026, 5, 3, 23, 59, 59))
    short_windows = plan_windows(short_fw, decl)
    assert len(short_windows) == 1
    assert short_windows[0].start == "2026-05-01"
    assert short_windows[0].stop == "2026-05-03"

    long_fw = _fetch_window(datetime(2026, 1, 1), datetime(2026, 5, 30, 23, 59, 59))
    long_windows = plan_windows(long_fw, decl)
    assert len(long_windows) == 3
    for rw in long_windows:
        assert rw.bounds is not None
        span_days = (rw.bounds.end.year * 366 + rw.bounds.end.month * 31 + rw.bounds.end.day) - (
            rw.bounds.start.year * 366 + rw.bounds.start.month * 31 + rw.bounds.start.day
        )
        assert span_days >= 0


def test_product_physical_facts_canonical_semantics_and_no_frequency_override():
    import inspect

    from rivretrieve._internal.providers.it_arpae.series import (
        PRODUCT_SPECS,
        SPECS_BY_PRODUCT_ID,
        build_source_descriptions,
        product_physical_facts,
        source_series,
    )
    from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, stable_id

    assert "frequency_override" not in inspect.signature(product_physical_facts).parameters
    assert "frequency_override" not in inspect.signature(source_series).parameters

    for spec in PRODUCT_SPECS:
        facts = product_physical_facts(spec)
        assert facts.facts_id == stable_id(facts.model_dump_json(exclude={"facts_id"}))

    for pid in ("discharge_daily_mean", "discharge_daily_mean_realtime"):
        facts = product_physical_facts(SPECS_BY_PRODUCT_ID[pid])
        assert facts.temporal_support.value == "interval"
        assert facts.day_definition.state is EvidenceState.NOT_ESTABLISHED
        assert facts.timestamp_anchor.value == "end"
        assert facts.clipping_axis is ClippingAxis.CALENDAR_DATE
        assert facts.label_time == "00:00"
        assert facts.frequency.value == "P1D"

    for pid in (
        "stage_daily_noon",
        "stage_subdaily_telemetry",
        "discharge_subdaily_realtime",
        "water_temperature_subdaily_realtime",
    ):
        facts = product_physical_facts(SPECS_BY_PRODUCT_ID[pid])
        assert facts.temporal_support.value == "instantaneous"
        assert facts.timestamp_anchor.value == "measurement_time"
        assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert facts.label_time is None
        if pid == "stage_daily_noon":
            assert facts.frequency.value == "P1D"
        else:
            assert facts.frequency.state is EvidenceState.NOT_ESTABLISHED
            assert facts.frequency.value is None

    desc = build_source_descriptions(
        (("11255", "discharge_daily_mean"), ("3028", "water_temperature_subdaily_realtime"))
    )
    assert len(desc.descriptions) == 2


def test_parse_isolates_malformed_payloads_and_duplicate_timestamps():
    rt_coords = ItArpaeRtDataCoordinates("254,0,0/1,-,-,-/B13082", "B13082")
    eve_coords = ItArpaeEveCoordinates("meteo_opendata_stazioni_annali_portata_media_giornaliera", "B13226", True)
    bad_bodies = [
        (rt_coords, "3028", "water_temperature_subdaily_realtime", b"not-json"),
        (rt_coords, "3028", "water_temperature_subdaily_realtime", b'{"not": "list"}'),
        (rt_coords, "3028", "water_temperature_subdaily_realtime", b'[{"t": "2026-11-29T00:00:00Z"}]'),
        (rt_coords, "3028", "water_temperature_subdaily_realtime", b'[{"t": "bad-date", "v": 280.0}]'),
        (rt_coords, "3028", "water_temperature_subdaily_realtime", b'[{"t": "2026-11-29T00:00:00Z", "v": "NaN"}]'),
        (
            rt_coords,
            "3028",
            "water_temperature_subdaily_realtime",
            json.dumps(
                [
                    {"t": "2026-11-29T00:00:00Z", "v": 280.0},
                    {"t": "2026-11-29T00:00:00Z", "v": 281.0},
                ]
            ).encode("utf-8"),
        ),
        (
            eve_coords,
            "11255",
            "discharge_daily_mean",
            json.dumps(
                {"_items": [{"station_id": "99999", "reftime": "Sun, 01 Jan 2006 00:00:00 GMT", "value": 1.0}]}
            ).encode("utf-8"),
        ),
        (
            eve_coords,
            "11255",
            "discharge_daily_mean",
            json.dumps(
                {
                    "_items": [
                        {"station_id": "11255", "reftime": "Sun, 01 Jan 2006 00:00:00 GMT", "value": 1.0},
                        {"station_id": "11255", "reftime": "Sun, 01 Jan 2006 00:00:00 GMT", "value": 2.0},
                    ]
                }
            ).encode("utf-8"),
        ),
    ]
    for coords, station_id, product_id, body in bad_bodies:
        parsed = parse(
            _payload(station_id, product_id, coords, body, datetime(2006, 1, 1), datetime(2026, 11, 30)),
            config(),
        )
        assert parsed.rows.is_empty()
        assert parsed.outcomes[0].status is OutcomeStatus.FAILED
        assert parsed.outcomes[0].series_id == parsed.series[0].series_id
        assert parsed.issues and parsed.issues[0].severity == "error"
        assert parsed.issues[0].code == "source.unsupported_structure"


def test_parse_group_isolates_malformed_ndjson_duplicates_and_unmapped_station():
    from rivretrieve._internal.engine import narrow_payload_for_pair
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.it_arpae.config import ItArpaePortataIstantaneaCoordinates
    from rivretrieve._internal.providers.it_arpae.parse import parse_group

    coords = ItArpaePortataIstantaneaCoordinates()
    fw = _fetch_window(datetime(2026, 11, 29, 0, 0), datetime(2026, 11, 29, 1, 0))
    codes = {
        "3028": ItArpaeStationCodeEntry(
            dballe_id="-/1055893,4490633/simnpr",
            dballe_network="simnpr",
            lon_e5=1055893,
            lat_e5=4490633,
            portata_istantanea_network="simnpr",
        ),
        "-/999503,4512860/fidupo": ItArpaeStationCodeEntry(
            dballe_id="-/999503,4512860/fidupo",
            dballe_network="fidupo",
            lon_e5=999503,
            lat_e5=4512860,
            portata_istantanea_network="fidupo",
        ),
    }

    def _group_payload(body: bytes, stations: tuple[str, ...]) -> tuple[Payload, dict[tuple[str, ProductId], Payload]]:
        base = Payload(
            source_coordinates=SourceCoordinates(coords),
            station_products=tuple((st, ProductId("discharge_subdaily_realtime")) for st in stations),
            fetch_window=fw,
            content=body,
            origin=SourceCallOrigin(
                url=PORTATA_ISTANTANEA_URL,
                request_parameters={},
                status_code=200,
                content_type="application/x-ndjson",
                source_path=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
                query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
                retrieved_at=datetime(2026, 11, 30, 8, 0, tzinfo=UTC),
            ),
            prerequisite_calls=(),
        )
        pairs = {
            (st, ProductId("discharge_subdaily_realtime")): narrow_payload_for_pair(
                base, st, ProductId("discharge_subdaily_realtime")
            )
            for st in stations
        }
        return base, pairs

    base_bad, pairs_bad = _group_payload(b"{broken-json", ("3028", "-/999503,4512860/fidupo"))
    bad_res = parse_group(base_bad, pairs_bad, config(), station_codes=codes)
    for pair in pairs_bad:
        assert bad_res[pair].rows.is_empty()
        assert bad_res[pair].outcomes[0].status is OutcomeStatus.FAILED
        assert bad_res[pair].issues[0].code == "source.unsupported_structure"

    dup_body = "\n".join(
        [
            json.dumps(
                {
                    "network": "simnpr",
                    "lon": 1055893,
                    "lat": 4490633,
                    "date": "2026-11-29T00:00:00Z",
                    "data": [{"vars": {"B13226": {"v": 900.0}}}],
                }
            ),
            json.dumps(
                {
                    "network": "simnpr",
                    "lon": 1055893,
                    "lat": 4490633,
                    "date": "2026-11-29T00:00:00Z",
                    "data": [{"vars": {"B13226": {"v": 905.0}}}],
                }
            ),
            json.dumps(
                {
                    "network": "fidupo",
                    "lon": 999503,
                    "lat": 4512860,
                    "date": "2026-11-29T00:00:00Z",
                    "data": [{"vars": {"B13226": {"v": 810.0}}}],
                }
            ),
        ]
    ).encode("utf-8")
    base_dup, pairs_dup = _group_payload(dup_body, ("3028", "-/999503,4512860/fidupo"))
    dup_res = parse_group(base_dup, pairs_dup, config(), station_codes=codes)
    assert dup_res[("3028", ProductId("discharge_subdaily_realtime"))].outcomes[0].status is OutcomeStatus.FAILED
    assert dup_res[("3028", ProductId("discharge_subdaily_realtime"))].issues[0].code == "source.unsupported_structure"
    assert dup_res[("-/999503,4512860/fidupo", ProductId("discharge_subdaily_realtime"))].rows.height == 1

    base_unmapped, pairs_unmapped = _group_payload(dup_body, ("999999",))
    with pytest.raises(FatalContractError, match="999999"):
        parse_group(base_unmapped, pairs_unmapped, config(), station_codes=codes)

    base_unmapped_bad, pairs_unmapped_bad = _group_payload(b"{broken-json", ("999999",))
    with pytest.raises(FatalContractError, match="999999"):
        parse_group(base_unmapped_bad, pairs_unmapped_bad, config(), station_codes=codes)


def test_eve_pagination_respects_meta_max_results_and_isolates_mid_chain_failure(monkeypatch, tmp_path):

    from rivretrieve._internal import discovery

    p1_11255 = json.dumps(
        {
            "_items": [
                {"station_id": "11255", "reftime": "Sun, 01 Jan 2023 00:00:00 GMT", "value": 4.62},
                {"station_id": "11255", "reftime": "Mon, 02 Jan 2023 00:00:00 GMT", "value": 9.03},
            ],
            "_meta": {"page": 1, "max_results": 2},
        }
    ).encode("utf-8")
    p2_bad = b"{truncated-page-2"
    ok_11265 = json.dumps(
        {
            "_items": [{"station_id": "11265", "reftime": "Sun, 01 Jan 2023 00:00:00 GMT", "value": 310.0}],
            "_meta": {"page": 1, "max_results": 2},
        }
    ).encode("utf-8")

    class _MultiStationStub:
        def send(self, request: TransportRequest) -> TransportResponse:
            where = json.loads((request.params or {})["where"])
            station = where["station_id"]
            page = (request.params or {})["page"]
            body = (p1_11255 if page == "1" else p2_bad) if station == "11255" else ok_11265
            return TransportResponse(
                status_code=200,
                content=body,
                content_type="application/json",
                retrieved_at=datetime(2026, 11, 30, 8, 0, tzinfo=UTC),
                url=request.url,
                request_parameters=dict(request.params or {}),
            )

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", lambda: _MultiStationStub())
    sel = rr.find(provider="it_arpae", station=["11255", "11265"], variant="discharge_daily_mean")
    res = rr.fetch(sel, start="2023-01-01", end="2023-01-03", cache="bypass", on_issue="ignore")
    assert res.data["station_id"].to_list() == ["11265"]
    assert len(res.data) == 1
    issues_11255 = [
        issue
        for issue in res.issues
        if issue.code == "source.unsupported_structure" and issue.details.get("station_id") == "11255"
    ]
    assert len(issues_11255) == 1
    outcomes_11255 = [o for o in res.outcomes if o.station_id == "11255"]
    assert [o.status for o in outcomes_11255] == [OutcomeStatus.UNRESOLVED]


def test_eve_pagination_spec_is_value_equal_across_deduplicated_requests() -> None:
    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.engine import RenderedWindow
    from rivretrieve._internal.providers.it_arpae.fetch import ItArpaeRequestPlanner
    from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
    from rivretrieve._internal.source_series import SeriesScope, SeriesWindow

    cfg = config()
    product = ProductId("discharge_daily_mean")
    bounds = _fetch_window(datetime(2023, 1, 1), datetime(2023, 1, 3))
    rendered = (RenderedWindow("2023-01-01", "2023-01-03", bounds),)
    need_a = ConsumerNeed(
        station="11255",
        product=product,
        scope=SeriesScope(provider_ids=("it_arpae",), station_ids=("11255",), product_ids=(str(product),)),
        known_series=(),
        interval=RequestedInterval(datetime(2023, 1, 1), datetime(2023, 1, 3)),
        window=SeriesWindow(start=datetime(2023, 1, 1), end=datetime(2023, 1, 3)),
        fetch_window=bounds,
        rendered=rendered,
    )
    need_b = ConsumerNeed(
        station="11255",
        product=product,
        scope=SeriesScope(provider_ids=("it_arpae",), station_ids=("11255",), product_ids=(str(product),)),
        known_series=(),
        interval=RequestedInterval(datetime(2023, 1, 1), datetime(2023, 1, 3)),
        window=SeriesWindow(start=datetime(2023, 1, 1), end=datetime(2023, 1, 3)),
        fetch_window=bounds,
        rendered=rendered,
    )
    planner = ItArpaeRequestPlanner()
    plan = planner.plan_observations((need_a, need_b), {}, cfg)
    assert len(plan.requests) == 2
    assert plan.requests[0].pagination == plan.requests[1].pagination

    calls: list[TransportRequest] = []

    class _SingleStub:
        def send(self, request: TransportRequest) -> TransportResponse:
            calls.append(request)
            body = json.dumps(
                {
                    "_items": [{"station_id": "11255", "reftime": "Sun, 01 Jan 2023 00:00:00 GMT", "value": 4.62}],
                    "_meta": {"page": 1, "max_results": 50000},
                }
            ).encode("utf-8")
            return TransportResponse(
                status_code=200,
                content=body,
                content_type="application/json",
                retrieved_at=datetime(2026, 11, 30, 8, 0, tzinfo=UTC),
                url=request.url,
                request_parameters=dict(request.params or {}),
            )

    acquisition = execute_planned_acquisition(planner, (need_a, need_b), cfg, _SingleStub())
    assert len(calls) == 1
    assert len(acquisition.value) == 1


def test_parse_reuses_known_series_adds_member_facts_and_preserves_none_retrieved_at():
    from rivretrieve._internal.providers.it_arpae.series import source_series

    cat_series = source_series("3028", "water_temperature_subdaily_realtime", origin="catalogue")
    raw_payload = Payload(
        source_coordinates=SourceCoordinates(ItArpaeRtDataCoordinates("254,0,0/1,-,-,-/B13082", "B13082")),
        station_products=(("3028", ProductId("water_temperature_subdaily_realtime")),),
        fetch_window=_fetch_window(datetime(2026, 11, 29, 0, 0), datetime(2026, 11, 29, 1, 0)),
        content=json.dumps([{"t": "2026-11-29T00:00:00Z", "v": 283.5}]).encode("utf-8"),
        origin=SourceCallOrigin(
            url="https://simc.arpae.it/meteozen/rt_data/timeseries/test",
            request_parameters={},
            status_code=200,
            content_type="application/json",
            source_path=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            query=UnknownOriginFact(UnknownOriginReason.NOT_APPLICABLE),
            retrieved_at=UnknownOriginFact(UnknownOriginReason.NOT_PUBLISHED),
        ),
        prerequisite_calls=(),
        known_series=(cat_series,),
    )
    parsed = parse(raw_payload, config())
    assert parsed.series[0].identity.origin == "response"
    assert parsed.series[0].facts[0].facts_id == cat_series.facts[0].facts_id
    assert parsed.inventories[0].acquired_at is None
    assert parsed.inventories[0].member_facts == ((cat_series.series_id, (cat_series.facts[0].facts_id,)),)
    assert parsed.outcomes[0].retrieved_at is None


def test_rolling_feeds_emit_observation_keys_disjoint_unresolved_and_reuse_cache(monkeypatch, tmp_path):

    from rivretrieve._internal import discovery

    coords = ItArpaeRtDataCoordinates("0,0,86400/1,-,-,-/B13226", "B13226")
    parsed = parse(
        _payload(
            "11255",
            "discharge_daily_mean_realtime",
            coords,
            json.dumps(
                [
                    {"t": "2026-11-20T00:00:00Z", "v": 41.2},
                    {"t": "2026-11-21T00:00:00Z", "v": 42.8},
                ]
            ).encode("utf-8"),
            datetime(2026, 11, 15, 0, 0),
            datetime(2026, 11, 25, 23, 59, 59),
        ),
        config(),
    )
    assert parsed.issues == ()
    assert len(parsed.outcomes) == 3
    success = next(o for o in parsed.outcomes if o.status is OutcomeStatus.SUCCESS)
    assert success.coverage == "observations"
    assert success.window.start == datetime(2026, 11, 20, 0, 0)
    assert success.window.end == datetime(2026, 11, 21, 0, 0)
    assert len(success.observation_keys) == 2
    unresolved = [o for o in parsed.outcomes if o.status is OutcomeStatus.UNRESOLVED]
    assert len(unresolved) == 2

    empty_parsed = parse(
        _payload(
            "11255",
            "discharge_daily_mean_realtime",
            coords,
            b"[]",
            datetime(2020, 1, 1, 0, 0),
            datetime(2020, 1, 5, 23, 59, 59),
        ),
        config(),
    )
    assert empty_parsed.issues == ()
    assert len(empty_parsed.outcomes) == 1
    assert empty_parsed.outcomes[0].status is OutcomeStatus.UNRESOLVED

    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "rolling_cache"))
    snap1 = json.dumps([{"t": "2026-11-20T00:00:00Z", "v": 41.2}, {"t": "2026-11-21T00:00:00Z", "v": 42.8}]).encode(
        "utf-8"
    )
    snap2 = json.dumps([{"t": "2026-11-21T00:00:00Z", "v": 42.8}, {"t": "2026-11-22T00:00:00Z", "v": 44.0}]).encode(
        "utf-8"
    )
    responses = [snap1, snap1, b"[]", snap2]

    class _RollingStub:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, request: TransportRequest) -> TransportResponse:
            body = responses[self.calls]
            self.calls += 1
            return TransportResponse(
                status_code=200,
                content=body,
                content_type="application/json",
                retrieved_at=datetime(2026, 11, 23, 8, 0, tzinfo=UTC),
                url=request.url,
                request_parameters={},
            )

    stub = _RollingStub()
    monkeypatch.setattr(discovery, "HttpClient", lambda: stub)
    sel = rr.find(provider="it_arpae", station="11255", variant="discharge_daily_mean_realtime")
    first = rr.fetch(sel, start="2026-11-18", end="2026-11-21", cache="reuse", on_issue="ignore")
    assert first.data["value"].to_list() == pytest.approx([41.2, 42.8])
    second_with_post_gap = rr.fetch(sel, start="2026-11-18", end="2026-11-22", cache="reuse", on_issue="ignore")
    assert second_with_post_gap.data["value"].to_list() == pytest.approx([41.2, 42.8])
    hist = rr.fetch(sel, start="2020-01-01", end="2020-01-05", cache="reuse", on_issue="ignore")
    assert hist.data.is_empty()
    calls_before_wider = stub.calls
    wider = rr.fetch(sel, start="2026-11-20", end="2026-11-22", cache="reuse", on_issue="ignore")
    assert stub.calls == calls_before_wider + 1
    assert wider.data["value"].to_list() == pytest.approx([41.2, 42.8, 44.0])


def test_water_temperature_annotations_use_wt_dballe_network():
    codes = it_arpae_declaration._load_station_codes(it_arpae_declaration._CATALOGUE_DIR)
    for station_id, expected_net in (("5393", "simnpr"), ("12479", "simnbo")):
        parsed = parse(
            _payload(
                station_id,
                "water_temperature_subdaily_realtime",
                ItArpaeRtDataCoordinates("254,0,0/1,-,-,-/B13082", "B13082"),
                json.dumps([{"t": "2026-11-29T00:00:00Z", "v": 283.15}]).encode("utf-8"),
                datetime(2026, 11, 29, 0, 0),
                datetime(2026, 11, 29, 1, 0),
            ),
            config(),
            station_codes=codes,
        )
        ann = parsed.annotations.series_tables["it_arpae.series"].rows
        assert ann["dballe_network"].to_list() == [expected_net]


def test_load_station_codes_validates_types_and_required_keys(tmp_path):
    from hashlib import sha256

    from rivretrieve._internal.issues import FatalContractError

    def _write_cat(codes_obj: object, *, bad_descriptor: bool = False) -> None:
        raw = json.dumps(codes_obj).encode("utf-8")
        (tmp_path / "station_codes.json").write_bytes(raw)
        if bad_descriptor:
            descriptor: object = ["not-a-dict"]
        else:
            descriptor = {
                "distribution": [
                    {"contentUrl": "station_codes.json", "sha256": sha256(raw).hexdigest()},
                ]
            }
        (tmp_path / "croissant.json").write_text(json.dumps(descriptor), encoding="utf-8")
        it_arpae_declaration._load_station_codes.cache_clear()

    valid_entry = {
        "dballe_id": "-/1055893,4490633/simnpr",
        "dballe_network": "simnpr",
        "lon_e5": 1055893,
        "lat_e5": 4490633,
    }
    for bad_codes, bad_desc in (
        ({"3028": valid_entry}, True),
        ({"3028": {"dballe_network": "simnpr", "lon_e5": 1, "lat_e5": 1}}, False),
        ({"3028": {**valid_entry, "lon_e5": True}}, False),
        ({"3028": {**valid_entry, "river_gauge_datum_m": True}}, False),
        ({"3028": {**valid_entry, "river_gauge_datum_m": "bad"}}, False),
        ({"3028": {**valid_entry, "water_temperature_dballe_id": 123}}, False),
    ):
        _write_cat(bad_codes, bad_descriptor=bad_desc)
        with pytest.raises(FatalContractError):
            it_arpae_declaration._load_station_codes(tmp_path)
    it_arpae_declaration._load_station_codes.cache_clear()


def test_origins_declarations_and_no_em_dashes():
    from rivretrieve._internal.providers.it_arpae import origins

    assert origins.CATALOGUE_SUPPORTING_INPUTS == {}
    assert "it-arpae-eve-stations" in origins.NATIVE_TABLE_ACQUISITION_IDS
    assert ("maintenance/catalogue/it_arpae/official/selection.json", None) in origins.CATALOGUE_BUILD_DECLARATIONS
    assert (
        "src/rivretrieve/_internal/providers/it_arpae/generate_catalogue.py",
        "build_catalogue",
    ) in origins.CATALOGUE_BUILD_DECLARATIONS
    assert (
        "src/rivretrieve/_internal/providers/it_arpae/generate_catalogue.py",
        "read_catalogue_sources",
    ) in origins.CATALOGUE_BUILD_DECLARATIONS
    assert "—" not in origins.PROVIDER_NAME
    assert "—" not in origins.VERIFIED_CITATION
    assert "—" not in origins.STATION_METADATA_NOTICE


def test_generate_catalogue_relative_cutoff_deterministic_ties_and_offline_cli(tmp_path):
    from hashlib import sha256

    from rivretrieve._internal.acquisition_provenance import (
        ArchiveMemberReference,
        AuthoredDeclarationInput,
        CatalogueBuildInputs,
        CodeReference,
        RecordingReference,
        RetainedInputReceipt,
        RetainedInputReference,
        RetainedInputUse,
    )
    from rivretrieve._internal.catalogues.native import write_native_table
    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.it_arpae import origins
    from rivretrieve._internal.providers.it_arpae.generate_catalogue import (
        NATIVE_STATION_SCHEMA,
        build_catalogue,
        main,
        read_catalogue_sources,
        read_native_sources,
        station_native_table,
    )

    assert "portata_istantanea_frequency" not in NATIVE_STATION_SCHEMA
    assert "water_temperature_frequency" not in NATIVE_STATION_SCHEMA

    retrieved_at = datetime(2027, 6, 15, 10, 0, tzinfo=UTC)
    eve_stations = [
        {
            "_id": "11255",
            "name": "Bobbio",
            "height": 250.0,
            "river_gauge_datum": 248.1,
            "owner": "ARPAE",
            "maintainer": "ARPAE-SIMC",
            "geometry": {"coordinates": [9.38600, 44.76900]},
            "summaries": [
                {
                    "href": "meteo_opendata_stazioni_annali_portata_media_giornaliera",
                    "reftime_start": "Thu, 01 Jan 1970 00:00:00 GMT",
                    "reftime_end": "Thu, 31 Dec 2026 00:00:00 GMT",
                }
            ],
        },
        {
            "_id": "3028",
            "name": "Boretto",
            "height": 22.0,
            "river_gauge_datum": 15.2,
            "owner": "ARPAE",
            "maintainer": "ARPAE-SIMC",
            "geometry": {"coordinates": [10.55893, 44.90633]},
            "summaries": [
                {
                    "href": "meteo_opendata_stazioni_livello_idrometrico",
                    "reftime_start": "Mon, 01 Jan 2024 00:00:00 GMT",
                    "reftime_end": "Tue, 15 Jun 2027 00:00:00 GMT",
                }
            ],
        },
    ]
    # Include an equal-distance tie pair for 11255 (b_idrtl9 vs a_idrtl9) in reversed list orders to verify determinism.
    rt_stations_order_a = [
        {
            "id": "-/938601,4476900/idrtl9",
            "network": "idrtl9",
            "lon": 938601,
            "lat": 4476900,
            "name": "Bobbio B",
            "geometry": {"coordinates": [9.38601, 44.76900]},
            "basin": {"name": "Po"},
            "subbasin": {"name": "Trebbia"},
            "region": {"name": "Emilia-Romagna"},
            "province": {"name": "PC"},
            "municipality": {"name": "Bobbio"},
        },
        {
            "id": "-/938599,4476900/idrtl9",
            "network": "idrtl9",
            "lon": 938599,
            "lat": 4476900,
            "name": "Bobbio A",
            "geometry": {"coordinates": [9.38599, 44.76900]},
            "basin": {"name": "Po"},
            "subbasin": {"name": "Trebbia"},
            "region": {"name": "Emilia-Romagna"},
            "province": {"name": "PC"},
            "municipality": {"name": "Bobbio"},
        },
        {
            "id": "-/1055893,4490633/simnpr",
            "network": "simnpr",
            "lon": 1055893,
            "lat": 4490633,
            "name": "Boretto",
            "geometry": {"coordinates": [10.55893, 44.90633]},
            "basin": {"name": "Po"},
            "subbasin": {"name": "Po"},
            "region": {"name": "Emilia-Romagna"},
            "province": {"name": "RE"},
            "municipality": {"name": "Boretto"},
        },
        {
            "id": "-/1055893,4490633/agrmet",
            "network": "agrmet",
            "lon": 1055893,
            "lat": 4490633,
            "name": "Boretto Met",
            "geometry": {"coordinates": [10.55893, 44.90633]},
            "subbasin": {"name": "Po"},
        },
    ]
    rt_stations_order_b = [
        rt_stations_order_a[1],
        rt_stations_order_a[0],
        rt_stations_order_a[3],
        rt_stations_order_a[2],
    ]

    archivesummary = [
        {"station": "-/938599,4476900/idrtl9", "variable": "0,0,86400/1,-,-,-/B13226", "end": "2027-06-10T00:00:00Z"},
        {"station": "-/938601,4476900/idrtl9", "variable": "0,0,86400/1,-,-,-/B13226", "end": "2026-06-01T00:00:00Z"},
        {"station": "-/1055893,4490633/simnpr", "variable": "254,0,0/1,-,-,-/B13082", "end": "2027-06-15T00:00:00Z"},
    ]
    portata_bytes = (
        json.dumps(
            {
                "network": "simnpr",
                "lon": 1055893,
                "lat": 4490633,
                "date": "2027-06-15T08:00:00Z",
                "data": [{"vars": {"B13226": {"v": 950.0}}}],
            }
        )
        + "\n"
    ).encode("utf-8")

    nt_a = station_native_table(
        [eve_stations], rt_stations_order_a, archivesummary, portata_bytes, retrieved_at=retrieved_at
    )
    nt_b = station_native_table(
        [eve_stations], rt_stations_order_b, archivesummary, portata_bytes, retrieved_at=retrieved_at
    )
    assert nt_a.data.equals(nt_b.data)
    bobbio_row = nt_a.data.filter(nt_a.data["station_id"] == "11255").row(0, named=True)
    # Deterministic tie-break picks lexicographically smaller id "-/938599,4476900/idrtl9".
    assert bobbio_row["dballe_id"] == "-/938599,4476900/idrtl9"

    # Ambiguous WT match at same coordinate raises FatalContractError.
    ambig_summary = [
        *archivesummary,
        {"station": "-/1055893,4490633/agrmet", "variable": "254,0,0/1,-,-,-/B13082", "end": "2027-06-14T00:00:00Z"},
    ]
    with pytest.raises(FatalContractError, match="Ambiguous"):
        station_native_table(
            [eve_stations], rt_stations_order_a, ambig_summary, portata_bytes, retrieved_at=retrieved_at
        )

    # Full offline rebuild via selection.json + RetainedInputReceipt + CLI main().
    ev_root = tmp_path / "evidence"
    inputs_dir = ev_root / "maintenance/catalogue/it_arpae/inputs"
    inputs_dir.mkdir(parents=True)
    files_payload = {
        "maintenance/catalogue/it_arpae/inputs/eve_stations_p1.json": (
            json.dumps({"_items": eve_stations}).encode("utf-8"),
            "https://apps.arpae.it/REST/meteo_opendata_stazioni?max_results=1000&page=1",
            "application/json",
            "eve_stations",
        ),
        "maintenance/catalogue/it_arpae/inputs/eve_datasets.json": (
            b"{}",
            "https://apps.arpae.it/REST/meteo_opendata_stazioni_dataset?max_results=100",
            "application/json",
            "eve_datasets",
        ),
        "maintenance/catalogue/it_arpae/inputs/rt_stations.json": (
            json.dumps(rt_stations_order_a).encode("utf-8"),
            "https://simc.arpae.it/meteozen/rt_data/stations",
            "application/json",
            "rt_stations",
        ),
        "maintenance/catalogue/it_arpae/inputs/rt_archivesummary.json": (
            json.dumps(archivesummary).encode("utf-8"),
            "https://simc.arpae.it/meteozen/rt_data/archivesummary",
            "application/json",
            "rt_archivesummary",
        ),
        "maintenance/catalogue/it_arpae/inputs/portata_istantanea.json": (
            portata_bytes,
            PORTATA_ISTANTANEA_URL,
            "application/x-ndjson",
            "portata_istantanea",
        ),
        "maintenance/catalogue/it_arpae/inputs/note_legali.html": (
            f"<html><body><p>{origins.VERIFIED_LICENSE}</p><p>{origins.VERIFIED_CITATION}</p></body></html>".encode(),
            origins.LICENSE_URL,
            "text/html",
            "terms",
        ),
        "maintenance/catalogue/it_arpae/inputs/dballe_tranges.html": (
            b"<html>tranges</html>",
            origins.TRANGES_URL,
            "text/html",
            "dballe_tranges",
        ),
    }

    native_rel = "maintenance/catalogue/it_arpae/official/native.parquet"
    native_path = ev_root / native_rel
    write_native_table(nt_a, native_path)
    native_bytes = native_path.read_bytes()

    captures = []
    receipt_inputs = [
        RetainedInputReference(
            archive_repository="https://github.com/RivRetrieve/verification-evidence",
            archive_revision="a" * 40,
            manifest_sha256="d" * 64,
            role="derived_input",
            consumer_path=native_rel,
            collection_id="it_arpae-catalogue-native-2026-11-30-v1",
            artifact_id="it-arpae-native",
            sha256=sha256(native_bytes).hexdigest(),
            byte_size=len(native_bytes),
        )
    ]
    for idx, (rel_path, (raw_bytes, url, media_type, kind)) in enumerate(files_payload.items()):
        (ev_root / rel_path).write_bytes(raw_bytes)
        digest = sha256(raw_bytes).hexdigest()
        rec_id = f"rec-{idx}"
        captures.append(
            {
                "kind": kind,
                "body": rel_path,
                "recording": RecordingReference(
                    recording_id=rec_id,
                    repository_path=rel_path,
                    source_url=url,
                    retrieved_at=retrieved_at,
                    sha256=digest,
                    media_type=media_type,
                ).model_dump(mode="json"),
            }
        )
        receipt_inputs.append(
            RetainedInputReference(
                archive_repository="https://github.com/RivRetrieve/verification-evidence",
                archive_revision="a" * 40,
                manifest_sha256="e" * 64,
                role="publisher_original",
                consumer_path=rel_path,
                collection_id="it_arpae-catalogue-2026-11-30-v1",
                artifact_id=f"art-{idx}",
                sha256=digest,
                byte_size=len(raw_bytes),
            )
        )

    selection_rel = "maintenance/catalogue/it_arpae/official/selection.json"
    selection_doc = {
        "native_table": native_rel,
        "native_revision": "b" * 40,
        "checked_on": "2027-06-15",
        "captures": captures,
        "publication_acquisitions": [
            {
                "acquisition_id": "it-arpae-eve-stations",
                "method": "http_campaign",
                "instant_type": "retrieval",
                "description": "Eve stations",
                "requested_from": ["https://apps.arpae.it/REST/meteo_opendata_stazioni?max_results=1000&page=1"],
                "retrieved_at_start": retrieved_at.isoformat(),
                "recording_ids": ["rec-0"],
            },
            {
                "acquisition_id": "it-arpae-eve-datasets",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "Eve datasets",
                "requested_from": ["https://apps.arpae.it/REST/meteo_opendata_stazioni_dataset?max_results=100"],
                "retrieved_at_start": retrieved_at.isoformat(),
                "recording_ids": ["rec-1"],
            },
            {
                "acquisition_id": "it-arpae-rt-stations",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "rt_data stations",
                "requested_from": ["https://simc.arpae.it/meteozen/rt_data/stations"],
                "retrieved_at_start": retrieved_at.isoformat(),
                "recording_ids": ["rec-2"],
            },
            {
                "acquisition_id": "it-arpae-rt-archivesummary",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "rt_data archivesummary",
                "requested_from": ["https://simc.arpae.it/meteozen/rt_data/archivesummary"],
                "retrieved_at_start": retrieved_at.isoformat(),
                "recording_ids": ["rec-3"],
            },
            {
                "acquisition_id": "it-arpae-portata-istantanea",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "portata_istantanea",
                "requested_from": [PORTATA_ISTANTANEA_URL],
                "retrieved_at_start": retrieved_at.isoformat(),
                "recording_ids": ["rec-4"],
            },
            {
                "acquisition_id": "it-arpae-legal-terms",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "legal",
                "requested_from": [origins.LICENSE_URL],
                "retrieved_at_start": retrieved_at.isoformat(),
                "recording_ids": ["rec-5"],
            },
            {
                "acquisition_id": "it-arpae-dballe-tranges",
                "method": "http_request",
                "instant_type": "retrieval",
                "description": "tranges",
                "requested_from": [origins.TRANGES_URL],
                "retrieved_at_start": retrieved_at.isoformat(),
                "recording_ids": ["rec-6"],
            },
        ],
        "source_bindings": [
            {
                "facts": ["source.station.eve_stations"],
                "source_id": "it_arpae",
                "acquisition_id": "it-arpae-eve-stations",
                "fact_group": "eve_st",
            },
            {
                "facts": ["source.product.eve_datasets"],
                "source_id": "it_arpae",
                "acquisition_id": "it-arpae-eve-datasets",
                "fact_group": "eve_ds",
            },
            {
                "facts": ["source.station.rt_data_stations"],
                "source_id": "it_arpae",
                "acquisition_id": "it-arpae-rt-stations",
                "fact_group": "rt_st",
            },
            {
                "facts": ["source.product.rt_data_timeseries"],
                "source_id": "it_arpae",
                "acquisition_id": "it-arpae-rt-archivesummary",
                "fact_group": "rt_as",
            },
            {
                "facts": ["source.product.portata_istantanea"],
                "source_id": "it_arpae",
                "acquisition_id": "it-arpae-portata-istantanea",
                "fact_group": "pi",
            },
            {
                "facts": ["source.provider.license", "source.provider.citation"],
                "source_id": "it_arpae",
                "acquisition_id": "it-arpae-legal-terms",
                "fact_group": "terms",
            },
            {
                "facts": ["source.product.dballe_tranges"],
                "source_id": "it_arpae",
                "acquisition_id": "it-arpae-dballe-tranges",
                "fact_group": "tranges",
            },
        ],
        "statements": [
            {
                "kind": "license",
                "exact_text": origins.VERIFIED_LICENSE,
                "recording_id": "rec-5",
                "fact": "source.provider.license",
            },
            {
                "kind": "citation",
                "exact_text": origins.VERIFIED_CITATION,
                "recording_id": "rec-5",
                "fact": "source.provider.citation",
            },
        ],
    }
    sel_bytes = json.dumps(selection_doc).encode("utf-8")
    (ev_root / selection_rel).write_bytes(sel_bytes)

    receipt = RetainedInputReceipt(
        schema_version=3,
        code_revision="c" * 40,
        declaration_revision="a" * 40,
        archive_code_revision="a" * 40,
        inputs=tuple(receipt_inputs),
        declaration_inputs=(
            AuthoredDeclarationInput(
                consumer_path=selection_rel,
                declaration=CodeReference(
                    repository="https://github.com/RivRetrieve/verification-evidence",
                    revision="a" * 40,
                    repository_path=selection_rel,
                    symbol=None,
                ),
                sha256=sha256(sel_bytes).hexdigest(),
                byte_size=len(sel_bytes),
            ),
        ),
    )
    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_text(receipt.model_dump_json(), encoding="utf-8")

    read_nt = read_native_sources(ev_root, selection_path=selection_rel, input_receipt=receipt)
    assert read_nt.data.equals(nt_a.data)

    sources = read_catalogue_sources(ev_root, selection_path=selection_rel, input_receipt=receipt)

    bad_selection = json.loads(sel_bytes)
    bad_selection["statements"][1]["exact_text"] = "Paraphrased ARPAE citation"
    bad_sel_bytes = json.dumps(bad_selection).encode("utf-8")
    (ev_root / selection_rel).write_bytes(bad_sel_bytes)
    bad_receipt = receipt.model_copy(
        update={
            "declaration_inputs": (
                receipt.declaration_inputs[0].model_copy(
                    update={"sha256": sha256(bad_sel_bytes).hexdigest(), "byte_size": len(bad_sel_bytes)}
                ),
            )
        }
    )
    with pytest.raises(FatalContractError, match="quotation is absent from recorded bytes"):
        read_catalogue_sources(ev_root, selection_path=selection_rel, input_receipt=bad_receipt)
    (ev_root / selection_rel).write_bytes(sel_bytes)
    # 11255 gets discharge_daily_mean (Eve) + discharge_daily_mean_realtime (2027-06-10 active in Jun 2027);
    # 3028 gets stage_subdaily_telemetry (Eve) + discharge_subdaily_realtime + water_temperature_subdaily_realtime.
    assert sorted(
        zip(sources.associations["station_id"].to_list(), sources.associations["product_id"].to_list(), strict=True)
    ) == [
        ("11255", "discharge_daily_mean"),
        ("11255", "discharge_daily_mean_realtime"),
        ("3028", "discharge_subdaily_realtime"),
        ("3028", "stage_subdaily_telemetry"),
        ("3028", "water_temperature_subdaily_realtime"),
    ]

    build_inputs = CatalogueBuildInputs(
        build=CodeReference(
            repository="https://github.com/RivRetrieve/RivRetrieve",
            revision="c" * 40,
            repository_path="src/rivretrieve/_internal/providers/it_arpae/generate_catalogue.py",
            symbol="write_catalogue",
        ),
        declarations=tuple(
            CodeReference(
                repository="https://github.com/RivRetrieve/RivRetrieve"
                if path.startswith("src/")
                else "https://github.com/RivRetrieve/verification-evidence",
                revision="c" * 40 if path.startswith("src/") else "a" * 40,
                repository_path=path,
                symbol=sym,
            )
            for path, sym in origins.CATALOGUE_BUILD_DECLARATIONS
        ),
        inputs=(
            RetainedInputUse(
                reference=ArchiveMemberReference(
                    archive_repository="https://github.com/RivRetrieve/verification-evidence",
                    archive_revision="a" * 40,
                    collection_id="it_arpae-catalogue-native-2026-11-30-v1",
                    manifest_sha256="d" * 64,
                    artifact_id="it-arpae-native",
                    sha256=sha256(native_bytes).hexdigest(),
                    byte_size=len(native_bytes),
                    role="derived_input",
                ),
                usage="native_table",
                facts=("source.station.eve_stations", "source.station.rt_data_stations"),
            ),
        ),
    )
    bi_path = tmp_path / "build_inputs.json"
    bi_path.write_text(build_inputs.model_dump_json(), encoding="utf-8")

    out_dir = tmp_path / "cat_out"
    rc = main(
        [
            "--evidence-root",
            str(ev_root),
            "--selection",
            selection_rel,
            "--input-receipt",
            str(receipt_path),
            "--build-inputs",
            str(bi_path),
            "--out",
            str(out_dir),
        ]
    )
    assert rc == 0
    codes_loaded = it_arpae_declaration._load_station_codes(out_dir)
    assert codes_loaded["11255"].dballe_id == "-/938599,4476900/idrtl9"
    assert not (out_dir / "station_codes.json").read_text(encoding="utf-8").__contains__("portata_istantanea_frequency")

    it_arpae_declaration._load_station_codes.cache_clear()
    _ = build_catalogue(
        sources.native_table,
        origins.STATION_CATALOGUE_ORIGINS,
        associations=sources.associations,
        checked_on=sources.checked_on,
        provenance=sources.provenance,
    )

    bad_sel_doc = dict(selection_doc)
    bad_sel_doc.pop("checked_on")
    bad_sel_bytes = json.dumps(bad_sel_doc).encode("utf-8")
    (ev_root / selection_rel).write_bytes(bad_sel_bytes)
    bad_receipt = receipt.model_copy(
        update={
            "declaration_inputs": (
                AuthoredDeclarationInput(
                    consumer_path=selection_rel,
                    declaration=CodeReference(
                        repository="https://github.com/RivRetrieve/verification-evidence",
                        revision="a" * 40,
                        repository_path=selection_rel,
                        symbol=None,
                    ),
                    sha256=sha256(bad_sel_bytes).hexdigest(),
                    byte_size=len(bad_sel_bytes),
                ),
            )
        }
    )
    with pytest.raises(FatalContractError, match="checked_on"):
        read_catalogue_sources(ev_root, selection_path=selection_rel, input_receipt=bad_receipt)


def test_eve_daily_cache_reuse_serves_without_network(monkeypatch, tmp_path):
    from rivretrieve._internal import discovery
    from rivretrieve._internal.recordings import ReplayTransport

    class _CountingStub:
        def __init__(self) -> None:
            self.calls = 0

        def send(self, request: TransportRequest) -> TransportResponse:
            self.calls += 1
            body = json.dumps(
                {
                    "_items": [
                        {"station_id": "11255", "reftime": "Mon, 01 Jan 2024 00:00:00 GMT", "value": 26.92},
                        {"station_id": "11255", "reftime": "Tue, 02 Jan 2024 00:00:00 GMT", "value": 52.79},
                    ],
                    "_meta": {"page": 1, "max_results": 50000},
                }
            ).encode("utf-8")
            return TransportResponse(
                status_code=200,
                content=body,
                content_type="application/json",
                retrieved_at=datetime(2026, 11, 30, 8, 0, tzinfo=UTC),
                url=request.url,
                request_parameters=dict(request.params or {}),
            )

    stub = _CountingStub()
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(discovery, "HttpClient", lambda: stub)
    sel = rr.from_bundle(
        rr.to_bundle(rr.pick(rr.find(provider="it_arpae", station="11255"), variant="discharge_daily_mean"))
    )
    live = rr.fetch(sel, start="2024-01-01", end="2024-01-02", cache="refresh", receipts=True)
    assert stub.calls == 1
    assert live.data.height == 2

    monkeypatch.setattr(discovery, "HttpClient", lambda: ReplayTransport(()))
    cached = rr.fetch(sel, start="2024-01-01", end="2024-01-02", cache="reuse", receipts=True)
    assert cached.data.height == 2
    assert cached.provenance.served_intervals
    assert stub.calls == 1


def test_it_arpae_rt_data_declares_date_window_rendering() -> None:
    from rivretrieve._internal import engine, window_planning
    from rivretrieve._internal.providers.it_arpae.config import window_declarations as arpae_windows

    decls = arpae_windows().products
    rt_decl = decls[ProductId("water_temperature_subdaily_realtime")]
    assert rt_decl.granularity == engine.WindowGranularity("date")
    assert rt_decl.rendering is engine.WindowRenderingVocabulary.DATE
    assert rt_decl.stop_convention is engine.StopConvention.INCLUSIVE
    windows = window_planning.plan_windows(
        _fetch_window(datetime(2026, 11, 20), datetime(2026, 11, 25, 23, 59, 59)),
        rt_decl,
    )
    assert tuple((w.start, w.stop) for w in windows) == (("2026-11-20", "2026-11-25"),)
    portata_decl = decls[ProductId("discharge_subdaily_realtime")]
    assert portata_decl.granularity == engine.WindowGranularity("none")
