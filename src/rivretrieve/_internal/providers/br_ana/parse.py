"""ANA parse : Payload × ProviderConfig → WithIssues[Rows] (native source variants, no quality policy).

Contributed by: Thiago von Däniken
"""

import hashlib
import json
import re
from calendar import monthrange
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from math import isfinite
from typing import cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, Rows, RowsSchema
from rivretrieve._internal.issues import FatalContractError, Issue
from rivretrieve._internal.primitives import ProductId, ProviderId
from rivretrieve._internal.provider_series import NATIVE_SCHEMA, build_native_frame
from rivretrieve._internal.providers.br_ana.annotations import (
    BR_ANA_DAILY_COTAS_SCHEMA,
    BR_ANA_DAILY_VAZAO_SCHEMA,
    BR_ANA_TELEMETRY_COTA_SCHEMA,
    BR_ANA_TELEMETRY_VAZAO_SCHEMA,
)
from rivretrieve._internal.providers.br_ana.config import (
    BrAnaDailySourceCoordinates,
    BrAnaSharedDailyCoordinates,
    BrAnaSharedTelemetryCoordinates,
    BrAnaSourceCoordinates,
)
from rivretrieve._internal.providers.br_ana.series import _DAILY_EVIDENCE, _TELEMETRY_EVIDENCE, describe_series
from rivretrieve._internal.source_annotations import AnnotationBundle, AnnotationSchema, ObservationAnnotationTable
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    stable_id,
)

_PROVIDER = ProviderId("br_ana")
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?")
_NUMBER = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")
_DAILY_SLOT_FIELDS: dict[str, tuple[tuple[int, str, str], ...]] = {
    prefix: tuple((day, f"{prefix}_{day:02d}", f"{prefix}_{day:02d}_Status") for day in range(1, 32))
    for prefix in ("Cota", "Vazao")
}


class SourceStructureError(ValueError):
    """A publisher series cannot be decoded without unsupported interpretation."""


@dataclass(frozen=True, slots=True)
class _DecodedObservations:
    rows: Rows
    issues: tuple[Issue, ...]
    annotation_columns: pl.DataFrame | None


def _telemetry_rows(
    observations: list[dict[str, object]],
    station: str,
    product: ProductId,
    coordinates: BrAnaSourceCoordinates,
) -> _DecodedObservations:
    times: list[datetime] = []
    values: list[float | None] = []
    statuses: list[str | None] = []
    status_field = f"{coordinates.field}_Status"
    for index, observation in enumerate(observations):
        if observation.get("codigoestacao") != station:
            raise SourceStructureError(f"ANA observation {index} station differs from the requested station")
        label = _time(observation.get("Data_Hora_Medicao"), index)
        if coordinates.field not in observation or status_field not in observation:
            raise SourceStructureError(f"ANA observation {index} is missing an adopted value or status field")
        status = observation[status_field]
        if status is not None and not isinstance(status, str):
            raise SourceStructureError(f"ANA observation {index} adopted status must be a source string or null")
        times.append(label)
        values.append(_value(observation[coordinates.field], index))
        statuses.append(status)
    issues: tuple[Issue, ...] = ()
    if not observations:
        issues = (
            Issue(
                severity="warning",
                code="missing_data",
                message="ANA response contains no adopted telemetry observations",
                details={"station_id": station, "product_id": product},
                provider_id=_PROVIDER,
            ),
        )
        return _DecodedObservations(pl.DataFrame(schema=NATIVE_SCHEMA), issues, None)
    combined = pl.DataFrame(
        {
            "time": pl.Series("time", times, dtype=pl.Datetime("us")),
            "value": pl.Series("value", values, dtype=pl.Float64),
            status_field: pl.Series(status_field, statuses, dtype=pl.String),
        }
    )
    if not combined["time"].is_sorted():
        combined = combined.sort("time", maintain_order=True)
    frame = build_native_frame(
        station_id=station,
        product_id=product,
        times=combined["time"],
        values=combined["value"],
        time_zone="unknown",
    )
    return _DecodedObservations(frame, issues, combined.select(status_field))


def _daily_rows(
    observations: list[dict[str, object]],
    station: str,
    product: ProductId,
    coordinates: BrAnaDailySourceCoordinates,
) -> _DecodedObservations:
    """Decode monthly source day slots for one exact mean/consistency variant."""
    times: list[datetime] = []
    values: list[float | None] = []
    statuses: list[str | None] = []
    methods: list[str | None] = []
    consistency_field = "nivelconsistencia" if coordinates.field_prefix == "Cota" else "Nivel_Consistencia"
    method_field = "Tipo_Medicao_Cotas" if coordinates.field_prefix == "Cota" else "Metodo_Obtencao_Vazoes"
    status_col_name = f"{coordinates.field_prefix}_Status"
    slot_fields = _DAILY_SLOT_FIELDS[coordinates.field_prefix]
    for index, observation in enumerate(observations):
        if observation.get("codigoestacao") != station:
            raise SourceStructureError(f"ANA observation {index} station differs from the requested station")
        mean = observation.get("Mediadiaria")
        consistency = observation.get(consistency_field)
        if mean not in ("0", "1") or consistency not in ("1", "2"):
            raise SourceStructureError(f"ANA observation {index} has an invalid mean or consistency code")
        if mean != "1" or consistency != coordinates.consistency:
            continue
        header = _time(observation.get("Data_Hora_Dado"), index)
        if header.day != 1 or header != datetime(header.year, header.month, 1):
            raise SourceStructureError(f"ANA observation {index} daily mean requires a midnight first-of-month header")
        if method_field not in observation:
            raise SourceStructureError(f"ANA observation {index} is missing daily method field {method_field}")
        method_value = observation[method_field]
        if method_value is not None and not isinstance(method_value, str):
            raise SourceStructureError(f"ANA observation {index} daily method field must be a source string or null")
        last_day = monthrange(header.year, header.month)[1]
        year = header.year
        month = header.month
        for day, field, status_field in slot_fields:
            if field not in observation or status_field not in observation:
                raise SourceStructureError(f"ANA observation {index} is missing a daily value or status field")
            raw = observation[field]
            status = observation[status_field]
            if status is not None and not isinstance(status, str):
                raise SourceStructureError(f"ANA observation {index} daily status must be a source string or null")
            if day > last_day:
                if raw not in (None, "") or status not in (None, "", "0"):
                    raise SourceStructureError(f"ANA observation {index} has a nonempty invalid calendar slot {field}")
                continue
            times.append(datetime(year, month, day))
            values.append(None if raw == "" else _value(raw, index))
            statuses.append(status)
            methods.append(method_value)
    issues: tuple[Issue, ...] = ()
    if not times:
        issues = (
            Issue(
                severity="warning",
                code="missing_data",
                message="ANA response contains no daily observations for the requested source variant",
                details={"station_id": station, "product_id": product},
                provider_id=_PROVIDER,
            ),
        )
        return _DecodedObservations(pl.DataFrame(schema=NATIVE_SCHEMA), issues, None)
    combined = pl.DataFrame(
        {
            "time": pl.Series("time", times, dtype=pl.Datetime("us")),
            "value": pl.Series("value", values, dtype=pl.Float64),
            status_col_name: pl.Series(status_col_name, statuses, dtype=pl.String),
            method_field: pl.Series(method_field, methods, dtype=pl.String),
        }
    )
    if not combined["time"].is_sorted():
        combined = combined.sort("time", maintain_order=True)
    frame = build_native_frame(
        station_id=station,
        product_id=product,
        times=combined["time"],
        values=combined["value"],
        time_zone="unknown",
    )
    return _DecodedObservations(frame, issues, combined.select(status_col_name, method_field))


def _observations(content: bytes) -> list[dict[str, object]]:
    try:
        document = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SourceStructureError("ANA response must be valid JSON") from error
    if (
        not isinstance(document, dict)
        or document.get("status") != "OK"
        or type(document.get("code")) is not int
        or document["code"] != 200
    ):
        raise SourceStructureError("ANA response must be a successful source envelope")
    items = document.get("items")
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise SourceStructureError("ANA successful response items must be a list of observation objects")
    return cast("list[dict[str, object]]", items)


def _time(value: object, index: int) -> datetime:
    if not isinstance(value, str) or _TIME.fullmatch(value) is None:
        raise SourceStructureError(f"ANA observation {index} requires a native naive measurement timestamp")
    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise SourceStructureError(f"ANA observation {index} has an invalid measurement timestamp") from error


def _value(value: object, index: int) -> float | None:
    if value is None:
        return None
    if not isinstance(value, str) or _NUMBER.fullmatch(value) is None:
        raise SourceStructureError(f"ANA observation {index} value must be a decimal string or null")
    result = float(value)
    if not isfinite(result):
        raise SourceStructureError(f"ANA observation {index} value must be finite")
    # No documented sentinel rule: finite source numbers remain numbers, including negative values.
    return result


def _validate_pair_coordinates(
    payload_coords: object,
    pair_coords: object,
    *,
    is_group: bool,
) -> BrAnaSourceCoordinates | BrAnaDailySourceCoordinates:
    if not isinstance(pair_coords, (BrAnaSourceCoordinates, BrAnaDailySourceCoordinates)):
        raise FatalContractError("ANA payload coordinates differ from the requested source product")
    if payload_coords == pair_coords:
        return pair_coords
    if (
        is_group
        and isinstance(pair_coords, BrAnaSourceCoordinates)
        and isinstance(payload_coords, BrAnaSharedTelemetryCoordinates)
    ):
        return pair_coords
    if (
        is_group
        and isinstance(pair_coords, BrAnaDailySourceCoordinates)
        and isinstance(payload_coords, BrAnaSharedDailyCoordinates)
        and (payload_coords.endpoint, payload_coords.field_prefix) == (pair_coords.endpoint, pair_coords.field_prefix)
    ):
        return pair_coords
    raise FatalContractError("ANA payload coordinates differ from the requested source product")


def _parse_pair_from_observations(
    payload: Payload,
    pair_payload: Payload,
    station: str,
    product: ProductId,
    coordinates: BrAnaSourceCoordinates | BrAnaDailySourceCoordinates,
    observations: list[dict[str, object]],
    *,
    content_hash: str,
    retrieved: datetime | None,
    calls: tuple[str, ...],
    include_sibling_daily: bool,
) -> ParsedSeries:
    definitions = []
    frames: list[pl.DataFrame] = []
    ann_frames: list[pl.DataFrame] = []
    ann_schema: AnnotationSchema | None = None
    outcomes = []
    issues = []
    window = SeriesWindow(
        start=datetime.fromisoformat(pair_payload.fetch_window.start.isoformat()),
        end=datetime.fromisoformat(pair_payload.fetch_window.end.isoformat()),
    )
    consistency_field = ""
    present: set[str] = set()
    selected: list[tuple[ProductId, BrAnaSourceCoordinates | BrAnaDailySourceCoordinates]]
    if isinstance(coordinates, BrAnaDailySourceCoordinates):
        consistency_field = "nivelconsistencia" if coordinates.field_prefix == "Cota" else "Nivel_Consistencia"
        # Only source-published identities are observations; an unobserved sibling stays unknown.
        present = {
            cast("str", row.get(consistency_field))
            for row in observations
            if row.get("Mediadiaria") == "1" and isinstance(row.get(consistency_field), str)
        }
        invalid = [
            row
            for row in observations
            if row.get("Mediadiaria") not in ("0", "1") or row.get(consistency_field) not in ("1", "2")
        ]
        if invalid:
            reason = "ANA response contains rows with unestablished mean/consistency identity"
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(
                        payload.acquisition_id, content_hash, str(retrieved), station, str(product), reason
                    ),
                    series_id=None,
                    station_id=station,
                    product_id=str(product),
                    window=window,
                    status=OutcomeStatus.UNSUPPORTED,
                    reason=reason,
                    retrieved_at=retrieved,
                    calls=calls,
                )
            )
            issues.append(
                Issue(
                    severity="warning",
                    code="source.unsupported_series",
                    message=reason,
                    details={"station_id": station, "product_id": str(product), "unrepresentable_rows": len(invalid)},
                    provider_id=_PROVIDER,
                )
            )
        selected = []
        if include_sibling_daily:
            consistencies: tuple[str, ...] = ("1", "2")
        else:
            consistencies = (coordinates.consistency,)
        for consistency in consistencies:
            if consistency not in present:
                continue
            native = replace(coordinates, consistency=consistency)  # type: ignore[arg-type]
            canonical_product = ProductId(
                ("stage" if native.field_prefix == "Cota" else "discharge")
                + "_daily_mean_"
                + ("bruto" if consistency == "1" else "consistido")
            )
            selected.append((canonical_product, native))
    else:
        selected = [(product, coordinates)]

    observed_id_list: list[str] = []
    for emitted_product, native in selected:
        definition = describe_series(station, emitted_product, native, origin="response")
        definitions.append(definition)
        facts = definition.facts[0]
        try:
            if isinstance(native, BrAnaDailySourceCoordinates):
                decoded = _daily_rows(
                    [
                        row
                        for row in observations
                        if row.get(consistency_field) == native.consistency and row.get("Mediadiaria") in ("0", "1")
                    ],
                    station,
                    emitted_product,
                    native,
                )
            else:
                decoded = _telemetry_rows(observations, station, emitted_product, native)
        except SourceStructureError as error:
            reason = str(error)
            outcomes.append(
                RetrievalOutcome(
                    outcome_id=stable_id(
                        payload.acquisition_id,
                        content_hash,
                        str(retrieved),
                        definition.series_id,
                        reason,
                    ),
                    series_id=definition.series_id,
                    station_id=station,
                    product_id=emitted_product,
                    window=window,
                    status=OutcomeStatus.UNSUPPORTED,
                    facts_ids=(facts.facts_id,),
                    reason=reason,
                    retrieved_at=retrieved,
                    calls=calls,
                )
            )
            issues.append(
                Issue(
                    severity="warning",
                    code="source.unsupported_series",
                    message=reason,
                    details={"station_id": station, "product_id": emitted_product, "series_id": definition.series_id},
                    provider_id=_PROVIDER,
                )
            )
            continue
        observed_id_list.append(definition.series_id)
        annotated_rows = decoded.rows.with_columns(
            pl.lit(definition.series_id).alias("series_id"),
            pl.lit(facts.facts_id).alias("facts_id"),
            pl.lit(facts.source_unit.value).alias("source_unit"),
        )
        frames.append(annotated_rows)
        if not annotated_rows.is_empty():
            if isinstance(native, BrAnaDailySourceCoordinates):
                schema = BR_ANA_DAILY_COTAS_SCHEMA if native.field_prefix == "Cota" else BR_ANA_DAILY_VAZAO_SCHEMA
            else:
                schema = (
                    BR_ANA_TELEMETRY_COTA_SCHEMA if native.field == "Cota_Adotada" else BR_ANA_TELEMETRY_VAZAO_SCHEMA
                )
            if decoded.annotation_columns is None or decoded.annotation_columns.height != annotated_rows.height:
                raise FatalContractError("ANA parsed rows and observation annotations count mismatch")
            ann_schema = schema
            ann_frames.append(decoded.annotation_columns)
        issues.extend(decoded.issues)
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(
                    payload.acquisition_id,
                    content_hash,
                    str(payload.origin.retrieved_at),
                    definition.series_id,
                    str(window),
                    "response",
                ),
                series_id=definition.series_id,
                station_id=station,
                product_id=emitted_product,
                window=window,
                status=OutcomeStatus.EMPTY if decoded.rows.is_empty() else OutcomeStatus.SUCCESS,
                facts_ids=(facts.facts_id,),
                retrieved_at=retrieved,
                calls=calls,
            )
        )
    observed_ids = tuple(observed_id_list)
    if isinstance(coordinates, BrAnaDailySourceCoordinates) and coordinates.consistency not in present:
        default_candidate = describe_series(station, str(product), coordinates, origin="mapping")
        candidate = next(
            (item for item in pair_payload.known_series if item.series_id == default_candidate.series_id),
            default_candidate,
        )
        definitions.append(candidate)
        reason = f"Requested ANA consistency {coordinates.consistency} is not published in this response; availability remains unresolved"
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(
                    payload.acquisition_id,
                    content_hash,
                    str(retrieved),
                    candidate.series_id,
                    reason,
                ),
                series_id=candidate.series_id,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.UNRESOLVED,
                reason=reason,
                retrieved_at=retrieved,
                calls=calls,
            )
        )
        issues.append(
            Issue(
                severity="warning",
                code="source.unresolved_inventory",
                message=reason,
                details={"station_id": station, "product_id": str(product), "series_id": candidate.series_id},
                provider_id=_PROVIDER,
            )
        )
    scope = pair_payload.scope or SeriesScope(
        provider_ids=("br_ana",), station_ids=(station,), product_ids=(str(product),)
    )
    if not definitions and not outcomes:
        reason = "No daily mean source identity is published in this response; sibling availability remains unresolved"
        outcomes.append(
            RetrievalOutcome(
                outcome_id=stable_id(
                    payload.acquisition_id,
                    content_hash,
                    str(payload.origin.retrieved_at),
                    station,
                    str(product),
                    str(window),
                    reason,
                ),
                series_id=None,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.UNRESOLVED,
                reason=reason,
                retrieved_at=retrieved,
                calls=calls,
            )
        )
        issues.append(
            Issue(
                severity="warning",
                code="source.unresolved_inventory",
                message=reason,
                details={"station_id": station, "product_id": str(product)},
                provider_id=_PROVIDER,
            )
        )
    reason = (
        "Scoped daily response does not establish unobserved consistency availability"
        if isinstance(coordinates, BrAnaDailySourceCoordinates)
        else "Adopted telemetry is supported; detailed Cota_Sensor, Cota_Manual and Cota_Display identities have unestablished quantity/unit mappings; inventory is incomplete"
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(
            payload.acquisition_id,
            content_hash,
            str(payload.origin.retrieved_at),
            "br_ana",
            station,
            str(product),
            str(retrieved),
            str(window),
        ),
        scope=scope,
        members=observed_ids,
        completeness=InventoryCompleteness.INCOMPLETE,
        access=coordinates.endpoint
        if isinstance(coordinates, BrAnaDailySourceCoordinates)
        else "HidroinfoanaSerieTelemetricaAdotada",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(_DAILY_EVIDENCE if isinstance(coordinates, BrAnaDailySourceCoordinates) else _TELEMETRY_EVIDENCE,),
        reason=reason,
    )
    rows = (
        frames[0]
        if len(frames) == 1
        else (pl.concat(frames) if frames else pl.DataFrame(schema=RowsSchema.polars_schema))
    )
    if ann_frames and ann_schema is not None:
        combined_ann = ann_frames[0] if len(ann_frames) == 1 else pl.concat(ann_frames)
        if combined_ann.height != rows.height:
            raise FatalContractError("ANA parsed rows and observation annotations count mismatch")
        ann_table = ObservationAnnotationTable.from_measured_rows(
            schema=ann_schema,
            rows=rows,
            columns=combined_ann,
        )
        bundle = AnnotationBundle(observation_tables={ann_schema.schema_id: ann_table}).canonicalize_for_sorted_rows()
    else:
        bundle = AnnotationBundle.empty()
    return ParsedSeries(
        rows.select(list(RowsSchema.polars_schema)),
        tuple(definitions),
        (inventory,),
        tuple(outcomes),
        tuple(issues),
        annotations=bundle,
    )


def parse_group(
    payload: Payload,
    pair_payloads: Mapping[tuple[str, ProductId], Payload],
    config: ProviderConfig,
) -> dict[tuple[str, ProductId], ParsedSeries]:
    """Decode one shared ANA JSON response once across all requested products or variants."""
    if not pair_payloads:
        raise FatalContractError("ANA group parse requires at least one station-product pair")
    stations = {station for station, _ in pair_payloads}
    if len(stations) != 1:
        raise FatalContractError("ANA payload requires a single station per request")

    validated_coords: dict[tuple[str, ProductId], BrAnaSourceCoordinates | BrAnaDailySourceCoordinates] = {}
    is_group = len(pair_payloads) > 1 or isinstance(
        payload.source_coordinates.value, (BrAnaSharedTelemetryCoordinates, BrAnaSharedDailyCoordinates)
    )
    for pair_key in pair_payloads:
        station, product = pair_key
        if product not in config.products:
            raise FatalContractError(f"ANA product is absent from provider config: {product}")
        validated_coords[pair_key] = _validate_pair_coordinates(
            payload.source_coordinates.value,
            config.products[product].coordinates.value,
            is_group=is_group,
        )

    retrieved = payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None
    calls = tuple(item.attempt_id for item in payload.attempt_traces) or (payload.acquisition_id,)
    content_hash = hashlib.sha256(payload.content).hexdigest()
    try:
        observations = _observations(payload.content)
    except SourceStructureError as error:
        reason = str(error)
        results: dict[tuple[str, ProductId], ParsedSeries] = {}
        empty_rows = pl.DataFrame(schema=RowsSchema.polars_schema)
        for pair_key, pair_payload in pair_payloads.items():
            station, product = pair_key
            window = SeriesWindow(
                start=datetime.fromisoformat(pair_payload.fetch_window.start.isoformat()),
                end=datetime.fromisoformat(pair_payload.fetch_window.end.isoformat()),
            )
            window_outcome = RetrievalOutcome(
                outcome_id=stable_id(
                    payload.acquisition_id,
                    content_hash,
                    str(retrieved),
                    station,
                    str(product),
                    reason,
                ),
                series_id=None,
                station_id=station,
                product_id=str(product),
                window=window,
                status=OutcomeStatus.UNSUPPORTED,
                reason=reason,
                retrieved_at=retrieved,
                calls=calls,
            )
            issue = Issue(
                severity="warning",
                code="source.unsupported_response",
                message=reason,
                details={"station_id": station, "product_id": str(product)},
                provider_id=_PROVIDER,
            )
            results[pair_key] = ParsedSeries(empty_rows, (), (), (window_outcome,), (issue,))
        return results

    include_sibling_daily = len(pair_payloads) == 1
    results = {
        pair_key: _parse_pair_from_observations(
            payload,
            pair_payload,
            pair_key[0],
            pair_key[1],
            validated_coords[pair_key],
            observations,
            content_hash=content_hash,
            retrieved=retrieved,
            calls=calls,
            include_sibling_daily=include_sibling_daily,
        )
        for pair_key, pair_payload in pair_payloads.items()
    }
    del observations
    return results


def parse(payload: Payload, config: ProviderConfig) -> ParsedSeries:
    if len(payload.station_products) != 1:
        raise FatalContractError("ANA payload requires exactly one station-product pair")
    key = payload.station_products[0]
    return parse_group(payload, {key: payload}, config)[key]
