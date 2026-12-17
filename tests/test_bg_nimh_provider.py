"""Focused source-independent tests for Bulgaria NIMH (``bg_nimh``)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal import discovery
from rivretrieve._internal.acquisition_provenance import (
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError, IssuePolicyError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.bg_nimh.annotations import (
    BG_NIMH_OBSERVATION_SCHEMA,
    BG_NIMH_SERIES_SCHEMA,
)
from rivretrieve._internal.providers.bg_nimh.config import BgNimhDailyCsvRoute, config, window_declarations
from rivretrieve._internal.providers.bg_nimh.declaration import declaration
from rivretrieve._internal.providers.bg_nimh.fetch import BASE_CSV_URL, SERVICE_ID, BgNimhRequestPlanner
from rivretrieve._internal.providers.bg_nimh.generate_catalogue import (
    build_provider_info,
    normalize_cyrillic_homoglyphs,
    parse_reki_const,
)
from rivretrieve._internal.providers.bg_nimh.generate_catalogue import (
    main as generate_catalogue_main,
)
from rivretrieve._internal.providers.bg_nimh.origins import build_acquisition_provenance
from rivretrieve._internal.providers.bg_nimh.parse import parse, parse_group
from rivretrieve._internal.providers.bg_nimh.series import (
    PRODUCT_SPECS,
    SPECS_BY_PRODUCT_ID,
    physical_facts,
    source_series,
    validate_station_id,
)
from rivretrieve._internal.source_acquisition import SourceResponseMeaning
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, OutcomeStatus, stable_id
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from rivretrieve._internal.window_planning import plan_windows
from tests._planner_helpers import execute_planner_fetch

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

    acq = execute_planner_fetch(
        BgNimhRequestPlanner(),
        "bg_nimh",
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
    assert policy.recommendations.minimum_interval_seconds == 0.25
    assert policy.recommendations.max_in_flight == 2
    assert policy.quotas == ()
    assert policy.min_interval_restriction is None
    assert policy.max_in_flight_restriction is None
    assert "no numeric rate limit" in policy.notes.lower()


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

    # SourceSeries deterministic IDs and content-identified facts_id across both products
    ids = {source_series("16850", spec).series_id for spec in PRODUCT_SPECS}
    assert len(ids) == 2
    for spec in PRODUCT_SPECS:
        facts = physical_facts(spec)
        assert facts.facts_id == stable_id(facts.model_dump_json(exclude={"facts_id"}))


def test_parse_group_isolates_malformed_cells_by_station_and_product() -> None:
    q_id = ProductId("discharge_daily_instantaneous")
    h_id = ProductId("stage_daily_instantaneous")

    # 1. Malformed unrequested row (99999) must not fail requested station 16850.
    csv_unreq = b"N,H,Q,dH,condition1,condition2\n16850,61,11.343,3,2,7\n99999,BAD_H,BAD_Q,BAD_DH,2,7\n"
    p_16850 = _day_payload(day="2026-11-25", station="16850", products=(q_id, h_id), content=csv_unreq)
    res_unreq = parse_group(
        p_16850,
        {("16850", q_id): p_16850, ("16850", h_id): p_16850},
        config(),
    )
    assert res_unreq[("16850", q_id)].outcomes[0].status is OutcomeStatus.SUCCESS
    assert res_unreq[("16850", q_id)].rows["value"].to_list() == [11.343]
    assert res_unreq[("16850", h_id)].outcomes[0].status is OutcomeStatus.SUCCESS
    assert res_unreq[("16850", h_id)].rows["value"].to_list() == [61.0]

    # 2. Malformed Q at requested station 16850 fails ONLY discharge; stage succeeds.
    csv_bad_q = b"N,H,Q,dH,condition1,condition2\n16850,61,NOT_NUM,3,2,7\n"
    p_bad_q = _day_payload(day="2026-11-25", station="16850", products=(q_id, h_id), content=csv_bad_q)
    res_bad_q = parse_group(
        p_bad_q,
        {("16850", q_id): p_bad_q, ("16850", h_id): p_bad_q},
        config(),
    )
    assert res_bad_q[("16850", q_id)].outcomes[0].status is OutcomeStatus.FAILED
    assert res_bad_q[("16850", q_id)].issues[0].code == "source.unsupported_structure"
    assert res_bad_q[("16850", h_id)].outcomes[0].status is OutcomeStatus.SUCCESS
    assert res_bad_q[("16850", h_id)].rows["value"].to_list() == [61.0]

    # 3. Malformed H at requested station 16850 fails ONLY stage; discharge succeeds.
    csv_bad_h = b"N,H,Q,dH,condition1,condition2\n16850,NOT_NUM,11.343,3,2,7\n"
    p_bad_h = _day_payload(day="2026-11-25", station="16850", products=(q_id, h_id), content=csv_bad_h)
    res_bad_h = parse_group(
        p_bad_h,
        {("16850", q_id): p_bad_h, ("16850", h_id): p_bad_h},
        config(),
    )
    assert res_bad_h[("16850", h_id)].outcomes[0].status is OutcomeStatus.FAILED
    assert res_bad_h[("16850", h_id)].issues[0].code == "source.unsupported_structure"
    assert res_bad_h[("16850", q_id)].outcomes[0].status is OutcomeStatus.SUCCESS
    assert res_bad_h[("16850", q_id)].rows["value"].to_list() == [11.343]

    # 4. Malformed dH at 16850 fails 16850 with unsupported_structure, while 51880 succeeds.
    csv_bad_dh = b"N,H,Q,dH,condition1,condition2\n16850,61,11.343,BAD_INT,2,7\n51880,-105,33.678,2,2,7\n"
    p_16850_dh = _day_payload(day="2026-11-25", station="16850", products=(q_id,), content=csv_bad_dh)
    p_51880 = _day_payload(day="2026-11-25", station="51880", products=(h_id,), content=csv_bad_dh)
    res_bad_dh = parse_group(
        p_16850_dh,
        {("16850", q_id): p_16850_dh, ("51880", h_id): p_51880},
        config(),
    )
    assert res_bad_dh[("16850", q_id)].outcomes[0].status is OutcomeStatus.FAILED
    assert res_bad_dh[("16850", q_id)].issues[0].code == "source.unsupported_structure"
    assert res_bad_dh[("51880", h_id)].outcomes[0].status is OutcomeStatus.SUCCESS
    assert res_bad_dh[("51880", h_id)].rows["value"].to_list() == [-105.0]

    # 5. File-level column-count defect on any row fails all requested pairs.
    csv_bad_cols = b"N,H,Q,dH,condition1,condition2\n16850,61,11.343,3,2,7\n99999,1,2\n"
    p_cols = _day_payload(day="2026-11-25", station="16850", products=(q_id, h_id), content=csv_bad_cols)
    res_cols = parse_group(
        p_cols,
        {("16850", q_id): p_cols, ("16850", h_id): p_cols},
        config(),
    )
    assert res_cols[("16850", q_id)].outcomes[0].status is OutcomeStatus.FAILED
    assert res_cols[("16850", h_id)].outcomes[0].status is OutcomeStatus.FAILED


def test_provenance_and_provider_info_derive_verbatim_terms_without_hardcoded_english() -> None:
    clause_1 = (
        "При всяко публикуване, разпространение или интегриране на данните — независимо от формата и целта — "
        "потребителят е длъжен ясно и видимо да посочи НИМХ като източник на първичните данни, "
        "включително когато данните са обработени, агрегирани или комбинирани с други източници."
    )
    clause_6 = (
        "Настоящите условия се уреждат от българското законодателство в съответствие с Директива 2003/4/ЕО "
        "относно обществения достъп до информация за околната среда, Директива 2019/1024/ЕС относно отворените "
        "данни и повторното използване на информацията от обществения сектор, и Директива 2007/2/ЕО (INSPIRE)."
    )
    acq_specs = (
        ("bg-nimh-registar-2025-pdf", ("source.station.registar_2025_pdf",)),
        ("bg-nimh-reki-data-const-b", ("source.station.reki_data_const_b",)),
        ("bg-nimh-consent-js", ("source.provider.terms", "source.provider.attribution")),
        ("bg-nimh-csv-schema", ("source.product.opendata_csv_schema",)),
        ("bg-nimh-hydro-semantics", ("source.product.hydro_bg_semantics",)),
        ("bg-nimh-danubehis-crs", ("source.station.crs_epsg4326",)),
    )
    native_identity = NativeTableIdentity(
        location_kind="retained",
        repository_path="maintenance/catalogue/bg_nimh/official/native.parquet",
        revision="0" * 40,
        sha256="a" * 64,
        byte_size=1234,
    )
    acquisitions = tuple(
        AcquisitionRecord(
            acquisition_id=acq_id,
            method="http_request",
            instant_type="retrieval",
            description=f"Acquired {acq_id}",
            requested_from=(f"https://example.invalid/{acq_id}",),
            retrieved_at_start=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
            recording_ids=(acq_id,),
        )
        for acq_id, _ in acq_specs
    )
    recordings = tuple(
        RecordingReference(
            recording_id=acq_id,
            repository_path=f"maintenance/catalogue/bg_nimh/official/{acq_id}.body",
            source_url=f"https://example.invalid/{acq_id}",
            retrieved_at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
            media_type="text/plain",
            sha256="b" * 64,
        )
        for acq_id, _ in acq_specs
    )
    bindings = tuple(
        FactBinding(fact_group=acq_id, facts=facts, source_id="bg_nimh", acquisition_id=acq_id)
        for acq_id, facts in acq_specs
    )
    statements = (
        SourceStatement(
            kind="terms",
            exact_text=clause_6,
            recording_id="bg-nimh-consent-js",
            fact="source.provider.terms",
            verification_status="verified_public_recording",
        ),
        SourceStatement(
            kind="citation",
            exact_text=clause_1,
            recording_id="bg-nimh-consent-js",
            fact="source.provider.attribution",
            verification_status="verified_public_recording",
        ),
    )

    provenance = build_acquisition_provenance(
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=bindings,
        statements=statements,
    )
    info = build_provider_info(date(2026, 11, 30), provenance)
    assert info["license"] is None
    assert info["citation"] == clause_1

    with pytest.raises(ValueError, match="terms statement"):
        build_acquisition_provenance(
            native_identity,
            recordings,
            acquisitions=acquisitions,
            source_bindings=bindings,
            statements=(statements[1],),
        )


def test_generate_catalogue_main_rejects_unsafe_output_paths(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    evidence_root.mkdir()
    receipt = tmp_path / "receipt.json"
    receipt.write_text("{}")

    existing_out = tmp_path / "existing"
    existing_out.mkdir()
    with pytest.raises(FatalContractError, match="new path"):
        generate_catalogue_main(
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt),
                "--out",
                str(existing_out),
            ]
        )

    with pytest.raises(FatalContractError, match="separate from retained inputs"):
        generate_catalogue_main(
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt),
                "--out",
                str(evidence_root / "nested"),
            ]
        )

    git_repo = tmp_path / "repo"
    (git_repo / ".git").mkdir(parents=True)
    with pytest.raises(FatalContractError, match="outside source checkouts"):
        generate_catalogue_main(
            [
                "--evidence-root",
                str(evidence_root),
                "--input-receipt",
                str(receipt),
                "--out",
                str(git_repo / "out"),
            ]
        )


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_rr_fetch_end_to_end_conversion_clipping_annotations_404_and_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    url_24 = f"{BASE_CSV_URL}/WEB_stations_HYDRO20261124.csv"
    url_25 = f"{BASE_CSV_URL}/WEB_stations_HYDRO20261125.csv"
    csv_24 = (
        b"N,H,Q,dH,condition1,condition2\n"
        b"16850,58,10.297,1,2,7\n"
        b"51880,-110,31.000,-2,2,6\n"
        b"71801,25,0.310,0,,8\n"
        b"51590,n.a.,n.a.,n.a.,0,0\n"
    )
    csv_25 = _SAMPLE_CSV

    # 1. Mixed 404 (day 24) + 200 (day 25) + cross-station/product coalescing + cm->m + negative stage + annotations
    responses_phase1: dict[str, bytes | int] = {url_24: 404, url_25: csv_25}
    transport_1 = _StubTransport(responses_phase1)
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport_1)

    sel = rr.find(provider="bg_nimh", station=("16850", "51880", "71801", "51590"))
    res = rr.fetch(
        sel,
        start="2026-11-24",
        end="2026-11-25",
        cache="reuse",
        on_issue="ignore",
    )
    # Only 2 HTTP GETs (1 per calendar day across 4 stations x 2 products)
    assert transport_1.requested_urls == [url_24, url_25]

    # 404 day emits source.http_not_found warnings and FAILED outcomes, while 200 day succeeds
    assert any(issue.code == "source.http_not_found" and issue.severity == "warning" for issue in res.issues)
    assert any(o.status is OutcomeStatus.FAILED for o in res.outcomes)
    assert any(o.status is OutcomeStatus.SUCCESS for o in res.outcomes)
    assert any(o.status is OutcomeStatus.EMPTY for o in res.outcomes)  # 51590 n.a.

    # Stage conversion cm -> m and negative stage preservation at 51880
    stage_rows = res.data.filter(res.data["product_id"] == "stage_daily_instantaneous").sort("station_id")
    assert stage_rows["station_id"].to_list() == ["16850", "51880", "71801"]
    assert stage_rows["value"].to_list() == pytest.approx([0.61, -1.05, 0.26])
    assert stage_rows["unit"].unique().to_list() == ["m"]
    assert stage_rows["time"].unique().to_list() == [datetime(2026, 11, 25, 8, 0, 0)]
    assert stage_rows["time_zone"].unique().to_list() == ["Europe/Sofia"]

    # Annotations on observations and series
    annotated = res.to_polars(annotations=True).sort("station_id", "product_id")
    canal_q = annotated.filter(
        (annotated["station_id"] == "71801") & (annotated["product_id"] == "discharge_daily_instantaneous")
    )
    assert canal_q["flow_threshold_code"].to_list() == [""]
    assert canal_q["delta_h_cm"].to_list() == [-4]
    series_df = rr.series(res, annotations=True)
    row_51880_q = series_df.filter(
        (series_df["station_id"] == "51880") & (series_df["product_id"] == "discharge_daily_instantaneous")
    )
    assert row_51880_q["provisional_rating_curve"].to_list() == [True]
    assert row_51880_q["sediment_unreliable_flag"].to_list() == [True]
    row_16850_h = series_df.filter(
        (series_df["station_id"] == "16850") & (series_df["product_id"] == "stage_daily_instantaneous")
    )
    assert row_16850_h["provisional_rating_curve"].to_list() == [False]
    assert row_16850_h["sediment_unreliable_flag"].to_list() == [False]

    # 2. cache="reuse" reuses cached day 25 (with zero HTTP calls) and re-requests previously-404 day 24
    transport_2 = _StubTransport({url_24: csv_24, url_25: 500})
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport_2)
    res_25_cached = rr.fetch(
        rr.find(provider="bg_nimh", station="16850", quantity="stage"),
        start="2026-11-25",
        end="2026-11-25",
        cache="reuse",
        on_issue="raise",
    )
    assert transport_2.requested_urls == []
    assert res_25_cached.data["value"].to_list() == pytest.approx([0.61])

    res_24_recovered = rr.fetch(
        rr.find(provider="bg_nimh", station="16850", quantity="stage"),
        start="2026-11-24",
        end="2026-11-24",
        cache="reuse",
        on_issue="ignore",
    )
    assert transport_2.requested_urls == [url_24]
    assert res_24_recovered.data["value"].to_list() == pytest.approx([0.58])
    assert any(o.status is OutcomeStatus.SUCCESS for o in res_24_recovered.outcomes)

    # 3. on_issue="raise" raises IssuePolicyError on 404 warning
    transport_3 = _StubTransport({url_24: 404})
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport_3)
    with pytest.raises(IssuePolicyError) as exc_info:
        rr.fetch(
            rr.find(provider="bg_nimh", station="16850", quantity="stage"),
            start="2026-11-24",
            end="2026-11-24",
            cache="bypass",
            on_issue="raise",
        )
    assert any(issue.code == "source.http_not_found" for issue in exc_info.value.issues)

    # 4. ClippingAxis.SOURCE_TIMESTAMP sub-day clipping excludes 08:00 when ending at 07:59:59
    transport_4 = _StubTransport({url_25: csv_25})
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport_4)
    clipped = rr.fetch(
        rr.find(provider="bg_nimh", station="16850", quantity="stage"),
        start="2026-11-25T00:00:00",
        end="2026-11-25T07:59:59",
        cache="bypass",
        on_issue="ignore",
    )
    assert clipped.data.is_empty()

    # 5. Non-measured station 51590 is excluded from res.data but retained in rr.annotations(res, schema=...)
    assert "51590" not in res.data["station_id"].to_list()
    schema_catalog = rr.annotations(res)
    assert {"bg_nimh.daily_csv", "bg_nimh.series"} <= set(schema_catalog["schema"].to_list())
    obs_annotations = rr.annotations(res, schema="bg_nimh.daily_csv")
    row_51590_ann = obs_annotations.filter(
        (obs_annotations["station_id"] == "51590") & (obs_annotations["product_id"] == "stage_daily_instantaneous")
    )
    assert row_51590_ann["measured"].to_list() == [False]
    assert row_51590_ann["flow_threshold_code"].to_list() == ["0"]
    assert row_51590_ann["stage_trend_code"].to_list() == ["0"]
    assert row_51590_ann["delta_h_cm"].to_list() == [None]

    # 6. End-to-end rr.fetch isolates a malformed CSV cell on day 24 without dropping day 25 or other station
    csv_24_bad = b"N,H,Q,dH,condition1,condition2\n16850,61,BAD_NUM,1,2,7\n51880,-110,31.000,-2,2,6\n"
    transport_5 = _StubTransport({url_24: csv_24_bad, url_25: csv_25})
    monkeypatch.setattr(discovery, "HttpClient", lambda: transport_5)
    isolated = rr.fetch(
        rr.find(provider="bg_nimh", station=("16850", "51880"), quantity="discharge"),
        start="2026-11-24",
        end="2026-11-25",
        cache="bypass",
        on_issue="ignore",
    )
    assert any(issue.code == "source.unsupported_structure" for issue in isolated.issues)
    assert any(o.status is OutcomeStatus.FAILED and o.station_id == "16850" for o in isolated.outcomes)
    assert isolated.data.filter(isolated.data["station_id"] == "16850")["value"].to_list() == pytest.approx([11.343])
    assert isolated.data.filter(isolated.data["station_id"] == "51880").sort("time")[
        "value"
    ].to_list() == pytest.approx([31.0, 33.678])


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_runtime_series_and_facts_id_match_packaged_catalogue() -> None:
    from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact

    catalogue_dir = Path(__file__).resolve().parents[1] / "src/rivretrieve/_internal/providers/bg_nimh/catalogue"
    artifact = load_packaged_catalogue_artifact(catalogue_dir)
    assert artifact.source_descriptions is not None
    descriptions = {(d.station_id, d.product_id): d for d in artifact.source_descriptions.descriptions}
    assert len(descriptions) == 68 * 2

    specs = {spec.product_id: spec for spec in PRODUCT_SPECS}
    for (station_id, product_id), packaged in descriptions.items():
        runtime = source_series(station_id, specs[product_id])
        assert packaged.series_id == runtime.series_id
        assert tuple(f.facts_id for f in packaged.facts) == (runtime.facts[0].facts_id,)
        facts = runtime.facts[0]
        assert facts.facts_id == stable_id(facts.model_dump_json(exclude={"facts_id"}))


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_bg_nimh_multiday_cache_reuse_and_bundle_roundtrip(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import polars.testing as pl_testing

    from rivretrieve._internal.observations import ReceiptAuthorship

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache-ok"))

    url_24 = f"{BASE_CSV_URL}/WEB_stations_HYDRO20261124.csv"
    url_25 = f"{BASE_CSV_URL}/WEB_stations_HYDRO20261125.csv"
    csv_24 = b"N,H,Q,dH,condition1,condition2\n16850,58,10.297,1,2,7\n"
    csv_25 = b"N,H,Q,dH,condition1,condition2\n16850,61,11.738,3,2,7\n"

    monkeypatch.setattr(discovery, "HttpClient", lambda: _StubTransport({url_24: csv_24, url_25: csv_25}))
    selection = rr.find(
        provider="bg_nimh",
        station="16850",
        quantity="discharge",
        frequency="P1D",
        statistic="instantaneous",
    )
    imported = rr.from_bundle(rr.to_bundle(selection))
    live = rr.fetch(imported, start="2026-11-24", end="2026-11-25", cache="refresh", receipts=True, on_issue="raise")

    reuse_transport = _StubTransport({})
    monkeypatch.setattr(discovery, "HttpClient", lambda: reuse_transport)
    cached = rr.fetch(imported, start="2026-11-24", end="2026-11-25", cache="reuse", receipts=True, on_issue="raise")
    assert reuse_transport.requested_urls == []
    pl_testing.assert_frame_equal(cached.data, live.data)
    assert cached.receipts.entries
    assert all(item.authorship is ReceiptAuthorship.STORE_EXCERPT for item in cached.receipts.entries)

    # Partial malformed CSV on day 24 must NOT be concealed by multi-day cache reuse while valid day 25 stays cached.
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache-partial"))
    malformed_24 = b"N,H,Q,dH,condition1,condition2\n16850,58,bad,1,2,7\n"
    monkeypatch.setattr(discovery, "HttpClient", lambda: _StubTransport({url_24: malformed_24, url_25: csv_25}))
    rr.fetch(imported, start="2026-11-24", end="2026-11-25", cache="refresh", on_issue="ignore")

    day25_only_transport = _StubTransport({})
    monkeypatch.setattr(discovery, "HttpClient", lambda: day25_only_transport)
    day25_cached = rr.fetch(imported, start="2026-11-25", end="2026-11-25", cache="reuse", on_issue="raise")
    assert day25_only_transport.requested_urls == []
    assert day25_cached.data["value"].to_list() == pytest.approx([11.738])

    retry_transport = _StubTransport({url_24: csv_24, url_25: csv_25})
    monkeypatch.setattr(discovery, "HttpClient", lambda: retry_transport)
    recovered = rr.fetch(imported, start="2026-11-24", end="2026-11-25", cache="reuse", on_issue="raise")
    assert url_24 in retry_transport.requested_urls
    assert recovered.data.sort("time")["value"].to_list() == pytest.approx([10.297, 11.738])

    post_recovery_transport = _StubTransport({})
    monkeypatch.setattr(discovery, "HttpClient", lambda: post_recovery_transport)
    post_recovery = rr.fetch(imported, start="2026-11-24", end="2026-11-25", cache="reuse", on_issue="raise")
    assert post_recovery_transport.requested_urls == []
    pl_testing.assert_frame_equal(post_recovery.data, recovered.data)


def test_bg_nimh_csv_error_isolated_as_unsupported_structure() -> None:
    fetch_window = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2026, 11, 25)),
        WindowEndpoint.from_datetime(datetime(2026, 11, 25)),
    )
    oversized = b"N,H,Q,dH,condition1,condition2\n16850," + (b"9" * 140_000) + b",11.738,-4,2,7\n"
    payload = Payload(
        acquisition_id="acq-csv-error",
        content=oversized,
        station_products=(("16850", ProductId("discharge_daily_instantaneous")),),
        source_coordinates=SourceCoordinates(BgNimhDailyCsvRoute("2026-11-25")),
        fetch_window=fetch_window,
        origin=SourceCallOrigin(
            url=f"{BASE_CSV_URL}/WEB_stations_HYDRO20261125.csv",
            request_parameters={},
            status_code=200,
            retrieved_at=datetime(2026, 11, 25, 11, 0, 0, tzinfo=UTC),
            content_type="text/csv",
            source_path=UnknownOriginFact(),
            query=UnknownOriginFact(),
        ),
        prerequisite_calls=(),
    )
    parsed = parse(payload, config())
    assert [o.status for o in parsed.outcomes] == [OutcomeStatus.FAILED]
    assert [i.code for i in parsed.issues] == ["source.unsupported_structure"]


def test_bg_nimh_fetch_does_not_emit_premature_complete_inventory(tmp_path: Path) -> None:
    from dataclasses import dataclass
    from typing import Any

    from rivretrieve._internal.driver import drive
    from rivretrieve._internal.engine import ObservationRequest, RequestedWindow
    from rivretrieve._internal.observations import ReceiptMode
    from rivretrieve._internal.primitives import ProviderId
    from rivretrieve._internal.providers.bg_nimh.fetch import BgNimhRequestPlanner
    from rivretrieve._internal.source_series import InventoryCompleteness
    from rivretrieve._internal.store import StoreRoot
    from tests._planner_helpers import WrappingPlanner
    from tests.test_internal_driver import _provenance

    url_25 = f"{BASE_CSV_URL}/WEB_stations_HYDRO20261125.csv"
    malformed = b"N,H,Q,dH,condition1,condition2\n16850,61,bad,-4,2,7\n"
    captured_inventories: list[Any] = []

    def capture_acq(acq: Any) -> Any:
        captured_inventories.extend(acq.inventories)
        return acq

    @dataclass(frozen=True)
    class _CapturingStages:
        config: Any = config()
        window_declarations: Any = window_declarations()
        request_planner: Any = WrappingPlanner(BgNimhRequestPlanner(), capture_acq)
        parse = staticmethod(parse)
        parse_group = staticmethod(parse_group)

    req = ObservationRequest(
        provider_id=ProviderId("bg_nimh"),
        stations=("16850",),
        products=(ProductId("discharge_daily_instantaneous"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 11, 25)),
            WindowEndpoint.from_datetime(datetime(2026, 11, 25)),
        ),
    )
    res = drive(
        req,
        _CapturingStages(),
        provenance=_provenance(req),
        receipts=ReceiptMode.OMIT,
        transport=_StubTransport({url_25: malformed}),
        cache="bypass",
        store=StoreRoot(tmp_path / "store-bg-no-premature"),
    )
    assert [inv for inv in captured_inventories if inv.completeness is InventoryCompleteness.COMPLETE] == []
    assert [inv for inv in res.inventories if inv.completeness is InventoryCompleteness.COMPLETE] == []
    assert [o.status for o in res.outcomes] == [OutcomeStatus.FAILED]
    assert [i.code for i in res.issues] == ["source.unsupported_structure"]

    valid_csv = b"N,H,Q,dH,condition1,condition2\n16850,61,11.738,-4,2,7\n"
    captured_inventories.clear()
    valid_res = drive(
        req,
        _CapturingStages(),
        provenance=_provenance(req),
        receipts=ReceiptMode.OMIT,
        transport=_StubTransport({url_25: valid_csv}),
        cache="bypass",
        store=StoreRoot(tmp_path / "store-bg-single-complete"),
    )
    assert [inv for inv in captured_inventories if inv.completeness is InventoryCompleteness.COMPLETE] == []
    assert len([inv for inv in valid_res.inventories if inv.completeness is InventoryCompleteness.COMPLETE]) == 1
