"""Recorded replay of retained Israel Water Authority (``il_iwa``) CKAN captures."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    ObservationRequest,
    ProductWindowDeclarations,
    ProviderConfig,
    RequestedWindow,
    WindowEndpoint,
)
from rivretrieve._internal.observations import ObservationProvenance, ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.il_iwa.config import config, window_declarations
from rivretrieve._internal.providers.il_iwa.fetch import IlIwaRequestPlanner
from rivretrieve._internal.providers.il_iwa.parse import parse, parse_group, parse_package_resources
from rivretrieve._internal.providers.il_iwa.series import (
    SPECS_BY_PRODUCT_ID,
    level_discharge_ld1_physical_facts,
    physical_facts,
)
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportResponse,
)

_SCOPE = "maintenance/observations/il_iwa/retrieval"


@dataclass(frozen=True)
class _IlIwaStages:
    config: ProviderConfig
    window_declarations: ProductWindowDeclarations
    request_planner: IlIwaRequestPlanner

    def parse(self, payload, cfg):
        return parse(payload, cfg)

    def parse_group(self, payload, members, cfg):
        return parse_group(payload, members, cfg)


def _stages() -> _IlIwaStages:
    return _IlIwaStages(
        config=config(),
        window_declarations=window_declarations(),
        request_planner=IlIwaRequestPlanner(),
    )


def _load(root: Path, group: str, slug: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / group / slug
    return base.with_suffix(".body").read_bytes(), json.loads(base.with_suffix(".receipt.json").read_text("utf-8"))


def _receipt_dt(rcpt: dict[str, object]) -> datetime:
    raw = str(rcpt.get("retrieved_at") or rcpt.get("acquired_at_utc") or rcpt.get("acquired_at"))
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC)


def _provenance(request: ObservationRequest) -> ObservationProvenance:
    return ObservationProvenance(
        source="il_iwa_recorded_replay",
        provider_id=request.provider_id,
        request={"stations": list(request.stations), "products": [str(p) for p in request.products]},
    )


class _RecordedTransport:
    def __init__(self, resolver) -> None:
        self._resolver = resolver
        self.requests: list[object] = []

    def send(self, req):
        self.requests.append(req)
        body, rcpt = self._resolver(req)
        status = int(str(rcpt.get("status_code", 200)))
        if status >= 400:
            raise TransportFailure(
                req,
                TransportFailureReason.HTTP_STATUS,
                1,
                status_code=status,
                category=TransportFailureCategory.HTTP_STATUS,
            )
        return TransportResponse(
            content=body,
            status_code=status,
            retrieved_at=_receipt_dt(rcpt),
            content_type=str(rcpt.get("content_type") or "application/json; charset=utf-8"),
            url=req.url,
            request_parameters=dict(req.params or {}),
        )


@pytest.mark.recorded(_SCOPE)
def test_il_iwa_recorded_ckan_replays_across_all_three_packages(
    retained_evidence_root: Path,
    tmp_path: Path,
) -> None:
    ld_pkg = _load(retained_evidence_root, "access_web", "il-iwa-pkg-level-discharge")
    hg_pkg = _load(retained_evidence_root, "access_web", "il-iwa-pkg-hidrograph")
    mx_pkg = _load(retained_evidence_root, "access_web", "il-iwa-pkg-maxdischarge-yearlyvolume")

    ld_routes = parse_package_resources("level_discharge", ld_pkg[0])
    hg_routes = parse_package_resources("hidrograph", hg_pkg[0])
    mx_routes = parse_package_resources("maxdischarge_yearlyvolume", mx_pkg[0])
    assert len(ld_routes) == 8
    assert len(hg_routes) == 4
    assert len(mx_routes) == 1

    # 1. level_discharge: LD[1] (1966/1967), LD[6] (2019/2020 + offline reuse), LD[7] multi-station batch & empty HY
    ld1_2105 = _load(retained_evidence_root, "series_meaning_web", "il-iwa-sm-ld-r1-2105-1966")
    ld6_2105 = _load(retained_evidence_root, "series_meaning_web", "il-iwa-sm-ld-r6-2105-2019")
    ld7_batch = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-ld-r7-multi-station-multi-hy")
    ld7_empty = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-ld-r7-empty-future-hy")

    def _ld_resolve(req):
        params = req.params or {}
        if req.url.endswith("/package_show"):
            return ld_pkg
        rid = params["resource_id"]
        filters = json.loads(str(params["filters"]))
        if rid == ld_routes[1].resource_id:
            return ld1_2105
        if rid == ld_routes[6].resource_id:
            return ld6_2105
        if rid == ld_routes[7].resource_id:
            if filters.get("שנה הידרולוגית") == "2025/2026":
                return ld7_empty
            return ld7_batch
        raise AssertionError(f"Unexpected LD request: {req.url} {params}")

    stages = _stages()
    ld_transport = _RecordedTransport(_ld_resolve)
    ld_store = StoreRoot(tmp_path / "ld_store")

    req_ld1 = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(1966, 10, 1, 0, 0, 0, 0),
            WindowEndpoint(1967, 9, 30, 23, 59, 59, 999999),
        ),
    )
    res_ld1 = drive(
        req_ld1,
        stages,
        transport=ld_transport,
        store=ld_store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_ld1),
    )
    assert res_ld1.canonical_rows.height == 365
    assert set(res_ld1.canonical_rows["facts_id"].unique().to_list()) == {level_discharge_ld1_physical_facts().facts_id}

    req_ld6 = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2019, 10, 1, 0, 0, 0, 0),
            WindowEndpoint(2020, 9, 30, 23, 59, 59, 999999),
        ),
    )
    res_ld6 = drive(
        req_ld6,
        stages,
        transport=ld_transport,
        store=ld_store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_ld6),
    )
    assert res_ld6.canonical_rows.height == 366
    assert set(res_ld6.canonical_rows["facts_id"].unique().to_list()) == {
        physical_facts(SPECS_BY_PRODUCT_ID["level_discharge_daily_discharge"]).facts_id
    }
    ld_transport.requests.clear()
    res_ld6_reuse = drive(
        req_ld6,
        stages,
        transport=ld_transport,
        store=ld_store,
        cache="reuse",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_ld6),
    )
    assert len(ld_transport.requests) == 0
    assert res_ld6_reuse.canonical_rows.height == 366

    ld_transport.requests.clear()
    req_ld7_batch = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105", "30131"),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2021, 10, 1, 0, 0, 0, 0),
            WindowEndpoint(2023, 9, 30, 23, 59, 59, 999999),
        ),
    )
    res_ld7_batch = drive(
        req_ld7_batch,
        stages,
        transport=ld_transport,
        store=StoreRoot(tmp_path / "ld7_batch"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_ld7_batch),
    )
    assert len(ld_transport.requests) == 2
    assert res_ld7_batch.canonical_rows.height == 1095
    ld7_ann = res_ld7_batch.annotations.observation_tables["il_iwa.level_discharge"]
    assert ld7_ann.row_count == 1460
    assert ld7_ann.unmeasured_count == 365

    req_ld7_empty = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105",),
        products=(ProductId("level_discharge_daily_discharge"),),
        window=RequestedWindow(
            WindowEndpoint(2025, 10, 1, 0, 0, 0, 0),
            WindowEndpoint(2026, 9, 30, 23, 59, 59, 999999),
        ),
    )
    res_ld7_empty = drive(
        req_ld7_empty,
        stages,
        transport=ld_transport,
        store=StoreRoot(tmp_path / "ld7_empty"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_ld7_empty),
    )
    assert res_ld7_empty.canonical_rows.height == 0
    assert [o.status for o in res_ld7_empty.outcomes] == [OutcomeStatus.UNRESOLVED]

    # 2. hidrograph: 3-page 18131 pagination sharing Q + H in 4 HTTP calls (1 lookup + 3 pages)
    hg_p0 = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-hg-r3-18131-p0")
    hg_p1 = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-hg-r3-18131-p1")
    hg_p2 = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-hg-r3-18131-p2")

    def _hg_resolve(req):
        params = req.params or {}
        if req.url.endswith("/package_show"):
            return hg_pkg
        offset = int(str(params.get("offset", 0)))
        return {0: hg_p0, 10000: hg_p1, 20000: hg_p2}[offset]

    hg_transport = _RecordedTransport(_hg_resolve)
    req_hg = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("18131",),
        products=(ProductId("hidrograph_event_discharge"), ProductId("hidrograph_event_stage")),
        window=RequestedWindow(
            WindowEndpoint(2019, 10, 1, 0, 0, 0, 0),
            WindowEndpoint(2024, 9, 30, 23, 59, 59, 999999),
        ),
    )
    res_hg = drive(
        req_hg,
        stages,
        transport=hg_transport,
        store=StoreRoot(tmp_path / "hg_store"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_hg),
    )
    assert len(hg_transport.requests) == 4
    assert res_hg.issues == ()
    assert any(o.status is OutcomeStatus.SUCCESS for o in res_hg.outcomes)
    assert not any(o.status is OutcomeStatus.FAILED for o in res_hg.outcomes)
    assert res_hg.canonical_rows.height > 29000

    # 3. maxdischarge_yearlyvolume: multi-station batch + HTTP 404 invalid resource failure
    mx_batch = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-mx-multi-station")
    err_404 = _load(retained_evidence_root, "retrieval_web", "il-iwa-ret-err-invalid-resource")

    mx_transport = _RecordedTransport(lambda req: mx_pkg if req.url.endswith("/package_show") else mx_batch)
    req_mx = ObservationRequest(
        provider_id=ProviderId("il_iwa"),
        stations=("2105", "30131"),
        products=(
            ProductId("maxdischarge_annual_peak_discharge"),
            ProductId("maxdischarge_annual_peak_stage"),
        ),
        window=RequestedWindow(
            WindowEndpoint(1940, 10, 1, 0, 0, 0, 0),
            WindowEndpoint(2025, 9, 30, 23, 59, 59, 999999),
        ),
    )
    res_mx = drive(
        req_mx,
        stages,
        transport=mx_transport,
        store=StoreRoot(tmp_path / "mx_store"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_mx),
    )
    assert len(mx_transport.requests) == 2
    assert res_mx.issues == ()
    assert any(o.status is OutcomeStatus.SUCCESS for o in res_mx.outcomes)
    assert not any(o.status is OutcomeStatus.FAILED for o in res_mx.outcomes)

    err_transport = _RecordedTransport(lambda req: mx_pkg if req.url.endswith("/package_show") else err_404)
    res_err = drive(
        req_mx,
        stages,
        transport=err_transport,
        store=StoreRoot(tmp_path / "mx_err"),
        cache="refresh",
        receipts=ReceiptMode.INCLUDE,
        provenance=_provenance(req_mx),
    )
    assert res_err.canonical_rows.height == 0
    assert all(o.status is OutcomeStatus.FAILED for o in res_err.outcomes)
