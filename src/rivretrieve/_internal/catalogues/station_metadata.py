"""Typed station metadata declarations, v4 builder, and multi-scope merger."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import polars as pl

from rivretrieve._internal.catalogue_origins import Field
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.source_annotations import (
    _PLACEHOLDER_DESCRIPTIONS,
    _validate_reference_url,
    parse_polars_dtype,
)
from rivretrieve._internal.station_metadata import (
    AREA_UNIT_TO_KM2,
    CORE_COLUMN_SET,
    CORE_DATUM_DTYPES,
    CORE_METADATA_STORAGE_COLUMNS,
    LENGTH_UNIT_TO_M,
    SOURCE_SCOPES_COLUMN,
    metadata_fields_frame_from_catalog,
    validate_v4_metadata_table,
)

type CoreMetadataTarget = Literal["station_name", "water_body_name", "drainage_area_km2", "elevation_m"]
_CORE_TARGETS: frozenset[str] = frozenset({"station_name", "water_body_name", "drainage_area_km2", "elevation_m"})
_NUMERIC_BODY_RE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
_HSPACE = r"[ \t\u00a0]"


@dataclass(frozen=True, slots=True)
class QuantityParseRule:
    """Declarative text parsing rule for string-encoded numeric quantities.

    Attributes
    ----------
    inline_suffix : str or None
        Exact unit suffix expected after the number within the full string.
    decimal_separator : {".", ","}, default "."
        Decimal separator used in the numeric text.
    strip_whitespace : bool, default False
        Whether leading or trailing horizontal whitespace is permitted around the number.
    thousands_separator : {",", ".", " "} or None, default None
        Optional thousands grouping separator stripped prior to float parsing.
    """

    inline_suffix: str | None = None
    decimal_separator: Literal[".", ","] = "."
    strip_whitespace: bool = False
    thousands_separator: Literal[",", ".", " "] | None = None

    def __post_init__(self) -> None:
        if self.inline_suffix is not None and (
            not isinstance(self.inline_suffix, str) or not self.inline_suffix.strip()
        ):
            raise ValueError("QuantityParseRule inline_suffix must be a nonblank string or None")
        if self.decimal_separator not in (".", ","):
            raise ValueError(f"Unsupported decimal_separator: {self.decimal_separator!r}")
        if self.thousands_separator is not None and self.thousands_separator not in (",", ".", " "):
            raise ValueError(f"Unsupported thousands_separator: {self.thousands_separator!r}")
        if self.thousands_separator == self.decimal_separator:
            raise ValueError("thousands_separator and decimal_separator cannot be identical")
        if not isinstance(self.strip_whitespace, bool):
            raise TypeError("strip_whitespace must be a bool")

    def parse_float(self, value: object) -> float | None:
        """Parse one string quantity into a finite float, or None when it does not match."""
        if not isinstance(value, str):
            return None
        text = value
        if self.inline_suffix is not None:
            pattern = re.compile(rf"^({_HSPACE}*.*?{_HSPACE}*){_HSPACE}*{re.escape(self.inline_suffix)}{_HSPACE}*$")
            match = pattern.fullmatch(text)
            if match is None:
                return None
            text = match.group(1)
        if self.strip_whitespace or self.inline_suffix is not None:
            text = text.strip(" \t\u00a0")
        if not text:
            return None
        if self.thousands_separator is not None:
            sep = re.escape(self.thousands_separator)
            dec = re.escape(self.decimal_separator)
            grouped = re.compile(rf"^[+-]?[0-9]{{1,3}}(?:{sep}[0-9]{{3}})+(?:{dec}[0-9]*)?$")
            plain = re.compile(rf"^[+-]?(?:[0-9]+(?:{dec}[0-9]*)?|{dec}[0-9]+)$")
            if grouped.fullmatch(text) is not None:
                text = text.replace(self.thousands_separator, "")
            elif plain.fullmatch(text) is None:
                return None
        if self.decimal_separator == ",":
            if "." in text:
                return None
            text = text.replace(",", ".")
        if _NUMERIC_BODY_RE.fullmatch(text) is None:
            return None
        parsed = float(text)
        return parsed if math.isfinite(parsed) else None


def _unit_factor(core_column: str, source_unit: str | None) -> float | None:
    if source_unit is None:
        return None
    if core_column == "drainage_area_km2":
        return AREA_UNIT_TO_KM2.get(source_unit)
    if core_column == "elevation_m":
        return LENGTH_UNIT_TO_M.get(source_unit)
    return None


@dataclass(frozen=True, slots=True)
class StationMetadataField:
    """Typed declaration for one native station metadata field.

    Attributes
    ----------
    source_field : str
        Exact verbatim native source field name.
    dtype : str or pl.DataType
        Canonical Polars scalar or single-level list dtype.
    core_column : {"station_name", "water_body_name", "drainage_area_km2", "elevation_m"} or None
        Shared core column populated by this field, or None for provider-specific fields.
    source_unit : str or None
        Published unit string verbatim, or None when absent or unknown.
    parse_rule : QuantityParseRule or None
        Optional declarative parsing rule for string-encoded numeric quantities.
    datum_field : str or None
        Native datum column name for elevation fields; mutually exclusive with ``datum``.
    datum_dtype : str or pl.DataType or None
        Canonical Polars dtype for ``datum_field`` (String or integer types).
    datum : str or None
        Documented datum label applying to every station for this elevation field.
    datum_support : tuple[str, ...]
        Distinct provenance fact names supporting a datum association.
    source_scope : str or None
        Source collection or endpoint scope distinguishing overlapping field names.
    source_facts : tuple[str, ...]
        Adopted source facts establishing this field's values.
    support_facts : tuple[str, ...]
        Additional adopted source facts establishing meaning or unit.
    description : str or None
        Optional non-placeholder field description.
    reference_url : str or None
        Optional HTTP or HTTPS documentation URL.
    """

    source_field: str
    dtype: str | pl.DataType
    core_column: CoreMetadataTarget | None = None
    source_unit: str | None = None
    parse_rule: QuantityParseRule | None = None
    datum_field: str | None = None
    datum_dtype: str | pl.DataType | None = None
    datum: str | None = None
    datum_support: tuple[str, ...] = ()
    source_scope: str | None = None
    source_facts: tuple[str, ...] = ()
    support_facts: tuple[str, ...] = ()
    description: str | None = None
    reference_url: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.source_field, str) or not self.source_field.strip():
            raise ValueError("StationMetadataField requires an exact nonblank source_field")
        canonical_dtype, _ = parse_polars_dtype(self.dtype)
        object.__setattr__(self, "dtype", canonical_dtype)
        if self.core_column is not None and self.core_column not in _CORE_TARGETS:
            raise ValueError(f"Unsupported core_column: {self.core_column!r}")
        if self.source_scope is not None and (not isinstance(self.source_scope, str) or not self.source_scope.strip()):
            raise ValueError("source_scope must be a nonblank string or None")
        if self.source_unit is not None and not isinstance(self.source_unit, str):
            raise TypeError("source_unit must be a string or None")
        if self.core_column in ("station_name", "water_body_name") and canonical_dtype not in (
            "String",
            "List(String)",
        ):
            raise ValueError(f"{self.core_column} requires String or List(String) dtype, got {canonical_dtype!r}")
        if self.core_column in ("drainage_area_km2", "elevation_m"):
            if _unit_factor(self.core_column, self.source_unit) is None:
                raise ValueError(
                    f"{self.core_column} requires a known convertible source_unit, got {self.source_unit!r}"
                )
            numeric_ok = canonical_dtype in {
                "String",
                "Int8",
                "Int16",
                "Int32",
                "Int64",
                "UInt8",
                "UInt16",
                "UInt32",
                "UInt64",
                "Float32",
                "Float64",
            }
            if not numeric_ok:
                raise ValueError(f"{self.core_column} requires a numeric or String dtype, got {canonical_dtype!r}")
        if self.parse_rule is not None:
            if not isinstance(self.parse_rule, QuantityParseRule):
                raise TypeError("parse_rule must be a QuantityParseRule or None")
            if canonical_dtype != "String":
                raise ValueError("parse_rule requires String dtype")
            if self.core_column not in ("drainage_area_km2", "elevation_m"):
                raise ValueError("parse_rule requires core_column drainage_area_km2 or elevation_m")
        if self.datum_field is not None and (not isinstance(self.datum_field, str) or not self.datum_field.strip()):
            raise ValueError("datum_field requires an exact nonblank source field")
        if self.datum is not None and not isinstance(self.datum, str):
            raise TypeError("datum must be a string or None")
        if self.datum_field is not None and self.datum is not None:
            raise ValueError("datum_field and datum are mutually exclusive")
        if self.datum_field is not None:
            if self.datum_dtype is None:
                object.__setattr__(self, "datum_dtype", "String")
            else:
                canonical_datum_dtype, _ = parse_polars_dtype(self.datum_dtype)
                if canonical_datum_dtype not in CORE_DATUM_DTYPES:
                    raise ValueError(
                        f"datum_dtype must be String or a 8-64 bit integer dtype, got {canonical_datum_dtype!r}"
                    )
                object.__setattr__(self, "datum_dtype", canonical_datum_dtype)
        elif self.datum_dtype is not None:
            raise ValueError("datum_dtype requires datum_field")
        associated = self.datum_field is not None or self.datum is not None
        if (associated or self.datum_support) and self.core_column != "elevation_m":
            raise ValueError("datum associations require core_column='elevation_m'")
        for support in (self.source_facts, self.support_facts, self.datum_support):
            if (
                not isinstance(support, tuple)
                or any(not isinstance(fact, str) or not fact.strip() for fact in support)
                or len(set(support)) != len(support)
            ):
                raise ValueError("Metadata support requires distinct nonblank fact names")
        if bool(self.datum_support) != associated:
            raise ValueError("Metadata datum associations require explicit datum_support facts")
        if self.description is not None:
            if not isinstance(self.description, str):
                raise TypeError("description must be a string or None")
            stripped = self.description.strip()
            if not stripped or stripped.casefold() in _PLACEHOLDER_DESCRIPTIONS:
                raise ValueError(f"Metadata field {self.source_field!r} requires a non-placeholder description")
        if self.reference_url is not None:
            _validate_reference_url(self.reference_url)

    @property
    def polars_dtype(self) -> pl.DataType:
        """Resolved Polars DataType for this field."""
        _, dtype = parse_polars_dtype(self.dtype)
        return dtype

    @property
    def datum_polars_dtype(self) -> pl.DataType | None:
        """Resolved Polars DataType for datum_field, if declared."""
        if self.datum_dtype is None:
            return None
        _, dtype = parse_polars_dtype(self.datum_dtype)
        return dtype


def metadata_field_support_fact(source_field: str, source_scope: str | None = None) -> str:
    """Name a v4 metadata projection support fact without altering its native field or scope."""
    if source_scope is None:
        return f"metadata.{source_field}"
    return f"metadata.{source_scope}.{source_field}"


def _convert_core_value(field: StationMetadataField, value: object) -> str | float | None:
    if value is None:
        return None
    if field.core_column in ("station_name", "water_body_name"):
        if field.dtype == "String":
            if isinstance(value, str) and value.strip():
                return value
            return None
        if isinstance(value, list):
            non_null = [item for item in value if isinstance(item, str) and item.strip()]
            distinct = set(non_null)
            if len(value) == 1 and len(non_null) == 1 and len(distinct) == 1:
                return non_null[0]
            return None
        return None
    assert field.core_column is not None
    factor = _unit_factor(field.core_column, field.source_unit)
    if factor is None:
        return None
    raw_num: float | None
    if field.parse_rule is not None:
        raw_num = field.parse_rule.parse_float(value)
    elif isinstance(value, str):
        parsed = QuantityParseRule().parse_float(value)
        raw_num = parsed
    elif isinstance(value, bool):
        return None
    elif isinstance(value, (int, float)):
        raw_num = float(value)
    else:
        return None
    if raw_num is None or not math.isfinite(raw_num):
        return None
    converted = raw_num * factor
    return converted if math.isfinite(converted) else None


def _extract_native_rows(
    provider_id: str,
    native_table: NativeTable,
    stations: pl.DataFrame,
    station_origin: Field,
    fields: tuple[StationMetadataField, ...],
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    if not isinstance(station_origin, Field):
        raise FatalContractError("Station metadata requires a native field identity origin")
    if not provider_id or stations.schema.get("station_id") != pl.String:
        raise FatalContractError("Station metadata requires string provider and station identities")
    if "provider_id" in stations.columns and (
        stations.schema["provider_id"] != pl.String
        or stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != provider_id)).height
    ):
        raise FatalContractError("Station metadata canonical scope contains another provider")
    identities = stations["station_id"].to_list()
    if any(not identity for identity in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("Station metadata has invalid or duplicate canonical identities")
    native = native_table.data
    for field in fields:
        actual = native.schema.get(field.source_field)
        if actual is None:
            raise FatalContractError(f"Station metadata native column {field.source_field!r} is missing")
        if actual != field.polars_dtype:
            raise FatalContractError(
                f"Station metadata native column {field.source_field!r} has dtype {actual}, expected {field.polars_dtype}"
            )
        if field.datum_field is not None:
            datum_actual = native.schema.get(field.datum_field)
            expected_datum = field.datum_polars_dtype
            if datum_actual is None or datum_actual != expected_datum:
                raise FatalContractError(
                    f"Station metadata datum column {field.datum_field!r} has dtype {datum_actual}, expected {expected_datum}"
                )
    native_rows: dict[str, dict[str, Any]] = {}
    for row in native.iter_rows(named=True):
        try:
            identity = station_origin.conversion.apply("station_id", station_origin.native_column, row)
        except (KeyError, ValueError, TypeError) as error:
            raise FatalContractError("Station metadata native identity conversion failed") from error
        if not isinstance(identity, str) or not identity or identity in native_rows:
            raise FatalContractError("Station metadata has invalid or duplicate native identities")
        native_rows[identity] = row
    return identities, native_rows


def _assign_column_names(
    fields: Sequence[StationMetadataField],
) -> tuple[dict[tuple[str | None, str], str], dict[tuple[str | None, str], str]]:
    name_counts: dict[str, int] = {}
    for field in fields:
        name_counts[field.source_field] = name_counts.get(field.source_field, 0) + 1
    datum_seen: set[tuple[str | None, str]] = set()
    for field in fields:
        if field.datum_field is not None:
            key = (field.source_scope, field.datum_field)
            if key not in datum_seen:
                datum_seen.add(key)
                name_counts[field.datum_field] = name_counts.get(field.datum_field, 0) + 1

    reserved = CORE_COLUMN_SET | {SOURCE_SCOPES_COLUMN}
    used: set[str] = set()
    field_columns: dict[tuple[str | None, str], str] = {}
    datum_columns: dict[tuple[str | None, str], str] = {}

    def qualify(scope: str | None, name: str, *, for_extra: bool) -> str:
        if name_counts[name] > 1 and scope is not None:
            candidate = f"{scope}.{name}"
        elif for_extra and name in reserved:
            candidate = f"{scope}.{name}" if scope is not None else f"{name}__source"
        else:
            candidate = name
        if candidate in used and scope is not None and not candidate.startswith(f"{scope}."):
            candidate = f"{scope}.{name}"
        if candidate in used:
            candidate = f"{candidate}__source"
        used.add(candidate)
        return candidate

    for field in fields:
        col = qualify(field.source_scope, field.source_field, for_extra=False)
        field_columns[(field.source_scope, field.source_field)] = col
        if field.datum_field is not None and (field.source_scope, field.datum_field) not in datum_columns:
            datum_columns[(field.source_scope, field.datum_field)] = qualify(
                field.source_scope, field.datum_field, for_extra=False
            )
    return field_columns, datum_columns


def _qualify_extra_column(
    candidate: str,
    source_scope: str | None,
    source_field: str,
    used_extra: set[str],
) -> str:
    reserved = CORE_COLUMN_SET | {SOURCE_SCOPES_COLUMN}
    resolved = candidate
    if resolved in reserved or resolved in used_extra:
        if (
            source_scope is not None
            and f"{source_scope}.{source_field}" not in used_extra
            and f"{source_scope}.{source_field}" not in reserved
        ):
            resolved = f"{source_scope}.{source_field}"
        else:
            resolved = f"{resolved}__source"
            while resolved in used_extra or resolved in reserved:
                resolved = f"{resolved}__source"
    used_extra.add(resolved)
    return resolved


def _series_equal_exact(left: pl.Series, right: pl.Series) -> bool:
    if left.dtype != right.dtype or left.len() != right.len():
        return False
    return bool(left.eq_missing(right).all())


def _build_from_scoped_rows(
    provider_id: str,
    identities: list[str],
    all_fields: tuple[StationMetadataField, ...],
    rows_by_scope: Sequence[tuple[str | None, Mapping[str, dict[str, Any]], tuple[StationMetadataField, ...]]],
    *,
    include_source_scopes: bool,
) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    sorted_ids = sorted(identities)
    declarations = [(field.source_scope, field.source_field) for field in all_fields]
    if len(set(declarations)) != len(declarations):
        raise FatalContractError("Station metadata has duplicate (source_scope, source_field) declarations")

    core_values: dict[str, list[Any]] = {
        "station_name": [None] * len(sorted_ids),
        "water_body_name": [None] * len(sorted_ids),
        "drainage_area_km2": [None] * len(sorted_ids),
        "elevation_m": [None] * len(sorted_ids),
        "elevation_datum": [None] * len(sorted_ids),
    }

    field_lookup: dict[tuple[str | None, str], Mapping[str, dict[str, Any]]] = {}
    for _scope, native_rows, scope_fields in rows_by_scope:
        for field in scope_fields:
            field_lookup[(field.source_scope, field.source_field)] = native_rows

    raw_field_columns: dict[tuple[str | None, str], list[Any]] = {
        (field.source_scope, field.source_field): [None] * len(sorted_ids) for field in all_fields
    }
    raw_datum_columns: dict[tuple[str | None, str], list[Any]] = {}
    datum_field_meta: dict[tuple[str | None, str], StationMetadataField] = {}
    for field in all_fields:
        if field.datum_field is not None:
            dkey = (field.source_scope, field.datum_field)
            if dkey not in raw_datum_columns:
                raw_datum_columns[dkey] = [None] * len(sorted_ids)
                datum_field_meta[dkey] = field

    source_scopes_col: list[list[str]] = [[] for _ in sorted_ids]
    fields_by_core: dict[str, list[StationMetadataField]] = {}
    for field in all_fields:
        if field.core_column is not None:
            fields_by_core.setdefault(field.core_column, []).append(field)

    for idx, sid in enumerate(sorted_ids):
        if include_source_scopes:
            present = []
            for scope, native_rows, _ in rows_by_scope:
                if scope is not None and sid in native_rows and scope not in present:
                    present.append(scope)
            source_scopes_col[idx] = sorted(present)

        for field in all_fields:
            fkey = (field.source_scope, field.source_field)
            row = field_lookup[fkey].get(sid)
            if row is not None:
                raw_field_columns[fkey][idx] = row[field.source_field]
                if field.datum_field is not None:
                    raw_datum_columns[(field.source_scope, field.datum_field)][idx] = row[field.datum_field]

        for core_col in ("station_name", "water_body_name", "drainage_area_km2"):
            candidates = fields_by_core.get(core_col, ())
            values = set()
            for field in candidates:
                row = field_lookup[(field.source_scope, field.source_field)].get(sid)
                if row is None:
                    continue
                converted = _convert_core_value(field, row[field.source_field])
                if converted is not None:
                    values.add(converted)
            if len(values) == 1:
                core_values[core_col][idx] = next(iter(values))

        elev_fields = fields_by_core.get("elevation_m", ())
        elev_entries: list[tuple[float | None, str | None]] = []
        for field in elev_fields:
            row = field_lookup[(field.source_scope, field.source_field)].get(sid)
            if row is None:
                continue
            elev_val = _convert_core_value(field, row[field.source_field])
            assert elev_val is None or isinstance(elev_val, float)
            if field.datum_field is not None:
                raw_datum = row[field.datum_field]
                datum_val = None if raw_datum is None else str(raw_datum)
            else:
                datum_val = field.datum
            elev_entries.append((elev_val, datum_val))

        non_null_elevs = {e for e, _ in elev_entries if e is not None}
        if len(non_null_elevs) == 1:
            resolved_elev = next(iter(non_null_elevs))
            core_values["elevation_m"][idx] = resolved_elev
            datums = {d for e, d in elev_entries if e == resolved_elev and d is not None}
            if len(datums) == 1:
                core_values["elevation_datum"][idx] = next(iter(datums))
        elif not non_null_elevs and elev_entries:
            datums = {d for _, d in elev_entries if d is not None}
            if len(datums) == 1:
                core_values["elevation_datum"][idx] = next(iter(datums))

    core_series: dict[str, pl.Series] = {
        "provider_id": pl.Series("provider_id", [provider_id] * len(sorted_ids), dtype=pl.String),
        "station_id": pl.Series("station_id", sorted_ids, dtype=pl.String),
        "station_name": pl.Series("station_name", core_values["station_name"], dtype=pl.String),
        "water_body_name": pl.Series("water_body_name", core_values["water_body_name"], dtype=pl.String),
        "drainage_area_km2": pl.Series("drainage_area_km2", core_values["drainage_area_km2"], dtype=pl.Float64),
        "elevation_m": pl.Series("elevation_m", core_values["elevation_m"], dtype=pl.Float64),
        "elevation_datum": pl.Series("elevation_datum", core_values["elevation_datum"], dtype=pl.String),
    }

    field_columns, datum_columns = _assign_column_names(all_fields)
    datum_field_keys_by_col: dict[tuple[str | None, str], list[StationMetadataField]] = {}
    for field in all_fields:
        if field.datum_field is not None:
            datum_field_keys_by_col.setdefault((field.source_scope, field.datum_field), []).append(field)

    extra_series: list[pl.Series] = []
    datum_extra_series: list[pl.Series] = []
    catalog: list[dict[str, Any]] = []
    used_extra: set[str] = set()
    resolved_datum_col_names: dict[tuple[str | None, str], str] = {}
    datum_entries: list[dict[str, Any]] = []

    elev_field_count = len(fields_by_core.get("elevation_m", ()))

    for dkey, owners in datum_field_keys_by_col.items():
        scope, datum_name = dkey
        owner = owners[0]
        datum_dtype = owner.datum_dtype
        assert datum_dtype is not None
        datum_pl_dtype = owner.datum_polars_dtype
        assert datum_pl_dtype is not None
        raw_series = pl.Series(datum_name, raw_datum_columns[dkey], dtype=datum_pl_dtype)
        sole_datum_owner = len(datum_field_keys_by_col) == 1 and elev_field_count == 1
        lossless_datum = (
            sole_datum_owner
            and datum_dtype == "String"
            and _series_equal_exact(raw_series.alias("elevation_datum"), core_series["elevation_datum"])
        )
        col_name = datum_columns[dkey]
        in_extra = not lossless_datum
        if in_extra:
            col_name = _qualify_extra_column(col_name, scope, datum_name, used_extra)
            datum_extra_series.append(raw_series.alias(col_name))
        resolved_datum_col_names[dkey] = col_name
        datum_entries.append(
            {
                "provider_id": provider_id,
                "column": col_name,
                "source_field": datum_name,
                "core_column": "elevation_datum",
                "in_extra": in_extra,
                "dtype": datum_dtype,
                "source_unit": None,
                "datum": None,
                "datum_column": None,
                "source_scope": scope,
                "support_fact": f"{metadata_field_support_fact(owner.source_field, scope)}.datum",
                "datum_support_fact": None,
                "description": None,
                "reference_url": None,
            }
        )

    for field in all_fields:
        fkey = (field.source_scope, field.source_field)
        raw_series = pl.Series(field.source_field, raw_field_columns[fkey], dtype=field.polars_dtype)
        core_col = field.core_column
        lossless = False
        if core_col is not None and len(fields_by_core.get(core_col, ())) == 1 and field.parse_rule is None:
            if core_col in ("station_name", "water_body_name") and field.dtype == "String":
                lossless = _series_equal_exact(raw_series.alias(core_col), core_series[core_col])
            elif core_col in ("drainage_area_km2", "elevation_m") and field.dtype == "Float64":
                factor = _unit_factor(core_col, field.source_unit)
                if factor == 1.0:
                    lossless = _series_equal_exact(raw_series.alias(core_col), core_series[core_col])
        col_name = field_columns[fkey]
        in_extra = not lossless
        if in_extra:
            col_name = _qualify_extra_column(col_name, field.source_scope, field.source_field, used_extra)
            extra_series.append(raw_series.alias(col_name))
        support = metadata_field_support_fact(field.source_field, field.source_scope)
        datum_col_name = (
            resolved_datum_col_names[(field.source_scope, field.datum_field)] if field.datum_field is not None else None
        )
        catalog.append(
            {
                "provider_id": provider_id,
                "column": col_name,
                "source_field": field.source_field,
                "core_column": core_col,
                "in_extra": in_extra,
                "dtype": str(field.dtype),
                "source_unit": field.source_unit,
                "datum": field.datum,
                "datum_column": datum_col_name,
                "source_scope": field.source_scope,
                "support_fact": support,
                "datum_support_fact": f"{support}.datum" if field.datum_support else None,
                "description": field.description,
                "reference_url": field.reference_url,
            }
        )

    extra_series.extend(datum_extra_series)
    catalog.extend(datum_entries)

    if include_source_scopes:
        extra_series.append(pl.Series(SOURCE_SCOPES_COLUMN, source_scopes_col, dtype=pl.List(pl.String)))
        catalog.append(
            {
                "provider_id": provider_id,
                "column": SOURCE_SCOPES_COLUMN,
                "source_field": SOURCE_SCOPES_COLUMN,
                "core_column": None,
                "in_extra": True,
                "dtype": "List(String)",
                "source_unit": None,
                "datum": None,
                "datum_column": None,
                "source_scope": None,
                "support_fact": None,
                "datum_support_fact": None,
                "description": "Source scopes containing this station record.",
                "reference_url": None,
            }
        )

    table = pl.DataFrame([core_series[name] for name in CORE_METADATA_STORAGE_COLUMNS] + extra_series)
    validate_v4_metadata_table(
        provider_id,
        table,
        catalog,
        expected_stations=pl.DataFrame(
            {"provider_id": [provider_id] * len(sorted_ids), "station_id": sorted_ids},
            schema={"provider_id": pl.String, "station_id": pl.String},
        ),
    )
    return table, catalog


def build_station_metadata_v4(
    provider_id: str,
    native_table: NativeTable,
    stations: pl.DataFrame,
    station_origin: Field,
    fields: tuple[StationMetadataField, ...],
) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Build a validated v4 wide station_metadata table and field catalog from one native table."""
    identities, native_rows = _extract_native_rows(provider_id, native_table, stations, station_origin, fields)
    if not set(identities) <= native_rows.keys():
        raise FatalContractError("Canonical station has no native metadata identity")
    return _build_from_scoped_rows(
        provider_id,
        identities,
        fields,
        ((None, native_rows, fields),),
        include_source_scopes=False,
    )


def scope_native_station_metadata(
    provider_id: str,
    native_table: NativeTable,
    stations: pl.DataFrame,
    *,
    native_key: str = "station_id",
    required_columns: Sequence[str] = (),
) -> pl.DataFrame:
    """Validate canonical station identities and semi-join a native table to those stations."""
    if not provider_id or stations.schema.get("station_id") != pl.String:
        raise FatalContractError(f"{provider_id or 'Station'} metadata requires canonical station identities")
    if "provider_id" in stations.columns and (
        stations.schema["provider_id"] != pl.String
        or stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != provider_id)).height
    ):
        raise FatalContractError(f"{provider_id} station metadata requires canonical {provider_id} station identities")
    identities = stations["station_id"].to_list()
    if any(not item for item in identities) or len(set(identities)) != len(identities):
        raise FatalContractError(f"{provider_id} station metadata has invalid or duplicate canonical identities")
    required = {native_key, *required_columns}
    missing_cols = sorted(required - set(native_table.data.columns))
    if missing_cols:
        raise FatalContractError(f"{provider_id} native table lacks required columns: {missing_cols!r}")
    if native_table.data.schema.get(native_key) != pl.String:
        raise FatalContractError(f"{provider_id} native key column {native_key!r} must have String dtype")
    join_keys = (
        stations.select("station_id")
        if native_key == "station_id"
        else stations.select(pl.col("station_id").alias(native_key))
    )
    scoped = native_table.data.join(join_keys, on=native_key, how="semi")
    if scoped.height != stations.height or scoped[native_key].n_unique() != stations.height:
        raise FatalContractError(f"Canonical {provider_id} station has missing or duplicate native metadata identity")
    return scoped


def merge_scoped_station_metadata(
    provider_id: str,
    stations: pl.DataFrame,
    sources: Sequence[tuple[str, NativeTable, Field, tuple[StationMetadataField, ...]]],
    *,
    include_source_scopes: bool = True,
) -> tuple[pl.DataFrame, list[dict[str, Any]]]:
    """Build a validated v4 wide table and field catalog by merging multiple scoped sources."""
    if not sources:
        raise FatalContractError("merge_scoped_station_metadata requires at least one source")
    identities = stations["station_id"].to_list()
    if not provider_id or stations.schema.get("station_id") != pl.String:
        raise FatalContractError("Station metadata requires string provider and station identities")
    if any(not identity for identity in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("Station metadata has invalid or duplicate canonical identities")
    all_fields: list[StationMetadataField] = []
    rows_by_scope: list[tuple[str | None, Mapping[str, dict[str, Any]], tuple[StationMetadataField, ...]]] = []
    seen_scopes: set[str] = set()
    for scope, native_table, station_origin, scope_fields in sources:
        if not scope or not scope.strip() or scope in seen_scopes:
            raise FatalContractError(f"Invalid or duplicate source scope: {scope!r}")
        seen_scopes.add(scope)
        for field in scope_fields:
            if field.source_scope != scope:
                raise FatalContractError(
                    f"Field {field.source_field!r} declares scope {field.source_scope!r}, expected {scope!r}"
                )
        _, native_rows = _extract_native_rows(provider_id, native_table, stations, station_origin, scope_fields)
        all_fields.extend(scope_fields)
        rows_by_scope.append((scope, native_rows, scope_fields))
    return _build_from_scoped_rows(
        provider_id,
        identities,
        tuple(all_fields),
        rows_by_scope,
        include_source_scopes=include_source_scopes,
    )


def validate_station_metadata_fields(
    provider_id: str,
    table: pl.DataFrame,
    catalog: Sequence[Mapping[str, Any]],
    fields: tuple[StationMetadataField, ...],
    *,
    allow_source_scopes: bool = False,
) -> None:
    """Check that a v4 station_metadata table and field catalog match their declarations."""
    validate_v4_metadata_table(provider_id, table, catalog)
    metadata_fields_frame_from_catalog(catalog)
    declared_by_key = {(field.source_scope, field.source_field): field for field in fields}
    if len(declared_by_key) != len(fields):
        raise FatalContractError("Station metadata has duplicate field declarations")
    datum_owners: dict[tuple[str | None, str], list[StationMetadataField]] = {}
    for field in fields:
        if field.datum_field is not None:
            datum_owners.setdefault((field.source_scope, field.datum_field), []).append(field)

    elev_field_count = sum(1 for field in fields if field.core_column == "elevation_m")
    seen_fields: set[tuple[str | None, str]] = set()
    seen_datums: set[tuple[str | None, str]] = set()
    datum_col_by_key: dict[tuple[str | None, str], str] = {}
    field_datum_cols: dict[tuple[str | None, str], str | None] = {}
    for entry in catalog:
        if entry["source_field"] == SOURCE_SCOPES_COLUMN and entry["source_scope"] is None:
            if not allow_source_scopes or entry["dtype"] != "List(String)" or not entry["in_extra"]:
                raise FatalContractError("Unexpected source_scopes entry in metadata field catalog")
            continue
        key = (entry["source_scope"], entry["source_field"])
        if entry["core_column"] == "elevation_datum" and key in datum_owners:
            owner = datum_owners[key][0]
            if (
                entry["dtype"] != owner.datum_dtype
                or entry["support_fact"]
                != f"{metadata_field_support_fact(owner.source_field, owner.source_scope)}.datum"
                or entry["source_unit"] is not None
                or entry["datum"] is not None
                or entry["datum_column"] is not None
                or entry["datum_support_fact"] is not None
                or entry["description"] is not None
                or entry["reference_url"] is not None
                or (
                    not entry["in_extra"]
                    and (owner.datum_dtype != "String" or len(datum_owners) != 1 or elev_field_count != 1)
                )
            ):
                raise FatalContractError("Metadata datum catalog entry conflicts with its declaration")
            seen_datums.add(key)
            datum_col_by_key[key] = str(entry["column"])
            continue
        field = declared_by_key.get(key)
        if field is None:
            raise FatalContractError(f"Metadata field catalog entry {key!r} has no matching declaration")
        expected_support = metadata_field_support_fact(field.source_field, field.source_scope)
        expected_datum_support = f"{expected_support}.datum" if field.datum_support else None
        if (
            entry["dtype"] != field.dtype
            or entry["core_column"] != field.core_column
            or entry["source_unit"] != field.source_unit
            or entry["datum"] != field.datum
            or entry["support_fact"] != expected_support
            or entry["datum_support_fact"] != expected_datum_support
            or entry["description"] != field.description
            or entry["reference_url"] != field.reference_url
        ):
            raise FatalContractError(f"Metadata field catalog entry {key!r} conflicts with its declaration")
        seen_fields.add(key)
        field_datum_cols[key] = entry["datum_column"]

    if seen_fields != set(declared_by_key) or seen_datums != set(datum_owners):
        raise FatalContractError("Station metadata field catalog does not match publication declarations")
    for field in fields:
        fkey = (field.source_scope, field.source_field)
        expected_datum_col = (
            datum_col_by_key[(field.source_scope, field.datum_field)] if field.datum_field is not None else None
        )
        if field_datum_cols[fkey] != expected_datum_col:
            raise FatalContractError(f"Metadata field catalog entry {fkey!r} has invalid datum_column linkage")
