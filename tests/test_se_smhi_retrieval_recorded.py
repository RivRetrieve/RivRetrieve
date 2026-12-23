"""Recorded replay of retained original Sweden SMHI HydroObs CSV and HTTP captures."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    ObservationRequest,
    ProductWindowDeclarations,
    ProviderConfig,
    RequestedWindow,
    WindowEndpoint,
)
from rivretrieve._internal.observations import ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.se_smhi.annotations import SE_SMHI_QUALITY_SCHEMA
from rivretrieve._internal.providers.se_smhi.config import config, window_declarations
from rivretrieve._internal.providers.se_smhi.fetch import SeSmhiRequestPlanner
from rivretrieve._internal.providers.se_smhi.parse import parse
from rivretrieve._internal.providers.se_smhi.series import source_series
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.source_series import InventoryCompleteness, OutcomeStatus, SeriesScope
from rivretrieve._internal.store import StoreRoot
from rivretrieve._internal.transport import HttpMethod
from tests.test_internal_driver import _provenance

_SCOPE = "maintenance/observations/se_smhi/retrieval"


@dataclass(frozen=True)
class _SeSmhiStages:
    request_planner: SeSmhiRequestPlanner
    config: ProviderConfig = config()
    window_declarations: ProductWindowDeclarations = window_declarations()
    parse = staticmethod(parse)


def _stages(now_utc: datetime) -> _SeSmhiStages:
    return _SeSmhiStages(request_planner=SeSmhiRequestPlanner(now_fn=lambda: now_utc))


def _capture(root: Path, group: str, name: str) -> tuple[bytes, dict[str, object]]:
    base = root / _SCOPE / group / name
    return base.with_suffix(".body").read_bytes(), json.loads(base.with_suffix(".receipt.json").read_text())


def _envelope_from_capture(root: Path, group: str, name: str) -> RecordingEnvelope:
    body, receipt = _capture(root, group, name)
    url = str(receipt["request_url"])
    status = int(cast("int", receipt["status"]))
    acquired_raw = str(receipt["acquired_at"]).replace("Z", "+00:00")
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
            ordinary_headers={"Accept": "text/plain,*/*", "User-Agent": "RivRetrieve"},
        ),
        content=body,
        status_code=status,
        retrieved_at=datetime.fromisoformat(acquired_raw),
        content_type=content_type,
    )


@pytest.mark.recorded(_SCOPE)
def test_recorded_all_four_products_replay_with_receipts_and_quality_annotations(
    retained_evidence_root: Path, tmp_path: Path
) -> None:
    now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)

    # 1. discharge_daily (p1/2357 ABISKO, historical query -> 1 archive GET)
    req_p1 = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2357",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2024, 1, 5)),
        ),
        known_series=(source_series("2357", "discharge_daily"),),
        scope=SeriesScope(provider_ids=("se_smhi",), station_ids=("2357",), product_ids=("discharge_daily",)),
    )
    res_p1 = drive(
        req_p1,
        _stages(now),
        provenance=_provenance(req_p1),
        transport=ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "access", "se-smhi-p1-s2357-ca-csv"),)
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "p1_2357"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_p1.issues == ()
    assert res_p1.canonical_rows.height == 5
    assert set(res_p1.canonical_rows["unit"].to_list()) == {"m3/s"}
    assert {r.authorship.value for r in res_p1.receipts.entries} >= {"publisher_payload"}
    q1_ann = res_p1.annotations.observation_tables[SE_SMHI_QUALITY_SCHEMA.schema_id]
    assert q1_ann.rows.height == 5
    assert set(q1_ann.rows["quality"].to_list()) <= {"G", "Y", "O"}

    # 2. discharge_15min (p2/2773 ÅKESTA KVARN 3, recent query -> 3-period aligned replay & dedup)
    req_p2 = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2773",),
        products=(ProductId("discharge_15min"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 20, 11, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21, 11, 45)),
        ),
        known_series=(source_series("2773", "discharge_15min"),),
        scope=SeriesScope(provider_ids=("se_smhi",), station_ids=("2773",), product_ids=("discharge_15min",)),
    )
    res_p2 = drive(
        req_p2,
        _stages(now),
        provenance=_provenance(req_p2),
        transport=ReplayTransport(
            (
                _envelope_from_capture(retained_evidence_root, "access", "se-smhi-p2-s2773-ca-csv"),
                _envelope_from_capture(retained_evidence_root, "access", "se-smhi-p2-s2773-latest-day-csv"),
                _envelope_from_capture(retained_evidence_root, "access", "se-smhi-p2-s2773-latest-hour-csv"),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "p2_2773"),
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_p2.issues == ()
    times_p2 = res_p2.canonical_rows["time"].to_list()
    assert len(times_p2) == len(set(times_p2))
    assert times_p2 == sorted(times_p2)
    assert times_p2[0] == datetime(2026, 12, 20, 11, 0)
    assert times_p2[-1] == datetime(2026, 12, 21, 11, 45)
    assert res_p2.annotations.observation_tables[SE_SMHI_QUALITY_SCHEMA.schema_id].rows.height == len(times_p2)
    assert len(res_p2.provenance.calls_made) == 3

    # 3. discharge_monthly (p10/2357 ABISKO -> 1 archive GET even when window is recent)
    req_p10 = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2357",),
        products=(ProductId("discharge_monthly"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21)),
        ),
        known_series=(source_series("2357", "discharge_monthly"),),
    )
    res_p10 = drive(
        req_p10,
        _stages(now),
        provenance=_provenance(req_p10),
        transport=ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "access", "se-smhi-p10-s2357-ca-csv"),)
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "p10_2357"),
    )
    assert res_p10.issues == ()
    assert res_p10.canonical_rows.height == 10  # Jan..Oct 2026
    assert res_p10.canonical_rows["time"][0] == datetime(2026, 1, 1, 0, 0)
    assert res_p10.canonical_rows["time"][-1] == datetime(2026, 10, 1, 0, 0)
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in res_p10.outcomes)

    # 4. water_temperature (p4/80057 ALBY KRV TEMP -> 1 archive GET, degC, O quality)
    req_p4 = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("80057",),
        products=(ProductId("water_temperature"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(1975, 1, 3)),
            WindowEndpoint.from_datetime(datetime(1975, 1, 10)),
        ),
        known_series=(source_series("80057", "water_temperature"),),
    )
    res_p4 = drive(
        req_p4,
        _stages(now),
        provenance=_provenance(req_p4),
        transport=ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "access", "se-smhi-p4-s80057-ca-csv"),)
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "p4_80057"),
    )
    assert res_p4.issues == ()
    assert res_p4.canonical_rows.height == 8
    assert set(res_p4.canonical_rows["unit"].to_list()) == {"degC"}
    assert set(res_p4.annotations.observation_tables[SE_SMHI_QUALITY_SCHEMA.schema_id].rows["quality"].to_list()) == {
        "O"
    }


@pytest.mark.recorded(_SCOPE)
def test_recorded_long_running_p2_364_three_period_overlap_dedup_and_offline_cache_reuse(
    retained_evidence_root: Path, tmp_path: Path
) -> None:
    now = datetime(2026, 12, 21, 21, 0, tzinfo=UTC)
    store = StoreRoot(tmp_path / "p2_364_store")
    known = source_series("364", "discharge_15min")
    scope = SeriesScope(provider_ids=("se_smhi",), station_ids=("364",), product_ids=("discharge_15min",))

    # Replay 59-year 2,094,551-row archive + latest-day (56 overlap, 129 newer) + latest-hour (4 overlap, 2 newer).
    req_recent = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("364",),
        products=(ProductId("discharge_15min"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 20, 10, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21, 20, 30)),
        ),
        known_series=(known,),
        scope=scope,
    )
    res_recent = drive(
        req_recent,
        _stages(now),
        provenance=_provenance(req_recent),
        transport=ReplayTransport(
            (
                _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s364-ca-csv"),
                _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s364-latest-day-csv"),
                _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s364-latest-hour-csv"),
            )
        ),
        cache="reuse",
        store=store,
        receipts=ReceiptMode.INCLUDE,
    )
    assert res_recent.issues == ()
    times = res_recent.canonical_rows["time"].to_list()
    # 8 archive rows (10:00..11:45) + 129 latest-day-only (12:00..20:00 next day) + 2 latest-hour-only (20:15, 20:30)
    assert len(times) == 8 + 129 + 2
    assert len(times) == len(set(times))
    assert times == sorted(times)
    assert times[0] == datetime(2026, 12, 20, 10, 0)
    assert times[-1] == datetime(2026, 12, 21, 20, 30)
    assert res_recent.annotations.observation_tables[SE_SMHI_QUALITY_SCHEMA.schema_id].rows.height == len(times)
    assert len(res_recent.provenance.calls_made) == 3

    # Historical sub-window inside corrected-archive hits cache="reuse" offline with 0 network calls!
    req_hist = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("364",),
        products=(ProductId("discharge_15min"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 20, 10, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 20, 11, 45)),
        ),
        known_series=(known,),
        scope=scope,
    )
    res_hist = drive(
        req_hist,
        _stages(now),
        provenance=_provenance(req_hist),
        transport=ReplayTransport(()),
        cache="reuse",
        store=store,
    )
    assert res_hist.canonical_rows.height == 8
    assert res_hist.canonical_rows["time"][0] == datetime(2026, 12, 20, 10, 0)
    assert res_hist.canonical_rows["time"][-1] == datetime(2026, 12, 20, 11, 45)


@pytest.mark.recorded(_SCOPE)
def test_recorded_active_p1_1069_100pct_overlap_rolling_no_contract_error(
    retained_evidence_root: Path, tmp_path: Path
) -> None:
    now = datetime(2026, 12, 21, 21, 0, tzinfo=UTC)
    req = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("1069",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2026, 12, 18)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21)),
        ),
        known_series=(source_series("1069", "discharge_daily"),),
    )
    res = drive(
        req,
        _stages(now),
        provenance=_provenance(req),
        transport=ReplayTransport(
            (
                _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p1-s1069-ca-ret-csv"),
                _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p1-s1069-latest-day-csv"),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "p1_1069"),
    )
    assert res.issues == ()
    assert res.canonical_rows["time"].to_list() == [
        datetime(2026, 12, 18, 0, 0),
        datetime(2026, 12, 19, 0, 0),
        datetime(2026, 12, 20, 0, 0),
    ]
    assert any(o.status is OutcomeStatus.UNRESOLVED for o in res.outcomes)
    assert len(res.provenance.calls_made) == 2


@pytest.mark.recorded(_SCOPE)
def test_recorded_inactive_rolling_404_header_only_archive_and_invalid_station_404(
    retained_evidence_root: Path, tmp_path: Path
) -> None:
    now = datetime(2026, 12, 21, 21, 0, tzinfo=UTC)

    # 1. Inactive p1/10434: archive succeeds + latest-day returns HTTP 404 -> non-fatal skip, URL preserved in provenance.
    req_10434 = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("10434",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2012, 9, 1)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21)),
        ),
        known_series=(source_series("10434", "discharge_daily"),),
    )
    res_10434 = drive(
        req_10434,
        _stages(now),
        provenance=_provenance(req_10434),
        transport=ReplayTransport(
            (
                _envelope_from_capture(retained_evidence_root, "catalogue", "se-smhi-edge-p1-s10434-ca-csv"),
                _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p1-s10434-latest-day-csv"),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "inact_10434"),
    )
    assert not res_10434.canonical_rows.is_empty()
    assert not any(o.status is OutcomeStatus.FAILED for o in res_10434.outcomes)
    assert any("period/latest-day/data.csv" in str(c.get("url", "")) for c in res_10434.provenance.calls_made)

    # 2. Inactive p2/8: archive succeeds + latest-day & latest-hour return HTTP 404 -> non-fatal skip, URLs preserved.
    req_p2_8 = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("8",),
        products=(ProductId("discharge_15min"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2015, 6, 1, 0, 0)),
            WindowEndpoint.from_datetime(datetime(2026, 12, 21, 20, 0)),
        ),
        known_series=(source_series("8", "discharge_15min"),),
    )
    res_p2_8 = drive(
        req_p2_8,
        _stages(now),
        provenance=_provenance(req_p2_8),
        transport=ReplayTransport(
            (
                _envelope_from_capture(retained_evidence_root, "catalogue", "se-smhi-edge-p2-s8-ca-csv"),
                _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s8-latest-day-csv"),
                _envelope_from_capture(retained_evidence_root, "step4", "se-smhi-p2-s8-latest-hour-csv"),
            )
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "inact_8"),
    )
    assert not res_p2_8.canonical_rows.is_empty()
    assert not any(o.status is OutcomeStatus.FAILED for o in res_p2_8.outcomes)
    urls_8 = {str(c.get("url", "")) for c in res_p2_8.provenance.calls_made}
    assert any("period/latest-day/data.csv" in u for u in urls_8)
    assert any("period/latest-hour/data.csv" in u for u in urls_8)

    # 3. Header-only 0-row archive p2/90038 -> UNRESOLVED + INCOMPLETE (never EMPTY).
    req_90038 = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("90038",),
        products=(ProductId("discharge_15min"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2020, 1, 1, 0, 0)),
            WindowEndpoint.from_datetime(datetime(2020, 1, 2, 0, 0)),
        ),
        known_series=(source_series("90038", "discharge_15min"),),
    )
    res_90038 = drive(
        req_90038,
        _stages(now),
        provenance=_provenance(req_90038),
        transport=ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "catalogue", "se-smhi-edge-p2-s90038-ca-csv"),)
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "hdr_90038"),
    )
    assert res_90038.canonical_rows.is_empty()
    assert [o.status for o in res_90038.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert [inv.completeness for inv in res_90038.inventories] == [InventoryCompleteness.INCOMPLETE]

    # 4. Invalid station corrected-archive 404 (p1/99999999) -> FAILED + source.http_not_found.
    req_404 = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("99999999",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2024, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2024, 1, 2)),
        ),
    )
    res_404 = drive(
        req_404,
        _stages(now),
        provenance=_provenance(req_404),
        transport=ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "access", "se-smhi-err-invalid-station-ca-csv"),)
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "err_404"),
    )
    assert res_404.canonical_rows.is_empty()
    assert [o.status for o in res_404.outcomes] == [OutcomeStatus.FAILED]
    assert any(i.code == "source.http_not_found" for i in res_404.issues)


@pytest.mark.recorded(_SCOPE)
def test_recorded_requested_start_offline_cache_reuse_and_post_record_unresolved(
    retained_evidence_root: Path, tmp_path: Path
) -> None:
    now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    store = StoreRoot(tmp_path / "abisko_start_store")
    known = source_series("2357", "discharge_daily")
    scope = SeriesScope(provider_ids=("se_smhi",), station_ids=("2357",), product_ids=("discharge_daily",))

    # p1/2357 ABISKO starts 1984-08-17; querying 1980-01-01..1984-08-20 covers [1980-01-01, 2026-12-20]
    # so repeat cache="reuse" queries over 1980..1984-08-20 hit local store offline with 0 HTTP calls!
    req_start = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("2357",),
        products=(ProductId("discharge_daily"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(1980, 1, 1)),
            WindowEndpoint.from_datetime(datetime(1984, 8, 20)),
        ),
        known_series=(known,),
        scope=scope,
    )
    first = drive(
        req_start,
        _stages(now),
        provenance=_provenance(req_start),
        transport=ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "access", "se-smhi-p1-s2357-ca-csv"),)
        ),
        cache="reuse",
        store=store,
    )
    assert first.canonical_rows.height == 4  # 1984-08-17..20
    assert any(inv.completeness is InventoryCompleteness.COMPLETE for inv in first.inventories)

    second = drive(
        req_start,
        _stages(now),
        provenance=_provenance(req_start),
        transport=ReplayTransport(()),
        cache="reuse",
        store=store,
    )
    assert second.canonical_rows.height == 4
    assert second.canonical_rows["time"].to_list() == first.canonical_rows["time"].to_list()

    # Post-record query on p4/80057 (ends 1975-12-30) -> UNRESOLVED only (never EMPTY).
    req_post = ObservationRequest(
        provider_id=ProviderId("se_smhi"),
        stations=("80057",),
        products=(ProductId("water_temperature"),),
        window=RequestedWindow(
            WindowEndpoint.from_datetime(datetime(2020, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2020, 1, 10)),
        ),
        known_series=(source_series("80057", "water_temperature"),),
    )
    res_post = drive(
        req_post,
        _stages(now),
        provenance=_provenance(req_post),
        transport=ReplayTransport(
            (_envelope_from_capture(retained_evidence_root, "access", "se-smhi-p4-s80057-ca-csv"),)
        ),
        cache="bypass",
        store=StoreRoot(tmp_path / "post_p4"),
    )
    assert res_post.canonical_rows.is_empty()
    assert [o.status for o in res_post.outcomes] == [OutcomeStatus.UNRESOLVED]
