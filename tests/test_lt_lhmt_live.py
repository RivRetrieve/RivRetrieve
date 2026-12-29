"""Lithuania live adapter proofs over the recorded official monthly response."""

from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.driver import drive
from rivretrieve._internal.engine import (
    FetchWindow,
    ObservationRequest,
    RequestedWindow,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.observations import ObservationProvenance, ReceiptMode
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.lt_lhmt.plugin import PLUGIN
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.recordings import ReplayTransport, read_recording
from rivretrieve._internal.window_planning import plan_windows
from tests._boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    LiveBoundaryProbe,
    WallClockExpectation,
    run_manifest_boundary_probes,
)

_PROVIDER = ProviderId("lt_lhmt")
_PRODUCTS = (ProductId("discharge_daily_mean"), ProductId("stage_daily_mean"))
_DECLARED = load_all_provider_plugins((_PROVIDER,))
_RECORDING_PATH = Path("tests/test_data/lt_lhmt_anyksciu-vms_2023-06.recording.json")

assert isinstance(PLUGIN.observations, LiveStages)
_STAGES = PLUGIN.observations.stages


def _fetch_window() -> FetchWindow:
    return _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2023, 6, 1)),
        WindowEndpoint.from_datetime(datetime(2023, 6, 30)),
    )


def _run(product: ProductId, replay: ReplayTransport) -> pl.DataFrame:
    fetched = _STAGES.fetch(
        ("anyksciu-vms",),
        (product,),
        {product: plan_windows(_fetch_window(), _STAGES.window_declarations.products[product])},
        _fetch_window(),
        _STAGES.config,
        replay,
    )
    return _STAGES.parse(fetched.value[0], _STAGES.config).rows


def _probe(product: ProductId, recording) -> LiveBoundaryProbe:
    return LiveBoundaryProbe(
        provider_id=_PROVIDER,
        product_id=product,
        recordings=(recording,),
        assertions={
            READING_COUNT: 30,
            FIRST_WALL_CLOCK_TIME: WallClockExpectation("2023-06-01T00:00:00", "+00:00"),
            LAST_WALL_CLOCK_TIME: WallClockExpectation("2023-06-30T00:00:00", "+00:00"),
        },
        run=lambda replay: _run(product, replay),
    )


@pytest.mark.recorded("tests/test_data/lt_lhmt_anyksciu-vms_2023-06.recording.json")
def test_each_lithuania_product_has_an_exact_live_replay_probe(retained_evidence_root) -> None:
    recording = read_recording(retained_evidence_root / _RECORDING_PATH)
    run_manifest_boundary_probes(_DECLARED, tuple(_probe(product, recording) for product in _PRODUCTS))


@pytest.mark.recorded("tests/test_data/lt_lhmt_anyksciu-vms_2023-06.recording.json")
def test_both_product_series_share_one_monthly_response_and_receipt(retained_evidence_root) -> None:
    recording = read_recording(retained_evidence_root / _RECORDING_PATH)
    replay = ReplayTransport((recording,))
    result = drive(
        ObservationRequest(
            provider_id=_PROVIDER,
            stations=("anyksciu-vms",),
            products=_PRODUCTS,
            window=RequestedWindow(
                start=WindowEndpoint.from_datetime(datetime(2023, 6, 3)),
                end=WindowEndpoint.from_datetime(datetime(2023, 6, 28)),
            ),
        ),
        _STAGES,
        provenance=ObservationProvenance(source="recording", provider_id=_PROVIDER),
        receipts=ReceiptMode.INCLUDE,
        transport=replay,
    )

    assert result.canonical_rows.group_by("product_id").len().sort("product_id").rows() == [
        ("discharge_daily_mean", 26),
        ("stage_daily_mean", 26),
    ]
    assert len(result.receipts.entries) == 1
    assert result.receipts.entries[0].content == recording.content
