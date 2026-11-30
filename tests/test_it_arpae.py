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
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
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
    assert meta["water_body_name_value"].null_count() == 0


def test_it_arpae_station_codes_verified_and_policies_declared():
    codes = it_arpae_declaration._load_station_codes(it_arpae_declaration._CATALOGUE_DIR)
    assert len(codes) == 380
    assert codes["3028"].dballe_id == "-/1055893,4490633/simnpr"
    assert codes["3028"].portata_istantanea_frequency == "PT15M"
    assert codes["3028"].water_temperature_frequency == "PT30M"
    assert codes["-/999503,4512860/fidupo"].portata_istantanea_frequency == "PT30M"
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
        water_temperature_frequency="PT30M",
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
            portata_istantanea_frequency="PT15M",
        ),
        "-/999503,4512860/fidupo": ItArpaeStationCodeEntry(
            dballe_id="-/999503,4512860/fidupo",
            dballe_network="fidupo",
            lon_e5=999503,
            lat_e5=4512860,
            portata_istantanea_network="fidupo",
            portata_istantanea_frequency="PT30M",
        ),
    }
    transport = _StubTransport({PORTATA_ISTANTANEA_URL: ndjson})
    from rivretrieve._internal.providers.it_arpae.fetch import fetch

    acq = fetch(
        ("3028", "-/999503,4512860/fidupo"),
        (ProductId("discharge_subdaily_realtime"),),
        {ProductId("discharge_subdaily_realtime"): ()},
        _fetch_window(datetime(2026, 11, 29, 0, 0), datetime(2026, 11, 29, 1, 0)),
        config(),
        transport,
        station_codes=codes,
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
    from rivretrieve._internal.providers.it_arpae.fetch import fetch

    fw = _fetch_window(datetime(2006, 1, 1), datetime(2006, 1, 3))
    acq = fetch(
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
    with pytest.raises(UnsupportedSourceStructureError):
        parse(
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


def test_runtime_series_id_matches_packaged_catalogue_for_all_series():
    from rivretrieve._internal.providers.it_arpae.series import source_series

    all_series = rr.series(rr.find(provider="it_arpae"))
    assert all_series.height == 525
    for row in all_series.iter_rows(named=True):
        runtime = source_series(row["station_id"], row["product_id"], origin="response")
        assert runtime.series_id == row["series_id"]
        assert runtime.identity.published_id == row["published_id"]
