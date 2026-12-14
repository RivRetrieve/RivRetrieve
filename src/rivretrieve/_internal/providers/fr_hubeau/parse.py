"""fr_hubeau native observations and source-series evidence.

Contributed by: Thiago von Däniken
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from math import isfinite
from typing import TYPE_CHECKING, cast

import polars as pl

from rivretrieve._internal.engine import Payload, ProviderConfig, RowsSchema, WithIssues
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import (
    NATIVE_SCHEMA,
    MappedAnnotationColumns,
    MappedNativeSeries,
    UnsupportedSourceStructureError,
    build_native_frame,
    parse_mapped_group,
    parse_mapped_series,
)
from rivretrieve._internal.providers.fr_hubeau.annotations import (
    FR_HUBEAU_OBS_ELAB_SCHEMA,
    FR_HUBEAU_TEMPERATURE_SCHEMA,
)
from rivretrieve._internal.providers.fr_hubeau.config import SERIES_MAPPINGS, FrHubeauSourceCoordinates
from rivretrieve._internal.source_series import OutcomeStatus, ParsedSeries

if TYPE_CHECKING:
    from rivretrieve._internal.request_planning import ConsumerNeed

_INT64_MIN = -(1 << 63)
_INT64_MAX = (1 << 63) - 1


@dataclass(frozen=True, slots=True)
class FrHubeauPageInterpretation:
    """Single-decode Hub'Eau page parse together with validated pagination link state."""

    parsed: ParsedSeries
    next_url: str | None
    next_url_error: str | None = None
    reported_count: int | None = None
    raw_row_count: int = 0


@dataclass(frozen=True, slots=True)
class FrHubeauBatchPageInterpretation:
    """Single-decode batched Hub'Eau page parse with per-pair interpretations and next link state."""

    interpretations: dict[tuple[str, ProductId], ParsedSeries]
    next_url: str | None
    next_url_error: str | None = None
    stop_reason: str | None = None
    reported_count: int | None = None
    raw_row_count: int = 0
    failed_pairs: frozenset[tuple[str, ProductId]] = frozenset()
    partial_content: bool = False


def _document_count(document: object) -> int | None:
    if not isinstance(document, dict):
        return None
    raw_count = cast("dict[str, object]", document).get("count")
    if raw_count is None:
        return None
    if isinstance(raw_count, bool) or not isinstance(raw_count, int) or raw_count < 0:
        raise UnsupportedSourceStructureError("fr_hubeau response count must be a non-negative integer or null")
    return raw_count


def next_url_from_document(document: object) -> str | None:
    """Extract and validate Hub'Eau's pagination ``next`` URL from a decoded JSON document."""
    if not isinstance(document, dict):
        raise UnsupportedSourceStructureError("fr_hubeau payload must be a JSON object")
    value = cast("dict[str, object]", document).get("next")
    if value is not None and not isinstance(value, str):
        raise UnsupportedSourceStructureError("fr_hubeau response next must be a URL or null")
    if value is not None and not value.startswith("https://hubeau.eaufrance.fr/api/"):
        raise UnsupportedSourceStructureError("fr_hubeau response next URL is outside Hub Eau")
    return value


def _optional_int64(row: dict[str, object], field: str) -> int | None:
    value = row.get(field)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not (_INT64_MIN <= value <= _INT64_MAX):
        raise UnsupportedSourceStructureError(
            f"fr_hubeau observation {field} annotation must be a signed 64-bit integer or null"
        )
    return value


def _optional_str(row: dict[str, object], field: str) -> str | None:
    value = row.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise UnsupportedSourceStructureError(f"fr_hubeau observation {field} annotation must be a string or null")
    return value


@dataclass(slots=True)
class _StationColumns:
    times: list[datetime] = field(default_factory=list)
    values: list[float | None] = field(default_factory=list)
    code_statut: list[int | None] = field(default_factory=list)
    libelle_statut: list[str | None] = field(default_factory=list)
    code_qualification_int: list[int | None] = field(default_factory=list)
    code_qualification_str: list[str | None] = field(default_factory=list)
    libelle_qualification: list[str | None] = field(default_factory=list)
    code_methode: list[int | None] = field(default_factory=list)
    libelle_methode: list[str | None] = field(default_factory=list)


def _append_validated_fields(
    row: dict[str, object],
    coordinates: FrHubeauSourceCoordinates,
    cols: _StationColumns,
    *,
    allowed_stations: set[str] | None = None,
) -> None:
    if coordinates.family == "daily":
        if allowed_stations is not None:
            raw_station = row.get("code_station")
            if not isinstance(raw_station, str) or raw_station not in allowed_stations:
                raise UnsupportedSourceStructureError(
                    "fr_hubeau daily response contains an unexpected station identity"
                )
        if row.get("grandeur_hydro_elab") != coordinates.field:
            raise UnsupportedSourceStructureError("fr_hubeau daily response contains an unexpected grandeur_hydro_elab")
        timestamp = _naive(row.get("date_obs_elab"))
        if any((timestamp.hour, timestamp.minute, timestamp.second, timestamp.microsecond)):
            raise UnsupportedSourceStructureError("fr_hubeau daily observation timestamp must label midnight")
        value = _value(row, "resultat_obs_elab")
        code_statut = _optional_int64(row, "code_statut")
        libelle_statut = _optional_str(row, "libelle_statut")
        code_qualification = _optional_int64(row, "code_qualification")
        libelle_qualification = _optional_str(row, "libelle_qualification")
        code_methode = _optional_int64(row, "code_methode")
        libelle_methode = _optional_str(row, "libelle_methode")
        cols.times.append(timestamp)
        cols.values.append(value)
        cols.code_statut.append(code_statut)
        cols.libelle_statut.append(libelle_statut)
        cols.code_qualification_int.append(code_qualification)
        cols.libelle_qualification.append(libelle_qualification)
        cols.code_methode.append(code_methode)
        cols.libelle_methode.append(libelle_methode)
    elif coordinates.family == "temperature":
        if row.get("symbole_unite") != "°C" or row.get("code_unite") != "27":
            raise UnsupportedSourceStructureError(
                "fr_hubeau temperature unit differs from the published Celsius contract"
            )
        if row.get("code_parametre") != "1301":
            raise UnsupportedSourceStructureError("fr_hubeau temperature parameter is not 1301")
        if allowed_stations is not None:
            raw_station = row.get("code_station")
            if not isinstance(raw_station, str) or raw_station not in allowed_stations:
                raise UnsupportedSourceStructureError(
                    "fr_hubeau temperature response contains an unexpected station identity"
                )
        date_part = row.get("date_mesure_temp")
        clock = row.get("heure_mesure_temp")
        if not isinstance(date_part, str) or not isinstance(clock, str):
            raise UnsupportedSourceStructureError("fr_hubeau temperature timestamp fields must be strings")
        timestamp = _naive(f"{date_part}T{clock}")
        value = _value(row, "resultat")
        code_qualification_str = _optional_str(row, "code_qualification")
        libelle_qualification = _optional_str(row, "libelle_qualification")
        cols.times.append(timestamp)
        cols.values.append(value)
        cols.code_qualification_str.append(code_qualification_str)
        cols.libelle_qualification.append(libelle_qualification)
    else:
        raise UnsupportedSourceStructureError(f"Unsupported fr_hubeau family: {coordinates.family}")


def _build_native_series(
    station: str,
    product: ProductId,
    coordinates: FrHubeauSourceCoordinates,
    cols: _StationColumns,
) -> MappedNativeSeries:
    schema = FR_HUBEAU_OBS_ELAB_SCHEMA if coordinates.family == "daily" else FR_HUBEAU_TEMPERATURE_SCHEMA
    if not cols.times:
        return MappedNativeSeries(
            rows=pl.DataFrame(schema=NATIVE_SCHEMA),
            annotations=MappedAnnotationColumns(
                schema=schema,
                columns={field.name: pl.Series(field.name, [], dtype=field.polars_dtype) for field in schema.fields},
            ),
        )
    if coordinates.family == "daily":
        combined = pl.DataFrame(
            {
                "time": pl.Series("time", cols.times, dtype=pl.Datetime("us")),
                "value": pl.Series("value", cols.values, dtype=pl.Float64),
                "code_statut": pl.Series("code_statut", cols.code_statut, dtype=pl.Int64),
                "libelle_statut": pl.Series("libelle_statut", cols.libelle_statut, dtype=pl.String),
                "code_qualification": pl.Series("code_qualification", cols.code_qualification_int, dtype=pl.Int64),
                "libelle_qualification": pl.Series(
                    "libelle_qualification", cols.libelle_qualification, dtype=pl.String
                ),
                "code_methode": pl.Series("code_methode", cols.code_methode, dtype=pl.Int64),
                "libelle_methode": pl.Series("libelle_methode", cols.libelle_methode, dtype=pl.String),
            }
        )
        ann_names = (
            "code_statut",
            "libelle_statut",
            "code_qualification",
            "libelle_qualification",
            "code_methode",
            "libelle_methode",
        )
    else:
        combined = pl.DataFrame(
            {
                "time": pl.Series("time", cols.times, dtype=pl.Datetime("us")),
                "value": pl.Series("value", cols.values, dtype=pl.Float64),
                "code_qualification": pl.Series("code_qualification", cols.code_qualification_str, dtype=pl.String),
                "libelle_qualification": pl.Series(
                    "libelle_qualification", cols.libelle_qualification, dtype=pl.String
                ),
            }
        )
        ann_names = ("code_qualification", "libelle_qualification")
    if not combined["time"].is_sorted():
        combined = combined.sort("time", maintain_order=True)
    frame = build_native_frame(
        station_id=station,
        product_id=product,
        times=combined["time"],
        values=combined["value"],
        time_zone="unknown",
    )
    return MappedNativeSeries(
        rows=frame,
        annotations=MappedAnnotationColumns(schema=schema, columns=combined.select(ann_names)),
    )


def _parse_native_document(
    payload: Payload,
    provider_config: ProviderConfig,
    document: object,
) -> WithIssues[MappedNativeSeries]:
    if len(payload.station_products) != 1:
        raise FatalContractError("fr_hubeau payload must contain one station-product pair")
    station, product = payload.station_products[0]
    coordinates = payload.source_coordinates.value
    if not isinstance(coordinates, FrHubeauSourceCoordinates):
        raise FatalContractError("fr_hubeau payload has invalid source coordinates")
    if not isinstance(document, dict):
        raise UnsupportedSourceStructureError("fr_hubeau payload must be a JSON object")
    root = cast("dict[str, object]", document)
    raw_rows = root.get("data")
    if not isinstance(raw_rows, list):
        raise UnsupportedSourceStructureError("fr_hubeau payload has no observation data list")
    cols = _StationColumns()
    allowed = {station}
    for raw in raw_rows:
        if not isinstance(raw, dict):
            raise UnsupportedSourceStructureError("fr_hubeau observation must be an object")
        _append_validated_fields(cast("dict[str, object]", raw), coordinates, cols, allowed_stations=allowed)
    return WithIssues(_build_native_series(station, product, coordinates, cols))


def _naive(value: object) -> datetime:
    if not isinstance(value, str):
        raise UnsupportedSourceStructureError("fr_hubeau observation timestamp must be a string")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise UnsupportedSourceStructureError("fr_hubeau observation timestamp is invalid") from error
    if parsed.tzinfo is not None:
        raise UnsupportedSourceStructureError("fr_hubeau parser expected a naive wall-clock timestamp")
    return parsed


def _value(row: dict[str, object], field: str) -> float | None:
    if field not in row:
        raise UnsupportedSourceStructureError(f"fr_hubeau observation is missing its {field} measurement")
    value = row[field]
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise UnsupportedSourceStructureError("fr_hubeau observation value must be numeric or null")
    try:
        number = float(value)
    except OverflowError as error:
        raise UnsupportedSourceStructureError(
            "fr_hubeau observation value is not representable as a finite number"
        ) from error
    if not isfinite(number):
        raise UnsupportedSourceStructureError("fr_hubeau observation value must be finite")
    return number


def interpret_page(payload: Payload, provider_config: ProviderConfig) -> FrHubeauPageInterpretation:
    """Decode one Hub'Eau response once into parsed rows, annotations, and validated pagination state."""
    coordinates = payload.source_coordinates.value
    if not isinstance(coordinates, FrHubeauSourceCoordinates):
        raise FatalContractError("fr_hubeau payload has invalid source coordinates")
    document: object = None
    decode_error: Exception | None = None
    try:
        document = json.loads(payload.content)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        decode_error = error

    def _native_from_decoded(
        tagged: Payload,
        cfg: ProviderConfig,
    ) -> WithIssues[MappedNativeSeries]:
        if decode_error is not None:
            raise UnsupportedSourceStructureError("fr_hubeau payload content is not valid JSON") from decode_error
        return _parse_native_document(tagged, cfg, document)

    parsed_result = parse_mapped_series(
        payload,
        provider_config,
        provider="fr_hubeau",
        mappings={
            **SERIES_MAPPINGS,
        },
        native_parse=_native_from_decoded,
    )

    if decode_error is not None:
        return FrHubeauPageInterpretation(
            parsed=parsed_result,
            next_url=None,
            next_url_error="fr_hubeau payload content is not valid JSON",
        )
    raw_row_count = (
        len(cast("list[object]", cast("dict[str, object]", document)["data"]))
        if isinstance(document, dict) and isinstance(cast("dict[str, object]", document).get("data"), list)
        else 0
    )
    reported_count: int | None = None
    try:
        reported_count = _document_count(document)
        next_url = next_url_from_document(document)
        next_url_error = None
    except UnsupportedSourceStructureError as error:
        next_url = None
        next_url_error = str(error)
    return FrHubeauPageInterpretation(
        parsed=parsed_result,
        next_url=next_url,
        next_url_error=next_url_error,
        reported_count=reported_count,
        raw_row_count=raw_row_count,
    )


def interpret_batch_page(
    payload: Payload,
    consumers: tuple[ConsumerNeed, ...],
    provider_config: ProviderConfig,
) -> FrHubeauBatchPageInterpretation:
    """Decode one single-station or batched Hub'Eau response page once."""
    if not consumers:
        raise FatalContractError("fr_hubeau batch page interpretation requires at least one consumer")
    empty_rows = pl.DataFrame(schema=RowsSchema.polars_schema)
    if len(consumers) == 1:
        need = consumers[0]
        single_payload = replace(
            payload,
            station_products=((need.station, need.product),),
            scope=need.scope,
            known_series=need.known_series or payload.known_series,
        )
        single = interpret_page(single_payload, provider_config)
        has_failure = any(
            outcome.status in (OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED, OutcomeStatus.FAILED)
            for outcome in single.parsed.outcomes
        )
        if has_failure:
            stop_reason: str | None = "Hub Eau cursor chain contains an unsupported observation page"
            parsed_single = single.parsed
        elif single.parsed.rows.is_empty():
            stop_reason = single.next_url_error
            parsed_single = ParsedSeries(
                empty_rows,
                single.parsed.series,
                (),
                (),
                single.parsed.issues,
            )
        else:
            stop_reason = single.next_url_error
            parsed_single = single.parsed
        return FrHubeauBatchPageInterpretation(
            interpretations={(need.station, need.product): parsed_single},
            next_url=single.next_url,
            next_url_error=single.next_url_error,
            stop_reason=stop_reason,
            reported_count=single.reported_count,
            raw_row_count=single.raw_row_count,
            failed_pairs=frozenset({(need.station, need.product)}) if has_failure else frozenset(),
            partial_content=payload.origin.status_code == 206,
        )

    coordinates = payload.source_coordinates.value
    if not isinstance(coordinates, FrHubeauSourceCoordinates):
        raise FatalContractError("fr_hubeau payload has invalid source coordinates")
    product = consumers[0].product
    if any(need.product != product for need in consumers):
        raise FatalContractError("fr_hubeau batched page must share one product")

    resolved_hash = hashlib.sha256(payload.content).hexdigest()
    pair_payloads = {
        (need.station, need.product): replace(
            payload,
            station_products=((need.station, need.product),),
            scope=need.scope,
            known_series=tuple(
                item
                for item in (need.known_series or payload.known_series)
                if item.station_id == need.station and item.product_id == need.product
            ),
        )
        for need in consumers
    }
    allowed_stations = {need.station for need in consumers}
    page_error: UnsupportedSourceStructureError | None = None
    station_errors: dict[str, UnsupportedSourceStructureError] = {}
    next_url: str | None = None
    next_url_error: str | None = None
    reported_count: int | None = None
    raw_row_count = 0
    by_station: dict[str, _StationColumns] = {st: _StationColumns() for st in allowed_stations}
    try:
        document = json.loads(payload.content)
    except (UnicodeDecodeError, json.JSONDecodeError):
        page_error = UnsupportedSourceStructureError("fr_hubeau payload content is not valid JSON")
        next_url_error = str(page_error)
    else:
        if not isinstance(document, dict):
            page_error = UnsupportedSourceStructureError("fr_hubeau payload must be a JSON object")
        else:
            raw_rows = cast("dict[str, object]", document).get("data")
            if not isinstance(raw_rows, list):
                page_error = UnsupportedSourceStructureError("fr_hubeau payload has no observation data list")
            else:
                raw_row_count = len(raw_rows)
                for raw in raw_rows:
                    if not isinstance(raw, dict):
                        page_error = UnsupportedSourceStructureError("fr_hubeau observation must be an object")
                        break
                    row = cast("dict[str, object]", raw)
                    raw_station = row.get("code_station")
                    if not isinstance(raw_station, str) or raw_station not in allowed_stations:
                        page_error = UnsupportedSourceStructureError(
                            f"fr_hubeau {coordinates.family} response contains an unexpected station identity"
                        )
                        break
                    if raw_station in station_errors:
                        continue
                    try:
                        _append_validated_fields(row, coordinates, by_station[raw_station])
                    except UnsupportedSourceStructureError as error:
                        station_errors[raw_station] = error
            try:
                reported_count = _document_count(document)
                next_url = next_url_from_document(document)
            except UnsupportedSourceStructureError as error:
                next_url = None
                next_url_error = str(error)

    grouped: dict[tuple[str, ProductId], ParsedSeries] = {}
    if page_error is not None:

        def _raise_page_error(
            _tagged: Payload,
            _matched: Mapping[tuple[str, ProductId], Payload],
            _cfg: ProviderConfig,
        ) -> Mapping[tuple[str, ProductId], WithIssues[MappedNativeSeries]]:
            assert page_error is not None
            raise page_error

        grouped.update(
            parse_mapped_group(
                payload,
                pair_payloads,
                provider_config,
                provider="fr_hubeau",
                mappings=SERIES_MAPPINGS,
                native_parse_group=_raise_page_error,
                response_hash=resolved_hash,
            )
        )
    else:
        healthy_payloads = {
            pair_key: pair_payload
            for pair_key, pair_payload in pair_payloads.items()
            if pair_key[0] not in station_errors
        }
        if healthy_payloads:

            def _native_batch(
                _tagged: Payload,
                matched: Mapping[tuple[str, ProductId], Payload],
                _cfg: ProviderConfig,
                *,
                _coords: FrHubeauSourceCoordinates = coordinates,
            ) -> Mapping[tuple[str, ProductId], WithIssues[MappedNativeSeries]]:
                return {
                    pair_key: WithIssues(
                        _build_native_series(pair_key[0], pair_key[1], _coords, by_station[pair_key[0]])
                    )
                    for pair_key in matched
                }

            grouped.update(
                parse_mapped_group(
                    payload,
                    healthy_payloads,
                    provider_config,
                    provider="fr_hubeau",
                    mappings=SERIES_MAPPINGS,
                    native_parse_group=_native_batch,
                    response_hash=resolved_hash,
                )
            )
        for pair_key, pair_payload in pair_payloads.items():
            station_err = station_errors.get(pair_key[0])
            if station_err is None:
                continue

            def _raise_station_error(
                _tagged: Payload,
                _cfg: ProviderConfig,
                *,
                _err: UnsupportedSourceStructureError = station_err,
            ) -> WithIssues[MappedNativeSeries]:
                raise _err

            grouped[pair_key] = parse_mapped_series(
                pair_payload,
                provider_config,
                provider="fr_hubeau",
                mappings=SERIES_MAPPINGS,
                native_parse=_raise_station_error,
            )

    final_interpretations: dict[tuple[str, ProductId], ParsedSeries] = {}
    failed_pairs: set[tuple[str, ProductId]] = set()
    for pair_key, pair_parsed in grouped.items():
        if any(
            outcome.status in (OutcomeStatus.UNSUPPORTED, OutcomeStatus.UNRESOLVED, OutcomeStatus.FAILED)
            for outcome in pair_parsed.outcomes
        ):
            failed_pairs.add(pair_key)
            final_interpretations[pair_key] = pair_parsed
        elif pair_parsed.rows.is_empty():
            final_interpretations[pair_key] = ParsedSeries(
                empty_rows,
                pair_parsed.series,
                (),
                (),
                pair_parsed.issues,
            )
        else:
            final_interpretations[pair_key] = pair_parsed

    stop_reason = str(page_error) if page_error is not None else next_url_error
    return FrHubeauBatchPageInterpretation(
        interpretations=final_interpretations,
        next_url=next_url if stop_reason is None else None,
        next_url_error=next_url_error,
        stop_reason=stop_reason,
        reported_count=reported_count,
        raw_row_count=raw_row_count,
        failed_pairs=frozenset(failed_pairs),
        partial_content=payload.origin.status_code == 206,
    )


def parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries:
    return interpret_page(payload, provider_config).parsed
