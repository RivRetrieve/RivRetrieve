"""Recorded replay of retained original Regione Toscana SIR (``it_sir``) CSV and boundary HTTP captures."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import cast

import pytest

from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    ObservationRequest,
    Payload,
    ProductWindowDeclarations,
    ProviderConfig,
    RequestedWindow,
    SourceCallOrigin,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.observations import ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.it_sir.annotations import IT_SIR_QUALITY_SCHEMA
from rivretrieve._internal.providers.it_sir.config import config, window_declarations
from rivretrieve._internal.providers.it_sir.fetch import ItSirRequestPlanner
from rivretrieve._internal.providers.it_sir.parse import parse
from rivretrieve._internal.providers.it_sir.series import source_series
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus, SeriesScope
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import HttpMethod
from tests.test_internal_driver import _provenance

_SCOPE = "maintenance/observations/it_sir/retrieval"


@dataclass(frozen=True)
class _ItSirStages:
    request_planner: ItSirRequestPlanner = ItSirRequestPlanner()
    config: ProviderConfig = config()
    window_declarations: ProductWindowDeclarations = window_declarations()
    parse = staticmethod(parse)


def _load_capture(root: Path, group: str, body_rel: str, receipt_rel: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / group
    return (
        (base / body_rel).read_bytes(),
        json.loads((base / receipt_rel).read_text(encoding="utf-8")),
    )


def _envelope_from_capture(root: Path, group: str, body_rel: str, receipt_rel: str) -> RecordingEnvelope:
    body, receipt = _load_capture(root, group, body_rel, receipt_rel)
    url = str(receipt["request_url"])
    status = int(cast("int", receipt["http_status"]))
    acquired_raw = str(receipt["finished_at_utc"]).replace("Z", "+00:00")
    resp_headers = receipt.get("response_headers")
    content_type: str | None = None
    if isinstance(resp_headers, dict):
        for k, v in resp_headers.items():
            if str(k).casefold() == "content-type" and isinstance(v, str) and v:
                content_type = v
                break
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            url,
            None,
            ordinary_headers={"Accept": "text/csv, text/plain;q=0.9, */*;q=0.1", "User-Agent": "RivRetrieve"},
        ),
        content=body,
        status_code=status,
        retrieved_at=datetime.fromisoformat(acquired_raw),
        content_type=content_type,
    )


@pytest.mark.recorded(_SCOPE)
def test_recorded_three_products_replay_annotations_and_discontinuous_gaps(
    retained_evidence_root: Path, tmp_path: Path
) -> None:
    stages = _ItSirStages()

    # 1. discharge_daily (TOS01004005 idro_p: discontinuous 2006 + 2022-2025, blank flag on 28/08/2023)
    req_q = ObservationRequest(
        provider_id=ProviderId("it_sir"),
        stations=("TOS01004005",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2023, 8, 27)),
            WindowEndpoint.from_datetime(datetime(2023, 8, 29)),
        ),
        known_series=(source_series("TOS01004005", "discharge_daily"),),
        scope=SeriesScope(provider_ids=("it_sir",), station_ids=("TOS01004005",), product_ids=("discharge_daily",)),
    )
    res_q = drive(
        req_q,
        stages,
        provenance=_provenance(req_q),
        transport=ReplayTransport(
            (
                _envelope_from_capture(
                    retained_evidence_root,
                    "access",
                    "samples/TOS01004005_idro_p.csv",
                    "receipts/it-sir-csv-auto-TOS01004005-idro-p.receipt.json",
                ),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "q_4005"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_q.issues == ()
    assert res_q.canonical_rows["time"].to_list() == [datetime(2023, 8, 28), datetime(2023, 8, 29)]
    assert res_q.canonical_rows["value"].to_list() == pytest.approx([0.473, 0.234])
    assert set(res_q.canonical_rows["unit"].to_list()) == {"m3/s"}
    assert set(res_q.canonical_rows["source_unit"].to_list()) == {"mc/s"}
    assert set(res_q.canonical_rows["time_zone"].to_list()) == {"unknown"}
    ann_q = res_q.annotations.observation_tables[IT_SIR_QUALITY_SCHEMA.schema_id]
    assert ann_q.rows["measured"].to_list() == [False, True, True]
    assert ann_q.rows["tipo_dato"].to_list() == ["@", None, "V"]

    # 1b. Internal discontinuous gap (2007-2021 omitted in TOS01004005 idro_p) -> EMPTY + COMPLETE + empty annotations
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
        stages,
        provenance=_provenance(req_gap),
        transport=ReplayTransport(
            (
                _envelope_from_capture(
                    retained_evidence_root,
                    "access",
                    "samples/TOS01004005_idro_p.csv",
                    "receipts/it-sir-csv-auto-TOS01004005-idro-p.receipt.json",
                ),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "q_4005_gap"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_gap.issues == ()
    assert res_gap.canonical_rows.is_empty()
    assert [o.status for o in res_gap.outcomes] == [OutcomeStatus.EMPTY]
    assert [i.completeness for i in res_gap.inventories] == [InventoryCompleteness.COMPLETE]
    assert res_gap.annotations.observation_tables == {}

    # 2. stage_daily (TOS01004005 idro_l: anomalous value;@ on 10/12/2008 excluded from data, preserved in slots)
    req_l = ObservationRequest(
        provider_id=ProviderId("it_sir"),
        stations=("TOS01004005",),
        products=(ProductId("stage_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2008, 12, 9)),
            WindowEndpoint.from_datetime(datetime(2008, 12, 11)),
        ),
        known_series=(source_series("TOS01004005", "stage_daily"),),
        scope=SeriesScope(provider_ids=("it_sir",), station_ids=("TOS01004005",), product_ids=("stage_daily",)),
    )
    res_l = drive(
        req_l,
        stages,
        provenance=_provenance(req_l),
        transport=ReplayTransport(
            (
                _envelope_from_capture(
                    retained_evidence_root,
                    "access",
                    "samples/TOS01004005_idro_l.csv",
                    "receipts/it-sir-csv-auto-TOS01004005-idro-l.receipt.json",
                ),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "l_4005"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_l.issues == ()
    assert res_l.canonical_rows["time"].to_list() == [datetime(2008, 12, 9), datetime(2008, 12, 11)]
    ann_l = res_l.annotations.observation_tables[IT_SIR_QUALITY_SCHEMA.schema_id]
    assert ann_l.rows["measured"].to_list() == [True, False, True]
    assert ann_l.rows["tipo_dato"].to_list() == ["P", "@", "P"]

    # 3. stage_daily_historical (TOS02004011 idro_h12: historical Annali stage with post-tail UNRESOLVED)
    req_h12 = ObservationRequest(
        provider_id=ProviderId("it_sir"),
        stations=("TOS02004011",),
        products=(ProductId("stage_daily_historical"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(1996, 12, 29)),
            WindowEndpoint.from_datetime(datetime(1997, 1, 5)),
        ),
        known_series=(source_series("TOS02004011", "stage_daily_historical"),),
        scope=SeriesScope(
            provider_ids=("it_sir",),
            station_ids=("TOS02004011",),
            product_ids=("stage_daily_historical",),
        ),
    )
    res_h12 = drive(
        req_h12,
        stages,
        provenance=_provenance(req_h12),
        transport=ReplayTransport(
            (
                _envelope_from_capture(
                    retained_evidence_root,
                    "access",
                    "samples/TOS02004011_idro_h12.csv",
                    "receipts/it-sir-csv-hist-TOS02004011-idro-h12.receipt.json",
                ),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "h12_4011"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_h12.canonical_rows.height == 3
    assert set(res_h12.canonical_rows["unit"].to_list()) == {"m"}
    assert [o.status for o in res_h12.outcomes] == [OutcomeStatus.SUCCESS, OutcomeStatus.UNRESOLVED]
    assert [i.completeness for i in res_h12.inventories] == [InventoryCompleteness.COMPLETE]


@pytest.mark.recorded(_SCOPE)
def test_recorded_boundary_captures_unresolved_http500_and_invalid_idst(
    retained_evidence_root: Path, tmp_path: Path
) -> None:
    stages = _ItSirStages()

    # 1. &ANNO=2024 invariance matches unparameterized CSV byte-for-byte
    anno_bytes, _ = _load_capture(
        retained_evidence_root,
        "step4",
        "boundaries/anno_filter_TOS01004005_idro_p.csv",
        "receipts/it-sir-ret-anno-filter-TOS01004005-idro-p.receipt.json",
    )
    plain_bytes, _ = _load_capture(
        retained_evidence_root,
        "access",
        "samples/TOS01004005_idro_p.csv",
        "receipts/it-sir-csv-auto-TOS01004005-idro-p.receipt.json",
    )
    assert anno_bytes == plain_bytes

    # 2. Blank-preamble (907 B) and populated-preamble (942 B) 0-row CSVs -> UNRESOLVED + INCOMPLETE
    for station_id, product_id, group, body_rel, rcpt_rel in (
        (
            "TOS10005950",
            "stage_daily",
            "step4",
            "boundaries/unlisted_TOS10005950_idro_l.csv",
            "receipts/it-sir-ret-unlisted-TOS10005950-idro-l.receipt.json",
        ),
        (
            "TOS02004029",
            "stage_daily_historical",
            "series",
            "witnesses/TOS02004029_idro_h12.csv",
            "receipts/it-sir-series-witness-TOS02004029-idro-h12.receipt.json",
        ),
    ):
        req_empty = ObservationRequest(
            provider_id=ProviderId("it_sir"),
            stations=(station_id,),
            products=(ProductId(product_id),),
            window=RequestedWindow(
                WindowEndpoint.from_datetime(datetime(2020, 1, 1)),
                WindowEndpoint.from_datetime(datetime(2020, 1, 5)),
            ),
            known_series=(source_series(station_id, product_id),),
            scope=SeriesScope(provider_ids=("it_sir",), station_ids=(station_id,), product_ids=(product_id,)),
        )
        res_empty = drive(
            req_empty,
            stages,
            provenance=_provenance(req_empty),
            transport=ReplayTransport((_envelope_from_capture(retained_evidence_root, group, body_rel, rcpt_rel),)),
            cache="bypass",
            store=StoreRoot(tmp_path / f"empty_{station_id}"),
            receipts=ReceiptMode.INCLUDE,
        )
        assert res_empty.canonical_rows.is_empty()
        assert [o.status for o in res_empty.outcomes] == [OutcomeStatus.UNRESOLVED]
        assert [i.completeness for i in res_empty.inventories] == [InventoryCompleteness.INCOMPLETE]

    # 3. HTTP 500 invalid station (TOS99999999) stays FAILED isolated from sibling success
    req_500 = ObservationRequest(
        provider_id=ProviderId("it_sir"),
        stations=("TOS01004005", "TOS99999999"),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2025, 1, 3)),
        ),
        known_series=(
            source_series("TOS01004005", "discharge_daily"),
            source_series("TOS99999999", "discharge_daily"),
        ),
        scope=SeriesScope(
            provider_ids=("it_sir",),
            station_ids=("TOS01004005", "TOS99999999"),
            product_ids=("discharge_daily",),
        ),
    )
    res_500 = drive(
        req_500,
        stages,
        provenance=_provenance(req_500),
        transport=ReplayTransport(
            (
                _envelope_from_capture(
                    retained_evidence_root,
                    "access",
                    "samples/TOS01004005_idro_p.csv",
                    "receipts/it-sir-csv-auto-TOS01004005-idro-p.receipt.json",
                ),
                _envelope_from_capture(
                    retained_evidence_root,
                    "access",
                    "witnesses/boundary_invalid_TOS99999999_idro_p.body",
                    "receipts/it-sir-boundary-invalid-TOS99999999-idro-p.receipt.json",
                ),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "err_500"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_500.canonical_rows.height == 3
    by_st = {o.station_id: o.status for o in res_500.outcomes}
    assert by_st == {"TOS01004005": OutcomeStatus.SUCCESS, "TOS99999999": OutcomeStatus.FAILED}

    # 4. 0-byte invalid_idst HTML -> FAILED + source.unsupported_structure
    zero_bytes, zero_rcpt = _load_capture(
        retained_evidence_root,
        "step4",
        "boundaries/invalid_idst_TOS01004005.body",
        "receipts/it-sir-ret-invalid-idst-TOS01004005.receipt.json",
    )
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 3)),
    )
    parsed_zero = parse(
        Payload(
            source_coordinates=config().products[ProductId("discharge_daily")].coordinates,
            station_products=(("TOS01004005", ProductId("discharge_daily")),),
            fetch_window=fw,
            content=zero_bytes,
            origin=SourceCallOrigin(
                url=str(zero_rcpt["request_url"]),
                request_parameters={},
                status_code=200,
                retrieved_at=datetime.fromisoformat(str(zero_rcpt["finished_at_utc"]).replace("Z", "+00:00")),
                content_type="text/html; charset=utf-8",
                source_path=UnknownOriginFact(),
                query=UnknownOriginFact(),
            ),
            prerequisite_calls=(),
        ),
        config(),
    )
    assert [o.status for o in parsed_zero.outcomes] == [OutcomeStatus.FAILED]
    assert [i.code for i in parsed_zero.issues] == ["source.unsupported_structure"]
