"""Recorded-evidence parser and lookup replay tests for Belgium (Flanders) Waterinfo VMM (`be_vmm`)."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from types import MappingProxyType

import polars as pl
import pytest

from rivretrieve._internal.catalogues.source_series import catalogue_series
from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.be_vmm.annotations import BE_VMM_QUALITY_SCHEMA
from rivretrieve._internal.providers.be_vmm.config import (
    BeVmmTimeseriesListCoordinates,
    BeVmmTimeseriesValuesCoordinates,
    config,
)
from rivretrieve._internal.providers.be_vmm.parse import parse, resolve_timeseries_list
from rivretrieve._internal.providers.be_vmm.series import PRODUCT_BY_ID
from rivretrieve._internal.source_series import OutcomeStatus
from rivretrieve._internal.time_axis import TimeAxis
from tests._catalogue import catalogue_reader

_SCOPE = "maintenance/observations/be_vmm/retrieval"


def _load_capture(root: Path, stem: str) -> tuple[bytes, dict[str, object]]:
    receipt = json.loads((root / _SCOPE / "receipts" / f"{stem}.receipt.json").read_text(encoding="utf-8"))
    hop = receipt["hops"][-1]
    body = (root / _SCOPE / hop["body_file"]).read_bytes()
    assert hashlib.sha256(body).hexdigest() == hop["sha256"]
    return body, hop


def _make_payload(
    station: str,
    product_id: str,
    coords: BeVmmTimeseriesValuesCoordinates | BeVmmTimeseriesListCoordinates,
    body: bytes,
    hop: dict[str, object],
    stem: str,
    *,
    known_series: tuple = (),
) -> Payload:
    retrieved = datetime.fromisoformat(str(hop["body_received_at"]).replace("Z", "+00:00"))
    return Payload(
        station_products=((station, ProductId(product_id)),),
        content=body,
        origin=SourceCallOrigin(
            url=str(hop["executed_url"]),
            request_parameters=MappingProxyType({}),
            status_code=int(str(hop["status"])),
            content_type=str((hop.get("headers") or {}).get("Content-Type", "application/json")),
            retrieved_at=retrieved,
            source_path="/tsmdownload/KiWIS/KiWIS",
            query=UnknownOriginFact(),
        ),
        source_coordinates=SourceCoordinates(coords),
        fetch_window=_make_fetch_window(
            WindowEndpoint(1970, 1, 1, 0, 0, 0, 0),
            WindowEndpoint(2031, 1, 1, 0, 0, 0, 0),
        ),
        acquisition_axis=TimeAxis.UTC,
        acquisition_id=stem,
        prerequisite_calls=(),
        known_series=known_series,
    )


@pytest.mark.recorded(_SCOPE)
def test_recorded_vmm_values_lookups_relabs_ohist_nulls_empty_and_500_replay(
    retained_evidence_root: Path,
) -> None:
    cfg = config()
    artifact = catalogue_reader("be_vmm").artifact
    pkg_series, _ = catalogue_series(artifact)
    by_pair = {(s.station_id, s.product_id): s for s in pkg_series}

    # 1. DST transition daily discharge (L01_428)
    body, hop = _load_capture(retained_evidence_root, "ret-L01-428-q-daggem-dst")
    known = by_pair[("L01_428", "discharge_daily_mean")]
    res = parse(
        _make_payload(
            "L01_428",
            "discharge_daily_mean",
            BeVmmTimeseriesValuesCoordinates("discharge_daily_mean", ts_id="67032042"),
            body,
            hop,
            "ret-L01-428-q-daggem-dst",
            known_series=(known,),
        ),
        cfg,
    )
    assert res.issues == ()
    assert res.rows.height == 8
    assert res.rows["time_zone"].unique().to_list() == ["+01:00"]
    assert res.rows["series_id"].unique().to_list() == [known.series_id]
    assert res.rows["facts_id"].unique().to_list() == [known.facts[0].facts_id]
    assert [o.status for o in res.outcomes] == [OutcomeStatus.SUCCESS]

    # 2. 1-year 15-min chunk (35,136 rows) and 5-year hourly chunk (37,864 rows)
    for stem, pid, tid, expected_rows in (
        ("ret-L01-428-q-pv15-1yr", "discharge_15min", "67053042", 35_136),
        ("ret-L01-428-q-p60-5yr", "discharge_hourly", "67052042", 37_864),
    ):
        body, hop = _load_capture(retained_evidence_root, stem)
        known_p = by_pair[("L01_428", pid)]
        parsed = parse(
            _make_payload(
                "L01_428",
                pid,
                BeVmmTimeseriesValuesCoordinates(pid, ts_id=tid),
                body,
                hop,
                stem,
                known_series=(known_p,),
            ),
            cfg,
        )
        assert parsed.issues == ()
        assert parsed.rows.height == expected_rows
        assert parsed.rows["series_id"].unique().to_list() == [known_p.series_id]

    # 3. 15m.Cmd.Pv.RelAbs (L05_407 -> Absolute Value 14.426 m TAW) vs 15m.Cmd.Pv.Abs (KL08_234 -> Value 19.72 m TAW)
    body_rel, hop_rel = _load_capture(retained_evidence_root, "ret-L05-407-h15-relabs")
    res_rel = parse(
        _make_payload(
            "L05_407",
            "stage_15min",
            BeVmmTimeseriesValuesCoordinates("stage_15min", ts_id="3374042"),
            body_rel,
            hop_rel,
            "ret-L05-407-h15-relabs",
            known_series=(by_pair[("L05_407", "stage_15min")],),
        ),
        cfg,
    )
    assert res_rel.issues == ()
    assert res_rel.rows["value"][0] == pytest.approx(14.426)

    body_abs, hop_abs = _load_capture(retained_evidence_root, "ret-ext-ovl-h15-abs")
    res_abs = parse(
        _make_payload(
            "KL08_234",
            "stage_15min",
            BeVmmTimeseriesValuesCoordinates("stage_15min", ts_id="209273042"),
            body_abs,
            hop_abs,
            "ret-ext-ovl-h15-abs",
        ),
        cfg,
    )
    assert res_abs.issues == ()
    assert res_abs.rows["value"][0] == pytest.approx(19.72)

    # 4. Published missing slot (Value=null, Quality Code=-1) on L04_00E Qhis
    body_gap, hop_gap = _load_capture(retained_evidence_root, "ret-L04-00E-qhis-null-minus1")
    res_gap = parse(
        _make_payload(
            "L04_00E",
            "discharge_daily_mean",
            BeVmmTimeseriesValuesCoordinates("discharge_daily_mean", ts_id="67751042"),
            body_gap,
            hop_gap,
            "ret-L04-00E-qhis-null-minus1",
            known_series=(by_pair[("L04_00E", "discharge_daily_mean")],),
        ),
        cfg,
    )
    assert res_gap.issues == ()
    assert res_gap.rows["value"].null_count() == 1
    q_ann = res_gap.annotations.observation_tables[BE_VMM_QUALITY_SCHEMA.schema_id].rows
    assert q_ann.filter(pl.col("quality_code") == -1).height == 1

    # 5. Historical O.Hist.DagGem (HIS_L_10-2, 1975) at 01:00+01:00
    body_his, hop_his = _load_capture(retained_evidence_root, "ret-HIS-L-10-2-ohist-1975")
    res_his = parse(
        _make_payload(
            "HIS_L_10-2",
            "stage_historical_daily_mean",
            BeVmmTimeseriesValuesCoordinates("stage_historical_daily_mean", ts_id="28095042"),
            body_his,
            hop_his,
            "ret-HIS-L-10-2-ohist-1975",
        ),
        cfg,
    )
    assert res_his.issues == ()
    assert res_his.rows.height == 14
    assert all(dt.hour == 1 and dt.minute == 0 for dt in res_his.rows["time"].to_list())

    # 6. Water temperature (IMC_687010 DagGem & Pv.15)
    for stem, pid, tid in (
        ("ret-IMC-687010-wt-daggem", "water_temperature_daily_mean", "265515042"),
        ("ret-IMC-687010-wt-pv15", "water_temperature_15min", "265516042"),
    ):
        body_wt, hop_wt = _load_capture(retained_evidence_root, stem)
        res_wt = parse(
            _make_payload(
                "IMC_687010",
                pid,
                BeVmmTimeseriesValuesCoordinates(pid, ts_id=tid),
                body_wt,
                hop_wt,
                stem,
                known_series=(by_pair[("IMC_687010", pid)],),
            ),
            cfg,
        )
        assert res_wt.issues == ()
        assert res_wt.rows.height >= 9

    # 7. Empty future window (2030) -> EMPTY
    body_empty, hop_empty = _load_capture(retained_evidence_root, "ret-L01-428-q-daggem-empty-2030")
    res_empty = parse(
        _make_payload(
            "L01_428",
            "discharge_daily_mean",
            BeVmmTimeseriesValuesCoordinates("discharge_daily_mean", ts_id="67032042"),
            body_empty,
            hop_empty,
            "ret-L01-428-q-daggem-empty-2030",
        ),
        cfg,
    )
    assert res_empty.rows.is_empty()
    assert [o.status for o in res_empty.outcomes] == [OutcomeStatus.EMPTY]

    # 8. getTimeseriesList lookup + ["No matches."] + invalid ts_id HTTP 500 error body
    body_lkp, _ = _load_capture(retained_evidence_root, "ret-tslist-L01-428-daggem")
    assert resolve_timeseries_list(body_lkp, "L01_428", PRODUCT_BY_ID["discharge_daily_mean"]) == "67032042"

    body_unk, hop_unk = _load_capture(retained_evidence_root, "ret-tslist-unknown-station")
    res_unk = parse(
        _make_payload(
            "INVALID999",
            "discharge_daily_mean",
            BeVmmTimeseriesListCoordinates("discharge_daily_mean", "DagGem"),
            body_unk,
            hop_unk,
            "ret-tslist-unknown-station",
        ),
        cfg,
    )
    assert [o.status for o in res_unk.outcomes] == [OutcomeStatus.NO_MATCH]

    body_err, hop_err = _load_capture(retained_evidence_root, "ret-invalid-tsid-error")
    assert int(str(hop_err["status"])) == 500
    res_err = parse(
        _make_payload(
            "L01_428",
            "discharge_daily_mean",
            BeVmmTimeseriesValuesCoordinates("discharge_daily_mean", ts_id="999999999"),
            body_err,
            hop_err,
            "ret-invalid-tsid-error",
        ),
        cfg,
    )
    assert [o.status for o in res_err.outcomes] == [OutcomeStatus.FAILED]
    assert [i.code for i in res_err.issues] == ["source.unsupported_structure"]
