import pytest

import rivretrieve as rr
from rivretrieve._internal.engine import UnknownTemporalSupport
from rivretrieve._internal.providers.ba_fhmzbih.declaration import declaration
from rivretrieve._internal.providers.registration import LiveStages
from tests._catalogue import catalogue_path, catalogue_reader, provider_info


@pytest.mark.usefixtures("reuse_packaged_catalogues")
def test_ba_fhmzbih_catalogue_and_live_declaration():
    assert "ba_fhmzbih" in rr.providers().get_column("provider_id").to_list()
    assert isinstance(declaration.observations, LiveStages)
    assert catalogue_reader("ba_fhmzbih").read_stations().data.height == 60
    products = catalogue_reader("ba_fhmzbih").read_products().data
    assert catalogue_reader("ba_fhmzbih").read_station_products().data.height == 180
    assert set(products.select("frequency", "statistic", "period_type", "period_anchor").iter_rows()) == {
        ("unknown", "unknown", "unknown", "unknown")
    }
    assert all(
        isinstance(product.semantics, UnknownTemporalSupport)
        for product in declaration.observations.stages.config.products.values()
    )
    assert set(rr.products("ba_fhmzbih")) == {
        "discharge_reported",
        "stage_reported",
        "water_temperature_reported",
    }
    assert provider_info("ba_fhmzbih").provider_id == "ba_fhmzbih"
    assert catalogue_path("ba_fhmzbih").exists()


def test_ba_fhmzbih_metadata_failure_emits_canonical_failed_outcome_and_issue():
    from datetime import UTC, datetime

    from rivretrieve._internal.engine import Payload, SourceCallOrigin, WindowEndpoint, _make_fetch_window
    from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
    from rivretrieve._internal.providers.ba_fhmzbih.config import config
    from rivretrieve._internal.providers.ba_fhmzbih.parse import interpret_metadata_payload
    from rivretrieve._internal.source_series import OutcomeStatus
    from rivretrieve._internal.transport import TransportResponse

    cfg = config()
    product = next(iter(cfg.products))
    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2025, 1, 1)),
        WindowEndpoint.from_datetime(datetime(2025, 1, 2)),
    )
    payload = Payload(
        source_coordinates=cfg.products[product].coordinates,
        station_products=(("100", product),),
        fetch_window=fw,
        content=b"not-html",
        origin=SourceCallOrigin.from_response(
            TransportResponse(
                b"not-html", 200, datetime(2026, 1, 1, tzinfo=UTC), "text/html", "https://example.test", {}
            )
        ),
        prerequisite_calls=(),
    )
    parsed = interpret_metadata_payload(
        payload,
        config(),
        error=UnsupportedSourceStructureError("bad metadata table"),
    )
    assert [o.status for o in parsed.outcomes] == [OutcomeStatus.FAILED]
    assert len(parsed.issues) == 1
    assert parsed.issues[0].severity == "error"
    assert parsed.issues[0].code == "source.unsupported_structure"
