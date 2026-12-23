"""Boundary probes are source-backed, small, and complete for every ported product."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import polars as pl
import pytest

import rivretrieve as rr
from rivretrieve._internal.boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    BoundaryProbe,
    BoundaryProbeContractError,
    BoundaryProbeHarness,
    StoreBoundaryProbe,
    WallClockExpectation,
    manifest_boundary_obligations,
    run_manifest_boundary_probes,
)
from rivretrieve._internal.discovery import EmptySelectionError
from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    UnknownOriginFact,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.providers.registration import load_manifest
from rivretrieve._internal.recordings import RecordedRequest, RecordingEnvelope, ReplayTransport
from rivretrieve._internal.store import StoreQuery, StoreRoot
from rivretrieve._internal.transport import HttpMethod, TransportRequest

_PROVIDER = ProviderId("provider")
_PRODUCT = ProductId("flow_instantaneous")
_ASSERTIONS = {
    READING_COUNT: 2,
    FIRST_WALL_CLOCK_TIME: WallClockExpectation("2026-01-01T23:00:00", "+01:00"),
    LAST_WALL_CLOCK_TIME: WallClockExpectation("2026-01-02T00:00:00", "+01:00"),
}


def _recording() -> RecordingEnvelope:
    return RecordingEnvelope(
        request=RecordedRequest(
            HttpMethod.GET,
            "https://source.test/observations",
            {"start": "2026-01-01", "end": "2026-01-02"},
            ordinary_headers={"User-Agent": "RivRetrieve"},
        ),
        content=b'{"values":[]}',
        status_code=200,
        retrieved_at=datetime(2026, 1, 3, 4, 5, tzinfo=UTC),
        content_type="application/json",
    )


def _frame() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "time": [datetime(2026, 1, 1, 23), datetime(2026, 1, 2)],
            "time_zone": ["+01:00", "+01:00"],
            "value": [10.0, 11.0],
        }
    )


def test_invented_payload_cannot_ground_probe_and_runner_does_not_run() -> None:
    unknown = UnknownOriginFact()
    invented_payload = Payload(
        source_coordinates=SourceCoordinates("flow"),
        station_products=(("station", _PRODUCT),),
        fetch_window=_make_fetch_window(
            WindowEndpoint.from_datetime(datetime(2026, 1, 1)),
            WindowEndpoint.from_datetime(datetime(2026, 1, 2)),
        ),
        content=b"invented",
        origin=SourceCallOrigin(unknown, unknown, unknown, unknown, unknown, unknown, unknown),
        prerequisite_calls=(),
    )
    ran = False

    def run_probe(_replay: object) -> pl.DataFrame:
        nonlocal ran
        ran = True
        return _frame()

    probe = BoundaryProbe(
        _PROVIDER,
        _PRODUCT,
        (cast("RecordingEnvelope", invented_payload),),
        _ASSERTIONS,
        run_probe,
    )
    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))

    with pytest.raises(
        BoundaryProbeContractError,
        match="no RecordingEnvelope carrying a recorded request and retrieval instant",
    ):
        harness.register(probe)

    assert ran is False


def test_oversized_probe_is_refused_naming_extra_assertion_without_running() -> None:
    ran = False

    def run_probe(_replay: object) -> pl.DataFrame:
        nonlocal ran
        ran = True
        return _frame()

    probe = BoundaryProbe(
        _PROVIDER,
        _PRODUCT,
        (_recording(),),
        {**_ASSERTIONS, "first_value": 10.0},
        run_probe,
    )
    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))

    with pytest.raises(BoundaryProbeContractError, match="extra assertion.*first_value"):
        harness.register(probe)

    assert ran is False


def test_unprobed_provider_product_is_refused_by_name_without_running_other_probe() -> None:
    ran = False

    def run_probe(_replay: object) -> pl.DataFrame:
        nonlocal ran
        ran = True
        return _frame()

    harness = BoundaryProbeHarness(
        (
            (_PROVIDER, _PRODUCT),
            (ProviderId("unprobed_provider"), ProductId("unprobed_product")),
        )
    )
    harness.register(BoundaryProbe(_PROVIDER, _PRODUCT, (_recording(),), _ASSERTIONS, run_probe))

    with pytest.raises(
        BoundaryProbeContractError,
        match="unprobed_provider/unprobed_product",
    ):
        harness.run()

    assert ran is False


def test_registered_probe_replays_and_checks_the_three_literals() -> None:
    def run_probe(replay: object) -> pl.DataFrame:
        # The runner resolves the recorded interaction through replay.
        assert isinstance(replay, ReplayTransport)
        replay.send(
            TransportRequest(
                HttpMethod.GET,
                "https://source.test/observations",
                params={"start": "2026-01-01", "end": "2026-01-02"},
            )
        )
        return _frame()

    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))
    harness.register(BoundaryProbe(_PROVIDER, _PRODUCT, (_recording(),), _ASSERTIONS, run_probe))

    (result,) = harness.run()

    assert result.equals(_frame())


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_ba_fhmzbih_daily_mean_absent_and_unestablished_physical_request_refused(monkeypatch) -> None:
    product_id = "discharge_daily_mean"
    assert product_id not in rr.products("ba_fhmzbih")
    selection = rr.find(
        provider="ba_fhmzbih",
        station="4024",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    assert [(item.field, item.value) for item in selection.scope.predicates] == [
        ("quantity", "discharge"),
        ("frequency", "P1D"),
        ("statistic", "mean"),
    ]

    def forbidden_transport():
        pytest.fail("Unestablished physical selection must not start retrieval")

    monkeypatch.setattr("rivretrieve._internal.discovery.HttpClient", forbidden_transport)

    with pytest.raises(EmptySelectionError, match="ba_fhmzbih") as exc_info:
        rr.fetch(selection, start="2025-03-23", end="2025-03-26")

    assert exc_info.value.reason.provider_ids == ("ba_fhmzbih",)
    assert exc_info.value.reason.station_ids == ("4024",)
    assert exc_info.value.reason.product_ids == ()
    assert tuple(rr.products("ba_fhmzbih")) == (
        "discharge_reported",
        "stage_reported",
        "water_temperature_reported",
    )


def test_probe_that_does_not_replay_its_recording_is_refused() -> None:
    def run_probe(_replay: object) -> pl.DataFrame:
        return _frame()

    harness = BoundaryProbeHarness(((_PROVIDER, _PRODUCT),))
    harness.register(BoundaryProbe(_PROVIDER, _PRODUCT, (_recording(),), _ASSERTIONS, run_probe))

    with pytest.raises(
        BoundaryProbeContractError,
        match="did not replay recorded request.*source.test/observations",
    ):
        harness.run()


def test_manifest_declarations_define_every_observation_product_obligation() -> None:
    obligations = manifest_boundary_obligations(load_manifest(BUILTIN_PROVIDER_IDS))
    assert obligations == (
        (ProviderId("ar_ina"), ProductId("discharge_daily_mean")),
        (ProviderId("ar_ina"), ProductId("discharge_instantaneous")),
        (ProviderId("ar_ina"), ProductId("discharge_monthly_max")),
        (ProviderId("ar_ina"), ProductId("discharge_monthly_mean")),
        (ProviderId("ar_ina"), ProductId("discharge_monthly_min")),
        (ProviderId("ar_ina"), ProductId("stage_4hourly")),
        (ProviderId("ar_ina"), ProductId("stage_daily_mean")),
        (ProviderId("ar_ina"), ProductId("stage_hourly")),
        (ProviderId("ar_ina"), ProductId("stage_instantaneous")),
        (ProviderId("ar_ina"), ProductId("stage_monthly_max")),
        (ProviderId("ar_ina"), ProductId("stage_monthly_mean")),
        (ProviderId("ar_ina"), ProductId("stage_monthly_min")),
        (ProviderId("ar_ina"), ProductId("stage_weekly_mean")),
        (ProviderId("ar_snih"), ProductId("discharge_annual_max_daily_mean")),
        (ProviderId("ar_snih"), ProductId("discharge_annual_min_daily_mean")),
        (ProviderId("ar_snih"), ProductId("discharge_daily_max_instantaneous")),
        (ProviderId("ar_snih"), ProductId("discharge_daily_mean")),
        (ProviderId("ar_snih"), ProductId("discharge_daily_min_instantaneous")),
        (ProviderId("ar_snih"), ProductId("discharge_monthly_mean")),
        (ProviderId("ar_snih"), ProductId("stage")),
        (ProviderId("ar_snih"), ProductId("stage_telemetry_raw")),
        (ProviderId("ar_snih"), ProductId("water_temperature")),
        (ProviderId("at_ehyd"), ProductId("owf_abfl_monatsmaxima")),
        (ProviderId("at_ehyd"), ProductId("owf_abfl_monatsminima")),
        (ProviderId("at_ehyd"), ProductId("owf_abfl_tagesmittel")),
        (ProviderId("at_ehyd"), ProductId("owf_wasserst_monatsmaxima")),
        (ProviderId("at_ehyd"), ProductId("owf_wasserst_monatsminima")),
        (ProviderId("at_ehyd"), ProductId("owf_wasserst_tagesmittel")),
        (ProviderId("at_ehyd"), ProductId("owf_wassertemp_monatsmittel")),
        (ProviderId("at_ehyd"), ProductId("pegel_bgis_abfluss")),
        (ProviderId("at_ehyd"), ProductId("pegel_bgis_wasserstand")),
        (ProviderId("at_ehyd"), ProductId("pegel_longterm_abfluss")),
        (ProviderId("at_ehyd"), ProductId("pegel_longterm_wasserstand")),
        (ProviderId("au_bom"), ProductId("discharge_daily_max")),
        (ProviderId("au_bom"), ProductId("discharge_daily_mean_09hr")),
        (ProviderId("au_bom"), ProductId("discharge_daily_mean_24hr")),
        (ProviderId("au_bom"), ProductId("discharge_daily_min")),
        (ProviderId("au_bom"), ProductId("discharge_hourly_mean")),
        (ProviderId("au_bom"), ProductId("discharge_monthly_mean")),
        (ProviderId("au_bom"), ProductId("discharge_yearly_mean")),
        (ProviderId("au_bom"), ProductId("stage_daily_max")),
        (ProviderId("au_bom"), ProductId("stage_daily_mean")),
        (ProviderId("au_bom"), ProductId("stage_daily_min")),
        (ProviderId("au_bom"), ProductId("stage_hourly_mean")),
        (ProviderId("au_bom"), ProductId("stage_monthly_mean")),
        (ProviderId("au_bom"), ProductId("stage_yearly_mean")),
        (ProviderId("au_bom"), ProductId("water_temperature_daily_max")),
        (ProviderId("au_bom"), ProductId("water_temperature_daily_mean")),
        (ProviderId("au_bom"), ProductId("water_temperature_daily_min")),
        (ProviderId("au_bom"), ProductId("water_temperature_monthly_mean")),
        (ProviderId("au_bom"), ProductId("water_temperature_yearly_mean")),
        (ProviderId("ba_fhmzbih"), ProductId("discharge_reported")),
        (ProviderId("ba_fhmzbih"), ProductId("stage_reported")),
        (ProviderId("ba_fhmzbih"), ProductId("water_temperature_reported")),
        (ProviderId("be_wal"), ProductId("discharge_complete")),
        (ProviderId("be_wal"), ProductId("discharge_daily_max")),
        (ProviderId("be_wal"), ProductId("discharge_daily_mean")),
        (ProviderId("be_wal"), ProductId("discharge_daily_min")),
        (ProviderId("be_wal"), ProductId("discharge_hourly_max")),
        (ProviderId("be_wal"), ProductId("discharge_hourly_mean")),
        (ProviderId("be_wal"), ProductId("discharge_hourly_min")),
        (ProviderId("be_wal"), ProductId("discharge_monthly_max")),
        (ProviderId("be_wal"), ProductId("discharge_monthly_mean")),
        (ProviderId("be_wal"), ProductId("discharge_monthly_min")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_complete")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_daily_max")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_daily_mean")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_daily_min")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_hourly_max")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_hourly_mean")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_hourly_min")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_monthly_max")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_monthly_mean")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_monthly_min")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_yearly_max")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_yearly_mean")),
        (ProviderId("be_wal"), ProductId("discharge_ultrasonic_yearly_min")),
        (ProviderId("be_wal"), ProductId("discharge_yearly_max")),
        (ProviderId("be_wal"), ProductId("discharge_yearly_mean")),
        (ProviderId("be_wal"), ProductId("discharge_yearly_min")),
        (ProviderId("be_wal"), ProductId("stage_absolute_complete")),
        (ProviderId("be_wal"), ProductId("stage_absolute_daily_max")),
        (ProviderId("be_wal"), ProductId("stage_absolute_daily_mean")),
        (ProviderId("be_wal"), ProductId("stage_absolute_daily_min")),
        (ProviderId("be_wal"), ProductId("stage_absolute_hourly_max")),
        (ProviderId("be_wal"), ProductId("stage_absolute_hourly_mean")),
        (ProviderId("be_wal"), ProductId("stage_absolute_hourly_min")),
        (ProviderId("be_wal"), ProductId("stage_absolute_monthly_max")),
        (ProviderId("be_wal"), ProductId("stage_absolute_monthly_mean")),
        (ProviderId("be_wal"), ProductId("stage_absolute_monthly_min")),
        (ProviderId("be_wal"), ProductId("stage_absolute_yearly_max")),
        (ProviderId("be_wal"), ProductId("stage_absolute_yearly_mean")),
        (ProviderId("be_wal"), ProductId("stage_absolute_yearly_min")),
        (ProviderId("be_wal"), ProductId("stage_complete")),
        (ProviderId("be_wal"), ProductId("stage_daily_max")),
        (ProviderId("be_wal"), ProductId("stage_daily_mean")),
        (ProviderId("be_wal"), ProductId("stage_daily_min")),
        (ProviderId("be_wal"), ProductId("stage_hourly_max")),
        (ProviderId("be_wal"), ProductId("stage_hourly_mean")),
        (ProviderId("be_wal"), ProductId("stage_hourly_min")),
        (ProviderId("be_wal"), ProductId("stage_monthly_max")),
        (ProviderId("be_wal"), ProductId("stage_monthly_mean")),
        (ProviderId("be_wal"), ProductId("stage_monthly_min")),
        (ProviderId("be_wal"), ProductId("stage_yearly_max")),
        (ProviderId("be_wal"), ProductId("stage_yearly_mean")),
        (ProviderId("be_wal"), ProductId("stage_yearly_min")),
        (ProviderId("be_wal"), ProductId("water_temperature_complete")),
        (ProviderId("be_wal"), ProductId("water_temperature_daily_max")),
        (ProviderId("be_wal"), ProductId("water_temperature_daily_mean")),
        (ProviderId("be_wal"), ProductId("water_temperature_daily_min")),
        (ProviderId("be_wal"), ProductId("water_temperature_hourly_max")),
        (ProviderId("be_wal"), ProductId("water_temperature_hourly_mean")),
        (ProviderId("be_wal"), ProductId("water_temperature_hourly_min")),
        (ProviderId("be_wal"), ProductId("water_temperature_monthly_max")),
        (ProviderId("be_wal"), ProductId("water_temperature_monthly_mean")),
        (ProviderId("be_wal"), ProductId("water_temperature_monthly_min")),
        (ProviderId("bg_nimh"), ProductId("discharge_daily_instantaneous")),
        (ProviderId("bg_nimh"), ProductId("stage_daily_instantaneous")),
        (ProviderId("br_ana"), ProductId("discharge_daily_mean_bruto")),
        (ProviderId("br_ana"), ProductId("discharge_daily_mean_consistido")),
        (ProviderId("br_ana"), ProductId("discharge_instantaneous")),
        (ProviderId("br_ana"), ProductId("stage_daily_mean_bruto")),
        (ProviderId("br_ana"), ProductId("stage_daily_mean_consistido")),
        (ProviderId("br_ana"), ProductId("stage_instantaneous")),
        (ProviderId("ca_eccc"), ProductId("discharge_daily_mean")),
        (ProviderId("ca_eccc"), ProductId("stage_daily_mean")),
        (ProviderId("ch_foen"), ProductId("discharge_10min_mean")),
        (ProviderId("ch_foen"), ProductId("discharge_1day_max")),
        (ProviderId("ch_foen"), ProductId("discharge_1day_mean")),
        (ProviderId("ch_foen"), ProductId("discharge_1day_min")),
        (ProviderId("ch_foen"), ProductId("discharge_1hour_mean")),
        (ProviderId("ch_foen"), ProductId("discharge_1month_max")),
        (ProviderId("ch_foen"), ProductId("discharge_1month_mean")),
        (ProviderId("ch_foen"), ProductId("discharge_1month_min")),
        (ProviderId("ch_foen"), ProductId("discharge_1year_max")),
        (ProviderId("ch_foen"), ProductId("discharge_1year_mean")),
        (ProviderId("ch_foen"), ProductId("discharge_1year_min")),
        (ProviderId("ch_foen"), ProductId("discharge_recent")),
        (ProviderId("ch_foen"), ProductId("stage_10min_mean")),
        (ProviderId("ch_foen"), ProductId("stage_1day_max")),
        (ProviderId("ch_foen"), ProductId("stage_1day_mean")),
        (ProviderId("ch_foen"), ProductId("stage_1day_min")),
        (ProviderId("ch_foen"), ProductId("stage_1hour_mean")),
        (ProviderId("ch_foen"), ProductId("stage_1month_max")),
        (ProviderId("ch_foen"), ProductId("stage_1month_mean")),
        (ProviderId("ch_foen"), ProductId("stage_1month_min")),
        (ProviderId("ch_foen"), ProductId("stage_1year_max")),
        (ProviderId("ch_foen"), ProductId("stage_1year_mean")),
        (ProviderId("ch_foen"), ProductId("stage_1year_min")),
        (ProviderId("ch_foen"), ProductId("stage_recent")),
        (ProviderId("ch_foen"), ProductId("water_temperature_10min_mean")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1day_max")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1day_mean")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1day_min")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1hour_mean")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1month_max")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1month_mean")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1month_min")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1year_max")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1year_mean")),
        (ProviderId("ch_foen"), ProductId("water_temperature_1year_min")),
        (ProviderId("ch_foen"), ProductId("water_temperature_recent")),
        (ProviderId("cl_dga"), ProductId("discharge_daily")),
        (ProviderId("cl_dga"), ProductId("discharge_monthly_mean")),
        (ProviderId("co_ideam"), ProductId("caudal_h")),
        (ProviderId("co_ideam"), ProductId("nivel_h")),
        (ProviderId("co_ideam"), ProductId("nv_media_a")),
        (ProviderId("co_ideam"), ProductId("nv_media_d")),
        (ProviderId("co_ideam"), ProductId("nv_media_m")),
        (ProviderId("co_ideam"), ProductId("nv_mn_a")),
        (ProviderId("co_ideam"), ProductId("nv_mn_d")),
        (ProviderId("co_ideam"), ProductId("nv_mn_m")),
        (ProviderId("co_ideam"), ProductId("nv_mx_a")),
        (ProviderId("co_ideam"), ProductId("nv_mx_d")),
        (ProviderId("co_ideam"), ProductId("nv_mx_m")),
        (ProviderId("co_ideam"), ProductId("q_media_a")),
        (ProviderId("co_ideam"), ProductId("q_media_d")),
        (ProviderId("co_ideam"), ProductId("q_media_m")),
        (ProviderId("co_ideam"), ProductId("q_mn_a")),
        (ProviderId("co_ideam"), ProductId("q_mn_d")),
        (ProviderId("co_ideam"), ProductId("q_mn_m")),
        (ProviderId("co_ideam"), ProductId("q_mx_a")),
        (ProviderId("co_ideam"), ProductId("q_mx_d")),
        (ProviderId("co_ideam"), ProductId("q_mx_m")),
        (ProviderId("cz_chmi"), ProductId("discharge_daily_mean")),
        (ProviderId("cz_chmi"), ProductId("discharge_hourly_mean")),
        (ProviderId("cz_chmi"), ProductId("stage_daily_mean")),
        (ProviderId("cz_chmi"), ProductId("stage_hourly_mean")),
        (ProviderId("cz_chmi"), ProductId("water_temperature_daily_mean")),
        (ProviderId("de_bayern"), ProductId("discharge_daily_max")),
        (ProviderId("de_bayern"), ProductId("discharge_daily_mean")),
        (ProviderId("de_bayern"), ProductId("discharge_daily_min")),
        (ProviderId("de_bayern"), ProductId("discharge_subdaily")),
        (ProviderId("de_bayern"), ProductId("stage_daily_max")),
        (ProviderId("de_bayern"), ProductId("stage_daily_mean")),
        (ProviderId("de_bayern"), ProductId("stage_daily_min")),
        (ProviderId("de_bayern"), ProductId("stage_subdaily")),
        (ProviderId("de_bayern"), ProductId("temperature_daily_max")),
        (ProviderId("de_bayern"), ProductId("temperature_daily_mean")),
        (ProviderId("de_bayern"), ProductId("temperature_daily_min")),
        (ProviderId("de_bayern"), ProductId("temperature_subdaily")),
        (ProviderId("de_niwis"), ProductId("abfluss")),
        (ProviderId("de_niwis"), ProductId("wasserstand")),
        (ProviderId("de_pegelonline"), ProductId("Q")),
        (ProviderId("de_pegelonline"), ProductId("TRM")),
        (ProviderId("de_pegelonline"), ProductId("TRM_WT")),
        (ProviderId("de_pegelonline"), ProductId("W")),
        (ProviderId("de_pegelonline"), ProductId("WT")),
        (ProviderId("de_rlp"), ProductId("P15_Q")),
        (ProviderId("de_rlp"), ProductId("P15_W")),
        (ProviderId("de_rlp"), ProductId("PTM_Q")),
        (ProviderId("de_rlp"), ProductId("PTM_W")),
        (ProviderId("dk_vanda"), ProductId("discharge")),
        (ProviderId("dk_vanda"), ProductId("stage")),
        (ProviderId("dk_vanda"), ProductId("temperature")),
        (ProviderId("ee_est"), ProductId("discharge_daily_max")),
        (ProviderId("ee_est"), ProductId("discharge_daily_mean")),
        (ProviderId("ee_est"), ProductId("discharge_daily_min")),
        (ProviderId("ee_est"), ProductId("discharge_hourly_max")),
        (ProviderId("ee_est"), ProductId("discharge_hourly_mean")),
        (ProviderId("ee_est"), ProductId("discharge_hourly_min")),
        (ProviderId("ee_est"), ProductId("stage_daily_max")),
        (ProviderId("ee_est"), ProductId("stage_daily_mean")),
        (ProviderId("ee_est"), ProductId("stage_daily_min")),
        (ProviderId("ee_est"), ProductId("stage_hourly_max")),
        (ProviderId("ee_est"), ProductId("stage_hourly_mean")),
        (ProviderId("ee_est"), ProductId("stage_hourly_min")),
        (ProviderId("ee_est"), ProductId("water_temperature_daily_max")),
        (ProviderId("ee_est"), ProductId("water_temperature_daily_mean")),
        (ProviderId("ee_est"), ProductId("water_temperature_daily_min")),
        (ProviderId("ee_est"), ProductId("water_temperature_hourly_max")),
        (ProviderId("ee_est"), ProductId("water_temperature_hourly_mean")),
        (ProviderId("ee_est"), ProductId("water_temperature_hourly_min")),
        (ProviderId("es_aca"), ProductId("5min_discharge")),
        (ProviderId("es_aca"), ProductId("5min_stage")),
        (ProviderId("es_aca"), ProductId("daily_discharge")),
        (ProviderId("es_aca"), ProductId("daily_stage")),
        (ProviderId("es_cedex"), ProductId("altura")),
        (ProviderId("es_cedex"), ProductId("caudal")),
        (ProviderId("fi_syke"), ProductId("discharge_reported")),
        (ProviderId("fi_syke"), ProductId("stage_reported")),
        (ProviderId("fi_syke"), ProductId("water_temperature_reported")),
        (ProviderId("fr_hubeau"), ProductId("discharge_daily_max")),
        (ProviderId("fr_hubeau"), ProductId("discharge_daily_mean")),
        (ProviderId("fr_hubeau"), ProductId("stage_daily_max")),
        (ProviderId("fr_hubeau"), ProductId("water_temperature_reported")),
        (ProviderId("fr_hydroportail"), ProductId("discharge_instantaneous")),
        (ProviderId("fr_hydroportail"), ProductId("stage_instantaneous")),
        (ProviderId("ie_opw"), ProductId("discharge_daily_max")),
        (ProviderId("ie_opw"), ProductId("discharge_daily_mean")),
        (ProviderId("ie_opw"), ProductId("discharge_daily_min")),
        (ProviderId("ie_opw"), ProductId("discharge_instantaneous")),
        (ProviderId("ie_opw"), ProductId("stage_daily_max")),
        (ProviderId("ie_opw"), ProductId("stage_daily_mean")),
        (ProviderId("ie_opw"), ProductId("stage_daily_min")),
        (ProviderId("ie_opw"), ProductId("stage_instantaneous")),
        (ProviderId("ie_opw"), ProductId("water_temperature_daily_max")),
        (ProviderId("ie_opw"), ProductId("water_temperature_daily_mean")),
        (ProviderId("ie_opw"), ProductId("water_temperature_daily_min")),
        (ProviderId("ie_opw"), ProductId("water_temperature_instantaneous")),
        (ProviderId("il_iwa"), ProductId("hidrograph_event_discharge")),
        (ProviderId("il_iwa"), ProductId("hidrograph_event_stage")),
        (ProviderId("il_iwa"), ProductId("level_discharge_daily_discharge")),
        (ProviderId("il_iwa"), ProductId("maxdischarge_annual_peak_discharge")),
        (ProviderId("il_iwa"), ProductId("maxdischarge_annual_peak_stage")),
        (ProviderId("is_imo"), ProductId("Q_U_FULL_SITE")),
        (ProviderId("is_imo"), ProductId("Q_U_FULL_STATION")),
        (ProviderId("is_imo"), ProductId("TWATER_L")),
        (ProviderId("is_imo"), ProductId("W_L_BR_S")),
        (ProviderId("is_imo"), ProductId("W_L_LB_S")),
        (ProviderId("is_imo"), ProductId("W_L_LB_S1")),
        (ProviderId("is_imo"), ProductId("W_L_LB_S2")),
        (ProviderId("is_imo"), ProductId("W_L_RD")),
        (ProviderId("is_imo"), ProductId("W_L_SK")),
        (ProviderId("is_imo"), ProductId("W_L_SK2")),
        (ProviderId("is_imo"), ProductId("W_U_FULL_STATION")),
        (ProviderId("it_arpae"), ProductId("discharge_daily_mean")),
        (ProviderId("it_arpae"), ProductId("discharge_daily_mean_realtime")),
        (ProviderId("it_arpae"), ProductId("discharge_subdaily_realtime")),
        (ProviderId("it_arpae"), ProductId("stage_daily_noon")),
        (ProviderId("it_arpae"), ProductId("stage_subdaily_telemetry")),
        (ProviderId("it_arpae"), ProductId("water_temperature_subdaily_realtime")),
        (ProviderId("it_bolzano"), ProductId("Q")),
        (ProviderId("it_bolzano"), ProductId("W")),
        (ProviderId("it_bolzano"), ProductId("WT")),
        (ProviderId("it_piemonte"), ProductId("discharge_annual_max")),
        (ProviderId("it_piemonte"), ProductId("discharge_annual_mean")),
        (ProviderId("it_piemonte"), ProductId("discharge_annual_min")),
        (ProviderId("it_piemonte"), ProductId("discharge_annual_peak")),
        (ProviderId("it_piemonte"), ProductId("discharge_canal_daily_mean")),
        (ProviderId("it_piemonte"), ProductId("discharge_daily_mean")),
        (ProviderId("it_piemonte"), ProductId("discharge_monthly_max")),
        (ProviderId("it_piemonte"), ProductId("discharge_monthly_mean")),
        (ProviderId("it_piemonte"), ProductId("discharge_monthly_min")),
        (ProviderId("it_piemonte"), ProductId("discharge_natural_annual_max")),
        (ProviderId("it_piemonte"), ProductId("discharge_natural_annual_mean")),
        (ProviderId("it_piemonte"), ProductId("discharge_natural_annual_min")),
        (ProviderId("it_piemonte"), ProductId("discharge_natural_daily_mean")),
        (ProviderId("it_piemonte"), ProductId("discharge_natural_monthly_max")),
        (ProviderId("it_piemonte"), ProductId("discharge_natural_monthly_mean")),
        (ProviderId("it_piemonte"), ProductId("discharge_natural_monthly_min")),
        (ProviderId("it_piemonte"), ProductId("discharge_river_annual_max")),
        (ProviderId("it_piemonte"), ProductId("discharge_river_annual_mean")),
        (ProviderId("it_piemonte"), ProductId("discharge_river_annual_min")),
        (ProviderId("it_piemonte"), ProductId("discharge_river_monthly_max")),
        (ProviderId("it_piemonte"), ProductId("discharge_river_monthly_mean")),
        (ProviderId("it_piemonte"), ProductId("discharge_river_monthly_min")),
        (ProviderId("it_piemonte"), ProductId("stage_canal_daily")),
        (ProviderId("it_piemonte"), ProductId("stage_daily")),
        (ProviderId("it_piemonte"), ProductId("stage_hourly_realtime")),
        (ProviderId("it_sir"), ProductId("discharge_daily")),
        (ProviderId("it_sir"), ProductId("stage_daily")),
        (ProviderId("it_sir"), ProductId("stage_daily_historical")),
        (ProviderId("lt_lhmt"), ProductId("discharge_daily_mean")),
        (ProviderId("lt_lhmt"), ProductId("stage_daily_mean")),
        (ProviderId("lv_lvgmc"), ProductId("stage_hourly_mean")),
        (ProviderId("lv_lvgmc"), ProductId("water_temperature_hourly_mean")),
        (ProviderId("nl_rws"), ProductId("discharge_m3s_gem24h")),
        (ProviderId("nl_rws"), ProductId("discharge_m3s_nvt")),
        (ProviderId("nl_rws"), ProductId("stage_nap_gem24h")),
        (ProviderId("nl_rws"), ProductId("stage_nap_nvt")),
        (ProviderId("nl_rws"), ProductId("stage_plaatslr_nvt")),
        (ProviderId("nl_rws"), ProductId("stage_taw_nvt")),
        (ProviderId("nl_rws"), ProductId("water_temperature_gem24h")),
        (ProviderId("nl_rws"), ProductId("water_temperature_nvt")),
        (ProviderId("no_nve"), ProductId("discharge_daily_mean")),
        (ProviderId("no_nve"), ProductId("discharge_hourly_mean")),
        (ProviderId("no_nve"), ProductId("discharge_instantaneous")),
        (ProviderId("no_nve"), ProductId("stage_daily_mean")),
        (ProviderId("no_nve"), ProductId("stage_hourly_mean")),
        (ProviderId("no_nve"), ProductId("stage_instantaneous")),
        (ProviderId("no_nve"), ProductId("water_temperature_daily_mean")),
        (ProviderId("no_nve"), ProductId("water_temperature_hourly_mean")),
        (ProviderId("no_nve"), ProductId("water_temperature_instantaneous")),
        (ProviderId("pe_senamhi"), ProductId("monthly_archive_n_niv_inst_00")),
        (ProviderId("pe_senamhi"), ProductId("monthly_archive_n_niv_inst_10")),
        (ProviderId("pe_senamhi"), ProductId("monthly_archive_n_nivelagua")),
        (ProviderId("pe_senamhi"), ProductId("monthly_archive_n_nivelmedio")),
        (ProviderId("pe_senamhi"), ProductId("monthly_archive_nivel_del_rio_06h")),
        (ProviderId("pe_senamhi"), ProductId("monthly_archive_nivel_del_rio_10h")),
        (ProviderId("pe_senamhi"), ProductId("monthly_archive_nivel_del_rio_14h")),
        (ProviderId("pe_senamhi"), ProductId("monthly_archive_nivel_del_rio_18h")),
        (ProviderId("pe_senamhi"), ProductId("monthly_archive_nivel_del_rio_promedio")),
        (ProviderId("pe_senamhi"), ProductId("phisis_daily_flow")),
        (ProviderId("pe_senamhi"), ProductId("phisis_daily_level")),
        (ProviderId("pe_senamhi"), ProductId("phisis_daily_level_above_sea_level")),
        (ProviderId("pe_senamhi"), ProductId("phisis_hourly_flow")),
        (ProviderId("pe_senamhi"), ProductId("phisis_hourly_level")),
        (ProviderId("pe_senamhi"), ProductId("phisis_hourly_level_above_sea_level")),
        (ProviderId("pl_imgw"), ProductId("discharge_daily")),
        (ProviderId("pl_imgw"), ProductId("stage_daily")),
        (ProviderId("pl_imgw"), ProductId("water_temperature_daily")),
        (ProviderId("se_smhi"), ProductId("discharge_15min")),
        (ProviderId("se_smhi"), ProductId("discharge_daily")),
        (ProviderId("se_smhi"), ProductId("discharge_monthly")),
        (ProviderId("se_smhi"), ProductId("water_temperature")),
        (ProviderId("si_arso"), ProductId("archive_discharge_daily")),
        (ProviderId("si_arso"), ProductId("archive_discharge_monthly_max")),
        (ProviderId("si_arso"), ProductId("archive_discharge_monthly_min")),
        (ProviderId("si_arso"), ProductId("archive_stage_daily")),
        (ProviderId("si_arso"), ProductId("archive_stage_monthly_max")),
        (ProviderId("si_arso"), ProductId("archive_stage_monthly_min")),
        (ProviderId("si_arso"), ProductId("archive_temperature_daily")),
        (ProviderId("si_arso"), ProductId("archive_temperature_monthly_max")),
        (ProviderId("si_arso"), ProductId("archive_temperature_monthly_min")),
        (ProviderId("si_arso"), ProductId("operational_discharge_10min")),
        (ProviderId("si_arso"), ProductId("operational_discharge_30min")),
        (ProviderId("si_arso"), ProductId("operational_discharge_hourly")),
        (ProviderId("si_arso"), ProductId("operational_stage_10min")),
        (ProviderId("si_arso"), ProductId("operational_stage_30min")),
        (ProviderId("si_arso"), ProductId("operational_stage_hourly")),
        (ProviderId("si_arso"), ProductId("operational_temperature_10min")),
        (ProviderId("si_arso"), ProductId("operational_temperature_30min")),
        (ProviderId("si_arso"), ProductId("operational_temperature_hourly")),
        (ProviderId("th_thaiwater"), ProductId("discharge_reported")),
        (ProviderId("th_thaiwater"), ProductId("stage_reported")),
        (ProviderId("uk_ea"), ProductId("discharge_15min_instantaneous")),
        (ProviderId("uk_ea"), ProductId("discharge_daily_max")),
        (ProviderId("uk_ea"), ProductId("discharge_daily_mean")),
        (ProviderId("uk_ea"), ProductId("discharge_daily_min")),
        (ProviderId("uk_ea"), ProductId("stage_15min_instantaneous")),
        (ProviderId("uk_ea"), ProductId("stage_daily_max")),
        (ProviderId("uk_ea"), ProductId("stage_daily_min")),
        (ProviderId("uk_ea"), ProductId("water_temperature_15min_instantaneous")),
        (ProviderId("uk_ea"), ProductId("water_temperature_daily_max")),
        (ProviderId("uk_ea"), ProductId("water_temperature_daily_mean")),
        (ProviderId("uk_ea"), ProductId("water_temperature_daily_min")),
        (ProviderId("uk_nrfa"), ProductId("amax-flow")),
        (ProviderId("uk_nrfa"), ProductId("amax-stage")),
        (ProviderId("uk_nrfa"), ProductId("gauging-flow")),
        (ProviderId("uk_nrfa"), ProductId("gauging-stage")),
        (ProviderId("uk_nrfa"), ProductId("gdf")),
        (ProviderId("uk_nrfa"), ProductId("gmf")),
        (ProviderId("uk_nrfa"), ProductId("ndf")),
        (ProviderId("uk_nrfa"), ProductId("nmf")),
        (ProviderId("uk_nrfa"), ProductId("pot-flow")),
        (ProviderId("uk_nrfa"), ProductId("pot-stage")),
        (ProviderId("usgs_nwis"), ProductId("discharge_daily_mean")),
        (ProviderId("usgs_nwis"), ProductId("discharge_instantaneous")),
        (ProviderId("usgs_nwis"), ProductId("stage_daily_max")),
        (ProviderId("usgs_nwis"), ProductId("stage_daily_mean")),
        (ProviderId("usgs_nwis"), ProductId("stage_daily_min")),
        (ProviderId("usgs_nwis"), ProductId("stage_instantaneous")),
    )


def test_store_boundary_probe_reads_validated_store_at_declared_query(tmp_path: Path) -> None:
    import shutil

    from rivretrieve._internal.store.integrity import seal_store

    fixture = Path(__file__).parent / "test_data" / "source_series_store_conformance" / "valid_future_austria"
    store = StoreRoot(tmp_path / "store")
    shutil.copytree(fixture, store)
    provider_id = ProviderId("fixture_bulk")
    seal_store(store, provider_id)
    product_id = ProductId("level")
    query = StoreQuery(
        store=store,
        provider_id=provider_id,
        stations=("at-001",),
        products=(product_id,),
        start=datetime(2024, 1, 2, 7, 30),
        end=datetime(2024, 1, 2, 7, 30),
    )
    harness = BoundaryProbeHarness(((provider_id, product_id),))
    harness.register(
        StoreBoundaryProbe(
            provider_id=provider_id,
            product_id=product_id,
            query=query,
            assertions={
                READING_COUNT: 1,
                FIRST_WALL_CLOCK_TIME: WallClockExpectation("2024-01-02T07:30:00", "Europe/Vienna"),
                LAST_WALL_CLOCK_TIME: WallClockExpectation("2024-01-02T07:30:00", "Europe/Vienna"),
            },
        )
    )

    (result,) = harness.run()

    assert result.select("station_id", "product_id").row(0) == ("at-001", "level")


def test_store_probe_query_must_match_registered_provider_product() -> None:
    query = StoreQuery(
        store=StoreRoot(Path("unused")),
        provider_id=ProviderId("different"),
        stations=("station",),
        products=(_PRODUCT,),
        start=datetime(2026, 1, 1),
        end=datetime(2026, 1, 2),
    )
    probe = StoreBoundaryProbe(_PROVIDER, _PRODUCT, query, _ASSERTIONS)

    with pytest.raises(BoundaryProbeContractError, match="query provider different"):
        BoundaryProbeHarness(((_PROVIDER, _PRODUCT),)).register(probe)


def test_manifest_probe_run_refuses_missing_declared_products_by_name() -> None:
    declared = load_manifest(BUILTIN_PROVIDER_IDS)

    with pytest.raises(BoundaryProbeContractError) as exc_info:
        run_manifest_boundary_probes(declared, ())

    message = str(exc_info.value)
    assert "ca_eccc/discharge_daily_mean" in message
    assert "pl_imgw/water_temperature_daily" in message
    assert "usgs_nwis/stage_instantaneous" in message


def test_manifest_obligation_refuses_wrong_evidence_kind_before_execution() -> None:
    provider_id = ProviderId("usgs_nwis")
    product_id = ProductId("discharge_instantaneous")
    store_probe = StoreBoundaryProbe(
        provider_id,
        product_id,
        StoreQuery(
            store=StoreRoot(Path("must-not-be-read")),
            provider_id=provider_id,
            stations=("09380000",),
            products=(product_id,),
            start=datetime(2020, 7, 1),
            end=datetime(2020, 7, 1, 23),
        ),
        _ASSERTIONS,
    )

    with pytest.raises(BoundaryProbeContractError, match="LiveStages.*requires ReplayTransport evidence"):
        run_manifest_boundary_probes(load_manifest(BUILTIN_PROVIDER_IDS), (store_probe,))


def test_manifest_bulk_obligation_refuses_live_replay_evidence() -> None:
    probe = BoundaryProbe(
        ProviderId("ca_eccc"),
        ProductId("discharge_daily_mean"),
        (_recording(),),
        _ASSERTIONS,
        lambda _replay: _frame(),
    )

    with pytest.raises(BoundaryProbeContractError, match="BulkStore.*requires validated-store evidence"):
        run_manifest_boundary_probes(load_manifest(BUILTIN_PROVIDER_IDS), (probe,))
