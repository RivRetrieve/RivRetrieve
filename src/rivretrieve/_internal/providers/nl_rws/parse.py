"""Decode Rijkswaterstaat DDAPI 2.0 OphalenWaarnemingen responses into ParsedSeries."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.source_annotations import (
    AnnotationBundle,
    ObservationAnnotationTable,
)
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    SourceSeries,
    admission,
    stable_id,
)

from .annotations import NL_RWS_OBSERVATION_SCHEMA
from .plugin import PROVIDER_ID
from .series import (
    clean_observation_value,
    extract_response_variant,
    match_admitted_product_id,
    parse_tijdstip,
    resolve_response_series,
)


def _as_dict(value: object) -> dict[str, object] | None:
    if isinstance(value, dict):
        return cast("dict[str, object]", value)
    return None


def _decode_waarnemingen(content: bytes) -> list[dict[str, object]]:
    """Decode DDAPI 2.0 JSON bytes once into WaarnemingenLijst entries.

    HTTP 204 No Content arrives as empty bytes (``b""``) and returns ``[]``.
    """
    if not content.strip():
        return []
    try:
        document = json.loads(content)
    except (ValueError, UnicodeDecodeError) as error:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response is not valid JSON") from error
    doc = _as_dict(document)
    if doc is None:
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response must be a JSON object")
    if doc.get("Succesvol") is not True:
        detail = doc.get("Foutmelding")
        if isinstance(detail, str) and detail.strip():
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response reported Succesvol!=true: {detail.strip()}")
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response reported Succesvol!=true")
    raw_list = doc.get("WaarnemingenLijst")
    if not isinstance(raw_list, list):
        raise UnsupportedSourceStructureError(f"{PROVIDER_ID} response missing WaarnemingenLijst JSON array")
    entries: list[dict[str, object]] = []
    for item in raw_list:
        entry = _as_dict(item)
        if entry is None:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} WaarnemingenLijst entry must be a JSON object")
        entries.append(entry)
    return entries


def _extract_metadata_str(meta: dict[str, object], scalar_key: str, list_key: str) -> str | None:
    val = meta.get(scalar_key)
    if isinstance(val, str):
        return val
    vals = meta.get(list_key)
    if isinstance(vals, list) and vals and isinstance(vals[0], str):
        return vals[0]
    return None


def _failed_parsed(payload: Payload, station: str, product: ProductId, reason: str) -> ParsedSeries:
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    outcome = RetrievalOutcome(
        outcome_id=stable_id(payload.acquisition_id, station, str(product), "failed"),
        series_id=None,
        station_id=station,
        product_id=product,
        window=window,
        status=OutcomeStatus.FAILED,
        reason=reason,
        retrieved_at=retrieved,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        details={
            "station_id": station,
            "product_id": str(product),
            "outcome_id": outcome.outcome_id,
        },
        provider_id=PROVIDER_ID,
    )
    return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), (outcome,), (issue,))


@dataclass(slots=True)
class _VariantAccum:
    aquo_meta: dict[str, object]
    variant: str
    unique_offsets: dict[str, None] = field(default_factory=dict)
    seen_by_instant: dict[datetime, int] = field(default_factory=dict)
    times: list[datetime] = field(default_factory=list)
    values: list[float | None] = field(default_factory=list)
    time_zones: list[str] = field(default_factory=list)
    statuswaarden: list[str | None] = field(default_factory=list)
    qcodes: list[str | None] = field(default_factory=list)
    conflict_reason: str | None = None


def _parse_decoded_for_product(
    entries: list[dict[str, object]],
    *,
    payload: Payload,
    station: str,
    product: ProductId,
) -> ParsedSeries:
    window = SeriesWindow(
        start=datetime.fromisoformat(payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(payload.fetch_window.end.isoformat()),
    )
    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    product_str = str(product)

    frames: list[pl.DataFrame] = []
    all_statuswaarden: list[str | None] = []
    all_qcodes: list[str | None] = []
    series_list: list[SourceSeries] = []
    outcomes: list[RetrievalOutcome] = []
    issues: list[Issue] = []
    malformed_reasons: list[str] = []

    grouped_entries: dict[str, _VariantAccum] = {}

    for entry in entries:
        aquo_meta = _as_dict(entry.get("AquoMetadata"))
        if aquo_meta is None:
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} WaarnemingenLijst entry missing AquoMetadata")

        if match_admitted_product_id(aquo_meta) != product_str:
            continue

        try:
            variant = extract_response_variant(
                station_id=station,
                product_id=product_str,
                aquo_metadata=aquo_meta,
            )
        except UnsupportedSourceStructureError as error:
            malformed_reasons.append(str(error))
            continue

        raw_metingen = entry.get("MetingenLijst")
        if raw_metingen is None:
            raw_metingen = []
        if not isinstance(raw_metingen, list):
            raise UnsupportedSourceStructureError(f"{PROVIDER_ID} MetingenLijst must be a JSON array")

        bucket = grouped_entries.get(variant)
        if bucket is None:
            bucket = _VariantAccum(aquo_meta=aquo_meta, variant=variant)
            grouped_entries[variant] = bucket

        for raw_m in raw_metingen:
            m = _as_dict(raw_m)
            if m is None:
                raise UnsupportedSourceStructureError(f"{PROVIDER_ID} MetingenLijst item must be a JSON object")
            tijdstip = m.get("Tijdstip")
            if not isinstance(tijdstip, str):
                raise UnsupportedSourceStructureError(f"{PROVIDER_ID} observation missing string Tijdstip")
            try:
                native_time, offset_str, utc_instant = parse_tijdstip(tijdstip)
            except (ValueError, FatalContractError) as error:
                raise UnsupportedSourceStructureError(f"{PROVIDER_ID} invalid Tijdstip: {tijdstip!r}") from error
            bucket.unique_offsets[offset_str] = None

            meetwaarde = _as_dict(m.get("Meetwaarde")) or {}
            num_raw = meetwaarde.get("Waarde_Numeriek")
            alpha_raw = meetwaarde.get("Waarde_Alfanumeriek")
            numeric_val: float | int | None = (
                num_raw if isinstance(num_raw, (int, float)) and not isinstance(num_raw, bool) else None
            )
            alpha_val: str | None = alpha_raw if isinstance(alpha_raw, str) else None

            wm = _as_dict(m.get("WaarnemingMetadata")) or {}
            statuswaarde = _extract_metadata_str(wm, "Statuswaarde", "StatuswaardeLijst")
            qcode = _extract_metadata_str(wm, "Kwaliteitswaardecode", "KwaliteitswaardecodeLijst")

            clean_value = clean_observation_value(numeric_val, alpha_val)

            if bucket.conflict_reason is None:
                prior_idx = bucket.seen_by_instant.get(utc_instant)
                if prior_idx is None:
                    bucket.seen_by_instant[utc_instant] = len(bucket.times)
                    bucket.times.append(native_time)
                    bucket.values.append(clean_value)
                    bucket.time_zones.append(offset_str)
                    bucket.statuswaarden.append(statuswaarde)
                    bucket.qcodes.append(qcode)
                elif (
                    bucket.times[prior_idx] != native_time
                    or bucket.time_zones[prior_idx] != offset_str
                    or bucket.values[prior_idx] != clean_value
                    or bucket.statuswaarden[prior_idx] != statuswaarde
                    or bucket.qcodes[prior_idx] != qcode
                ):
                    wbp = _as_dict(bucket.aquo_meta.get("WaardeBepalingsMethode"))
                    conflict_variant = str(wbp.get("Code", "")).strip() if wbp is not None else ""
                    bucket.conflict_reason = (
                        f"{PROVIDER_ID} duplicate timestamp conflict at {native_time.isoformat()}{offset_str} "
                        f"for {station}/{product_str} ({conflict_variant})"
                    )

    series_conflict_reason: str | None = None
    for bucket in grouped_entries.values():
        conflict_reason = bucket.conflict_reason
        resolved = resolve_response_series(
            station_id=station,
            aquo_metadata=bucket.aquo_meta,
            offsets=tuple(bucket.unique_offsets),
        )
        assert resolved is not None

        series_list.append(resolved)

        if conflict_reason is not None:
            series_conflict_reason = series_conflict_reason or conflict_reason
            conflict_outcome = RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, resolved.series_id, product_str, "conflict"),
                series_id=resolved.series_id,
                station_id=station,
                product_id=product,
                window=window,
                facts_ids=tuple(f.facts_id for f in resolved.facts),
                status=OutcomeStatus.FAILED,
                reason=conflict_reason,
                retrieved_at=retrieved,
            )
            outcomes.append(conflict_outcome)
            issues.append(
                Issue(
                    severity="error",
                    code="source.unsupported_structure",
                    message=conflict_reason,
                    details={
                        "station_id": station,
                        "product_id": product_str,
                        "series_id": resolved.series_id,
                        "outcome_id": conflict_outcome.outcome_id,
                    },
                    provider_id=PROVIDER_ID,
                )
            )
            continue

        if not bucket.times:
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(payload.acquisition_id, resolved.series_id, product_str),
                    series_id=resolved.series_id,
                    station_id=station,
                    product_id=product,
                    window=window,
                    facts_ids=tuple(f.facts_id for f in resolved.facts),
                    status=OutcomeStatus.EMPTY,
                    reason=None,
                    retrieved_at=retrieved,
                )
            )
            continue

        supported_facts_ids: list[str] = []
        unsupported_reason: str | None = None
        for f in resolved.facts:
            adm = admission(f)
            if adm.status != "supported":
                unsupported_reason = adm.reason
            else:
                supported_facts_ids.append(f.facts_id)

        if unsupported_reason is None:
            if len(resolved.facts) == 1:
                only_fact = resolved.facts[0]
                tz_col: str | list[str] = (
                    only_fact.time_zone.value if only_fact.time_zone.value is not None else bucket.time_zones
                )
                facts_id_col: str | list[str] = only_fact.facts_id
                source_unit_col: str | None | list[str | None] = only_fact.source_unit.value
            else:
                facts_by_offset = {f.time_zone.value: f for f in resolved.facts}
                tz_col = bucket.time_zones
                facts_id_col = [facts_by_offset[tz].facts_id for tz in bucket.time_zones]
                first_unit = resolved.facts[0].source_unit.value
                if all(f.source_unit.value == first_unit for f in resolved.facts[1:]):
                    source_unit_col = first_unit
                else:
                    source_unit_col = [facts_by_offset[tz].source_unit.value for tz in bucket.time_zones]
            frames.append(
                build_rows_frame(
                    station_id=station,
                    product_id=product_str,
                    times=bucket.times,
                    values=bucket.values,
                    time_zone=tz_col,
                    series_id=resolved.series_id,
                    facts_id=facts_id_col,
                    source_unit=source_unit_col,
                )
            )
            if not all_statuswaarden:
                all_statuswaarden = bucket.statuswaarden
                all_qcodes = bucket.qcodes
            else:
                all_statuswaarden.extend(bucket.statuswaarden)
                all_qcodes.extend(bucket.qcodes)

        status = OutcomeStatus.UNSUPPORTED if unsupported_reason is not None else OutcomeStatus.SUCCESS
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, resolved.series_id, product_str),
                series_id=resolved.series_id,
                station_id=station,
                product_id=product,
                window=window,
                facts_ids=tuple(supported_facts_ids),
                status=status,
                reason=unsupported_reason,
                retrieved_at=retrieved,
            )
        )

    if not series_list and malformed_reasons:
        for idx, reason in enumerate(malformed_reasons):
            outcome = RetrievalOutcome(
                outcome_id=stable_id(payload.acquisition_id, station, product_str, "missing-method", str(idx)),
                series_id=None,
                station_id=station,
                product_id=product,
                window=window,
                status=OutcomeStatus.FAILED,
                reason=reason,
                retrieved_at=retrieved,
            )
            outcomes.append(outcome)
            issues.append(
                Issue(
                    severity="error",
                    code="source.unsupported_structure",
                    message=reason,
                    details={
                        "station_id": station,
                        "product_id": product_str,
                        "outcome_id": outcome.outcome_id,
                    },
                    provider_id=PROVIDER_ID,
                )
            )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (), tuple(outcomes), tuple(issues))

    if not series_list:
        reason = f"No Rijkswaterstaat DDAPI 2.0 observations returned for {station}/{product_str} in requested window"
        evidence = f"source-call:{payload.acquisition_id}"
        empty_inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, station, product_str, "empty-inventory"),
            scope=payload.scope
            or SeriesScope(provider_ids=(PROVIDER_ID,), station_ids=(station,), product_ids=(product_str,)),
            members=(),
            completeness=InventoryCompleteness.COMPLETE,
            access=product_str,
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(evidence,),
        )
        no_match_outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, station, product_str, "no-match"),
            series_id=None,
            station_id=station,
            product_id=product,
            window=window,
            status=OutcomeStatus.NO_MATCH,
            reason=reason,
            retrieved_at=retrieved,
        )
        return ParsedSeries(pl.DataFrame(schema=RowsSchema.polars_schema), (), (empty_inventory,), (no_match_outcome,))

    for idx, reason in enumerate(malformed_reasons):
        outcome = RetrievalOutcome(
            outcome_id=stable_id(payload.acquisition_id, station, product_str, "missing-method", str(idx)),
            series_id=None,
            station_id=station,
            product_id=product,
            window=window,
            status=OutcomeStatus.UNRESOLVED,
            reason=reason,
            retrieved_at=retrieved,
        )
        outcomes.append(outcome)
        issues.append(
            Issue(
                severity="error",
                code="source.unsupported_structure",
                message=reason,
                details={
                    "station_id": station,
                    "product_id": product_str,
                    "outcome_id": outcome.outcome_id,
                },
                provider_id=PROVIDER_ID,
            )
        )

    evidence = f"source-call:{payload.acquisition_id}"
    incomplete_reason = series_conflict_reason or (malformed_reasons[0] if malformed_reasons else None)
    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, station, product_str, "inventory"),
        scope=payload.scope
        or SeriesScope(provider_ids=(PROVIDER_ID,), station_ids=(station,), product_ids=(product_str,)),
        members=tuple(s.series_id for s in series_list),
        member_facts=tuple((s.series_id, tuple(f.facts_id for f in s.facts)) for s in series_list),
        completeness=(
            InventoryCompleteness.INCOMPLETE if incomplete_reason is not None else InventoryCompleteness.COMPLETE
        ),
        access=product_str,
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(evidence,),
        reason=incomplete_reason,
    )
    rows_frame = (
        frames[0]
        if len(frames) == 1
        else (pl.concat(frames) if frames else pl.DataFrame(schema=RowsSchema.polars_schema))
    )
    if rows_frame.height > 0:
        ann_table = ObservationAnnotationTable.from_measured_rows(
            schema=NL_RWS_OBSERVATION_SCHEMA,
            rows=rows_frame,
            columns={
                "statuswaarde": pl.Series("statuswaarde", all_statuswaarden, dtype=pl.String),
                "kwaliteitswaardecode": pl.Series("kwaliteitswaardecode", all_qcodes, dtype=pl.String),
            },
        )
        annotations = AnnotationBundle(observation_tables={NL_RWS_OBSERVATION_SCHEMA.schema_id: ann_table})
    else:
        annotations = AnnotationBundle.empty()

    return ParsedSeries(
        rows_frame,
        tuple(series_list),
        (inventory,),
        tuple(outcomes),
        issues=tuple(issues),
        annotations=annotations,
    )


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    """Parse one single-pair DDAPI 2.0 response payload."""
    if len(payload.station_products) != 1:
        raise FatalContractError(
            f"{PROVIDER_ID} parse() expects a single (station, product) pair; use parse_group() for shared payloads"
        )
    station, product = payload.station_products[0]
    try:
        entries = _decode_waarnemingen(payload.content)
        result = _parse_decoded_for_product(entries, payload=payload, station=station, product=product)
    except UnsupportedSourceStructureError as error:
        return _failed_parsed(payload, station, product, str(error))
    finally:
        entries = []
    return result


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
) -> Mapping[tuple[str, ProductId], ParsedSeries]:
    """Decode a shared DDAPI 2.0 response once into independent per-product ParsedSeries."""
    if not pair_payloads:
        raise FatalContractError(f"{PROVIDER_ID} parse_group() requires at least one (station, product) pair")
    stations = {station for station, _ in pair_payloads}
    if len(stations) != 1:
        raise FatalContractError(
            f"{PROVIDER_ID} parse_group() expects a single station per payload, got {sorted(stations)!r}"
        )
    try:
        entries = _decode_waarnemingen(payload.content)
    except UnsupportedSourceStructureError as error:
        return {
            (station, product): _failed_parsed(pair_payload, station, product, str(error))
            for (station, product), pair_payload in pair_payloads.items()
        }

    results: dict[tuple[str, ProductId], ParsedSeries] = {}
    try:
        for (station, product), pair_payload in pair_payloads.items():
            try:
                results[(station, product)] = _parse_decoded_for_product(
                    entries,
                    payload=pair_payload,
                    station=station,
                    product=product,
                )
            except UnsupportedSourceStructureError as error:
                results[(station, product)] = _failed_parsed(pair_payload, station, product, str(error))
    finally:
        entries.clear()
    return results
