"""Temporary format-version-3 station metadata compatibility shim.

Keep all 31 unmigrated v3 packaged catalogues green until Effort #1426 migrates
every built-in provider to format version 4 and deletes this module.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

import polars as pl

from rivretrieve._internal.catalogue_origins import Field
from rivretrieve._internal.catalogues.native import NativeTable
from rivretrieve._internal.issues import FatalContractError

LEGACY_FORMAT_VERSION = 3
SUPPORTED_FORMAT_VERSIONS = frozenset({LEGACY_FORMAT_VERSION, 4})

ATTRIBUTE_ROLES = ("station_name", "water_body_name", "drainage_area", "elevation")
SOURCE_METADATA_SCHEMA = pl.Schema(
    {
        "provider_id": pl.String,
        "station_id": pl.String,
        "source_field": pl.String,
        "source_scope": pl.String,
        "source_value": pl.String,
        "source_dtype": pl.String,
        "source_unit": pl.String,
        "state": pl.Enum(["value", "source_null", "no_metadata"]),
        "attribute_role": pl.Enum(ATTRIBUTE_ROLES),
        "support_fact": pl.String,
        "source_datum": pl.String,
        "source_datum_field": pl.String,
        "source_datum_dtype": pl.String,
        "datum_support_fact": pl.String,
    }
)
STATION_METADATA_SCHEMA = pl.Schema(
    {
        "provider_id": pl.String,
        "station_id": pl.String,
        "station_name": pl.String,
        "latitude": pl.Float64,
        "longitude": pl.Float64,
        "crs": pl.String,
        "water_body_name_field": pl.List(pl.String),
        "water_body_name_value": pl.List(pl.String),
        "drainage_area_field": pl.List(pl.String),
        "drainage_area_value": pl.List(pl.String),
        "drainage_area_unit": pl.List(pl.String),
        "elevation_field": pl.List(pl.String),
        "elevation_value": pl.List(pl.String),
        "elevation_unit": pl.List(pl.String),
        "elevation_datum": pl.List(pl.String),
    }
)
_KEYS = ["provider_id", "station_id"]
_INTEGER_BOUNDS = {
    **{f"Int{bits}": (-(2 ** (bits - 1)), 2 ** (bits - 1) - 1) for bits in (8, 16, 32, 64, 128)},
    **{f"UInt{bits}": (0, 2**bits - 1) for bits in (8, 16, 32, 64, 128)},
}
SOURCE_DATUM_DTYPES = frozenset({"String", *_INTEGER_BOUNDS})
SOURCE_SCALAR_DTYPES = frozenset({"String", "Boolean", "Float32", "Float64", *_INTEGER_BOUNDS})

_INLINE_QUANTITY_FIELDS: dict[tuple[str, str, str | None, str | None], tuple[str, str]] = {
    ("ba_fhmzbih", "drainage_area", None, "metadata_CATCHMENT_SIZE"): ("km²", "km²"),
    ("ch_foen", "drainage_area", "station_page", "Catchment size"): ("km2", "km2"),
    ("ch_foen", "elevation", "station_page", "Station altitude"): ("m", "m a.s.l."),
    ("ie_opw", "drainage_area", "hydro_stations", "CATCHMENT_SIZE"): ("km²", "km²"),
}
_PADDED_QUANTITY_FIELDS = {("usgs_nwis", "elevation", None, "alt_va")}
_NUMBER_TEXT = r"[ \t\u00a0]*[+-]?(?:(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?|\.[0-9]+)"
_NUMBER_TEXT_RE = re.compile(_NUMBER_TEXT)
_SEPARATOR = r"[ \t\u00a0]*"
_SPLIT_INLINE_RE_CACHE: dict[str, re.Pattern[str]] = {}
_PLAIN_QUOTED_JSON_STR_PATTERN = r'^"[^"\\\x00-\x1f]*"$'
_SIMPLE_JSON_FLOAT_PATTERN = r"^-?(?:0|[1-9][0-9]*)\.[0-9]+$"
_SIMPLE_JSON_INT_PATTERN = r"^(?:0|-?[1-9][0-9]*)$"
_SIMPLE_JSON_UINT_PATTERN = r"^(?:0|[1-9][0-9]*)$"
_HAS_NON_WS = r"[^\s\x1c-\x1f]"
_PLAIN_QUOTED_JSON_STR_FULLMATCH = re.compile(r'"[^"\\\x00-\x1f]*"').fullmatch
_SIMPLE_JSON_FLOAT_FULLMATCH = re.compile(r"-?(?:0|[1-9][0-9]*)\.[0-9]+").fullmatch
_SIMPLE_JSON_INT_FULLMATCH = re.compile(r"0|-?[1-9][0-9]*").fullmatch
_METADATA_ATTR_COLS = (
    "source_field",
    "source_scope",
    "source_value",
    "source_dtype",
    "source_unit",
    "support_fact",
    "source_datum",
    "source_datum_field",
    "source_datum_dtype",
    "datum_support_fact",
)


def _unquote_json_str(encoded: str) -> str:
    if _PLAIN_QUOTED_JSON_STR_FULLMATCH(encoded) is not None:
        return encoded[1:-1]
    return cast("str", json.loads(encoded))


def _unquote_json_str_series(series: pl.Series) -> pl.Series:
    if series.is_empty() or series.null_count() == series.len():
        return series
    plain = series.str.contains(_PLAIN_QUOTED_JSON_STR_PATTERN)
    escaped = series.is_not_null() & ~plain.fill_null(False)
    unquoted = series.str.strip_prefix('"').str.strip_suffix('"')
    if not escaped.any():
        return unquoted
    indices = escaped.arg_true().to_list()
    decoded = [cast("str", json.loads(series[idx])) for idx in indices]
    return unquoted.scatter(indices, decoded)


def split_inline_quantity(value: object, suffix: str) -> str | None:
    """Return unchanged numeric text only when the whole string has the given suffix."""
    if not isinstance(value, str):
        return None
    pattern = _SPLIT_INLINE_RE_CACHE.get(suffix)
    if pattern is None:
        pattern = re.compile(rf"({_NUMBER_TEXT}){_SEPARATOR}{re.escape(suffix)}{_SEPARATOR}")
        _SPLIT_INLINE_RE_CACHE[suffix] = pattern
    match = pattern.fullmatch(value)
    return match[1] if match is not None else None


def _summary_quantity_value_fields(
    provider_id: str,
    attribute_role: str,
    source_scope: str | None,
    source_field: str | None,
    encoded: str | None,
    source_dtype: str | None,
    source_unit: str | None,
) -> str | None:
    if encoded is None or source_dtype != "String":
        return encoded
    key = (provider_id, attribute_role, source_scope, source_field)
    if key in _PADDED_QUANTITY_FIELDS:
        value = _unquote_json_str(encoded)
        if _NUMBER_TEXT_RE.fullmatch(value) is not None:
            return json.dumps(value.lstrip(" \t\u00a0"), ensure_ascii=False)
    rule = _INLINE_QUANTITY_FIELDS.get(key)
    if rule is not None:
        unit, suffix = rule
        if source_unit == unit:
            numeric = split_inline_quantity(_unquote_json_str(encoded), suffix)
            if numeric is not None:
                return json.dumps(numeric, ensure_ascii=False)
    return encoded


def _scalar(text: str, dtype: str) -> object:
    if type(text) is str:
        if dtype == "String" and _PLAIN_QUOTED_JSON_STR_FULLMATCH(text) is not None:
            return text[1:-1]
        if dtype in ("Float64", "Float32") and _SIMPLE_JSON_FLOAT_FULLMATCH(text) is not None:
            f_val = float(text)
            if math.isfinite(f_val):
                return f_val
        elif dtype in _INTEGER_BOUNDS and _SIMPLE_JSON_INT_FULLMATCH(text) is not None:
            i_val = int(text)
            lower, upper = _INTEGER_BOUNDS[dtype]
            if lower <= i_val <= upper:
                return i_val
    try:
        value = json.loads(text)
    except (ValueError, TypeError) as error:
        raise FatalContractError("Packaged station metadata has invalid JSON scalar text") from error
    if value is None or isinstance(value, (list, dict)) or (isinstance(value, float) and not math.isfinite(value)):
        raise FatalContractError("Packaged station metadata requires a non-null finite JSON scalar")
    if dtype in _INTEGER_BOUNDS:
        lower, upper = _INTEGER_BOUNDS[dtype]
        valid = type(value) is int and lower <= value <= upper
    elif dtype in ("Float32", "Float64"):
        valid = type(value) is float
    elif dtype == "Boolean":
        valid = type(value) is bool
    else:
        valid = dtype == "String" and isinstance(value, str)
    if not valid:
        raise FatalContractError("Packaged station metadata scalar does not match its source dtype")
    return value


def metadata_support_fact(attribute_role: str, source_field: str, source_scope: str | None = None) -> str:
    """Name a legacy v3 projection fact without changing its native field or source scope."""
    scope = "" if source_scope is None else f"{source_scope}."
    return f"metadata.{attribute_role}.{scope}{source_field}"


def _int_scalar_ok_expr(col_name: str, dtype_col_name: str) -> pl.Expr:
    val = pl.col(col_name)
    dtype = pl.col(dtype_col_name)
    is_sint = val.str.contains(_SIMPLE_JSON_INT_PATTERN)
    is_uint = val.str.contains(_SIMPLE_JSON_UINT_PATTERN)
    as_i64 = val.cast(pl.Int64, strict=False)
    as_u64 = val.cast(pl.UInt64, strict=False)
    sint_checks = pl.lit(False)
    for bits in (8, 16, 32, 64):
        lo, hi = _INTEGER_BOUNDS[f"Int{bits}"]
        sint_checks = sint_checks | ((dtype == f"Int{bits}") & as_i64.is_between(lo, hi, closed="both"))
    uint_checks = pl.lit(False)
    for bits in (8, 16, 32, 64):
        lo, hi = _INTEGER_BOUNDS[f"UInt{bits}"]
        uint_checks = uint_checks | ((dtype == f"UInt{bits}") & as_u64.is_between(lo, hi, closed="both"))
    return ((is_sint & sint_checks) | (is_uint & uint_checks)).fill_null(False)


def source_metadata_frame(stations: pl.DataFrame, metadata: pl.DataFrame) -> pl.DataFrame:
    """Validate a legacy v3 packaged projection and select each gauge's attributes once."""
    if metadata.schema != SOURCE_METADATA_SCHEMA:
        raise FatalContractError("Packaged station metadata has an invalid schema")
    unique_stations = stations.select(_KEYS).unique() if stations.width else stations.unique()
    if metadata.height:
        is_no_meta = pl.col("state") == "no_metadata"
        is_exposed = ~is_no_meta
        expected_datum_fact = (
            pl.lit("metadata.elevation.")
            + pl.when(pl.col("source_scope").is_not_null())
            .then(pl.col("source_scope") + pl.lit("."))
            .otherwise(pl.lit(""))
            + pl.col("source_field")
            + pl.lit(".datum")
        )
        rules: tuple[tuple[pl.Expr, str], ...] = (
            (
                pl.col("provider_id").is_null()
                | (pl.col("provider_id") == "")
                | pl.col("station_id").is_null()
                | (pl.col("station_id") == "")
                | pl.col("attribute_role").is_null()
                | pl.col("state").is_null(),
                "Packaged station metadata has a missing identity, role or state",
            ),
            (
                is_no_meta & pl.any_horizontal(*(pl.col(col).is_not_null() for col in _METADATA_ATTR_COLS)),
                "Packaged no_metadata row contains source attributes",
            ),
            (
                is_exposed
                & (
                    pl.col("source_field").is_null()
                    | ~pl.col("source_field").str.contains(_HAS_NON_WS)
                    | pl.col("source_dtype").is_null()
                    | ~pl.col("source_dtype").str.contains(_HAS_NON_WS)
                    | pl.col("support_fact").is_null()
                    | ~pl.col("support_fact").str.contains(_HAS_NON_WS)
                ),
                "Packaged station metadata lacks field, dtype or support fact",
            ),
            (
                is_exposed & pl.col("source_scope").is_not_null() & ~pl.col("source_scope").str.contains(_HAS_NON_WS),
                "Packaged station metadata has an empty source scope",
            ),
            (
                is_exposed & ~pl.col("source_dtype").is_in(list(SOURCE_SCALAR_DTYPES)),
                "Packaged station metadata has an unsupported source dtype",
            ),
            (
                is_exposed
                & pl.col("attribute_role").is_in(["station_name", "water_body_name"])
                & (pl.col("source_dtype") != "String"),
                "Packaged source name requires String source dtype",
            ),
            (
                is_exposed
                & (pl.col("attribute_role") != "elevation")
                & pl.any_horizontal(
                    pl.col("source_datum").is_not_null(),
                    pl.col("source_datum_field").is_not_null(),
                    pl.col("source_datum_dtype").is_not_null(),
                    pl.col("datum_support_fact").is_not_null(),
                ),
                "Packaged datum association requires an elevation field",
            ),
            (
                is_exposed
                & pl.col("datum_support_fact").is_null()
                & (pl.col("source_datum").is_not_null() | pl.col("source_datum_field").is_not_null()),
                "Packaged datum association lacks its support fact",
            ),
            (
                is_exposed
                & pl.col("datum_support_fact").is_not_null()
                & (
                    (pl.col("datum_support_fact") != expected_datum_fact)
                    | (pl.col("source_datum").is_null() & pl.col("source_datum_field").is_null())
                    | (
                        pl.col("source_datum_field").is_not_null()
                        & ~pl.col("source_datum_field").str.contains(_HAS_NON_WS)
                    )
                ),
                "Packaged datum association has invalid field or support",
            ),
            (
                is_exposed & pl.col("source_datum_field").is_null() & pl.col("source_datum_dtype").is_not_null(),
                "Packaged declared datum cannot have a native dtype",
            ),
            (
                is_exposed
                & pl.col("source_datum_field").is_not_null()
                & (
                    pl.col("source_datum_dtype").is_null()
                    | ~pl.col("source_datum_dtype").is_in(list(SOURCE_DATUM_DTYPES))
                ),
                "Packaged native datum requires a string or integer dtype",
            ),
            (
                is_exposed
                & pl.col("source_datum_field").is_not_null()
                & pl.col("source_datum").is_not_null()
                & (pl.col("source_datum_dtype") != "String")
                & ~_int_scalar_ok_expr("source_datum", "source_datum_dtype"),
                "__CHECK_DATUM__",
            ),
            (
                is_exposed & (pl.col("state") == "source_null") & pl.col("source_value").is_not_null(),
                "Packaged source_null row contains a value",
            ),
        )
        sv = pl.col("source_value")
        sd = pl.col("source_dtype")
        fast_scalar_ok = (
            ((sd == "String") & sv.str.contains(_PLAIN_QUOTED_JSON_STR_PATTERN))
            | (
                sd.is_in(["Float32", "Float64"])
                & sv.str.contains(_SIMPLE_JSON_FLOAT_PATTERN)
                & sv.cast(pl.Float64, strict=False).is_finite()
            )
            | ((sd == "Boolean") & sv.is_in(["true", "false"]))
            | _int_scalar_ok_expr("source_value", "source_dtype")
        ).fill_null(False)
        scalar_residual_expr = (pl.col("state") == "value") & (sv.is_null() | ~fast_scalar_ok)
        rule_flags = metadata.select(
            *(expr.fill_null(False).any().alias(f"r{idx}") for idx, (expr, _) in enumerate(rules)),
            scalar_residual_expr.fill_null(False).any().alias("r_scalar"),
        ).row(0)

        if any(rule_flags):
            first_failure: tuple[int, int, str] | None = None
            for rule_idx, (expr, message) in enumerate(rules):
                if not rule_flags[rule_idx]:
                    continue
                mask = metadata.select(expr.fill_null(False).alias("_m"))["_m"]
                if message == "__CHECK_DATUM__":
                    for row_idx in mask.arg_true().to_list():
                        s_datum = metadata["source_datum"][row_idx]
                        s_datum_dtype = metadata["source_datum_dtype"][row_idx]
                        try:
                            mismatch = str(_scalar(s_datum, s_datum_dtype)) != s_datum
                        except FatalContractError as exc:
                            cand = (row_idx, rule_idx, str(exc))
                            if first_failure is None or cand < first_failure:
                                first_failure = cand
                            break
                        if mismatch:
                            cand = (row_idx, rule_idx, "Packaged datum code does not match its native dtype")
                            if first_failure is None or cand < first_failure:
                                first_failure = cand
                            break
                elif mask.any():
                    row_idx = int(mask.arg_true()[0])
                    cand = (row_idx, rule_idx, message)
                    if first_failure is None or cand < first_failure:
                        first_failure = cand

            if rule_flags[-1]:
                mask = metadata.select(scalar_residual_expr.fill_null(False).alias("_m"))["_m"]
                for row_idx in mask.arg_true().to_list():
                    if first_failure is not None and row_idx >= first_failure[0]:
                        break
                    s_val = metadata["source_value"][row_idx]
                    s_dtype = metadata["source_dtype"][row_idx]
                    try:
                        _scalar(s_val, s_dtype)
                    except FatalContractError as exc:
                        cand = (row_idx, len(rules), str(exc))
                        if first_failure is None or cand < first_failure:
                            first_failure = cand
                        break

            if first_failure is not None:
                raise FatalContractError(first_failure[2])

        group_stats = metadata.group_by("provider_id", "station_id", "attribute_role").agg(
            pl.len().alias("_n"),
            is_no_meta.any().alias("_has_no_meta"),
        )
        if group_stats.select((pl.col("_has_no_meta") & (pl.col("_n") > 1)).any()).item():
            raise FatalContractError("Packaged no_metadata conflicts with source attributes")
        if metadata.select(*_KEYS, "attribute_role", "source_scope", "source_field").is_duplicated().any():
            raise FatalContractError("Packaged station metadata contains duplicate source fields")
        if unique_stations.height:
            role_counts = group_stats.group_by(_KEYS).len("_role_count")
            missing = (
                unique_stations.join(role_counts, on=_KEYS, how="left")
                .select((pl.col("_role_count").is_null() | (pl.col("_role_count") != len(ATTRIBUTE_ROLES))).any())
                .item()
            )
            if missing:
                raise FatalContractError("Selected station role is absent from packaged station metadata")
    elif unique_stations.height:
        raise FatalContractError("Selected station role is absent from packaged station metadata")

    return metadata.join(unique_stations, on=_KEYS, how="semi").sort(
        *_KEYS, "attribute_role", "source_field", "source_scope", "source_value", "support_fact"
    )


def _summary_quantity_values(frame: pl.DataFrame) -> pl.Series:
    if not frame.height:
        return frame["source_value"]
    is_str_val = (pl.col("source_dtype") == "String") & pl.col("source_value").is_not_null()
    plain = pl.col("source_value").str.contains(_PLAIN_QUOTED_JSON_STR_PATTERN)
    unquoted = pl.col("source_value").str.strip_prefix('"').str.strip_suffix('"')

    expr = pl.col("source_value")
    for prov, role, scope, field in _PADDED_QUANTITY_FIELDS:
        scope_cond = pl.col("source_scope").is_null() if scope is None else (pl.col("source_scope") == scope)
        key_cond = (
            is_str_val
            & (pl.col("provider_id") == prov)
            & (pl.col("attribute_role") == role)
            & scope_cond
            & (pl.col("source_field") == field)
        )
        num_match = plain & unquoted.str.contains(rf"^{_NUMBER_TEXT}$")
        cleaned = pl.lit('"') + unquoted.str.strip_chars_start(" \t\u00a0") + pl.lit('"')
        expr = pl.when(key_cond & num_match).then(cleaned).otherwise(expr)

    for (prov, role, scope, field), (unit, suffix) in _INLINE_QUANTITY_FIELDS.items():
        scope_cond = pl.col("source_scope").is_null() if scope is None else (pl.col("source_scope") == scope)
        key_cond = (
            is_str_val
            & (pl.col("provider_id") == prov)
            & (pl.col("attribute_role") == role)
            & scope_cond
            & (pl.col("source_field") == field)
            & (pl.col("source_unit") == unit)
        )
        extracted = unquoted.str.extract(rf"^({_NUMBER_TEXT}){_SEPARATOR}{re.escape(suffix)}{_SEPARATOR}$", 1)
        inline_match = plain & extracted.is_not_null()
        expr = pl.when(key_cond & inline_match).then(pl.lit('"') + extracted + pl.lit('"')).otherwise(expr)

    out = frame.select(expr.alias("_v"))["_v"]
    rule_cond = pl.lit(False)
    for prov, role, scope, field in (*_PADDED_QUANTITY_FIELDS, *_INLINE_QUANTITY_FIELDS):
        scope_cond = pl.col("source_scope").is_null() if scope is None else (pl.col("source_scope") == scope)
        rule_cond = rule_cond | (
            (pl.col("provider_id") == prov)
            & (pl.col("attribute_role") == role)
            & scope_cond
            & (pl.col("source_field") == field)
        )
    escaped_rule_mask = frame.select((is_str_val & rule_cond & ~plain.fill_null(False)).alias("_m"))["_m"]
    if escaped_rule_mask.any():
        indices = escaped_rule_mask.arg_true().to_list()
        sub = frame[indices].select(
            "provider_id",
            "attribute_role",
            "source_scope",
            "source_field",
            "source_value",
            "source_dtype",
            "source_unit",
        )
        decoded = [_summary_quantity_value_fields(*row) for row in sub.iter_rows()]
        out = out.scatter(indices, decoded)
    return out


def station_metadata_frame(stations: pl.DataFrame, source: pl.DataFrame, locations: pl.DataFrame) -> pl.DataFrame:
    """Summarise validated legacy v3 source rows with aligned lists ordered by native field."""
    sorted_stations = (stations.select(_KEYS) if stations.width else stations).unique().sort(_KEYS)
    if not sorted_stations.height:
        return pl.DataFrame(schema=STATION_METADATA_SCHEMA)

    if locations.height:
        loc = (
            locations.select("provider_id", "station_id", "latitude", "longitude", "crs")
            .unique(subset=_KEYS, keep="last")
            .with_columns(
                pl.col("latitude").cast(pl.Float64),
                pl.col("longitude").cast(pl.Float64),
                pl.col("crs").cast(pl.String),
            )
        )
        result = sorted_stations.join(loc, on=_KEYS, how="left", maintain_order="left")
    else:
        result = sorted_stations.with_columns(
            pl.lit(None, dtype=pl.Float64).alias("latitude"),
            pl.lit(None, dtype=pl.Float64).alias("longitude"),
            pl.lit(None, dtype=pl.String).alias("crs"),
        )

    exposed = (
        source.filter(pl.col("state") != "no_metadata").join(sorted_stations, on=_KEYS, how="semi")
        if source.height
        else source
    )

    if exposed.height:
        name_rows = exposed.filter(
            (pl.col("attribute_role") == "station_name")
            & (pl.col("state") == "value")
            & pl.col("source_value").is_not_null()
        )
        if name_rows.height:
            decoded_names = _unquote_json_str_series(name_rows["source_value"]).alias("_decoded_name")
            name_agg = (
                name_rows.select(*_KEYS, decoded_names)
                .filter(pl.col("_decoded_name").str.contains(_HAS_NON_WS))
                .group_by(_KEYS)
                .agg(
                    pl.col("_decoded_name").n_unique().alias("_n"),
                    pl.col("_decoded_name").first().alias("_first"),
                )
                .select(
                    *_KEYS,
                    pl.when(pl.col("_n") == 1).then(pl.col("_first")).otherwise(None).alias("station_name"),
                )
            )
            result = result.join(name_agg, on=_KEYS, how="left", maintain_order="left")
        else:
            result = result.with_columns(pl.lit(None, dtype=pl.String).alias("station_name"))

        wb_rows = exposed.filter(pl.col("attribute_role") == "water_body_name")
        if wb_rows.height:
            wb_sorted = wb_rows.sort("provider_id", "station_id", "source_field", "source_scope")
            wb_agg = (
                wb_sorted.with_columns(_unquote_json_str_series(wb_sorted["source_value"]).alias("_wb_val"))
                .group_by(_KEYS, maintain_order=True)
                .agg(
                    pl.col("source_field").alias("water_body_name_field"),
                    pl.col("_wb_val").alias("water_body_name_value"),
                )
            )
            result = result.join(wb_agg, on=_KEYS, how="left", maintain_order="left")
        else:
            result = result.with_columns(
                pl.lit(None, dtype=pl.List(pl.String)).alias("water_body_name_field"),
                pl.lit(None, dtype=pl.List(pl.String)).alias("water_body_name_value"),
            )

        da_rows = exposed.filter(pl.col("attribute_role") == "drainage_area")
        if da_rows.height:
            da_sorted = da_rows.sort("provider_id", "station_id", "source_field", "source_scope")
            da_agg = (
                da_sorted.with_columns(_summary_quantity_values(da_sorted).alias("_da_val"))
                .group_by(_KEYS, maintain_order=True)
                .agg(
                    pl.col("source_field").alias("drainage_area_field"),
                    pl.col("_da_val").alias("drainage_area_value"),
                    pl.col("source_unit").alias("drainage_area_unit"),
                )
            )
            result = result.join(da_agg, on=_KEYS, how="left", maintain_order="left")
        else:
            result = result.with_columns(
                pl.lit(None, dtype=pl.List(pl.String)).alias("drainage_area_field"),
                pl.lit(None, dtype=pl.List(pl.String)).alias("drainage_area_value"),
                pl.lit(None, dtype=pl.List(pl.String)).alias("drainage_area_unit"),
            )

        el_rows = exposed.filter(pl.col("attribute_role") == "elevation")
        if el_rows.height:
            el_sorted = el_rows.sort("provider_id", "station_id", "source_field", "source_scope")
            el_agg = (
                el_sorted.with_columns(_summary_quantity_values(el_sorted).alias("_el_val"))
                .group_by(_KEYS, maintain_order=True)
                .agg(
                    pl.col("source_field").alias("elevation_field"),
                    pl.col("_el_val").alias("elevation_value"),
                    pl.col("source_unit").alias("elevation_unit"),
                    pl.col("source_datum").alias("elevation_datum"),
                )
            )
            result = result.join(el_agg, on=_KEYS, how="left", maintain_order="left")
        else:
            result = result.with_columns(
                pl.lit(None, dtype=pl.List(pl.String)).alias("elevation_field"),
                pl.lit(None, dtype=pl.List(pl.String)).alias("elevation_value"),
                pl.lit(None, dtype=pl.List(pl.String)).alias("elevation_unit"),
                pl.lit(None, dtype=pl.List(pl.String)).alias("elevation_datum"),
            )
    else:
        result = result.with_columns(
            pl.lit(None, dtype=pl.String).alias("station_name"),
            pl.lit(None, dtype=pl.List(pl.String)).alias("water_body_name_field"),
            pl.lit(None, dtype=pl.List(pl.String)).alias("water_body_name_value"),
            pl.lit(None, dtype=pl.List(pl.String)).alias("drainage_area_field"),
            pl.lit(None, dtype=pl.List(pl.String)).alias("drainage_area_value"),
            pl.lit(None, dtype=pl.List(pl.String)).alias("drainage_area_unit"),
            pl.lit(None, dtype=pl.List(pl.String)).alias("elevation_field"),
            pl.lit(None, dtype=pl.List(pl.String)).alias("elevation_value"),
            pl.lit(None, dtype=pl.List(pl.String)).alias("elevation_unit"),
            pl.lit(None, dtype=pl.List(pl.String)).alias("elevation_datum"),
        )

    return result.select(list(STATION_METADATA_SCHEMA)).cast(STATION_METADATA_SCHEMA)


@dataclass(frozen=True, slots=True)
class MetadataField:
    """Legacy v3 station metadata field declaration retained until #1426 removes the shim."""

    attribute_role: Literal["station_name", "water_body_name", "drainage_area", "elevation"]
    source_field: str
    source_unit: str | None = None
    datum_field: str | None = None
    datum: str | None = None
    datum_support: tuple[str, ...] = ()
    support_facts: tuple[str, ...] = ()
    source_scope: str | None = None
    source_facts: tuple[str, ...] = ()
    inline_unit: Literal["km2", "km²", "m"] | None = None

    def __post_init__(self) -> None:
        if self.attribute_role not in ATTRIBUTE_ROLES:
            raise ValueError("Metadata field has an invalid attribute role")
        if not isinstance(self.source_field, str) or not self.source_field.strip():
            raise ValueError("Metadata field requires an exact nonblank source field")
        if self.source_scope is not None and (not isinstance(self.source_scope, str) or not self.source_scope.strip()):
            raise ValueError("Metadata source scope must be a nonblank string or None")
        if self.source_unit is not None and not isinstance(self.source_unit, str):
            raise TypeError("Metadata source unit must be a string or None")
        if self.inline_unit is not None:
            if self.inline_unit not in ("km2", "km²", "m"):
                raise ValueError("Metadata inline unit is unsupported")
            if self.source_unit is not None or self.attribute_role not in ("drainage_area", "elevation"):
                raise ValueError("Metadata inline units require a quantity without a field-wide unit")
        if self.datum_field is not None and (not isinstance(self.datum_field, str) or not self.datum_field.strip()):
            raise ValueError("Metadata datum field requires an exact nonblank source field")
        if self.datum is not None and not isinstance(self.datum, str):
            raise TypeError("Metadata datum must be a string or None")
        if self.datum_field is not None and self.datum is not None:
            raise ValueError("Metadata datum field and declaration are mutually exclusive")
        associated = self.datum_field is not None or self.datum is not None
        if (associated or self.datum_support) and self.attribute_role != "elevation":
            raise ValueError("Only elevation metadata can declare a datum association")
        for support in (self.source_facts, self.support_facts, self.datum_support):
            if (
                not isinstance(support, tuple)
                or any(not isinstance(fact, str) or not fact.strip() for fact in support)
                or len(set(support)) != len(support)
            ):
                raise ValueError("Metadata support requires distinct nonblank fact names")
        if bool(self.datum_support) != associated:
            raise ValueError("Metadata datum associations require explicit support facts")


def _source_unit(field: MetadataField, value: object) -> str | None:
    if field.inline_unit is not None:
        return field.inline_unit if split_inline_quantity(value, field.inline_unit) is not None else None
    return field.source_unit


def build_station_metadata(
    provider_id: str,
    native_table: NativeTable,
    stations: pl.DataFrame,
    station_origin: Field,
    fields: tuple[MetadataField, ...],
) -> pl.DataFrame:
    """Project legacy v3 fields without converting their values or units."""
    if not isinstance(station_origin, Field):
        raise FatalContractError("Station metadata requires a native field identity origin")
    if not provider_id or stations.schema.get("station_id") != pl.String:
        raise FatalContractError("Station metadata requires string provider and station identities")
    if (
        "provider_id" in stations.columns
        and stations.filter(pl.col("provider_id").is_null() | (pl.col("provider_id") != provider_id)).height
    ):
        raise FatalContractError("Station metadata canonical scope contains another provider")
    identities = stations["station_id"].to_list()
    if any(not identity for identity in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("Station metadata has invalid or duplicate canonical identities")
    declarations = [(field.attribute_role, field.source_scope, field.source_field) for field in fields]
    if len(set(declarations)) != len(declarations):
        raise FatalContractError("Station metadata has duplicate field declarations")
    native = native_table.data
    for field in fields:
        dtype = native.schema.get(field.source_field)
        if dtype is None or str(dtype) not in SOURCE_SCALAR_DTYPES:
            raise FatalContractError("Station metadata field requires a supported native scalar dtype")
        if field.attribute_role in ("station_name", "water_body_name") and dtype != pl.String:
            raise FatalContractError("Station metadata name fields require native strings")
        if field.datum_field is not None and str(native.schema.get(field.datum_field)) not in SOURCE_DATUM_DTYPES:
            raise FatalContractError("Station metadata datum fields require native string or integer codes")
    native_rows = {}
    for row in native.iter_rows(named=True):
        try:
            identity = station_origin.conversion.apply("station_id", station_origin.native_column, row)
        except (KeyError, ValueError, TypeError) as error:
            raise FatalContractError("Station metadata native identity conversion failed") from error
        if not isinstance(identity, str) or not identity or identity in native_rows:
            raise FatalContractError("Station metadata has invalid or duplicate native identities")
        native_rows[identity] = row
    if not set(identities) <= native_rows.keys():
        raise FatalContractError("Canonical station has no native metadata identity")
    rows = []
    for station in identities:
        for role in ATTRIBUTE_ROLES:
            selected = [field for field in fields if field.attribute_role == role]
            if not selected:
                rows.append(
                    {"provider_id": provider_id, "station_id": station, "attribute_role": role, "state": "no_metadata"}
                )
            for field in selected:
                value = native_rows[station][field.source_field]
                try:
                    encoded = None if value is None else json.dumps(value, ensure_ascii=False, allow_nan=False)
                except (TypeError, ValueError) as error:
                    raise FatalContractError("Station metadata value is not a finite JSON scalar") from error
                datum = native_rows[station][field.datum_field] if field.datum_field is not None else field.datum
                rows.append(
                    {
                        "provider_id": provider_id,
                        "station_id": station,
                        "attribute_role": role,
                        "source_field": field.source_field,
                        "source_scope": field.source_scope,
                        "source_value": encoded,
                        "source_dtype": str(native.schema[field.source_field]),
                        "source_unit": _source_unit(field, value),
                        "state": "source_null" if value is None else "value",
                        "support_fact": metadata_support_fact(role, field.source_field, field.source_scope),
                        "source_datum": None if datum is None else str(datum),
                        "source_datum_field": field.datum_field,
                        "source_datum_dtype": str(native.schema[field.datum_field])
                        if field.datum_field is not None
                        else None,
                        "datum_support_fact": (
                            f"{metadata_support_fact(role, field.source_field, field.source_scope)}.datum"
                            if field.datum_support
                            else None
                        ),
                    }
                )
    result = pl.DataFrame(rows, schema=SOURCE_METADATA_SCHEMA)
    keys = pl.DataFrame(
        {"provider_id": [provider_id] * len(identities), "station_id": identities},
        schema={"provider_id": pl.String, "station_id": pl.String},
    )
    return source_metadata_frame(keys, result)


def validate_metadata_fields(metadata: pl.DataFrame, fields: tuple[MetadataField, ...]) -> None:
    """Check that legacy v3 emitted fields and associations match their publication declarations."""
    declarations = {(field.attribute_role, field.source_scope, field.source_field): field for field in fields}
    if len(declarations) != len(fields):
        raise FatalContractError("Station metadata has duplicate field declarations")
    exposed = metadata.filter(pl.col("state") != "no_metadata")
    identities = set(exposed.select("attribute_role", "source_scope", "source_field").iter_rows())
    if metadata.height and identities != set(declarations):
        raise FatalContractError("Station metadata fields do not match publication declarations")
    for row in exposed.iter_rows(named=True):
        field = declarations[(row["attribute_role"], row["source_scope"], row["source_field"])]
        fact = metadata_support_fact(field.attribute_role, field.source_field, field.source_scope)
        if (
            row["support_fact"] != fact
            or row["source_unit"]
            != _source_unit(field, None if row["source_value"] is None else json.loads(row["source_value"]))
            or row["source_datum_field"] != field.datum_field
            or row["datum_support_fact"] != (f"{fact}.datum" if field.datum_support else None)
            or (field.datum_field is None and row["source_datum"] != field.datum)
        ):
            raise FatalContractError("Station metadata values or associations conflict with their declaration")


def merge_scoped_metadata(
    provider_id: str,
    stations: pl.DataFrame,
    frames: Sequence[pl.DataFrame],
) -> pl.DataFrame:
    """Merge exposed rows from legacy v3 scoped metadata partitions and backfill ``no_metadata`` rows."""
    if not provider_id or stations.schema.get("station_id") != pl.String:
        raise FatalContractError("Station metadata requires string provider and station identities")
    identities = stations["station_id"].to_list()
    if any(not identity for identity in identities) or len(set(identities)) != len(identities):
        raise FatalContractError("Station metadata has invalid or duplicate canonical identities")
    keys = pl.DataFrame(
        {"provider_id": [provider_id] * len(identities), "station_id": identities},
        schema={"provider_id": pl.String, "station_id": pl.String},
    )
    exposed_parts = [frame.filter(pl.col("state") != "no_metadata") for frame in frames if frame.height]
    exposed = pl.concat(exposed_parts, how="vertical") if exposed_parts else pl.DataFrame(schema=SOURCE_METADATA_SCHEMA)
    if exposed.height and not set(exposed["station_id"].to_list()) <= set(identities):
        raise FatalContractError("Station metadata contains identities outside the canonical catalogue")
    role_grid = keys.join(
        pl.DataFrame(
            {"attribute_role": list(ATTRIBUTE_ROLES)},
            schema={"attribute_role": SOURCE_METADATA_SCHEMA["attribute_role"]},
        ),
        how="cross",
    )
    missing_roles = role_grid.join(
        exposed.select("provider_id", "station_id", "attribute_role").unique(),
        on=["provider_id", "station_id", "attribute_role"],
        how="anti",
    )
    if missing_roles.height:
        backfill = pl.DataFrame(
            [
                {
                    "provider_id": row["provider_id"],
                    "station_id": row["station_id"],
                    "attribute_role": row["attribute_role"],
                    "state": "no_metadata",
                }
                for row in missing_roles.iter_rows(named=True)
            ],
            schema=SOURCE_METADATA_SCHEMA,
        )
        combined = pl.concat([exposed, backfill], how="vertical") if exposed.height else backfill
    else:
        combined = exposed
    return source_metadata_frame(keys, combined)


_V3_PRIMARY_NAME: dict[str, str] = {"de_pegelonline": "longname"}
_V3_PRIMARY_WATER_BODY: dict[str, str] = {"de_pegelonline": "water_longname"}
_V3_PRIMARY_AREA: dict[str, str] = {
    "ca_eccc": "DRAINAGE_AREA_GROSS",
    "usgs_nwis": "drain_area_va",
    "no_nve": "drainageBasinArea",
}
_V3_PARTIAL_MULTISOURCE_PROVIDERS: frozenset[str] = frozenset({"at_ehyd", "ch_foen", "fr_hubeau"})
_V3_PARSE_RULES: dict[tuple[str, str | None, str], tuple[str | None, str, bool, str | None]] = {
    ("ba_fhmzbih", None, "metadata_CATCHMENT_SIZE"): ("km²", ".", True, ","),
    ("ch_foen", "station_page", "Catchment size"): ("km2", ".", True, ","),
    ("ch_foen", "station_page", "Station altitude"): ("m a.s.l.", ".", True, ","),
    ("ie_opw", "hydro_stations", "CATCHMENT_SIZE"): ("km²", ".", True, ","),
    ("at_ehyd", "owf_stammdaten", "orogr.Einzugsgebiet [km²]"): (None, ",", True, None),
    ("usgs_nwis", None, "alt_va"): (None, ".", True, ","),
    ("usgs_nwis", None, "drain_area_va"): (None, ".", True, ","),
    ("usgs_nwis", None, "contrib_drain_area_va"): (None, ".", True, ","),
    ("pl_imgw", None, "gauge_altitude"): (None, ".", True, None),
}
_V3_CATALOG_CACHE: dict[tuple[str, str, int, int], tuple[list[dict[str, object]], dict[str, object]]] = {}
_V3_POLARS_DTYPES: dict[str, pl.DataType] = {
    "Boolean": pl.Boolean(),
    "Int8": pl.Int8(),
    "Int16": pl.Int16(),
    "Int32": pl.Int32(),
    "Int64": pl.Int64(),
    "UInt8": pl.UInt8(),
    "UInt16": pl.UInt16(),
    "UInt32": pl.UInt32(),
    "UInt64": pl.UInt64(),
    "Float32": pl.Float32(),
    "Float64": pl.Float64(),
    "String": pl.String(),
}


def _v3_parse_float(
    value: object,
    factor: float,
    *,
    inline_suffix: str | None = None,
    decimal_separator: str = ".",
    strip_whitespace: bool = False,
    thousands_separator: str | None = None,
) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        converted = float(value) * factor
        return converted if math.isfinite(converted) else None
    if not isinstance(value, str):
        return None
    text = value
    if inline_suffix is not None:
        pattern = re.compile(rf"([ \t\u00a0]*.*?[ \t\u00a0]*)[ \t\u00a0]*{re.escape(inline_suffix)}[ \t\u00a0]*")
        match = pattern.fullmatch(text)
        if match is None:
            return None
        text = match.group(1)
    if strip_whitespace or inline_suffix is not None:
        text = text.strip(" \t\u00a0")
    if not text:
        return None
    if thousands_separator is not None:
        sep = re.escape(thousands_separator)
        dec = re.escape(decimal_separator)
        grouped = re.compile(rf"^[+-]?[0-9]{{1,3}}(?:{sep}[0-9]{{3}})+(?:{dec}[0-9]*)?$")
        plain = re.compile(rf"^[+-]?(?:[0-9]+(?:{dec}[0-9]*)?|{dec}[0-9]+)$")
        if grouped.fullmatch(text) is not None:
            text = text.replace(thousands_separator, "")
        elif plain.fullmatch(text) is None:
            return None
    if decimal_separator == ",":
        if "." in text:
            return None
        text = text.replace(",", ".")
    if re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", text) is None:
        return None
    converted = float(text) * factor
    return converted if math.isfinite(converted) else None


def _v3_is_primary(provider_id: str, role: str, source_field: str) -> bool:
    if role == "station_name":
        return provider_id not in _V3_PRIMARY_NAME or _V3_PRIMARY_NAME[provider_id] == source_field
    if role == "water_body_name":
        return provider_id not in _V3_PRIMARY_WATER_BODY or _V3_PRIMARY_WATER_BODY[provider_id] == source_field
    if role == "drainage_area":
        return provider_id not in _V3_PRIMARY_AREA or _V3_PRIMARY_AREA[provider_id] == source_field
    return role == "elevation"


def _v3_core_column(
    provider_id: str,
    role: str,
    source_field: str,
    source_unit: str | None,
    area_factors: dict[str, float],
    length_factors: dict[str, float],
) -> str | None:
    if not _v3_is_primary(provider_id, role, source_field):
        return None
    if role in ("station_name", "water_body_name"):
        return role
    if role == "drainage_area" and source_unit in area_factors:
        return "drainage_area_km2"
    if role == "elevation" and source_unit in length_factors:
        return "elevation_m"
    return None


def _v3_decode_values(series: pl.Series, dtype_str: str) -> list[object]:
    raw_list = series.to_list()
    if dtype_str == "String":
        return [None if v is None else _unquote_json_str(v) for v in raw_list]
    return [None if v is None else _scalar(v, dtype_str) for v in raw_list]


def _v3_provider_plan(provider_id: str, meta_path: object) -> tuple[list[dict[str, object]], dict[str, object]]:
    from pathlib import Path

    from rivretrieve._internal.station_metadata import (
        AREA_UNIT_TO_KM2,
        CORE_COLUMN_SET,
        LENGTH_UNIT_TO_M,
        SOURCE_SCOPES_COLUMN,
    )

    stat_key = None
    try:
        if isinstance(meta_path, Path):
            if meta_path.is_symlink():
                raise FatalContractError(f"Catalogue files cannot be symlinks: {meta_path}")
            st = meta_path.stat()
            stat_key = (provider_id, str(meta_path), st.st_mtime_ns, st.st_size)
            cached = _V3_CATALOG_CACHE.get(stat_key)
            if cached is not None:
                return cached
            full = pl.scan_parquet(meta_path, low_memory=True).collect(engine="streaming")
        else:
            with cast("Any", meta_path).open("rb") as stream:
                full = pl.read_parquet(stream, low_memory=True)
    except FatalContractError:
        raise
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise FatalContractError(f"Unable to read station_metadata.parquet for {provider_id!r}") from exc
    if full.schema != SOURCE_METADATA_SCHEMA:
        raise FatalContractError(f"Packaged station metadata schema mismatch for {provider_id!r}")

    exposed = full.filter(pl.col("state") != "no_metadata")
    if exposed.is_empty():
        result: tuple[list[dict[str, object]], dict[str, object]] = (
            [],
            {"fields": [], "datums": [], "include_scopes": False},
        )
        if stat_key is not None:
            _V3_CATALOG_CACHE[stat_key] = result
        return result

    grouped_meta = (
        exposed.group_by("attribute_role", "source_scope", "source_field")
        .agg(
            pl.col("source_dtype").first().alias("source_dtype"),
            pl.col("source_unit").drop_nulls().first().alias("source_unit"),
            pl.col("support_fact").first().alias("support_fact"),
            pl.col("source_datum_field").drop_nulls().first().alias("source_datum_field"),
            pl.col("source_datum_dtype").drop_nulls().first().alias("source_datum_dtype"),
            pl.col("datum_support_fact").drop_nulls().first().alias("datum_support_fact"),
            pl.when(pl.col("source_datum_field").is_null())
            .then(pl.col("source_datum"))
            .otherwise(None)
            .drop_nulls()
            .first()
            .alias("declared_datum"),
        )
        .sort("attribute_role", "source_field", "source_scope")
        .to_dicts()
    )

    name_counts: dict[str, int] = {}
    datum_seen: set[tuple[str | None, str]] = set()
    for row in grouped_meta:
        sf = str(row["source_field"])
        name_counts[sf] = name_counts.get(sf, 0) + 1
        df_name = row["source_datum_field"]
        if df_name is not None:
            dkey = (row["source_scope"], str(df_name))
            if dkey not in datum_seen:
                datum_seen.add(dkey)
                name_counts[str(df_name)] = name_counts.get(str(df_name), 0) + 1

    core_counts: dict[str, int] = {}
    for row in grouped_meta:
        cc = _v3_core_column(
            provider_id,
            str(row["attribute_role"]),
            str(row["source_field"]),
            row["source_unit"],
            AREA_UNIT_TO_KM2,
            LENGTH_UNIT_TO_M,
        )
        row["core_column"] = cc
        if cc is not None:
            core_counts[cc] = core_counts.get(cc, 0) + 1

    reserved = CORE_COLUMN_SET | {SOURCE_SCOPES_COLUMN}
    used_cols: set[str] = set()
    used_extra: set[str] = set()
    datum_specs: list[dict[str, object]] = []
    datum_col_by_key: dict[tuple[str | None, str], str] = {}
    datum_owners: dict[tuple[str | None, str], dict[str, object]] = {}
    for row in grouped_meta:
        df_name = row["source_datum_field"]
        if df_name is not None:
            dkey = (row["source_scope"], str(df_name))
            datum_owners.setdefault(dkey, row)

    elev_field_count = core_counts.get("elevation_m", 0)
    unique_station_ids = full["station_id"].unique().sort()
    all_station_count = unique_station_ids.len()

    field_specs: list[dict[str, object]] = []
    catalog: list[dict[str, object]] = []
    for row in grouped_meta:
        role = str(row["attribute_role"])
        sf = str(row["source_field"])
        sc = row["source_scope"]
        dtype_str = str(row["source_dtype"])
        unit = row["source_unit"]
        cc = row["core_column"]
        rule = _V3_PARSE_RULES.get((provider_id, sc, sf))
        lossless = False
        if cc is not None and core_counts.get(cc, 0) == 1 and rule is None:
            sub = exposed.filter(
                (pl.col("attribute_role") == role)
                & (pl.col("source_field") == sf)
                & pl.col("source_scope").eq_missing(sc)
            )
            covers_all = sub["station_id"].n_unique() == all_station_count
            if covers_all:
                if cc in ("station_name", "water_body_name") and dtype_str == "String":
                    vals = _v3_decode_values(sub["source_value"], "String")
                    has_blank = any(isinstance(v, str) and not v.strip() for v in vals)
                    lossless = not has_blank
                elif (
                    cc == "drainage_area_km2"
                    and dtype_str == "Float64"
                    and AREA_UNIT_TO_KM2.get(unit or "") == 1.0
                    or cc == "elevation_m"
                    and dtype_str == "Float64"
                    and LENGTH_UNIT_TO_M.get(unit or "") == 1.0
                ):
                    lossless = True

        col_name = f"{sc}.{sf}" if name_counts[sf] > 1 and sc is not None else sf
        in_extra = not lossless
        if in_extra:
            if col_name in reserved or col_name in used_extra:
                if sc is not None and f"{sc}.{sf}" not in used_extra and f"{sc}.{sf}" not in reserved:
                    col_name = f"{sc}.{sf}"
                else:
                    col_name = f"{col_name}__source"
                    while col_name in used_extra or col_name in reserved:
                        col_name = f"{col_name}__source"
            used_extra.add(col_name)
        used_cols.add(col_name)

        spec = {
            **row,
            "column": col_name,
            "in_extra": in_extra,
            "rule": rule,
        }
        field_specs.append(spec)
        catalog.append(
            {
                "provider_id": provider_id,
                "column": col_name,
                "source_field": sf,
                "core_column": cc,
                "in_extra": in_extra,
                "dtype": dtype_str,
                "source_unit": unit,
                "datum": row["declared_datum"],
                "datum_column": None,
                "source_scope": sc,
                "support_fact": row["support_fact"],
                "datum_support_fact": row["datum_support_fact"],
                "description": None,
                "reference_url": None,
            }
        )

    for dkey, owner in datum_owners.items():
        sc, df_name = dkey
        d_dtype = str(owner["source_datum_dtype"])
        sub = exposed.filter(
            (pl.col("attribute_role") == owner["attribute_role"])
            & (pl.col("source_field") == owner["source_field"])
            & pl.col("source_scope").eq_missing(sc)
        )
        sole_owner = (
            len(datum_owners) == 1 and elev_field_count == 1 and sub["station_id"].n_unique() == all_station_count
        )
        in_extra = not (sole_owner and d_dtype == "String")
        col_name = f"{sc}.{df_name}" if name_counts[df_name] > 1 and sc is not None else df_name
        if in_extra:
            if col_name in reserved or col_name in used_extra:
                if sc is not None and f"{sc}.{df_name}" not in used_extra and f"{sc}.{df_name}" not in reserved:
                    col_name = f"{sc}.{df_name}"
                else:
                    col_name = f"{col_name}__source"
                    while col_name in used_extra or col_name in reserved:
                        col_name = f"{col_name}__source"
            used_extra.add(col_name)
        datum_col_by_key[dkey] = col_name
        datum_specs.append(
            {
                "source_scope": sc,
                "source_field": df_name,
                "owner_role": owner["attribute_role"],
                "owner_field": owner["source_field"],
                "dtype": d_dtype,
                "column": col_name,
                "in_extra": in_extra,
                "support_fact": owner["datum_support_fact"],
            }
        )
        catalog.append(
            {
                "provider_id": provider_id,
                "column": col_name,
                "source_field": df_name,
                "core_column": "elevation_datum",
                "in_extra": in_extra,
                "dtype": d_dtype,
                "source_unit": None,
                "datum": None,
                "datum_column": None,
                "source_scope": sc,
                "support_fact": owner["datum_support_fact"],
                "datum_support_fact": None,
                "description": None,
                "reference_url": None,
            }
        )

    for entry in catalog:
        owner_key = (entry["source_scope"], entry["source_field"])
        for spec in field_specs:
            if (spec["source_scope"], spec["source_field"]) == owner_key and spec["source_datum_field"] is not None:
                d_scope = cast("str | None", spec["source_scope"])
                entry["datum_column"] = datum_col_by_key[(d_scope, str(spec["source_datum_field"]))]
                break

    include_scopes = provider_id in _V3_PARTIAL_MULTISOURCE_PROVIDERS
    if include_scopes:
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

    plan_out: dict[str, object] = {
        "fields": field_specs,
        "datums": datum_specs,
        "include_scopes": include_scopes,
    }
    result = (catalog, plan_out)
    if stat_key is not None:
        _V3_CATALOG_CACHE[stat_key] = result
    return result


def read_v3_metadata_fields(provider_id: str, catalogue: object) -> pl.DataFrame:
    """Return the v4 field-guide DataFrame derived from a legacy v3 catalogue directory."""
    from rivretrieve._internal.station_metadata import metadata_fields_frame_from_catalog

    target = cast("Any", catalogue).joinpath("station_metadata.parquet")
    catalog, _ = _v3_provider_plan(provider_id, target)
    return metadata_fields_frame_from_catalog(catalog)


def read_v3_metadata_frame(
    provider_id: str,
    catalogue: object,
    selected_keys: pl.DataFrame,
    locations: pl.DataFrame,
    *,
    extra_columns: Sequence[str] = (),
) -> pl.DataFrame:
    """Project a legacy v3 station_metadata.parquet slice into the v4 core + extra schema."""
    from pathlib import Path

    from rivretrieve._internal.station_metadata import (
        AREA_UNIT_TO_KM2,
        CORE_METADATA_SCHEMA,
        LENGTH_UNIT_TO_M,
        SOURCE_SCOPES_COLUMN,
    )

    station_ids = selected_keys["station_id"].unique().sort().to_list()
    target = cast("Any", catalogue).joinpath("station_metadata.parquet")
    catalog, plan = _v3_provider_plan(provider_id, target)
    try:
        if isinstance(target, Path):
            if target.is_symlink():
                raise FatalContractError(f"Catalogue files cannot be symlinks: {target}")
            packaged = (
                pl.scan_parquet(target, low_memory=True)
                .filter(pl.col("station_id").is_in(station_ids))
                .collect(engine="streaming")
            )
        else:
            with target.open("rb") as stream:
                packaged = pl.read_parquet(stream, low_memory=True).filter(pl.col("station_id").is_in(station_ids))
    except FatalContractError:
        raise
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise FatalContractError(f"Unable to read station_metadata.parquet for {provider_id!r}") from exc
    validated = source_metadata_frame(selected_keys, packaged)
    exposed = validated.filter(pl.col("state") != "no_metadata")

    idx_by_station = {sid: i for i, sid in enumerate(station_ids)}
    n = len(station_ids)
    core_candidates: dict[str, list[set[object]]] = {
        "station_name": [set() for _ in range(n)],
        "water_body_name": [set() for _ in range(n)],
        "drainage_area_km2": [set() for _ in range(n)],
    }
    elev_entries: list[list[tuple[float | None, str | None]]] = [[] for _ in range(n)]
    extra_data: dict[str, list[object]] = {col: [None] * n for col in extra_columns}
    scopes_by_idx: list[set[str]] = [set() for _ in range(n)] if plan["include_scopes"] else []
    extra_set = set(extra_columns)

    field_specs = cast("list[dict[str, object]]", plan["fields"])
    datum_specs = cast("list[dict[str, object]]", plan["datums"])
    spec_by_key = {(s["attribute_role"], s["source_scope"], s["source_field"]): s for s in field_specs}
    datum_col_by_owner = {(d["owner_role"], d["source_scope"], d["owner_field"]): str(d["column"]) for d in datum_specs}

    for row in exposed.iter_rows(named=True):
        s_idx = idx_by_station[row["station_id"]]
        sc = row["source_scope"]
        if scopes_by_idx and sc is not None:
            scopes_by_idx[s_idx].add(str(sc))
        key = (row["attribute_role"], sc, row["source_field"])
        spec = spec_by_key[key]
        dtype_str = str(spec["source_dtype"])
        raw_val = row["source_value"]
        val = (
            None
            if raw_val is None
            else (_unquote_json_str(raw_val) if dtype_str == "String" else _scalar(raw_val, dtype_str))
        )
        col_name = str(spec["column"])
        if col_name in extra_set:
            extra_data[col_name][s_idx] = val
        d_col = datum_col_by_owner.get(key)
        if d_col is not None and d_col in extra_set:
            raw_d = row["source_datum"]
            d_dtype = str(row["source_datum_dtype"])
            extra_data[d_col][s_idx] = (
                None if raw_d is None else (raw_d if d_dtype == "String" else _scalar(raw_d, d_dtype))
            )

        cc = spec["core_column"]
        if cc in ("station_name", "water_body_name"):
            if isinstance(val, str) and val.strip():
                core_candidates[str(cc)][s_idx].add(val)
        elif cc == "drainage_area_km2":
            unit = row["source_unit"]
            factor = AREA_UNIT_TO_KM2.get(unit) if unit is not None else None
            if factor is not None:
                rule = cast("tuple[str | None, str, bool, str | None] | None", spec["rule"])
                if rule is not None:
                    suf, dec, strip_ws, th = rule
                    parsed = _v3_parse_float(
                        val,
                        factor,
                        inline_suffix=suf,
                        decimal_separator=dec,
                        strip_whitespace=strip_ws,
                        thousands_separator=th,
                    )
                else:
                    parsed = _v3_parse_float(val, factor)
                if parsed is not None:
                    core_candidates["drainage_area_km2"][s_idx].add(parsed)
        elif cc == "elevation_m":
            unit = row["source_unit"]
            factor = LENGTH_UNIT_TO_M.get(unit) if unit is not None else None
            parsed = None
            if factor is not None:
                rule = cast("tuple[str | None, str, bool, str | None] | None", spec["rule"])
                if rule is not None:
                    suf, dec, strip_ws, th = rule
                    parsed = _v3_parse_float(
                        val,
                        factor,
                        inline_suffix=suf,
                        decimal_separator=dec,
                        strip_whitespace=strip_ws,
                        thousands_separator=th,
                    )
                else:
                    parsed = _v3_parse_float(val, factor)
            datum_val = row["source_datum"]
            elev_entries[s_idx].append((parsed, datum_val))

    if SOURCE_SCOPES_COLUMN in extra_set:
        extra_data[SOURCE_SCOPES_COLUMN] = [sorted(s) for s in scopes_by_idx]

    station_names = [next(iter(s)) if len(s) == 1 else None for s in core_candidates["station_name"]]
    water_bodies = [next(iter(s)) if len(s) == 1 else None for s in core_candidates["water_body_name"]]
    drainage_areas = [next(iter(s)) if len(s) == 1 else None for s in core_candidates["drainage_area_km2"]]
    elevations: list[float | None] = [None] * n
    datums: list[str | None] = [None] * n
    for i, entries in enumerate(elev_entries):
        non_null = {e for e, _ in entries if e is not None}
        if len(non_null) == 1:
            resolved_e = next(iter(non_null))
            elevations[i] = resolved_e
            ds = {d for e, d in entries if e == resolved_e and d is not None}
            if len(ds) == 1:
                datums[i] = next(iter(ds))
        elif not non_null and entries:
            ds = {d for _, d in entries if d is not None}
            if len(ds) == 1:
                datums[i] = next(iter(ds))

    storage = pl.DataFrame(
        {
            "provider_id": [provider_id] * n,
            "station_id": station_ids,
            "station_name": station_names,
            "water_body_name": water_bodies,
            "drainage_area_km2": drainage_areas,
            "elevation_m": elevations,
            "elevation_datum": datums,
        },
        schema={
            "provider_id": pl.String,
            "station_id": pl.String,
            "station_name": pl.String,
            "water_body_name": pl.String,
            "drainage_area_km2": pl.Float64,
            "elevation_m": pl.Float64,
            "elevation_datum": pl.String,
        },
    )
    dtype_by_col = {str(entry["column"]): str(entry["dtype"]) for entry in catalog}
    extra_series = []
    for col in extra_columns:
        dt_name = dtype_by_col[col]
        dt = pl.List(pl.String) if dt_name == "List(String)" else _V3_POLARS_DTYPES[dt_name]
        extra_series.append(pl.Series(col, extra_data[col], dtype=dt))

    if locations.height:
        loc = (
            locations.select("provider_id", "station_id", "latitude", "longitude", "crs")
            .unique(subset=_KEYS, keep="last")
            .with_columns(
                pl.col("latitude").cast(pl.Float64),
                pl.col("longitude").cast(pl.Float64),
                pl.col("crs").cast(pl.String),
            )
        )
    else:
        loc = pl.DataFrame(
            schema={
                "provider_id": pl.String,
                "station_id": pl.String,
                "latitude": pl.Float64,
                "longitude": pl.Float64,
                "crs": pl.String,
            }
        )
    joined = (
        selected_keys.select(_KEYS)
        .unique()
        .sort(_KEYS)
        .join(storage, on=_KEYS, how="left", maintain_order="left")
        .join(loc, on=_KEYS, how="left", maintain_order="left")
    )
    result = joined.select(list(CORE_METADATA_SCHEMA.names()))
    if extra_series:
        extra_df = pl.DataFrame([pl.Series("station_id", station_ids, dtype=pl.String), *extra_series])
        result = result.join(extra_df, on="station_id", how="left", maintain_order="left")
    return result
