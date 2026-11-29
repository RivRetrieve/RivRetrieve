"""Focused source-independent tests for Bulgaria NIMH (``bg_nimh``)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

import rivretrieve as rr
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
from rivretrieve._internal.providers.bg_nimh.annotations import (
    BG_NIMH_OBSERVATION_SCHEMA,
    BG_NIMH_SERIES_SCHEMA,
)
from rivretrieve._internal.providers.bg_nimh.config import BgNimhDailyCsvRoute, config, window_declarations
from rivretrieve._internal.providers.bg_nimh.declaration import declaration
from rivretrieve._internal.providers.bg_nimh.fetch import BASE_CSV_URL, SERVICE_ID, fetch
from rivretrieve._internal.providers.bg_nimh.generate_catalogue import (
    normalize_cyrillic_homoglyphs,
    parse_reki_const,
)
from rivretrieve._internal.providers.bg_nimh.parse import parse, parse_group
from rivretrieve._internal.providers.bg_nimh.series import (
    PRODUCT_SPECS,
    SPECS_BY_PRODUCT_ID,
    physical_facts,
    source_series,
    validate_station_id,
)
from rivretrieve._internal.source_acquisition import SourceResponseMeaning
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, OutcomeStatus
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from rivretrieve._internal.window_planning import plan_windows

_SAMPLE_CSV = (
    b"N,H,Q,dH,condition1,condition2\n"
    b"16850,61,11.343,3,2,7\n"
    b"51880,-105,33.678,2,2,7\n"
    b"71801,26,0.319,-4,,6\n"
    b"51590,n.a.,n.a.,n.a.,0,0\n"
)


class _StubTransport:
    """In-memory deterministic transport recording requested URLs."""

    def __init__(self, responses: dict[str, bytes | int]) -> None:
        self._responses = responses
        self.requested_urls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requested_urls.append(request.url)
        outcome = self._responses.get(request.url, 404)
        if isinstance(outcome, int):
            raise TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                1,
                status_code=outcome,
                category=TransportFailureCategory.HTTP_STATUS,
            )
        return TransportResponse(
            url=request.url,
            request_parameters={},
            status_code=200,
            content=outcome,
            content_type="text/csv",
            retrieved_at=datetime(2026, 11, 25, 11, 0, 0, tzinfo=UTC),
            attempts=1,
        )


def _day_payload(
    *,
    day: str,
    station: str,
    products: tuple[ProductId, ...],
    content: bytes,
) -> Payload:
    dt_start = datetime.fromisoformat(f"{day}T00:00:00")
    dt_end = datetime.fromisoformat(f"{day}T23:59:59.999999")
    bounds = _make_fetch_window(WindowEndpoint.from_datetime(dt_start), WindowEndpoint.from_datetime(dt_end))
    return Payload(
        source_coordinates=SourceCoordinates(BgNimhDailyCsvRoute(day)),
        station_products=tuple((station, product) for product in products),
        fetch_window=bounds,
        content=content,
        origin=SourceCallOrigin(
            url=f"{BASE_CSV_URL}/WEB_stations_HYDRO{day.replace('-', '')}.csv",
            request_parameters={},
            status_code=200,
            retrieved_at=datetime(2026, 11, 25, 11, 0, 0, tzinfo=UTC),
            content_type="text/csv",
            source_path=UnknownOriginFact(),
            query=UnknownOriginFact(),
            attempts=1,
        ),
        prerequisite_calls=(),
    )


def test_discovery_and_packaged_catalogue() -> None:
    providers = rr.providers()
    assert "bg_nimh" in providers["provider_id"].to_list()

    all_series = rr.find(provider="bg_nimh")
    # 68 operational stations * 2 products = 136 station-series
    assert len(all_series.locations) == 68
    assert len(all_series.series) == 136

    discharge_instant = rr.find(
        provider="bg_nimh",
        quantity="discharge",
        frequency="P1D",
        statistic="instantaneous",
    )
    assert len(discharge_instant.series) == 68

    # Must not match daily mean queries
    discharge_mean = rr.find(
        provider="bg_nimh",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    assert len(discharge_mean.series) == 0


def test_physical_facts_and_station_id_validation() -> None:
    assert validate_station_id(" 16850 ") == "16850"
    with pytest.raises(FatalContractError):
        validate_station_id("1685")
    with pytest.raises(FatalContractError):
        validate_station_id("16850*")

    q_facts = physical_facts(SPECS_BY_PRODUCT_ID["discharge_daily_instantaneous"])
    assert q_facts.quantity.value == "discharge"
    assert q_facts.source_unit.value == "m3/s"
    assert q_facts.frequency.value == "P1D"
    assert q_facts.statistic.value == "instantaneous"
    assert q_facts.temporal_support.value == "instantaneous"
    assert q_facts.time_zone.value == "Europe/Sofia"
    assert q_facts.label_time == "08:00"
    assert q_facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert q_facts.vertical_reference.state is EvidenceState.SOURCE_SILENT
    assert q_facts.vertical_datum.state is EvidenceState.SOURCE_SILENT

    h_facts = physical_facts(SPECS_BY_PRODUCT_ID["stage_daily_instantaneous"])
    assert h_facts.quantity.value == "stage"
    assert h_facts.source_unit.value == "cm"
    assert h_facts.normalized_unit == "cm"
    assert h_facts.vertical_reference.value == "gauge_zero"
    assert h_facts.vertical_datum.state is EvidenceState.SOURCE_SILENT


def test_window_planning_emits_unpadded_single_days() -> None:
    decl = window_declarations().products[ProductId("discharge_daily_instantaneous")]
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2026, 11, 23, 0, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2026, 11, 25, 23, 59, 59)),
    )
    rendered = plan_windows(fw, decl)
    assert [(w.start, w.stop) for w in rendered] == [
        ("2026-11-23", "2026-11-23"),
        ("2026-11-24", "2026-11-24"),
        ("2026-11-25", "2026-11-25"),
    ]


def test_fetch_coalesces_across_stations_and_products_and_maps_404_to_no_observations() -> None:
    q_id = ProductId("discharge_daily_instantaneous")
    h_id = ProductId("stage_daily_instantaneous")
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2026, 7, 31, 0, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2026, 8, 1, 23, 59, 59)),
    )
    decl = window_declarations().products[q_id]
    rendered = plan_windows(fw, decl)
    url_0731 = f"{BASE_CSV_URL}/WEB_stations_HYDRO20260731.csv"
    url_0801 = f"{BASE_CSV_URL}/WEB_stations_HYDRO20260801.csv"
    transport = _StubTransport({url_0731: 404, url_0801: _SAMPLE_CSV})

    acq = fetch(
        ("16850", "51880", "71801"),
        (q_id, h_id),
        {q_id: rendered, h_id: rendered},
        fw,
        config(),
        transport,
    )
    # Exactly 2 HTTP GETs (one per calendar day) across all 3 stations x 2 products (not 12!)
    assert transport.requested_urls == [url_0731, url_0801]
    assert len(acq.value) == 1
    assert acq.value[0].station_products == (
        ("16850", q_id),
        ("16850", h_id),
        ("51880", q_id),
        ("51880", h_id),
        ("71801", q_id),
        ("71801", h_id),
    )
    assert len(acq.failed_requests) == 6
    assert all(f.meaning is SourceResponseMeaning.NO_OBSERVATIONS for f in acq.failed_requests)


def test_declaration_exposes_lazy_stages_and_service_policy() -> None:
    assert declaration.required_credentials == ()
    assert len(declaration.service_policies) == 1
    policy = declaration.service_policies[0]
    assert policy.service_id == SERVICE_ID
    assert policy.host_origins == ("https://info.meteo.bg",)
    assert policy.recommendations.minimum_interval_seconds == 1.0
    assert policy.recommendations.max_in_flight == 2


def test_parse_group_preserves_negative_stage_canals_unmeasured_slots_and_annotations() -> None:
    q_id = ProductId("discharge_daily_instantaneous")
    h_id = ProductId("stage_daily_instantaneous")

    # 1. Negative stage + sediment_unreliable_flag at 51880
    payload_51880 = _day_payload(day="2026-11-25", station="51880", products=(q_id, h_id), content=_SAMPLE_CSV)
    parsed_51880 = parse_group(
        payload_51880,
        {("51880", q_id): payload_51880, ("51880", h_id): payload_51880},
        config(),
    )
    h_res = parsed_51880[("51880", h_id)]
    assert h_res.rows["value"].to_list() == [-105.0]
    assert h_res.rows["time"].to_list() == [datetime(2026, 11, 25, 8, 0, 0)]
    assert h_res.rows["time_zone"].to_list() == ["Europe/Sofia"]
    obs_ann = h_res.annotations.observation_tables[BG_NIMH_OBSERVATION_SCHEMA.schema_id].rows
    assert obs_ann["measured"].to_list() == [True]
    assert obs_ann["delta_h_cm"].to_list() == [2]
    assert obs_ann["flow_threshold_code"].to_list() == ["2"]
    assert obs_ann["stage_trend_code"].to_list() == ["7"]

    s_ann_h = h_res.annotations.series_tables[BG_NIMH_SERIES_SCHEMA.schema_id].rows
    assert s_ann_h["provisional_rating_curve"].to_list() == [False]
    assert s_ann_h["sediment_unreliable_flag"].to_list() == [True]

    q_res = parsed_51880[("51880", q_id)]
    assert q_res.rows["value"].to_list() == [33.678]
    s_ann_q = q_res.annotations.series_tables[BG_NIMH_SERIES_SCHEMA.schema_id].rows
    assert s_ann_q["provisional_rating_curve"].to_list() == [True]
    assert s_ann_q["sediment_unreliable_flag"].to_list() == [True]

    # 2. Diversion canal 71801 with blank condition1=""
    payload_71801 = _day_payload(day="2026-11-25", station="71801", products=(q_id,), content=_SAMPLE_CSV)
    parsed_71801 = parse(payload_71801, config())
    assert parsed_71801.rows["value"].to_list() == [0.319]
    obs_71801 = parsed_71801.annotations.observation_tables[BG_NIMH_OBSERVATION_SCHEMA.schema_id].rows
    assert obs_71801["flow_threshold_code"].to_list() == [""]
    assert obs_71801["stage_trend_code"].to_list() == ["6"]
    assert obs_71801["delta_h_cm"].to_list() == [-4]

    # 3. Unmeasured 'n.a.' row at 51590 -> 0 observation rows, measured=False annotation slot, OutcomeStatus.EMPTY
    payload_51590 = _day_payload(day="2026-11-25", station="51590", products=(q_id,), content=_SAMPLE_CSV)
    parsed_51590 = parse(payload_51590, config())
    assert parsed_51590.rows.height == 0
    assert parsed_51590.outcomes[0].status is OutcomeStatus.EMPTY
    obs_51590 = parsed_51590.annotations.observation_tables[BG_NIMH_OBSERVATION_SCHEMA.schema_id].rows
    assert obs_51590["measured"].to_list() == [False]
    assert obs_51590["delta_h_cm"].to_list() == [None]
    assert obs_51590["flow_threshold_code"].to_list() == ["0"]
    assert obs_51590["stage_trend_code"].to_list() == ["0"]


def test_parse_rejects_malformed_csv_as_unsupported_structure() -> None:
    q_id = ProductId("discharge_daily_instantaneous")
    bad = _day_payload(day="2026-11-25", station="16850", products=(q_id,), content=b"wrong,header\n1,2\n")
    res = parse(bad, config())
    assert res.rows.height == 0
    assert res.outcomes[0].status is OutcomeStatus.FAILED
    assert res.issues[0].code == "source.unsupported_structure"


def test_catalogue_homoglyph_normalization_and_reki_const_parser() -> None:
    assert normalize_cyrillic_homoglyphs("oперативна") == "оперативна"
    assert normalize_cyrillic_homoglyphs("c.Пaвел баня") == "с.Павел баня"
    assert normalize_cyrillic_homoglyphs("Tунджа") == "Тунджа"

    reki_sample = (
        "БАСЕЙН,№ ХМС,РЕКА,МЕСТОПОЛОЖЕНИЕ,Qmin [m3/s],Qср. [m3/s],Qmax [m3/s]\n"
        "Дунавски басейн,16850,Огоста,Мизия,2.000,18.273,735.000\n"
    ).encode()
    parsed = parse_reki_const(reki_sample)
    assert parsed == {"16850": {"basin_district": "Дунавски басейн"}}

    # SourceSeries deterministic IDs across both products
    ids = {source_series("16850", spec).series_id for spec in PRODUCT_SPECS}
    assert len(ids) == 2
