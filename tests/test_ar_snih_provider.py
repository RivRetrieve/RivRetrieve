"""Focused source-independent tests for Argentina SSRH SNIH (``ar_snih``)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

import rivretrieve as rr
from rivretrieve._internal.catalogues.native import RetrievedAt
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
from rivretrieve._internal.providers.ar_snih.annotations import (
    AR_SNIH_OBSERVATION_SCHEMA,
    AR_SNIH_SERIES_SCHEMA,
    CALIFICADOR_LABELS,
)
from rivretrieve._internal.providers.ar_snih.config import ArSnihSourceCoordinates, config, window_declarations
from rivretrieve._internal.providers.ar_snih.declaration import _load_station_routing, declaration
from rivretrieve._internal.providers.ar_snih.fetch import (
    HISTORICAL_URL,
    SERVICE_ID,
    TELEMETRY_URL,
    ArSnihRequestCoordinates,
    ArSnihRequestPlanner,
    StationRouting,
)
from rivretrieve._internal.providers.ar_snih.generate_catalogue import (
    ACTIVE_BAJA_DATE,
    ACTIVE_BAJA_SENTINEL,
    build_station_products,
    build_station_routing_json,
    build_stations,
    station_native_table,
)
from rivretrieve._internal.providers.ar_snih.origins import STATION_METADATA_FIELDS
from rivretrieve._internal.providers.ar_snih.parse import parse, parse_dotnet_date_ms
from rivretrieve._internal.providers.ar_snih.series import (
    NO_DATA_MIN,
    PRODUCT_SPECS,
    SPECS_BY_PRODUCT_ID,
    VALIDATED_NETWORK_IDS,
    physical_facts,
    source_series,
    validate_station_id,
)
from rivretrieve._internal.providers.ar_snih.station_metadata import project_station_metadata
from rivretrieve._internal.source_series import ClippingAxis, OutcomeStatus, stable_id
from rivretrieve._internal.transport import HttpMethod, ReplaySafety
from rivretrieve._internal.window_planning import plan_windows


def _make_payload(
    *,
    station: str,
    product_id: str,
    start: str,
    end: str,
    content: bytes,
    red_id: int = 1,
) -> Payload:
    spec = SPECS_BY_PRODUCT_ID[product_id]
    bounds = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime.fromisoformat(start)),
        WindowEndpoint.from_datetime(datetime.fromisoformat(end)),
    )
    coords = ArSnihRequestCoordinates(
        product_id=spec.product_id,
        codigo=spec.codigo,
        route=spec.route,
        validados=(red_id in VALIDATED_NETWORK_IDS) if spec.route == "historical" else None,
        red_id=red_id,
        red_name="Red Hidrológica Nacional" if red_id == 1 else "INA",
        mes_hidrologico=9,
    )
    url = HISTORICAL_URL if spec.route == "historical" else TELEMETRY_URL
    return Payload(
        source_coordinates=SourceCoordinates(coords),
        station_products=((station, ProductId(product_id)),),
        fetch_window=bounds,
        content=content,
        origin=SourceCallOrigin(
            url=url,
            request_parameters={},
            status_code=200,
            retrieved_at=datetime(2026, 12, 18, 9, 0, tzinfo=UTC),
            content_type="application/json; charset=utf-8",
            source_path=UnknownOriginFact(),
            query=UnknownOriginFact(),
            attempts=1,
            acquisition_id="test-acq",
        ),
        prerequisite_calls=(),
    )


def _ms(iso: str) -> str:
    dt = datetime.fromisoformat(iso).replace(tzinfo=UTC)
    return f"/Date({int(round((dt - datetime(1970, 1, 1, tzinfo=UTC)).total_seconds() * 1000))})/"


def test_declaration_imports_lazily_in_fresh_process() -> None:
    code = (
        "import sys; "
        "from rivretrieve._internal.providers.ar_snih import declaration; "
        "loaded = [m for m in ('fetch','parse','config','series') "
        "if f'rivretrieve._internal.providers.ar_snih.{m}' in sys.modules]; "
        "assert not loaded, loaded; "
        "assert declaration.declaration.required_credentials == ()"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


def test_product_specs_and_physical_facts() -> None:
    assert len(PRODUCT_SPECS) == 9
    assert set(VALIDATED_NETWORK_IDS) == {1, 21, 22}
    assert NO_DATA_MIN == -998.999
    assert AR_SNIH_OBSERVATION_SCHEMA.schema_id == "ar_snih.historical"
    assert AR_SNIH_SERIES_SCHEMA.schema_id == "ar_snih.series"
    assert CALIFICADOR_LABELS["S"] == "Río Seco"
    for spec in PRODUCT_SPECS:
        facts = physical_facts(spec)
        assert facts.facts_id == stable_id(facts.model_dump_json(exclude={"facts_id"}))
        assert facts.time_zone.value == "UTC"
        assert facts.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
        assert facts.day_definition.value is None
        assert facts.vertical_datum.value is None
        if spec.quantity == "stage":
            assert facts.vertical_reference.value == "gauge_zero"
        else:
            assert facts.vertical_reference.value is None
        ss = source_series("10604", spec)
        assert ss.variant == spec.variant
        assert ss.identity.published_id == f"10604/{spec.variant}"


@pytest.mark.parametrize("bad", ["", "0", "-1", "010604", "10604a", "10.5"])
def test_validate_station_id_rejects_non_canonical(bad: str) -> None:
    with pytest.raises(FatalContractError):
        validate_station_id(bad)


def test_source_coordinates_rejects_mismatch() -> None:
    with pytest.raises(ValueError, match="codigo"):
        ArSnihSourceCoordinates("stage", 101, "historical")
    with pytest.raises(ValueError, match="route"):
        ArSnihSourceCoordinates("stage", 1, "telemetry")


def test_parse_dotnet_date_ms_pre_and_post_epoch() -> None:
    assert parse_dotnet_date_ms("/Date(0)/") == datetime(1970, 1, 1, 0, 0)
    assert parse_dotnet_date_ms(_ms("1905-01-01T12:00:00")) == datetime(1905, 1, 1, 12, 0)
    assert parse_dotnet_date_ms(_ms("2026-12-10T03:00:00")) == datetime(2026, 12, 10, 3, 0)
    with pytest.raises(Exception, match="FechaHora"):
        parse_dotnet_date_ms("2026-12-10")


def test_window_planning_iso_instant_seamless_chunks() -> None:
    wins = window_declarations()
    bounds = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2024, 1, 1, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 5, 23, 59, 59, 999999)),
    )
    rendered = plan_windows(bounds, wins.products[ProductId("stage")])
    assert len(rendered) == 2
    assert rendered[0].start == "2024-01-01T00:00:00.000Z"
    assert rendered[0].stop == "2024-12-30T23:59:59.999Z"
    assert rendered[1].start == "2024-12-31T00:00:00.000Z"
    assert rendered[1].stop == "2025-01-05T23:59:59.999Z"


def test_planner_validados_and_post_request() -> None:
    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.request_planning import ConsumerNeed
    from rivretrieve._internal.source_series import ScopeState, SeriesScope, SeriesWindow

    cfg = config()
    wins = window_declarations()
    planner = ArSnihRequestPlanner(
        station_routing={
            "13050": StationRouting(1, "Red Hidrológica Nacional", 9),
            "60149": StationRouting(6, "INA", 9),
            "210001": StationRouting(21, "COREBE", 9),
        }
    )
    dt_start = datetime(2024, 1, 1, 0, 0)
    dt_end = datetime(2024, 1, 2, 23, 59, 59, 999999)
    bounds = _make_fetch_window(
        WindowEndpoint.from_datetime(dt_start),
        WindowEndpoint.from_datetime(dt_end),
    )
    needs = tuple(
        ConsumerNeed(
            station=stn,
            product=ProductId(pid),
            scope=SeriesScope(state=ScopeState.ACTIVE),
            known_series=(),
            interval=RequestedInterval(dt_start, dt_end),
            window=SeriesWindow(start=dt_start, end=dt_end),
            fetch_window=bounds,
            rendered=plan_windows(bounds, wins.products[ProductId(pid)]),
        )
        for stn, pid in (("13050", "stage"), ("60149", "stage"), ("210001", "stage"), ("13050", "stage_telemetry_raw"))
    )
    assert planner.plan_lookups(needs, cfg) == ()
    plan = planner.plan_observations(needs, {}, cfg)
    assert len(plan.requests) == 4
    bodies = [json.loads(r.request.body.decode()) for r in plan.requests]  # type: ignore[union-attr]
    assert [b.get("validados") for b in bodies] == [True, False, True, None]
    assert plan.requests[0].request.method is HttpMethod.POST
    assert plan.requests[0].request.replay_safety is ReplaySafety.SAFE
    assert plan.requests[0].service_id == SERVICE_ID


def test_parse_historical_gap_marker_flagged_slot_and_duplicate() -> None:
    cfg = config()
    body = json.dumps(
        {
            "d": {
                "RespuestaOK": "True",
                "MsgErr": "",
                "Mediciones": [
                    {"FechaHora": _ms("2024-01-01T03:00:00"), "Medicion": -0.15, "Calificador": " ", "Validado": True},
                    # Duplicate timestamp -> keep first, emit info issue
                    {"FechaHora": _ms("2024-01-01T03:00:00"), "Medicion": 9.99, "Calificador": "", "Validado": True},
                    # Unflagged sentinel -> omit from rows and slot annotations
                    {"FechaHora": _ms("2024-01-02T03:00:00"), "Medicion": -999.0, "Calificador": "", "Validado": True},
                    # Flagged sentinel -> omit from rows, keep unmeasured slot annotation
                    {
                        "FechaHora": _ms("2024-01-03T03:00:00"),
                        "Medicion": -999.0,
                        "Calificador": "S",
                        "Validado": False,
                    },
                    # Flagged measured -> keep in rows and slot annotations
                    {"FechaHora": _ms("2024-01-04T03:00:00"), "Medicion": 1.25, "Calificador": "D", "Validado": False},
                ],
            }
        }
    ).encode()
    res = parse(
        _make_payload(
            station="13050", product_id="stage", start="2024-01-01T00:00:00", end="2024-01-05T00:00:00", content=body
        ),
        cfg,
    )
    assert res.rows["value"].to_list() == pytest.approx([-0.15, 1.25])
    assert res.rows["time_zone"].to_list() == ["+00:00", "+00:00"]
    codes = {i.code for i in res.issues}
    assert codes == {"source.gap_marker", "source.duplicate_timestamp"}
    obs = res.annotations.observation_tables["ar_snih.historical"].rows.sort("time")
    assert obs.height == 3
    assert obs["measured"].to_list() == [True, False, True]
    assert obs["calificador"].to_list() == ["", "S", "D"]
    assert obs["validado"].to_list() == [True, False, False]


def test_parse_telemetry_and_error_envelopes() -> None:
    cfg = config()
    ur_body = json.dumps(
        {
            "d": {
                "RespuestaOK": True,
                "MsgErr": "",
                "Mediciones": [
                    {
                        "FechaHora": _ms("2026-12-10T03:00:00"),
                        "Mediciones": [
                            {"Codigo": 500, "Valor": 22.0},
                            {"Codigo": 1, "Valor": 4.5},
                        ],
                    },
                    {
                        "FechaHora": _ms("2026-12-10T04:00:00"),
                        "Mediciones": [{"Codigo": 1, "Valor": -999.0}],
                    },
                ],
            }
        }
    ).encode()
    res = parse(
        _make_payload(
            station="13050",
            product_id="stage_telemetry_raw",
            start="2026-12-10T00:00:00",
            end="2026-12-10T23:59:59",
            content=ur_body,
        ),
        cfg,
    )
    assert res.rows["value"].to_list() == pytest.approx([4.5])
    assert {i.code for i in res.issues} == {"source.gap_marker"}
    assert "ar_snih.historical" not in res.annotations.observation_tables

    rejected = parse(
        _make_payload(
            station="13050",
            product_id="stage",
            start="2026-01-01T00:00:00",
            end="2026-01-02T00:00:00",
            content=b'{"d":{"RespuestaOK":"False","MsgErr":"Backend error","Mediciones":[]}}',
        ),
        cfg,
    )
    assert rejected.outcomes[0].status is OutcomeStatus.FAILED
    assert rejected.issues[0].code == "source.request_rejected"

    bad_json = parse(
        _make_payload(
            station="13050",
            product_id="stage",
            start="2026-01-01T00:00:00",
            end="2026-01-02T00:00:00",
            content=b"not-json",
        ),
        cfg,
    )
    assert bad_json.outcomes[0].status is OutcomeStatus.FAILED
    assert bad_json.issues[0].code == "source.unsupported_structure"


def test_parse_telemetry_ignores_boolean_codigo() -> None:
    cfg = config()
    ur_body = json.dumps(
        {
            "d": {
                "RespuestaOK": True,
                "MsgErr": "",
                "Mediciones": [
                    {
                        "FechaHora": _ms("2026-12-10T03:00:00"),
                        "Mediciones": [
                            {"Codigo": True, "Valor": 99.0},
                            {"Codigo": 1, "Valor": 4.25},
                        ],
                    }
                ],
            }
        }
    ).encode()
    res = parse(
        _make_payload(
            station="13050",
            product_id="stage_telemetry_raw",
            start="2026-12-10T00:00:00",
            end="2026-12-10T23:59:59",
            content=ur_body,
        ),
        cfg,
    )
    assert res.rows["value"].to_list() == pytest.approx([4.25])


def test_parse_empty_future_window_is_unresolved_while_past_is_empty() -> None:
    cfg = config()
    empty_body = b'{"d":{"RespuestaOK":"True","MsgErr":"","Mediciones":[]}}'
    # _make_payload uses retrieved_at = 2026-12-18T09:00:00Z
    past = parse(
        _make_payload(
            station="13050",
            product_id="discharge_daily_mean",
            start="2026-12-01T00:00:00",
            end="2026-12-05T23:59:59.999999",
            content=empty_body,
        ),
        cfg,
    )
    assert past.outcomes[0].status is OutcomeStatus.EMPTY

    future = parse(
        _make_payload(
            station="13050",
            product_id="discharge_daily_mean",
            start="2026-12-01T00:00:00",
            end="2027-01-07T23:59:59.999999",
            content=empty_body,
        ),
        cfg,
    )
    assert future.outcomes[0].status is OutcomeStatus.UNRESOLVED


def test_station_native_table_filters_stubs_negates_coords_and_preserves_verbatim_metadata() -> None:
    from rivretrieve._internal.catalogues.station_metadata import validate_station_metadata_fields

    redes = json.dumps({"d": [{"Codigo": 1, "Descripcion": "RHN"}, {"Codigo": 99, "Descripcion": "Stub"}]}).encode()
    sistemas = json.dumps(
        {
            "d": [
                {"Codigo": 1, "Descripcion": "Sistema Río de la Plata"},
                {"Codigo": 2, "Descripcion": "Sistema Río Uruguay"},
            ]
        }
    ).encode()
    cuencas = json.dumps({"d": [{"Codigo": 2, "Nombre": "Cuenca A"}]}).encode()
    filtros_js = (
        b'listaProvincias.push({ Codigo: 10, Nombre: "R\\u00EDo Negro" });\n'
        b'listaProvincias.push({ Codigo: 13, Nombre: "Buenos Aires" });\n'
    )
    asoc = json.dumps(
        {
            "d": [
                {"Estacion": 10604, "Codigo": 1},
                {"Estacion": 10604, "Codigo": 101},
                {"Estacion": 11499, "Codigo": 206},
                {"Estacion": 19999, "Codigo": 999},
                {"Estacion": 88888, "Codigo": 1},
            ]
        }
    ).encode()
    est = json.dumps(
        {
            "d": [
                {
                    "Codigo": 10604,
                    "Red": 99,
                    "Descripcion": "Ghost",
                    "Rio": "NA",
                    "Provincia": 10,
                    "Sistema": 1,
                    "Cuenca": 1,
                    "Subcuenca": "",
                    "AfluenteDe": "",
                    "Departamento": "",
                    "Poblado": "",
                    "Lugar": "Ghost",
                    "Tipo": "H",
                    "Transmision": "T",
                    "Alta": "/Date(415594800000)/",
                    "Baja": ACTIVE_BAJA_SENTINEL,
                    "MesHidrologico": 9,
                    "Latitud": 25.0,
                    "Longitud": 65.0,
                    "Area": -999,
                    "Cota": -999,
                    "CeroEscala": 0,
                    "SistemaCota": -1,
                },
                {
                    "Codigo": 10604,
                    "Red": 1,
                    "Descripcion": "Algarrobal",
                    "Rio": "San Francisco",
                    "Provincia": 10,
                    "Sistema": 1,
                    "Cuenca": 2,
                    "Subcuenca": "Sub A",
                    "AfluenteDe": "Río Bermejo",
                    "Departamento": "Orán",
                    "Poblado": "Algarrobal",
                    "Lugar": "Puente RN 50",
                    "Tipo": "H",
                    "Transmision": "T",
                    "Alta": "/Date(415594800000)/",
                    "Baja": ACTIVE_BAJA_SENTINEL,
                    "MesHidrologico": 9,
                    "Latitud": 23.4,
                    "Longitud": 64.5,
                    "Area": 12000.0,
                    "Cota": 420.0,
                    "CeroEscala": 418.0,
                    "SistemaCota": 2,
                },
                {
                    "Codigo": 11499,
                    "Red": 1,
                    "Descripcion": "Tunel",
                    "Rio": "NA",
                    "Provincia": 13,
                    "Sistema": 2,
                    "Cuenca": -1,
                    "Subcuenca": "",
                    "AfluenteDe": "",
                    "Departamento": "",
                    "Poblado": "",
                    "Lugar": "Tunel",
                    "Tipo": "N",
                    "Transmision": "M",
                    "Alta": "/Date(-2177442000000)/",
                    "Baja": "/Date(1262314800000)/",
                    "MesHidrologico": 7,
                    "Latitud": 32.8,
                    "Longitud": 70.1,
                    "Area": 0.0,
                    "Cota": -99.0,
                    "CeroEscala": -999.0,
                    "SistemaCota": -999,
                },
                {
                    "Codigo": 19999,
                    "Red": 1,
                    "Descripcion": "MetOnly",
                    "Rio": "NA",
                    "Provincia": 10,
                    "Sistema": 1,
                    "Cuenca": 2,
                    "Subcuenca": "",
                    "AfluenteDe": "",
                    "Departamento": "",
                    "Poblado": "",
                    "Lugar": "MetOnly",
                    "Tipo": "M",
                    "Transmision": "T",
                    "Alta": "/Date(415594800000)/",
                    "Baja": ACTIVE_BAJA_SENTINEL,
                    "MesHidrologico": 1,
                    "Latitud": 30.0,
                    "Longitud": 60.0,
                    "Area": -999,
                    "Cota": 100.0,
                    "CeroEscala": 0,
                    "SistemaCota": -1,
                },
            ]
        }
    ).encode()
    nt = station_native_table(
        est,
        redes,
        sistemas,
        cuencas,
        filtros_js,
        asoc,
        retrieved_at=RetrievedAt(datetime(2026, 12, 18, tzinfo=UTC)),
    )
    assert nt.data["station_id"].to_list() == ["10604", "11499"]
    r0 = nt.data.row(0, named=True)
    r1 = nt.data.row(1, named=True)
    assert (r0["latitude"], r0["longitude"]) == pytest.approx((-23.4, -64.5))
    assert (r0["Area"], r0["Cota"], r0["Baja"]) == (12000.0, 420.0, ACTIVE_BAJA_DATE)
    assert (r1["Rio"], r1["Area"], r1["Cota"], r1["Baja"]) == ("NA", 0.0, -99.0, date(2010, 1, 1))
    assert r0["snih_filtros_js_provincias.Nombre"] == "Río Negro"
    assert r0["snih_leer_lista_cuencas.Nombre"] == "Cuenca A"
    assert r1["snih_leer_lista_cuencas.Nombre"] is None
    assert r1["Subcuenca"] is None

    stations = build_stations(nt)
    meta_table, meta_catalog = project_station_metadata(nt, stations)
    validate_station_metadata_fields("ar_snih", meta_table, meta_catalog, STATION_METADATA_FIELDS)
    assert meta_table["water_body_name"].to_list() == ["San Francisco", "NA"]
    assert meta_table["drainage_area_km2"].to_list() == [12000.0, 0.0]
    assert meta_table["elevation_m"].to_list() == [420.0, -99.0]
    assert meta_table["elevation_datum"].to_list() == [None, None]
    assert meta_table["snih_leer_lista_redes.Descripcion"].to_list() == ["RHN", "RHN"]
    assert meta_table["snih_leer_lista_sistemas.Descripcion"].to_list() == [
        "Sistema Río de la Plata",
        "Sistema Río Uruguay",
    ]
    assert meta_table["snih_leer_lista_cuencas.Nombre"].to_list() == ["Cuenca A", None]
    assert meta_table["snih_filtros_js_provincias.Nombre"].to_list() == ["Río Negro", "Buenos Aires"]

    sp = build_station_products(nt, checked_on=datetime(2026, 12, 18, tzinfo=UTC).date())
    avail_10604 = set(
        sp.filter((sp["station_id"] == "10604") & (sp["availability"] == "available"))["product_id"].to_list()
    )
    assert avail_10604 == {"stage", "stage_telemetry_raw", "discharge_daily_mean"}
    avail_11499 = set(
        sp.filter((sp["station_id"] == "11499") & (sp["availability"] == "available"))["product_id"].to_list()
    )
    assert avail_11499 == {"water_temperature"}

    routing = json.loads(build_station_routing_json(nt))
    assert routing["10604"] == {"mes_hidrologico": 9, "red_id": 1, "red_name": "RHN"}


def test_packaged_station_codes_verified_and_tamper_rejected(tmp_path: Path) -> None:
    loaded = _load_station_routing(declaration.catalogue)
    assert len(loaded) == 778
    assert loaded["13050"].red_id == 1
    assert loaded["60149"].red_id == 6

    raw = b'{"10604":{"red_id":1,"red_name":"RHN","mes_hidrologico":9}}\n'
    (tmp_path / "station_codes.json").write_bytes(raw)
    (tmp_path / "croissant.json").write_text(
        json.dumps({"distribution": [{"contentUrl": "station_codes.json", "sha256": hashlib.sha256(raw).hexdigest()}]}),
        encoding="utf-8",
    )
    assert _load_station_routing(tmp_path)["10604"].red_id == 1

    (tmp_path / "station_codes.json").write_bytes(b'{"10604":{"red_id":2,"red_name":"RHN","mes_hidrologico":9}}\n')
    with pytest.raises(FatalContractError):
        _load_station_routing(tmp_path)


def test_packaged_catalogue_discovery_counts() -> None:
    sel = rr.find(provider="ar_snih")
    assert len(sel.locations) == 778
    assert len(rr.find(provider="ar_snih", quantity="temperature").locations) == 251
