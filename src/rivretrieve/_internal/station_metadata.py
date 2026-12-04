"""Pure projections of source-supported station attributes and canonical geometry."""

from __future__ import annotations

import json
import math
import re
from typing import cast

import polars as pl

from rivretrieve._internal.issues import FatalContractError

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


# Only these source fields have reviewed inline-unit summary presentation.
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
    """Return unchanged numeric text only when the whole string has the given suffix.

    Decimal signs, leading spaces and grouped thousands remain unchanged.
    Only horizontal spaces separating or following the suffix are removed.
    Qualified text, placeholders and non-string scalars do not match.
    """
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


def _summary_quantity_value(item: dict) -> str | None:
    return _summary_quantity_value_fields(
        item["provider_id"],
        item["attribute_role"],
        item["source_scope"],
        item["source_field"],
        item["source_value"],
        item["source_dtype"],
        item["source_unit"],
    )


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
    """Name a projection fact without changing its native field or source scope."""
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
    """Validate the packaged projection and select each gauge's attributes once."""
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
    """Transform summary quantity JSON strings in Polars with exact fallback on escaped strings."""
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
    # Check escaped rows matching any special rule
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
    """Summarise validated source rows with aligned lists ordered by native field."""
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
