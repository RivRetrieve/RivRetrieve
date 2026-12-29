"""ThaiWater live adapter proofs over the recorded official graph response."""

from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.engine import FetchWindow, WindowEndpoint, _make_fetch_window
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.providers.registration import LiveStages
from rivretrieve._internal.providers.th_thaiwater.plugin import PLUGIN
from rivretrieve._internal.recordings import RecordingEnvelope, ReplayTransport, read_recording
from rivretrieve._internal.transport import TransportRequest, TransportResponse
from rivretrieve._internal.window_planning import plan_windows
from tests._boundary_probes import (
    FIRST_WALL_CLOCK_TIME,
    LAST_WALL_CLOCK_TIME,
    READING_COUNT,
    LiveBoundaryProbe,
    WallClockExpectation,
    run_manifest_boundary_probes,
)

_PROVIDER = ProviderId("th_thaiwater")
_PRODUCTS = (ProductId("discharge_reported"), ProductId("stage_reported"))
_DECLARED = load_all_provider_plugins((_PROVIDER,))


@pytest.fixture
def recording(retained_evidence_root: Path) -> RecordingEnvelope:
    return read_recording(
        retained_evidence_root / "tests/test_data/th_thaiwater_1373273_2026-08-01_2026-08-02.recording.json"
    )


assert isinstance(PLUGIN.observations, LiveStages)
_STAGES = PLUGIN.observations.stages


def _fetch_window() -> FetchWindow:
    return _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2026, 8, 1)),
        WindowEndpoint.from_datetime(datetime(2026, 8, 2, 23, 59, 59)),
    )


def _run(product: ProductId, replay: ReplayTransport) -> pl.DataFrame:
    fetched = _STAGES.fetch(
        ("1373273",),
        (product,),
        {product: plan_windows(_fetch_window(), _STAGES.window_declarations.products[product])},
        _fetch_window(),
        _STAGES.config,
        replay,
    )
    return _STAGES.parse(fetched.value[0], _STAGES.config).rows


def _probe(product: ProductId, recording: RecordingEnvelope) -> LiveBoundaryProbe:
    return LiveBoundaryProbe(
        provider_id=_PROVIDER,
        product_id=product,
        recordings=(recording,),
        assertions={
            READING_COUNT: 288,
            FIRST_WALL_CLOCK_TIME: WallClockExpectation("2026-08-01T00:00:00", "unknown"),
            LAST_WALL_CLOCK_TIME: WallClockExpectation("2026-08-02T23:50:00", "unknown"),
        },
        run=lambda replay: _run(product, replay),
    )


@pytest.mark.recorded("tests/test_data/th_thaiwater_1373273_2026-08-01_2026-08-02.recording.json")
def test_each_thaiwater_product_has_an_exact_live_replay_probe(recording) -> None:
    run_manifest_boundary_probes(_DECLARED, tuple(_probe(product, recording) for product in _PRODUCTS))


@pytest.mark.recorded("tests/test_data/th_thaiwater_1373273_2026-08-01_2026-08-02.recording.json")
def test_one_graph_response_coalesces_both_products(recording) -> None:
    replay = ReplayTransport((recording,))
    rendered = plan_windows(_fetch_window(), _STAGES.window_declarations.products[_PRODUCTS[0]])
    fetched = _STAGES.fetch(
        ("1373273",),
        _PRODUCTS,
        dict.fromkeys(_PRODUCTS, rendered),
        _fetch_window(),
        _STAGES.config,
        replay,
    )

    assert len(fetched.value) == 1
    assert fetched.value[0].station_products == tuple(("1373273", product) for product in _PRODUCTS)
    parsed = _STAGES.parse(fetched.value[0], _STAGES.config).rows
    assert parsed.group_by("product_id").len().sort("product_id").rows() == [
        ("discharge_reported", 288),
        ("stage_reported", 288),
    ]
    assert parsed["time_zone"].unique().to_list() == ["unknown"]


def test_thaiwater_declares_only_the_source_proven_date_request_contract() -> None:
    declarations = _STAGES.window_declarations.products

    assert set(declarations) == set(_STAGES.config.products)
    assert {item.granularity for item in declarations.values()} == {"capped-span"}
    assert {item.size for item in declarations.values()} == {365}


class _CountingReplay(ReplayTransport):
    def __init__(self, recordings: tuple[RecordingEnvelope, ...]) -> None:
        super().__init__(recordings)
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        return super().send(request)
