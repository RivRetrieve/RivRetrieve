"""Tests for Germany (Rhineland-Palatinate) LfU RLP (``de_rlp``) Step 3 series identity and physical facts."""

from __future__ import annotations

import pytest

from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_series import ClippingAxis, EvidenceState, admission


def test_physical_facts_and_admission_for_all_four_products() -> None:
    from rivretrieve._internal.providers.de_rlp.series import (
        PRODUCT_SPECS,
        SPECS_BY_PRODUCT_ID,
        physical_facts,
    )

    assert [spec.product_id for spec in PRODUCT_SPECS] == ["P15_Q", "P15_W", "PTM_Q", "PTM_W"]

    # PTM_Q: daily mean discharge in m³/s -> m3/s (factor 1.0)
    ptm_q = physical_facts(SPECS_BY_PRODUCT_ID["PTM_Q"])
    assert ptm_q.quantity.state is EvidenceState.KNOWN and ptm_q.quantity.value == "discharge"
    assert ptm_q.source_unit.state is EvidenceState.KNOWN and ptm_q.source_unit.value == "m³/s"
    assert ptm_q.normalized_unit == "m3/s"
    assert ptm_q.frequency.state is EvidenceState.KNOWN and ptm_q.frequency.value == "P1D"
    assert ptm_q.statistic.state is EvidenceState.KNOWN and ptm_q.statistic.value == "mean"
    assert ptm_q.clipping_axis is ClippingAxis.CALENDAR_DATE
    assert ptm_q.vertical_reference.state is EvidenceState.NOT_ESTABLISHED
    assert ptm_q.vertical_datum.state is EvidenceState.NOT_ESTABLISHED
    assert ptm_q.time_zone.state is EvidenceState.SOURCE_SILENT
    assert ptm_q.day_definition.state is EvidenceState.SOURCE_SILENT
    assert ptm_q.temporal_support.state is EvidenceState.SOURCE_SILENT
    assert ptm_q.timestamp_anchor.state is EvidenceState.SOURCE_SILENT
    assert ptm_q.label_time is None
    adm_q = admission(ptm_q)
    assert adm_q.status == "supported"
    assert adm_q.target_unit == "m3/s"
    assert adm_q.factor == 1.0
    assert adm_q.offset == 0.0

    # P15_Q: 15-minute discharge, statistic explicitly SOURCE_SILENT
    p15_q = physical_facts(SPECS_BY_PRODUCT_ID["P15_Q"])
    assert p15_q.frequency.state is EvidenceState.KNOWN and p15_q.frequency.value == "PT15M"
    assert p15_q.statistic.state is EvidenceState.SOURCE_SILENT and p15_q.statistic.value is None
    assert p15_q.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert admission(p15_q).status == "supported"
    assert admission(p15_q).factor == 1.0

    # PTM_W: daily mean stage in cm -> m (factor 0.01), per-station vertical_datum
    ptm_w_2016 = physical_facts(SPECS_BY_PRODUCT_ID["PTM_W"], pnp_datum="DHHN2016")
    ptm_w_92 = physical_facts(SPECS_BY_PRODUCT_ID["PTM_W"], pnp_datum="DHHN92")
    ptm_w_none = physical_facts(SPECS_BY_PRODUCT_ID["PTM_W"], pnp_datum=None)
    for pf in (ptm_w_2016, ptm_w_92, ptm_w_none):
        assert pf.quantity.value == "stage"
        assert pf.source_unit.value == "cm"
        assert pf.normalized_unit == "cm"
        assert pf.frequency.value == "P1D"
        assert pf.statistic.value == "mean"
        assert pf.clipping_axis is ClippingAxis.CALENDAR_DATE
        assert pf.vertical_reference.state is EvidenceState.KNOWN
        assert pf.vertical_reference.value == "gauge_zero"
        assert pf.time_zone.state is EvidenceState.SOURCE_SILENT
        assert pf.day_definition.state is EvidenceState.SOURCE_SILENT
        assert pf.temporal_support.state is EvidenceState.SOURCE_SILENT
        assert pf.timestamp_anchor.state is EvidenceState.SOURCE_SILENT
        assert pf.label_time is None
        adm_w = admission(pf)
        assert adm_w.status == "supported"
        assert adm_w.target_unit == "m"
        assert adm_w.factor == 0.01
        assert adm_w.offset == 0.0

    assert ptm_w_2016.vertical_datum.state is EvidenceState.KNOWN
    assert ptm_w_2016.vertical_datum.value == "DHHN2016"
    assert ptm_w_92.vertical_datum.state is EvidenceState.KNOWN
    assert ptm_w_92.vertical_datum.value == "DHHN92"
    assert ptm_w_none.vertical_datum.state is EvidenceState.SOURCE_SILENT
    assert ptm_w_none.vertical_datum.value is None
    assert len({ptm_w_2016.facts_id, ptm_w_92.facts_id, ptm_w_none.facts_id}) == 3

    # P15_W: 15-minute stage, statistic SOURCE_SILENT, gauge_zero + per-station vertical_datum
    p15_w = physical_facts(SPECS_BY_PRODUCT_ID["P15_W"], pnp_datum="DHHN2016")
    assert p15_w.frequency.value == "PT15M"
    assert p15_w.statistic.state is EvidenceState.SOURCE_SILENT
    assert p15_w.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert p15_w.vertical_reference.value == "gauge_zero"
    assert p15_w.vertical_datum.value == "DHHN2016"
    assert admission(p15_w).factor == 0.01


def test_source_series_identity_stability_and_validation() -> None:
    from rivretrieve._internal.providers.de_rlp.series import SOURCE_NAMESPACE, source_series

    s1 = source_series("2718040300", "PTM_W", pnp_datum="DHHN2016")
    s2 = source_series("2718040300", "PTM_W", pnp_datum="DHHN2016")
    assert s1 == s2
    assert s1.identity.namespace == SOURCE_NAMESPACE
    assert s1.identity.published_id == "PTM/W"
    assert s1.variant is None

    # Discharge ignores pnp_datum so facts_id stays identical across stations
    q1 = source_series("2718040300", "PTM_Q", pnp_datum="DHHN2016")
    q2 = source_series("2540080400", "PTM_Q", pnp_datum=None)
    assert q1.facts[0].facts_id == q2.facts[0].facts_id

    with pytest.raises(FatalContractError):
        source_series("12345", "PTM_Q")
    with pytest.raises(FatalContractError):
        source_series("2718040300", "PTM_WT")
    with pytest.raises(FatalContractError):
        source_series("2718040300", "PTM_W", pnp_datum="NHN")
    with pytest.raises(FatalContractError):
        source_series("2718040300", "PTM_W", pnp_datum="-")


def test_build_source_descriptions_groups_stage_by_vertical_datum() -> None:
    from rivretrieve._internal.providers.de_rlp.series import build_source_descriptions

    datum_map = {
        "2718040300": "DHHN2016",
        "2540080400": "DHHN92",
        "2377050700": None,
    }
    pairs = tuple((sid, pid) for sid in datum_map for pid in ("P15_Q", "P15_W", "PTM_Q", "PTM_W"))
    descs = build_source_descriptions(pairs, pnp_datum_by_station=datum_map)

    assert descs.provider_id == "de_rlp"
    # 1 group each for P15_Q and PTM_Q + 3 datum groups each for P15_W and PTM_W = 8 groups
    assert len(descs.descriptions) == 8
    covered = {(sid, d.product_id) for d in descs.descriptions for sid in d.station_ids}
    assert covered == set(pairs)


def test_packaged_de_rlp_offline_discovery_filtering_by_physical_facts() -> None:
    import polars as pl

    import rivretrieve as rr

    # 1. Daily mean discharge -> PTM_Q (138 stations)
    ptm_q = rr.as_frame(rr.find(provider="de_rlp", quantity="discharge", frequency="P1D", statistic="mean"))
    assert ptm_q.height == 138
    assert ptm_q["product_id"].unique().to_list() == ["PTM_Q"]
    assert ptm_q["admission"].unique().to_list() == ["supported"]
    assert ptm_q["source_unit"].unique().to_list() == ["m³/s"]
    assert ptm_q["normalized_unit"].unique().to_list() == ["m3/s"]
    assert ptm_q["unit"].unique().to_list() == ["m3/s"]

    # 2. Daily mean stage -> PTM_W (138 stations, cm -> m, gauge_zero, per-station vertical_datum)
    ptm_w = rr.as_frame(rr.find(provider="de_rlp", quantity="stage", frequency="P1D", statistic="mean"))
    assert ptm_w.height == 138
    assert ptm_w["product_id"].unique().to_list() == ["PTM_W"]
    assert ptm_w["admission"].unique().to_list() == ["supported"]
    assert ptm_w["source_unit"].unique().to_list() == ["cm"]
    assert ptm_w["normalized_unit"].unique().to_list() == ["cm"]
    assert ptm_w["unit"].unique().to_list() == ["m"]
    assert ptm_w["vertical_reference"].unique().to_list() == ["gauge_zero"]
    assert ptm_w.filter(pl.col("vertical_datum") == "DHHN2016").height == 128
    assert ptm_w.filter(pl.col("vertical_datum") == "DHHN92").height == 4
    assert ptm_w.filter(pl.col("vertical_datum_state") == "source_silent").height == 6

    # 3. 15-minute series -> P15_Q + P15_W (276 series, statistic_state=source_silent)
    p15 = rr.as_frame(rr.find(provider="de_rlp", frequency="PT15M"))
    assert p15.height == 276
    assert sorted(p15["product_id"].unique().to_list()) == ["P15_Q", "P15_W"]
    assert p15["admission"].unique().to_list() == ["supported"]
    assert p15["statistic_state"].unique().to_list() == ["source_silent"]
    p15_w = p15.filter(pl.col("product_id") == "P15_W")
    assert p15_w["vertical_reference"].unique().to_list() == ["gauge_zero"]
    assert p15_w.filter(pl.col("vertical_datum") == "DHHN2016").height == 128
    assert p15_w.filter(pl.col("vertical_datum") == "DHHN92").height == 4
    assert p15_w.filter(pl.col("vertical_datum_state") == "source_silent").height == 6

    # 4. All 552 series retain SOURCE_SILENT temporal fields
    all_rows = rr.as_frame(rr.find(provider="de_rlp"))
    assert all_rows.height == 552
    assert all_rows["admission"].unique().to_list() == ["supported"]
    for col in ("time_zone_state", "day_definition_state", "temporal_support_state", "timestamp_anchor_state"):
        assert all_rows[col].unique().to_list() == ["source_silent"]
