"""Bulk store consent gate : AbsentStore × Fetch → BulkStoreMissingIssue."""

from __future__ import annotations

from rivretrieve._internal.observations import ReceiptMode
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.registry import ProviderRegistry
from tests._synthetic import SyntheticProviderFixture, bulk_stage_spec


def test_absent_store_fetch_returns_download_issue_without_creating_cache(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    registry = ProviderRegistry()
    spec = bulk_stage_spec("zz_bulk_consent", station_id="B1")
    mounted = synthetic_provider.mount_bulk(spec, precompile=False, registry=registry)

    result = mounted.handle.observations(
        stations="B1",
        products=ProductId("discharge_daily_mean"),
        start="2020-01-01",
        end="2020-01-02",
        on_issue="ignore",
        receipts=ReceiptMode.OMIT,
    )

    assert result.data.is_empty()
    assert [issue.code for issue in result.issues] == ["bulk.store_missing"]
    assert 'rivretrieve.download("zz_bulk_consent")' in result.issues[0].message
    assert not mounted.cache_root.exists()
