"""Unit and contract tests for Italy (Tuscany) SIR (``it_sir``) Step 4 retrieval behavior."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    ObservationRequest,
    Payload,
    ProductWindowDeclarations,
    ProviderConfig,
    RequestedWindow,
    SourceCallOrigin,
    StopConvention,
    Unit,
    UnknownOriginFact,
    UnknownTemporalSupport,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.observations import ObservationProvenance, ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.it_sir.annotations import IT_SIR_QUALITY_SCHEMA
from rivretrieve._internal.providers.it_sir.series import source_series
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    OutcomeStatus,
    SeriesScope,
    SeriesWindow,
    TimeAxis,
)
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import HttpMethod

BASE_URL = "https://www.sir.toscana.it/archivio/download.php"


def _make_csv(
    *,
    station_name: str,
    station_code: str,
    col_header: str,
    rows: list[str],
) -> bytes:
    preamble = [
        f'"Stazione";"{station_name}"',
        f'"Codice";"{station_code}"',
        '"Comune";"Carrara"',
        '"Provincia";"MS"',
        '"GB [m]";"E";1588323;"N";4881587',
        '"WGS84 [°]";"Lat";44.082;"Lon";10.103',
        '"Quota [m]";108,00',
        "",
        ";;;ATTENZIONE i dati sono nel fomato csv ed utilizzano",
        ';;;come separatore di colonna il "punto e virgola" e',
        ';;;come separatore decimale la "virgola"',
        ";;;verificare le proprie impostazioni internazionali per una corretta visulizzazione.",
        ";;;Il valore contrassegnato con N corrisponde al dato non validato",
        ";;;Il valore contrassegnato con R corrisponde al dato ricostruito",
        ";;;Il valore contrassegnato con I corrisponde al dato incerto",
        ";;;Il valore contrassegnato con @ corrisponde al dato mancante",
        ";;;Il valore contrassegnato con V corrisponde al dato validato",
        ";;;Il valore contrassegnato con P corrisponde al dato prevalidato soggetto ad eventuali modifiche",
        ";;;La metodologia di validazione adottata e disponibile all indirizzo",
        ";;;http://www.sir.toscana.it/criteri-validazione",
        f'"gg/mm/aaaa";"{col_header}";"Tipo Dato"',
    ]
    return ("\r\n".join(preamble + rows) + "\r\n").encode("utf-8")


def _envelope(url: str, content: bytes, *, status_code: int = 200, content_type: str = "text/csv; charset=UTF-8"):
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            url,
            None,
            ordinary_headers={"Accept": "text/csv, text/plain;q=0.9, */*;q=0.1", "User-Agent": "RivRetrieve"},
        ),
        content=content,
        status_code=status_code,
        retrieved_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
        content_type=content_type,
    )


def test_config_window_declarations_and_station_id_validation() -> None:
    from rivretrieve._internal.providers.it_sir.config import (
        SERVICE_ID,
        ItSirRouteCoordinates,
        config,
        validate_station_id,
        window_declarations,
    )

    assert SERVICE_ID == "it_sir.portal"
    cfg = config()
    assert cfg.zone == ZoneValue("unknown")
    assert cfg.cache is None
    assert set(cfg.products) == {
        ProductId("discharge_daily"),
        ProductId("stage_daily"),
        ProductId("stage_daily_historical"),
    }
    assert cfg.products[ProductId("discharge_daily")].unit is Unit.M3_S
    assert cfg.products[ProductId("stage_daily")].unit is Unit.M
    assert cfg.products[ProductId("stage_daily_historical")].unit is Unit.M
    for prod_cfg in cfg.products.values():
        assert isinstance(prod_cfg.semantics, UnknownTemporalSupport)

    wins = window_declarations()
    assert set(wins.products) == set(cfg.products)
    for decl in wins.products.values():
        assert decl.granularity == WindowGranularity("none")
        assert decl.rendering is WindowRenderingVocabulary.NONE
        assert decl.stop_convention is StopConvention.INCLUSIVE
        assert decl.fetch_padding == timedelta(0)

    assert validate_station_id("TOS01004005") == "TOS01004005"
    for bad in ("", "TOS1234", "tos01004005", "TOS01004005 ", "ABC01004005", "TOS010040050", "TOS٠١٠٠٤٠٠٥"):
        with pytest.raises(FatalContractError):
            validate_station_id(bad)

    with pytest.raises(FatalContractError):
        ItSirRouteCoordinates(product_id="discharge_daily", native_id="idro_l")


def test_planner_url_and_no_http500_coercion() -> None:
    from rivretrieve._internal.providers.it_sir.config import SERVICE_ID, config
    from rivretrieve._internal.providers.it_sir.fetch import ItSirRequestPlanner, observation_csv_url
    from rivretrieve._internal.request_planning import ConsumerNeed

    assert observation_csv_url("TOS01004005", "idro_p") == f"{BASE_URL}?IDST=idro_p&IDS=TOS01004005"
    planner = ItSirRequestPlanner()
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2024, 1, 10)),
    )
    need = ConsumerNeed(
        station="TOS01004005",
        product=ProductId("discharge_daily"),
        scope=SeriesScope(provider_ids=("it_sir",), station_ids=("TOS01004005",), product_ids=("discharge_daily",)),
        known_series=(source_series("TOS01004005", "discharge_daily"),),
        interval=RequestedInterval(datetime(2024, 1, 1), datetime(2024, 1, 10)),
        window=SeriesWindow(start=datetime(2024, 1, 1), end=datetime(2024, 1, 10), axis=TimeAxis.NATIVE),
        fetch_window=fw,
        rendered=(),
    )
    assert planner.plan_lookups((need,), config()) == ()
    plan = planner.plan_observations((need,), {}, config())
    assert len(plan.requests) == 1
    req = plan.requests[0]
    assert req.service_id == SERVICE_ID
    assert req.request.method is HttpMethod.GET
    assert req.request.url == f"{BASE_URL}?IDST=idro_p&IDS=TOS01004005"
    assert req.response_meanings is None
    assert len(req.failure_targets) == 1
    assert req.failure_targets[0].series_id == source_series("TOS01004005", "discharge_daily").series_id

    with pytest.raises(FatalContractError):
        observation_csv_url("TOS01004005", "invalid_idst")

    from rivretrieve._internal.engine import RenderedWindow

    bad_need = ConsumerNeed(
        station="TOS01004005",
        product=ProductId("discharge_daily"),
        scope=need.scope,
        known_series=need.known_series,
        interval=need.interval,
        window=need.window,
        fetch_window=fw,
        rendered=(RenderedWindow(start="2024-01-01", stop="2024-01-10"),),
    )
    with pytest.raises(FatalContractError):
        planner.plan_observations((bad_need,), {}, config())


def test_driver_clipping_anomalous_at_legacy_a_blank_flag_and_post_tail(tmp_path) -> None:
    from rivretrieve._internal.providers.it_sir.config import config as it_sir_config
    from rivretrieve._internal.providers.it_sir.config import window_declarations as it_sir_windows
    from rivretrieve._internal.providers.it_sir.fetch import ItSirRequestPlanner
    from rivretrieve._internal.providers.it_sir.parse import parse as it_sir_parse

    class _Stages:
        config: ProviderConfig = it_sir_config()
        window_declarations: ProductWindowDeclarations = it_sir_windows()
        request_planner = ItSirRequestPlanner()
        parse = staticmethod(it_sir_parse)

    # Populated CSV spanning 2006-01-01 to 2006-01-06 + discontinuous gap to 2022-01-01 with:
    # - V measured, blank-flag measured, ;;@ missing, value;@ anomalous, ;;A legacy, P measured
    csv_bytes = _make_csv(
        station_name="Carrara",
        station_code="TOS01004005",
        col_header="Portata [mc/s]",
        rows=[
            "01/01/2006;1,055;V",
            "02/01/2006;0,473;",
            "03/01/2006;;@",
            "04/01/2006;21,496;@",
            "05/01/2006;;A",
            "06/01/2006;2,500;P",
            "01/01/2022;3,100;V",
        ],
    )
    url = f"{BASE_URL}?IDST=idro_p&IDS=TOS01004005"

    # Request 2006-01-02..2022-01-03 -> clipped rows (02, 06, 2022-01-01), post-tail UNRESOLVED (2022-01-02..03)
    req = ObservationRequest(
        provider_id=ProviderId("it_sir"),
        stations=("TOS01004005",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2006, 1, 2)),
            WindowEndpoint.from_datetime(datetime(2022, 1, 3)),
        ),
        known_series=(source_series("TOS01004005", "discharge_daily"),),
        scope=SeriesScope(provider_ids=("it_sir",), station_ids=("TOS01004005",), product_ids=("discharge_daily",)),
    )
    res = drive(
        req,
        _Stages(),
        provenance=ObservationProvenance(source="it_sir", provider_id=ProviderId("it_sir")),
        transport=ReplayTransport((_envelope(url, csv_bytes),)),
        cache="bypass",
        store=StoreRoot(tmp_path / "run1"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res.issues == ()
    assert res.canonical_rows["time"].to_list() == [
        datetime(2006, 1, 2),
        datetime(2006, 1, 6),
        datetime(2022, 1, 1),
    ]
    assert res.canonical_rows["value"].to_list() == pytest.approx([0.473, 2.5, 3.1])
    assert res.canonical_rows["unit"].to_list() == ["m3/s", "m3/s", "m3/s"]
    assert res.canonical_rows["source_unit"].to_list() == ["mc/s", "mc/s", "mc/s"]
    assert res.canonical_rows["time_zone"].to_list() == ["unknown", "unknown", "unknown"]
    assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS, OutcomeStatus.UNRESOLVED]
    assert [i.completeness for i in res.inventories] == [InventoryCompleteness.COMPLETE]

    ann = res.annotations.observation_tables[IT_SIR_QUALITY_SCHEMA.schema_id]
    assert ann.rows["time"].to_list() == [
        datetime(2006, 1, 2),
        datetime(2006, 1, 3),
        datetime(2006, 1, 4),
        datetime(2006, 1, 5),
        datetime(2006, 1, 6),
        datetime(2022, 1, 1),
    ]
    assert ann.rows["measured"].to_list() == [True, False, False, False, True, True]
    assert ann.rows["tipo_dato"].to_list() == [None, "@", "@", "A", "P", "V"]

    # Discontinuous internal gap window (2010-01-01..2015-12-31) -> EMPTY + COMPLETE + empty annotations
    req_gap = ObservationRequest(
        provider_id=ProviderId("it_sir"),
        stations=("TOS01004005",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2010, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2015, 12, 31)),
        ),
        known_series=(source_series("TOS01004005", "discharge_daily"),),
        scope=SeriesScope(provider_ids=("it_sir",), station_ids=("TOS01004005",), product_ids=("discharge_daily",)),
    )
    res_gap = drive(
        req_gap,
        _Stages(),
        provenance=ObservationProvenance(source="it_sir", provider_id=ProviderId("it_sir")),
        transport=ReplayTransport((_envelope(url, csv_bytes),)),
        cache="bypass",
        store=StoreRoot(tmp_path / "run_gap"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_gap.canonical_rows.is_empty()
    assert [o.status for o in res_gap.outcomes] == [OutcomeStatus.EMPTY]
    assert [i.completeness for i in res_gap.inventories] == [InventoryCompleteness.COMPLETE]
    assert res_gap.annotations.observation_tables == {}

    # Unmeasured-only window (2006-01-03..2006-01-05) -> EMPTY + COMPLETE + 3 unmeasured slots
    req_unm = ObservationRequest(
        provider_id=ProviderId("it_sir"),
        stations=("TOS01004005",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2006, 1, 3)),
            WindowEndpoint.from_datetime(datetime(2006, 1, 5)),
        ),
        known_series=(source_series("TOS01004005", "discharge_daily"),),
        scope=SeriesScope(provider_ids=("it_sir",), station_ids=("TOS01004005",), product_ids=("discharge_daily",)),
    )
    res_unm = drive(
        req_unm,
        _Stages(),
        provenance=ObservationProvenance(source="it_sir", provider_id=ProviderId("it_sir")),
        transport=ReplayTransport((_envelope(url, csv_bytes),)),
        cache="bypass",
        store=StoreRoot(tmp_path / "run_unm"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_unm.canonical_rows.is_empty()
    assert [o.status for o in res_unm.outcomes] == [OutcomeStatus.EMPTY]
    assert [i.completeness for i in res_unm.inventories] == [InventoryCompleteness.COMPLETE]
    ann_unm = res_unm.annotations.observation_tables[IT_SIR_QUALITY_SCHEMA.schema_id]
    assert ann_unm.rows["measured"].to_list() == [False, False, False]
    assert ann_unm.rows["tipo_dato"].to_list() == ["@", "@", "A"]

    # Entirely post-tail window (2022-02-01..2022-02-05) -> UNRESOLVED + INCOMPLETE, empty annotations
    req_post = ObservationRequest(
        provider_id=ProviderId("it_sir"),
        stations=("TOS01004005",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2022, 2, 1)),
            WindowEndpoint.from_datetime(datetime(2022, 2, 5)),
        ),
        known_series=(source_series("TOS01004005", "discharge_daily"),),
        scope=SeriesScope(provider_ids=("it_sir",), station_ids=("TOS01004005",), product_ids=("discharge_daily",)),
    )
    res_post = drive(
        req_post,
        _Stages(),
        provenance=ObservationProvenance(source="it_sir", provider_id=ProviderId("it_sir")),
        transport=ReplayTransport((_envelope(url, csv_bytes),)),
        cache="bypass",
        store=StoreRoot(tmp_path / "run_post"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_post.canonical_rows.is_empty()
    assert [o.status for o in res_post.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert [i.completeness for i in res_post.inventories] == [InventoryCompleteness.INCOMPLETE]
    assert res_post.annotations.observation_tables == {}


def test_header_only_unresolved_http500_isolation_and_structural_failures(tmp_path) -> None:
    from rivretrieve._internal.providers.it_sir.config import config as it_sir_config
    from rivretrieve._internal.providers.it_sir.config import window_declarations as it_sir_windows
    from rivretrieve._internal.providers.it_sir.fetch import ItSirRequestPlanner
    from rivretrieve._internal.providers.it_sir.parse import parse as it_sir_parse

    class _Stages:
        config: ProviderConfig = it_sir_config()
        window_declarations: ProductWindowDeclarations = it_sir_windows()
        request_planner = ItSirRequestPlanner()
        parse = staticmethod(it_sir_parse)

    # 1. Both blank-preamble and populated-preamble 0-row CSVs -> UNRESOLVED + INCOMPLETE
    for station_name, station_code, expected_kind in (
        ("", "TOS10005950", "blank-preamble"),
        ("Seravezza 2", "TOS02004029", "populated-preamble"),
    ):
        csv_empty = _make_csv(
            station_name=station_name,
            station_code=station_code,
            col_header="Livello [m]",
            rows=[],
        )
        req = ObservationRequest(
            provider_id=ProviderId("it_sir"),
            stations=(station_code,),
            products=(ProductId("stage_daily"),),
            window=RequestedWindow(
                WindowEndpoint.from_datetime(datetime(2020, 1, 1)),
                WindowEndpoint.from_datetime(datetime(2020, 1, 5)),
            ),
            known_series=(source_series(station_code, "stage_daily"),),
            scope=SeriesScope(provider_ids=("it_sir",), station_ids=(station_code,), product_ids=("stage_daily",)),
        )
        res = drive(
            req,
            _Stages(),
            provenance=ObservationProvenance(source="it_sir", provider_id=ProviderId("it_sir")),
            transport=ReplayTransport((_envelope(f"{BASE_URL}?IDST=idro_l&IDS={station_code}", csv_empty),)),
            cache="bypass",
            store=StoreRoot(tmp_path / f"hdr_{station_code}"),
            receipts=ReceiptMode.INCLUDE,
        )
        assert res.canonical_rows.is_empty()
        assert [o.status for o in res.outcomes] == [OutcomeStatus.UNRESOLVED]
        assert expected_kind in (res.outcomes[0].reason or "")
        assert [i.completeness for i in res.inventories] == [InventoryCompleteness.INCOMPLETE]

    # 2. HTTP 500 stays FAILED and stays isolated from sibling station success
    ok_csv = _make_csv(
        station_name="Carrara",
        station_code="TOS01004005",
        col_header="Livello [m]",
        rows=["01/01/2020;-0,01;V"],
    )
    req_mix = ObservationRequest(
        provider_id=ProviderId("it_sir"),
        stations=("TOS01004005", "TOS99999999"),
        products=(ProductId("stage_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2020, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2020, 1, 1)),
        ),
        known_series=(
            source_series("TOS01004005", "stage_daily"),
            source_series("TOS99999999", "stage_daily"),
        ),
        scope=SeriesScope(
            provider_ids=("it_sir",),
            station_ids=("TOS01004005", "TOS99999999"),
            product_ids=("stage_daily",),
        ),
    )
    res_mix = drive(
        req_mix,
        _Stages(),
        provenance=ObservationProvenance(source="it_sir", provider_id=ProviderId("it_sir")),
        transport=ReplayTransport(
            (
                _envelope(f"{BASE_URL}?IDST=idro_l&IDS=TOS01004005", ok_csv),
                _envelope(
                    f"{BASE_URL}?IDST=idro_l&IDS=TOS99999999",
                    b"",
                    status_code=500,
                    content_type="text/html; charset=utf-8",
                ),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "mix500"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_mix.canonical_rows["value"].to_list() == pytest.approx([-0.01])
    statuses = {o.station_id: o.status for o in res_mix.outcomes}
    assert statuses == {"TOS01004005": OutcomeStatus.SUCCESS, "TOS99999999": OutcomeStatus.FAILED}

    # 3. Structural failure cases -> FAILED + source.unsupported_structure
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2020, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2020, 1, 5)),
    )
    bad_payloads = [
        b"",  # 0-byte body (invalid IDST)
        b"\xff\xfeinvalid utf8",  # invalid UTF-8
        _make_csv(station_name="X", station_code="TOS99999999", col_header="Livello [m]", rows=["01/01/2020;1,0;V"]),
        _make_csv(station_name="X", station_code="TOS01004005", col_header="Portata [mc/s]", rows=["01/01/2020;1,0;V"]),
        _make_csv(station_name="X", station_code="TOS01004005", col_header="Livello [m]", rows=["1/1/2020;1,0;V"]),
        _make_csv(
            station_name="X",
            station_code="TOS01004005",
            col_header="Livello [m]",
            rows=["01/01/2020;1,0;V", "01/01/2020;1,1;V"],  # duplicate date
        ),
        _make_csv(
            station_name="X",
            station_code="TOS01004005",
            col_header="Livello [m]",
            rows=["02/01/2020;1,0;V", "01/01/2020;1,1;V"],  # out of order
        ),
        _make_csv(station_name="X", station_code="TOS01004005", col_header="Livello [m]", rows=["01/01/2020;bad;V"]),
        _make_csv(station_name="X", station_code="TOS01004005", col_header="Livello [m]", rows=["01/01/2020;NaN;V"]),
        _make_csv(station_name="X", station_code="TOS01004005", col_header="Livello [m]", rows=["01/01/2020;inf;V"]),
        _make_csv(station_name="X", station_code="TOS01004005", col_header="Livello [m]", rows=["01/01/2020;-inf;V"]),
        _make_csv(station_name="X", station_code="TOS01004005", col_header="Livello [m]", rows=["29/02/2021;1,0;V"]),
        _make_csv(station_name="X", station_code="TOS01004005", col_header="Livello [m]", rows=[";;"]),
        _make_csv(station_name="X", station_code="TOS01004005", col_header="Livello [m]", rows=["01/01/2020;1,0"]),
        _make_csv(
            station_name="X", station_code="TOS01004005", col_header="Livello [m]", rows=["01/01/2020;1,0;V;extra"]
        ),
    ]
    for content in bad_payloads:
        payload = Payload(
            source_coordinates=it_sir_config().products[ProductId("stage_daily")].coordinates,
            station_products=(("TOS01004005", ProductId("stage_daily")),),
            fetch_window=fw,
            content=content,
            origin=SourceCallOrigin(
                url=f"{BASE_URL}?IDST=idro_l&IDS=TOS01004005",
                request_parameters={},
                status_code=200,
                retrieved_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
                content_type="text/csv; charset=UTF-8",
                source_path=UnknownOriginFact(),
                query=UnknownOriginFact(),
            ),
            prerequisite_calls=(),
        )
        parsed = it_sir_parse(payload, it_sir_config())
        assert [o.status for o in parsed.outcomes] == [OutcomeStatus.FAILED]
        assert [i.code for i in parsed.issues] == ["source.unsupported_structure"]
