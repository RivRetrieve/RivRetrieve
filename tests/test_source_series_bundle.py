"""Durable public exports retain response-owned identity and exact receipt bytes."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import polars as pl
import polars.testing as pl_testing
import pytest

import rivretrieve as rr
from tests._synthetic import (
    DEFAULT_RETRIEVED_AT,
    ScriptedTransport,
    SyntheticObservationRow,
    SyntheticProviderFixture,
    http_failure,
    live_hydro_spec,
    synthetic_json_document,
    synthetic_series_payload,
)

_PROVIDER = "zz_bundle"
_NAMESPACE = f"{_PROVIDER}.time_series_id"
_KNOWN = "ts-s1-daily"
_CURRENT = "ts-s2-current"
_ENDED = "ts-s2-ended"


def _daily_body(
    station_id: str,
    published_id: str,
    *,
    start: datetime,
    days: int,
) -> bytes:
    rows = [
        SyntheticObservationRow(start + timedelta(days=offset), 100.0 + offset, "unknown") for offset in range(days)
    ]
    doc = synthetic_json_document(
        [
            synthetic_series_payload(
                station_id=station_id,
                product_id="discharge_daily_mean",
                published_id=published_id,
                variant=published_id,
                namespace=_NAMESPACE,
                observations=rows,
            )
        ]
    )
    return json.dumps(doc, separators=(",", ":")).encode("utf-8")


def _mount_and_fetch_daily(synthetic_provider: SyntheticProviderFixture):
    content = _daily_body("S1", _KNOWN, start=datetime(2023, 1, 1), days=1)
    transport = ScriptedTransport(lambda _req: content)
    synthetic_provider.mount_live(live_hydro_spec(_PROVIDER), transport=transport)
    selection = rr.find(provider=_PROVIDER, station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    result = rr.fetch(selection, start="2023-01-01", end="2023-01-01", receipts=True, on_issue="ignore")
    return result, content


def test_recorded_result_round_trip_keeps_response_identity_facts_outcomes_and_receipts(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    result, content = _mount_and_fetch_daily(synthetic_provider)
    assert result.data.height == 1
    assert result.source_series
    assert all(item.identity.namespace == _NAMESPACE for item in result.source_series)
    assert {item.identity.published_id for item in result.source_series} == {_KNOWN}
    restored = rr.from_bundle(rr.to_bundle(result))
    pl_testing.assert_frame_equal(restored.data, result.data)
    pl_testing.assert_frame_equal(rr.series(restored), rr.series(result))
    assert restored.scope == result.scope
    assert restored.source_series == result.source_series
    assert restored.outcomes == result.outcomes
    assert restored.inventories == result.inventories
    assert restored.provenance.calls_made == result.provenance.calls_made
    assert restored.receipts.entries[0].content == content


def test_post_fetch_pick_preserves_original_request_and_publisher_receipt(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    result, content = _mount_and_fetch_daily(synthetic_provider)
    concrete = result.data["series_id"][0]
    narrowed = rr.pick(result, series_id=concrete, on_issue="ignore")
    assert narrowed.scope == result.scope
    assert narrowed.view_scope.series_ids == (concrete,)
    assert narrowed.provenance == result.provenance
    assert narrowed.receipts.entries[0].content == content
    restored = rr.from_bundle(rr.to_bundle(narrowed))
    assert restored.view_scope == narrowed.view_scope
    pl_testing.assert_frame_equal(restored.data, narrowed.data)


def test_selection_bundle_preserves_unknown_station_coordinates() -> None:
    from rivretrieve._internal.selection import StationLocation, _Selection
    from rivretrieve._internal.source_series import SeriesScope

    selected = _Selection(
        scope=SeriesScope(provider_ids=("synthetic",), station_ids=("0085",)),
        locations=(StationLocation("synthetic", "0085", None, None, "unknown"),),
    )

    restored = rr.from_bundle(rr.to_bundle(selected))

    assert restored.locations == selected.locations


@pytest.mark.parametrize("retired_version", [4, 999])
def test_bundle_refuses_unknown_format_before_scientific_decode(retired_version: int) -> None:
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json", json.dumps({"format": "rivretrieve-source-series", "version": retired_version})
        )
        archive.writestr("observations.parquet", b"not a parquet file")
    with pytest.raises(ValueError, match="format version"):
        rr.from_bundle(output.getvalue())


def test_catalogue_known_explicit_restriction_reuses_without_stale_policy_failure(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    content = _daily_body("S1", _KNOWN, start=datetime(2023, 1, 1), days=1)
    transport = ScriptedTransport(lambda _req: content)
    synthetic_provider.mount_live(live_hydro_spec(_PROVIDER), transport=transport)
    selection = rr.find(provider=_PROVIDER, station="S1", quantity="discharge", frequency="P1D", statistic="mean")
    rr.fetch(selection, start="2023-01-01", end="2023-01-01", cache="reuse", on_issue="raise")
    pending = rr.pick(selection, variant=_KNOWN, on_issue="raise")
    result = rr.fetch(pending, start="2023-01-01", end="2023-01-01", cache="reuse", on_issue="raise")
    assert len(transport.calls) == 1
    assert result.data.height == 1
    assert {item.identity.published_id for item in result.source_series if pending.scope.matches(item)} == {_KNOWN}
    assert not any(issue.code == "selection.unresolved_inventory" for issue in result.issues)
    assert pending.scope.variants == (_KNOWN,)


@pytest.mark.parametrize("variant", [_CURRENT, "authored-unknown"])
def test_before_fetch_restriction_bundle_retains_acquired_scoped_inventory(
    synthetic_provider: SyntheticProviderFixture,
    variant: str,
) -> None:
    known_body = _daily_body("S2", _CURRENT, start=datetime(2000, 1, 1), days=7)
    empty_body = json.dumps(synthetic_json_document([]), separators=(",", ":")).encode("utf-8")

    def _respond(request):
        assert (request.params or {}).get("variant") == variant
        return known_body if variant == _CURRENT else empty_body

    synthetic_provider.mount_live(live_hydro_spec(_PROVIDER), transport=ScriptedTransport(_respond))
    selection = rr.find(provider=_PROVIDER, station="S2", quantity="discharge", frequency="P1D", statistic="mean")
    restricted = rr.from_bundle(rr.to_bundle(rr.pick(selection, variant=variant, on_issue="ignore")))
    result = rr.fetch(restricted, start="2000-01-01", end="2000-01-07", receipts=True, on_issue="ignore")
    assert result.data.height == (7 if variant == _CURRENT else 0)
    assert result.receipts.entries[0].content == (known_body if variant == _CURRENT else empty_body)
    restored = rr.from_bundle(rr.to_bundle(result))
    pl_testing.assert_frame_equal(restored.data, result.data)
    assert restored.inventories == result.inventories
    assert restored.scope == restricted.scope
    all_known_ids = {item.series_id for item in restored.source_series}
    assert all(set(inventory.members).issubset(all_known_ids) for inventory in restored.inventories)
    inspected = rr.series(restored)
    assert set(inspected["published_id"].drop_nulls().to_list()) == ({_CURRENT} if variant == _CURRENT else set())
    if variant != _CURRENT:
        assert {item.status.value for item in restored.outcomes} == {"unresolved"}


def test_recorded_ended_empty_result_bundle_retains_inventory_definition(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    ended_empty_body = _daily_body("S2", _ENDED, start=datetime(2024, 1, 1), days=0)
    synthetic_provider.mount_live(
        live_hydro_spec(_PROVIDER), transport=ScriptedTransport(lambda _req: ended_empty_body)
    )
    selection = rr.find(provider=_PROVIDER, station="S2", quantity="discharge", frequency="P1D", statistic="mean")
    restricted = rr.pick(selection, variant=_ENDED, on_issue="raise")
    result = rr.fetch(restricted, start="2024-01-01", end="2024-01-07", on_issue="raise")
    assert result.data.is_empty()
    assert {item.status.value for item in result.outcomes} == {"empty"}
    restored = rr.from_bundle(rr.to_bundle(result))
    assert restored.scope == restricted.scope
    assert restored.inventories == result.inventories
    assert {item.identity.published_id for item in restored.source_series} == {_ENDED}


def test_bundle_container_is_deterministic_without_rewriting_source_timestamps(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    result, _content = _mount_and_fetch_daily(synthetic_provider)
    monkeypatch.setattr("zipfile.time.localtime", lambda *args: (2020, 1, 2, 3, 4, 6, 3, 2, -1))
    first = rr.to_bundle(result)
    monkeypatch.setattr("zipfile.time.localtime", lambda *args: (2026, 9, 19, 12, 30, 22, 5, 262, -1))
    second = rr.to_bundle(result)
    assert first == second
    restored = rr.from_bundle(first)
    assert restored.receipts.entries[0].origin.retrieved_at == DEFAULT_RETRIEVED_AT
    assert restored.provenance.calls_made == result.provenance.calls_made


def test_bundle_rejects_inventory_fact_membership_missing_from_its_source_definition(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    result, _ = _mount_and_fetch_daily(synthetic_provider)
    output = BytesIO()
    with (
        ZipFile(BytesIO(rr.to_bundle(result))) as source,
        ZipFile(output, "w", compression=ZIP_DEFLATED) as destination,
    ):
        for name in source.namelist():
            content = source.read(name)
            if name == "manifest.json":
                manifest = json.loads(content)
                inventory = next(
                    item for item in manifest["inventories"] if item["origin"] == "response" and item["members"]
                )
                inventory["member_facts"] = [[inventory["members"][0], ["not-an-acquired-fact-segment"]]]
                content = json.dumps(manifest).encode()
            destination.writestr(name, content)
    with pytest.raises(ValueError, match="(?i)inventory.*physical fact"):
        rr.from_bundle(output.getvalue())


def test_failed_explicit_identity_remains_inspectable_without_claiming_unknown_physical_facts(
    synthetic_provider: SyntheticProviderFixture,
) -> None:
    good_body = _daily_body("S1", _KNOWN, start=datetime(2024, 1, 2), days=1)
    transport = ScriptedTransport(lambda _req: good_body).when_param(
        "variant", "99999", lambda req: http_failure(req, status_code=404)
    )
    synthetic_provider.mount_live(live_hydro_spec(_PROVIDER), transport=transport)
    selection = rr.pick(
        rr.find(provider=_PROVIDER, station="S1", quantity="discharge", frequency="P1D"),
        variant=(_KNOWN, "99999"),
        on_issue="ignore",
    )
    result = rr.fetch(selection, start="2024-01-02", end="2024-01-02", on_issue="ignore")
    failed_outcome = next(item for item in result.outcomes if item.status.value == "failed")
    inspected = rr.series(result)
    failed = inspected.filter(pl.col("series_id") == failed_outcome.series_id)
    assert failed.height == 1
    assert failed["quantity"].to_list() == [None]
    assert failed["published_id"].to_list() == [None]
    assert failed["outcomes"].to_list() == [["failed"]]


@pytest.mark.parametrize("origin", [[], {}], ids=["array", "object"])
@pytest.mark.parametrize("record_kind", ["series", "inventory"])
def test_bundle_record_origins_reach_model_validation(record_kind: str, origin: object) -> None:
    from pydantic import ValidationError

    from rivretrieve._internal.export_bundle import _decode_inventories_list, _decode_series_list
    from rivretrieve._internal.source_series import (
        InventorySnapshot,
        PhysicalFacts,
        SeriesScope,
        SourceIdentity,
        SourceSeries,
    )

    if record_kind == "series":
        record = SourceSeries(
            series_id="series",
            provider_id="synthetic",
            station_id="station",
            product_id="product",
            identity=SourceIdentity(namespace="synthetic", origin="catalogue", evidence=("authored",)),
            facts=(PhysicalFacts(facts_id="facts"),),
        ).model_dump(mode="json")
        record["identity"]["origin"] = origin
        decode = _decode_series_list
        model = SourceSeries
    else:
        record = InventorySnapshot(
            snapshot_id="inventory",
            scope=SeriesScope(),
            members=(),
            completeness="complete",
            access="product",
            origin="catalogue",
            evidence=("authored",),
        ).model_dump(mode="json")
        record["origin"] = origin
        decode = _decode_inventories_list
        model = InventorySnapshot

    with pytest.raises(ValidationError) as expected:
        model.model_validate(record)
    with pytest.raises(ValidationError) as actual:
        decode([record])
    assert actual.value.errors() == expected.value.errors()


@pytest.mark.parametrize("check_date", ["20260101", "2026-W01-1", "2026-01-01", "2026-01-01T00:00:00"])
def test_bundle_inventory_date_matches_model_validation(check_date: str) -> None:
    from pydantic import ValidationError

    from rivretrieve._internal.export_bundle import _decode_inventories_list
    from rivretrieve._internal.source_series import InventorySnapshot, SeriesScope

    record = InventorySnapshot(
        snapshot_id="inventory",
        scope=SeriesScope(),
        members=(),
        completeness="complete",
        access="product",
        origin="catalogue",
        evidence=("authored",),
    ).model_dump(mode="json")
    record["catalogue_check_date"] = check_date
    if check_date in {"20260101", "2026-W01-1"}:
        with pytest.raises(ValidationError) as expected:
            InventorySnapshot.model_validate(record)
        with pytest.raises(ValidationError) as actual:
            _decode_inventories_list([record])
        assert actual.value.errors() == expected.value.errors()
    else:
        from datetime import date

        decoded = _decode_inventories_list([record])[0]
        assert decoded.catalogue_check_date == date(2026, 1, 1)
        assert decoded == InventorySnapshot.model_validate(record)
