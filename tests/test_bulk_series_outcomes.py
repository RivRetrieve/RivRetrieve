"""Public local bulk queries expose outcomes even without observation rows."""

from __future__ import annotations

from datetime import date, datetime

import pytest

import rivretrieve as rr
from rivretrieve._internal.source_series import OutcomeStatus
from tests._synthetic import (
    SyntheticProviderFixture,
    bulk_stage_spec,
    default_bulk_stage_rows,
    forbidden_transport,
)


@pytest.mark.parametrize("source_vintage", [date(2026, 1, 1), None], ids=["dated", "undated"])
@pytest.mark.parametrize("scenario", ["success", "empty", "explicit", "mixed"])
def test_public_compiled_queries_report_success_empty_and_unsettled_explicit_identity(
    synthetic_provider: SyntheticProviderFixture,
    source_vintage: date | None,
    scenario: str,
) -> None:
    provider_id = "zz_bulk_dated" if source_vintage is not None else "zz_bulk_undated"
    station, inside, outside = "B1", "2020-01-01", "2020-02-01"
    spec = bulk_stage_spec(provider_id, station_id=station)
    synthetic_provider.mount_bulk(
        spec,
        rows=default_bulk_stage_rows(station),
        precompile=True,
        source_vintage=source_vintage,
        transport=forbidden_transport("Explicit local bulk retrieval must not contact observation services"),
    )

    selection = rr.find(provider=provider_id, station=station, quantity="stage")
    successful = rr.fetch(selection, start=inside, end=inside, on_issue="ignore")
    assert successful.data.height == 1
    if scenario == "success":
        assert len(successful.outcomes) == 1, "compilation metadata cannot substitute for this query outcome"
        outcome = successful.outcomes[0]
        assert outcome.status is OutcomeStatus.SUCCESS
        assert outcome.series_id == successful.data["series_id"].item()
        assert outcome.facts_ids == (successful.data["facts_id"].item(),)
        assert outcome.window.start == datetime.fromisoformat(inside)
        assert outcome.window.end == datetime.fromisoformat(inside).replace(
            hour=23, minute=59, second=59, microsecond=999999
        )
        assert outcome.retrieved_at is None, "a local store query is not a fresh publisher response"
        return
    if scenario == "empty":
        empty = rr.fetch(selection, start=outside, end=outside, on_issue="ignore")
        assert empty.data.is_empty()
        assert len(empty.outcomes) == 1
        assert empty.outcomes[0].status is OutcomeStatus.EMPTY
        assert empty.outcomes[0].series_id == successful.data["series_id"].item()
        assert empty.outcomes[0].window.start == datetime.fromisoformat(outside)
        return
    if scenario == "mixed":
        restriction = rr.pick(
            selection, series_id=(successful.data["series_id"].item(), "unresolved-source-identity"), on_issue="ignore"
        )
        mixed = rr.fetch(restriction, start=inside, end=inside, on_issue="ignore")
        assert mixed.data.height == 1
        assert any(
            item.requested_selector is not None and item.requested_selector.value == "unresolved-source-identity"
            for item in mixed.outcomes
        )
        assert all(not item.calls and item.retrieved_at is None for item in mixed.outcomes)
        return
    restriction = rr.pick(selection, variant="unpublished-test-restriction", on_issue="ignore")
    unresolved = rr.fetch(restriction, start=inside, end=inside, on_issue="ignore")
    assert unresolved.data.is_empty()
    assert unresolved.outcomes, "an unmatched explicit restriction must not silently disappear"
    assert all(
        item.status in (OutcomeStatus.NO_MATCH, OutcomeStatus.UNRESOLVED) and item.reason
        for item in unresolved.outcomes
    )
    assert all(item.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY) for item in unresolved.outcomes)
