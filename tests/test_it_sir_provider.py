"""Focused source-independent public-API integration tests for Regione Toscana SIR (``it_sir``)."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
import rivretrieve._internal.discovery as discovery
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.providers.it_sir.annotations import IT_SIR_QUALITY_SCHEMA
from rivretrieve._internal.providers.it_sir.config import DOWNLOAD_BASE_URL, SERVICE_ID
from rivretrieve._internal.providers.it_sir.declaration import declaration
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.request_policy import RequestPolicy, ServicePolicyOverride
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus
from rivretrieve._internal.transport import HttpMethod, TransportRequest, TransportResponse

pytestmark = pytest.mark.usefixtures("reuse_packaged_catalogues")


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


class _StubClient:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        return self._handler(request)


def _csv_response(
    req: TransportRequest,
    content: bytes,
    *,
    status: int = 200,
    content_type: str = "text/csv; charset=UTF-8",
) -> TransportResponse:
    return TransportResponse(
        content=content,
        status_code=status,
        retrieved_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
        content_type=content_type,
        url=req.url,
        request_parameters=dict(req.params or {}),
    )


def test_it_sir_declaration_import_stays_lazy_and_exposes_live_stages() -> None:
    code = (
        "import sys; "
        "import rivretrieve._internal.providers.it_sir.declaration as d; "
        "from rivretrieve._internal.providers.registration import LiveStages; "
        "assert isinstance(d.declaration.observations, LiveStages); "
        "assert d.declaration.required_credentials == (); "
        "loaded = {m for m in sys.modules if m.startswith('rivretrieve._internal.providers.it_sir.')}; "
        "assert loaded == {'rivretrieve._internal.providers.it_sir.declaration'}, sorted(loaded)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)

    assert isinstance(declaration.observations, LiveStages)
    stages = declaration.observations.stages
    assert stages.observation_source == "live"
    assert declaration.required_credentials == ()
    assert [p.service_id for p in declaration.service_policies] == [SERVICE_ID, "it_sir.geoserver"]


def test_it_sir_public_discovery_metadata_and_policy_surface() -> None:
    providers = rr.providers()
    assert "it_sir" in providers["provider_id"].to_list()

    products = rr.products("it_sir")
    assert set(products) == {
        "discharge_daily",
        "stage_daily",
        "stage_daily_historical",
    }

    found = rr.find(provider="it_sir")
    all_series = rr.series(found)
    assert all_series.height == 370
    assert all_series["station_id"].n_unique() == 218

    meta = rr.metadata(found, extra=True)
    assert meta.height == 218

    fields = rr.metadata_fields("it_sir")
    assert not fields.is_empty()

    effective = rr.policy("it_sir")
    by_id = {svc.service_id: svc for svc in effective.services}
    assert set(by_id) == {"it_sir.portal", "it_sir.geoserver"}
    assert by_id["it_sir.portal"].operations == ("observations", "catalogue_capture")
    assert by_id["it_sir.portal"].minimum_interval_seconds == 1.25
    assert by_id["it_sir.portal"].max_in_flight == 1
    assert by_id["it_sir.geoserver"].operations == ("catalogue_capture",)

    relaxed = rr.policy(
        "it_sir",
        policy=RequestPolicy(
            services={"it_sir.portal": ServicePolicyOverride(minimum_interval_seconds=0.5, max_in_flight=2)}
        ),
    )
    relaxed_portal = next(svc for svc in relaxed.services if svc.service_id == "it_sir.portal")
    assert relaxed_portal.minimum_interval_seconds == 0.5
    assert relaxed_portal.max_in_flight == 2


def test_it_sir_public_fetch_three_products_annotations_bundle_cache_and_utc_refusal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    payloads = {
        f"{DOWNLOAD_BASE_URL}?IDST=idro_p&IDS=TOS01004411": _make_csv(
            station_name="Aulla",
            station_code="TOS01004411",
            col_header="Portata [mc/s]",
            rows=[
                "01/01/2006;1,055;V",
                "27/08/2023;;@",
                "28/08/2023;0,473;",
                "29/08/2023;21,496;@",
                "30/08/2023;;A",
                "31/08/2023;2,500;P",
            ],
        ),
        f"{DOWNLOAD_BASE_URL}?IDST=idro_l&IDS=TOS01004411": _make_csv(
            station_name="Aulla",
            station_code="TOS01004411",
            col_header="Livello [m]",
            rows=[
                "28/08/2023;-0,05;V",
                "29/08/2023;0,00;@",
                "30/08/2023;0,42;P",
            ],
        ),
        f"{DOWNLOAD_BASE_URL}?IDST=idro_h12&IDS=TOS01004411": _make_csv(
            station_name="Aulla",
            station_code="TOS01004411",
            col_header="Livello [m]",
            rows=[
                "29/08/2023;1,12;V",
                "30/08/2023;1,18;V",
            ],
        ),
    }

    def _handle(req: TransportRequest) -> TransportResponse:
        assert req.method is HttpMethod.GET
        assert req.url in payloads, req.url
        return _csv_response(req, payloads[req.url])

    client = _StubClient(_handle)
    monkeypatch.setattr(discovery, "HttpClient", lambda: client)

    sel = rr.find(provider="it_sir", station="TOS01004411")
    assert rr.series(sel).height == 3

    # 1. Fetch all three products with post-tail extension (2023-09-02 > last row) via rr.fetch
    res = rr.fetch(sel, start="2023-08-27", end="2023-09-02", cache="refresh", receipts=True, on_issue="ignore")
    assert len(client.requests) == 3
    assert res.issues == ()

    q = res.data.filter(pl.col("product_id") == "discharge_daily").sort("time")
    assert q["time"].to_list() == [datetime(2023, 8, 28), datetime(2023, 8, 31)]
    assert q["value"].to_list() == pytest.approx([0.473, 2.5])
    assert set(q["unit"].to_list()) == {"m3/s"}
    assert set(q["source_unit"].to_list()) == {"mc/s"}
    assert set(q["time_zone"].to_list()) == {"unknown"}

    stage = res.data.filter(pl.col("product_id") == "stage_daily").sort("time")
    assert stage["time"].to_list() == [datetime(2023, 8, 28), datetime(2023, 8, 30)]
    assert stage["value"].to_list() == pytest.approx([-0.05, 0.42])
    assert set(stage["unit"].to_list()) == {"m"}
    assert set(stage["source_unit"].to_list()) == {"m"}

    hist = res.data.filter(pl.col("product_id") == "stage_daily_historical").sort("time")
    assert hist["time"].to_list() == [datetime(2023, 8, 29), datetime(2023, 8, 30)]
    assert hist["value"].to_list() == pytest.approx([1.12, 1.18])
    assert set(hist["unit"].to_list()) == {"m"}

    # Every product has SUCCESS over covered archive + UNRESOLVED post-tail (2023-09-01/02)
    by_prod_statuses: dict[str, list[OutcomeStatus]] = {}
    for outcome in res.outcomes:
        by_prod_statuses.setdefault(outcome.product_id, []).append(outcome.status)
    for prod_id in ("discharge_daily", "stage_daily", "stage_daily_historical"):
        assert by_prod_statuses[prod_id] == [OutcomeStatus.SUCCESS, OutcomeStatus.UNRESOLVED]

    # 2. Public annotations + to_polars(annotations=...) + rr.pick
    ann_summary = rr.annotations(res)
    assert IT_SIR_QUALITY_SCHEMA.schema_id in ann_summary["schema"].to_list()
    ann_table = rr.annotations(res, schema=IT_SIR_QUALITY_SCHEMA.schema_id)
    q_ann = ann_table.filter(pl.col("product_id") == "discharge_daily").sort("time")
    assert q_ann["time"].to_list() == [
        datetime(2023, 8, 27),
        datetime(2023, 8, 28),
        datetime(2023, 8, 29),
        datetime(2023, 8, 30),
        datetime(2023, 8, 31),
    ]
    assert q_ann["measured"].to_list() == [False, True, False, False, True]
    assert q_ann["tipo_dato"].to_list() == ["@", None, "@", "A", "P"]

    joined = res.to_polars(annotations=True).filter(pl.col("product_id") == "discharge_daily").sort("time")
    assert joined["value"].to_list() == pytest.approx([0.473, 2.5])
    assert joined["tipo_dato"].to_list() == [None, "P"]

    picked = rr.pick(res, quantity="discharge")
    pl_testing.assert_frame_equal(picked.data, q)
    assert picked.data["series_id"].n_unique() == 1
    assert picked.provenance.calls_made == res.provenance.calls_made

    # 3. rr.to_utc refuses non-empty it_sir results (time_zone="unknown")
    with pytest.raises(FatalContractError, match="it_sir"):
        rr.to_utc(res)

    # 4. Bundle round-trip preserves data, series, outcomes, inventories, and annotations
    restored = rr.from_bundle(rr.to_bundle(res))
    pl_testing.assert_frame_equal(restored.data, res.data)
    assert restored.source_series == res.source_series
    assert restored.outcomes == res.outcomes
    assert restored.inventories == res.inventories
    pl_testing.assert_frame_equal(
        rr.annotations(restored, schema=IT_SIR_QUALITY_SCHEMA.schema_id),
        ann_table,
    )

    # 5. Cache reuse makes 0 HTTP requests for an already-cached covered span; cache bypass re-fetches
    q_sel = rr.pick(sel, quantity="discharge")
    before_reuse = len(client.requests)
    cached = rr.fetch(q_sel, start="2023-08-27", end="2023-08-31", cache="reuse", receipts=True)
    assert len(client.requests) == before_reuse
    pl_testing.assert_frame_equal(cached.data, q)

    bypassed = rr.fetch(q_sel, start="2023-08-27", end="2023-08-31", cache="bypass")
    assert len(client.requests) == before_reuse + 1
    pl_testing.assert_frame_equal(bypassed.data, q)

    # 6. Discontinuous internal gap (2010..2015) -> EMPTY + COMPLETE; rr.fetch_by_provider works
    by_prov = rr.fetch_by_provider(q_sel, start="2010-01-01", end="2015-12-31", cache="bypass")
    assert set(by_prov) == {"it_sir"}
    gap_res = by_prov["it_sir"]
    assert gap_res.data.is_empty()
    assert [o.status for o in gap_res.outcomes] == [OutcomeStatus.EMPTY]
    assert [i.completeness for i in gap_res.inventories] == [InventoryCompleteness.COMPLETE]

    # 7. Unmeasured-slot-only window still carries unknown-zone slot annotations -> rr.to_utc refuses
    unm_res = rr.fetch(q_sel, start="2023-08-29", end="2023-08-30", cache="bypass")
    assert unm_res.data.is_empty()
    assert [o.status for o in unm_res.outcomes] == [OutcomeStatus.EMPTY]
    with pytest.raises(FatalContractError, match="it_sir"):
        rr.to_utc(unm_res)


def test_it_sir_public_fetch_boundary_isolation_header_only_http500_and_malformed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RIVRETRIEVE_CACHE_DIR", str(tmp_path / "cache"))

    # 1. Header-only 0-row CSV -> UNRESOLVED + INCOMPLETE
    header_only = _make_csv(
        station_name="Seravezza 2",
        station_code="TOS02004029",
        col_header="Livello [m]",
        rows=[],
    )
    client_hdr = _StubClient(lambda req: _csv_response(req, header_only))
    monkeypatch.setattr(discovery, "HttpClient", lambda: client_hdr)
    sel_hdr = rr.find(provider="it_sir", station="TOS02004029", quantity="stage", statistic="mean")
    res_hdr = rr.fetch(sel_hdr, start="2020-01-01", end="2020-01-05", cache="bypass", on_issue="ignore")
    assert res_hdr.data.is_empty()
    assert [o.status for o in res_hdr.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert [i.completeness for i in res_hdr.inventories] == [InventoryCompleteness.INCOMPLETE]

    # 2. HTTP 500 on one station stays FAILED and isolated from sibling success
    ok_csv = _make_csv(
        station_name="Carrara",
        station_code="TOS01004005",
        col_header="Portata [mc/s]",
        rows=["01/01/2024;1,250;V"],
    )

    def _mix_handler(req: TransportRequest) -> TransportResponse:
        if "IDS=TOS01004005" in req.url:
            return _csv_response(req, ok_csv)
        return _csv_response(req, b"", status=500, content_type="text/html; charset=utf-8")

    monkeypatch.setattr(discovery, "HttpClient", lambda: _StubClient(_mix_handler))
    sel_mix = rr.find(
        provider="it_sir",
        station=["TOS01004005", "TOS01004411"],
        quantity="discharge",
    )
    res_mix = rr.fetch(sel_mix, start="2024-01-01", end="2024-01-01", cache="bypass", on_issue="ignore")
    assert res_mix.data["station_id"].to_list() == ["TOS01004005"]
    assert res_mix.data["value"].to_list() == pytest.approx([1.25])
    by_st = {o.station_id: o.status for o in res_mix.outcomes}
    assert by_st == {"TOS01004005": OutcomeStatus.SUCCESS, "TOS01004411": OutcomeStatus.FAILED}

    # 3. 0-byte non-CSV response -> FAILED + source.unsupported_structure
    monkeypatch.setattr(
        discovery,
        "HttpClient",
        lambda: _StubClient(lambda req: _csv_response(req, b"", status=200, content_type="text/html; charset=utf-8")),
    )
    sel_bad = rr.find(provider="it_sir", station="TOS01004005", quantity="discharge")
    res_bad = rr.fetch(sel_bad, start="2024-01-01", end="2024-01-01", cache="bypass", on_issue="ignore")
    assert res_bad.data.is_empty()
    assert [o.status for o in res_bad.outcomes] == [OutcomeStatus.FAILED]
    assert any(i.code == "source.unsupported_structure" for i in res_bad.issues)
