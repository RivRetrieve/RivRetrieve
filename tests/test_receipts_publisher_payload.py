"""publisher receipt : LiveFetch × ReceiptRequest → UntouchedPublisherPayload."""

import json
from datetime import UTC, datetime, timedelta

import rivretrieve as rr
from rivretrieve._internal.observations import ReceiptAuthorship
from tests._synthetic import (
    ScriptedTransport,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    json_response,
    live_hydro_spec,
    synthetic_json_document,
    synthetic_series_payload,
)


def test_live_fetch_receipt_is_untouched_publisher_payload(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    retrieved_at = datetime(2026, 2, 10, 14, 30, tzinfo=UTC)
    payload_doc = synthetic_json_document(
        [
            synthetic_series_payload(
                station_id="S1",
                product_id="discharge_daily_mean",
                published_id="ts-s1-daily",
                variant="ts-s1-daily",
                observations=[
                    SyntheticObservationRow(
                        time=datetime(2024, 1, 1) + timedelta(days=offset),
                        value=100.0 + offset * 10.0,
                        time_zone="unknown",
                    )
                    for offset in range(7)
                ],
            )
        ]
    )
    raw_bytes = json.dumps(payload_doc, separators=(",", ":")).encode("utf-8")
    transport = ScriptedTransport(
        lambda req: json_response(
            raw_bytes,
            req,
            status_code=200,
            retrieved_at=retrieved_at,
            content_type="application/geo+json",
        )
    )
    mounted = synthetic_provider.mount_live(
        live_hydro_spec(),
        transport=transport,
        base_url="https://example.test/ogcapi/v1/collections/daily/items",
    )

    selection = rr.find(
        provider=str(mounted.provider_id),
        station="S1",
        quantity="discharge",
        frequency="P1D",
        statistic="mean",
    )
    result = rr.fetch(
        selection,
        start="2024-01-01",
        end="2024-01-07",
        receipts=True,
        on_issue="ignore",
    )

    assert result.provenance.provider_id == str(mounted.provider_id)
    assert result.provenance.source == "live"
    assert result.data.select("station_id", "product_id", "time", "time_zone").row(0) == (
        "S1",
        "discharge_daily_mean",
        datetime(2024, 1, 1),
        "unknown",
    )
    assert not hasattr(result, "raw")
    assert len(result.receipts.entries) == 1
    receipt = result.receipts.entries[0]
    assert receipt.authorship is ReceiptAuthorship.PUBLISHER_PAYLOAD
    assert receipt.authorship.value == "publisher_payload"
    assert receipt.content == raw_bytes
    assert receipt.origin.url == "https://example.test/ogcapi/v1/collections/daily/items"
    assert dict(receipt.origin.request_parameters) == dict(transport.calls[0].params or {})
    assert receipt.origin.status_code == 200
    assert receipt.origin.retrieved_at == retrieved_at
    assert receipt.origin.content_type == "application/geo+json"
