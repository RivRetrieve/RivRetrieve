"""Decode and parse Iceland IMO (``is_imo``) static Zarr v2, Blosc1-LZ4, and filter Parquet payloads."""

from __future__ import annotations

import io
import json
import math
import struct
from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

import polars as pl
import pyarrow as pa

from rivretrieve._internal.engine import Payload, RowsSchema, UnknownOriginFact
from rivretrieve._internal.issues import Issue
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError, build_rows_frame
from rivretrieve._internal.providers.is_imo.annotations import (
    IS_IMO_QUALITY_SCHEMA,
    build_quality_annotation_columns,
)
from rivretrieve._internal.providers.is_imo.series import (
    EXCLUDED_NON_RIVER_STATIONS,
    PROVIDER_ID,
    source_series,
    spec_for_product,
    validate_zarr_group_attrs,
)
from rivretrieve._internal.source_annotations import AnnotationBundle, ObservationAnnotationTable
from rivretrieve._internal.source_series import (
    InventoryCompleteness,
    InventorySnapshot,
    OutcomeStatus,
    ParsedSeries,
    RetrievalOutcome,
    SeriesScope,
    SeriesWindow,
    reuse_known_series,
    stable_id,
)

_LZ4_CODEC = pa.Codec("lz4_raw")

_BLOSC_HEADER_SIZE = 16
_BLOSC_VERSION_2 = 2
_BLOSC_FLAG_SHUFFLE = 0x01
_BLOSC_FLAG_MEMCPYED = 0x02
_BLOSC_FLAG_BITSHUFFLE = 0x04
_BLOSC_FLAG_DELTA = 0x08
_BLOSC_CODEC_MASK = 0xE0
_BLOSC_CODEC_LZ4 = 0x20

_HTML_PREFIXES = (b"<!doctype html", b"<html")

_FILTER_REQUIRED_COLUMNS = frozenset(
    {
        "station_no",
        "site_no",
        "external_web_visible",
        "stationparameter_name",
        "ts_shortname",
        "unit_symbol",
    }
)


@dataclass(frozen=True, slots=True)
class ZarrArrayMeta:
    """Validated Zarr v2 array metadata for an IMO ``time`` or ``data`` array."""

    shape: tuple[int, ...]
    chunks: tuple[int, ...]
    dtype: str
    order: str


@dataclass(frozen=True, slots=True)
class FilterLookupEntry:
    """Resolved public filter Parquet row for an uncatalogued ``(station_id, product_id)`` pair."""

    site_no: str
    unit_symbol: str | None


def _normalized_content_type(content_type: str | UnknownOriginFact | None) -> str:
    if not isinstance(content_type, str):
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def is_html_spa_fallback(content: bytes, content_type: str | UnknownOriginFact | None = None) -> bool:
    """Return whether a CloudFront response is an HTML SPA fallback rather than binary/JSON data."""
    if _normalized_content_type(content_type) == "text/html":
        return True
    head = content[:256].lstrip().lower()
    return any(head.startswith(prefix) for prefix in _HTML_PREFIXES)


def _reject_html_spa(content: bytes, content_type: str | UnknownOriginFact | None, *, label: str) -> None:
    if is_html_spa_fallback(content, content_type):
        raise UnsupportedSourceStructureError(
            f"IMO {label} returned CloudFront HTML SPA fallback instead of expected Zarr/Parquet payload"
        )


def decode_zarr_group_attrs(
    content: bytes,
    *,
    content_type: str | UnknownOriginFact | None = None,
) -> Mapping[str, object]:
    """Validate an IMO Zarr group ``.zattrs`` JSON response."""
    _reject_html_spa(content, content_type, label=".zattrs")
    try:
        decoded = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        raise UnsupportedSourceStructureError(f"Malformed IMO Zarr .zattrs JSON: {error}") from error
    if not isinstance(decoded, dict):
        raise UnsupportedSourceStructureError(f"IMO Zarr .zattrs must be a JSON object, got {type(decoded).__name__}")
    validate_zarr_group_attrs(decoded)
    return decoded


def decode_zarr_array_meta(
    content: bytes,
    *,
    content_type: str | UnknownOriginFact | None = None,
    expected_dtype: str,
    expected_ndim: int,
    expected_cols: int | None = None,
) -> ZarrArrayMeta:
    """Validate an IMO Zarr v2 ``.zarray`` metadata document."""
    _reject_html_spa(content, content_type, label=".zarray")
    try:
        doc = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        raise UnsupportedSourceStructureError(f"Malformed IMO Zarr .zarray JSON: {error}") from error
    if not isinstance(doc, dict):
        raise UnsupportedSourceStructureError(f"IMO Zarr .zarray must be a JSON object, got {type(doc).__name__}")

    if doc.get("zarr_format") != 2:
        raise UnsupportedSourceStructureError(
            f"IMO Zarr .zarray requires zarr_format=2, got {doc.get('zarr_format')!r}"
        )
    dtype = doc.get("dtype")
    if dtype != expected_dtype:
        raise UnsupportedSourceStructureError(f"IMO Zarr .zarray expected dtype {expected_dtype!r}, got {dtype!r}")
    order = doc.get("order")
    if order != "C":
        raise UnsupportedSourceStructureError(f"IMO Zarr .zarray requires C-order layout, got {order!r}")
    filters = doc.get("filters")
    if filters not in (None, []):
        raise UnsupportedSourceStructureError(f"IMO Zarr .zarray has unsupported filters: {filters!r}")

    compressor = doc.get("compressor")
    if not isinstance(compressor, dict) or compressor.get("id") != "blosc":
        raise UnsupportedSourceStructureError(f"IMO Zarr .zarray requires blosc compressor, got {compressor!r}")
    if compressor.get("cname") != "lz4":
        raise UnsupportedSourceStructureError(
            f"IMO Zarr .zarray requires blosc lz4 compressor, got {compressor.get('cname')!r}"
        )

    raw_shape = doc.get("shape")
    raw_chunks = doc.get("chunks")
    if (
        not isinstance(raw_shape, list)
        or len(raw_shape) != expected_ndim
        or any(isinstance(v, bool) or type(v) is not int or v < 0 for v in raw_shape)
    ):
        raise UnsupportedSourceStructureError(f"IMO Zarr .zarray has invalid shape: {raw_shape!r}")
    if (
        not isinstance(raw_chunks, list)
        or len(raw_chunks) != expected_ndim
        or any(isinstance(v, bool) or type(v) is not int or v <= 0 for v in raw_chunks)
    ):
        raise UnsupportedSourceStructureError(f"IMO Zarr .zarray has invalid chunks: {raw_chunks!r}")

    shape = tuple(int(v) for v in raw_shape)
    chunks = tuple(int(v) for v in raw_chunks)
    if expected_cols is not None and (shape[1] != expected_cols or chunks[1] != expected_cols):
        raise UnsupportedSourceStructureError(
            f"IMO Zarr data .zarray expected {expected_cols} columns, got shape={shape!r}, chunks={chunks!r}"
        )
    return ZarrArrayMeta(shape=shape, chunks=chunks, dtype=str(dtype), order=str(order))


def decode_blosc1_lz4(
    buf: bytes,
    *,
    expected_typesize: int,
    expected_nbytes: int,
    content_type: str | UnknownOriginFact | None = None,
) -> bytes:
    """Decode one Blosc1-LZ4 compressed Zarr v2 chunk without external Blosc dependencies."""
    _reject_html_spa(buf, content_type, label="Zarr chunk")
    if len(buf) < _BLOSC_HEADER_SIZE:
        raise UnsupportedSourceStructureError(f"IMO Blosc1 chunk too short ({len(buf)} bytes)")

    version, _versionlz, flags, typesize, nbytes, blocksize, cbytes = struct.unpack_from("<BBBBIII", buf, 0)
    if version != _BLOSC_VERSION_2:
        raise UnsupportedSourceStructureError(f"Unsupported Blosc1 format version {version}; expected 2")
    if typesize != expected_typesize:
        raise UnsupportedSourceStructureError(
            f"IMO Blosc1 typesize {typesize} contradicts expected {expected_typesize}"
        )
    if cbytes != len(buf):
        raise UnsupportedSourceStructureError(
            f"IMO Blosc1 cbytes header ({cbytes}) does not match payload size ({len(buf)})"
        )
    if nbytes != expected_nbytes:
        raise UnsupportedSourceStructureError(
            f"IMO Blosc1 nbytes ({nbytes}) contradicts expected chunk size ({expected_nbytes})"
        )
    if flags & (_BLOSC_FLAG_BITSHUFFLE | _BLOSC_FLAG_DELTA):
        raise UnsupportedSourceStructureError(f"Unsupported Blosc1 filter flags 0x{flags:02x}")

    if flags & _BLOSC_FLAG_MEMCPYED:
        if len(buf) < _BLOSC_HEADER_SIZE + nbytes:
            raise UnsupportedSourceStructureError("Truncated BLOSC_MEMCPYED chunk payload")
        return buf[_BLOSC_HEADER_SIZE : _BLOSC_HEADER_SIZE + nbytes]

    codec_bits = flags & _BLOSC_CODEC_MASK
    if codec_bits != _BLOSC_CODEC_LZ4:
        raise UnsupportedSourceStructureError(f"Unsupported Blosc1 codec flags 0x{flags:02x}; expected LZ4")
    if nbytes == 0:
        return b""
    if blocksize <= 0 or (blocksize % typesize) != 0:
        raise UnsupportedSourceStructureError(f"Invalid Blosc1 blocksize {blocksize} for typesize {typesize}")

    nblocks = (nbytes + blocksize - 1) // blocksize
    bstarts_end = _BLOSC_HEADER_SIZE + 4 * nblocks
    if len(buf) < bstarts_end:
        raise UnsupportedSourceStructureError("Truncated Blosc1 bstarts table")
    bstarts = struct.unpack_from(f"<{nblocks}i", buf, _BLOSC_HEADER_SIZE)

    shuffle = bool(flags & _BLOSC_FLAG_SHUFFLE)
    out = bytearray(nbytes)
    mv_buf = memoryview(buf)

    for bidx in range(nblocks):
        blen = min(blocksize, nbytes - bidx * blocksize)
        if (blen % typesize) != 0:
            raise UnsupportedSourceStructureError(f"Blosc1 block {bidx} length {blen} not divisible by {typesize}")
        pos = bstarts[bidx]
        if pos < bstarts_end or pos > len(buf):
            raise UnsupportedSourceStructureError(f"Blosc1 block {bidx} start offset {pos} out of bounds")

        if shuffle and blen == blocksize:
            raw_block = bytearray()
            sub_ulen = blen // typesize
            for stream_idx in range(typesize):
                raw_sub, pos = _read_blosc_stream(mv_buf, pos, sub_ulen, label=f"block {bidx} stream {stream_idx}")
                raw_block.extend(raw_sub)
            raw_block_view: bytes | bytearray | memoryview = raw_block
        else:
            raw_block_view, _ = _read_blosc_stream(mv_buf, pos, blen, label=f"block {bidx}")

        if len(raw_block_view) != blen:
            raise UnsupportedSourceStructureError(
                f"Blosc1 block {bidx} decoded {len(raw_block_view)} bytes; expected {blen}"
            )

        dst_start = bidx * blocksize
        if shuffle:
            n_elems = blen // typesize
            block_out = bytearray(blen)
            src_mv = memoryview(raw_block_view)
            for byte_lane in range(typesize):
                block_out[byte_lane::typesize] = src_mv[byte_lane * n_elems : (byte_lane + 1) * n_elems]
            out[dst_start : dst_start + blen] = block_out
        else:
            out[dst_start : dst_start + blen] = raw_block_view

    return bytes(out)


def _read_blosc_stream(mv_buf: memoryview, pos: int, expected_ulen: int, *, label: str) -> tuple[bytes, int]:
    if pos + 4 > len(mv_buf):
        raise UnsupportedSourceStructureError(f"Truncated Blosc1 stream header at {label}")
    (csize,) = struct.unpack_from("<i", mv_buf, pos)
    pos += 4
    if csize == 0:
        return b"\x00" * expected_ulen, pos
    if csize < 0:
        raw_len = -csize
        if raw_len != expected_ulen or pos + raw_len > len(mv_buf):
            raise UnsupportedSourceStructureError(f"Invalid uncompressed Blosc1 stream size {csize} at {label}")
        return bytes(mv_buf[pos : pos + raw_len]), pos + raw_len
    if pos + csize > len(mv_buf):
        raise UnsupportedSourceStructureError(f"Truncated Blosc1 stream payload at {label}")
    chunk_bytes = bytes(mv_buf[pos : pos + csize])
    pos += csize
    if csize == expected_ulen:
        return chunk_bytes, pos
    try:
        decompressed = _LZ4_CODEC.decompress(chunk_bytes, expected_ulen)
    except Exception as error:
        raise UnsupportedSourceStructureError(f"Corrupt Blosc1-LZ4 stream at {label}: {error}") from error
    if len(decompressed) != expected_ulen:
        raise UnsupportedSourceStructureError(
            f"Blosc1-LZ4 stream at {label} expanded to {len(decompressed)} bytes; expected {expected_ulen}"
        )
    return decompressed, pos


def decode_time_chunk(
    buf: bytes,
    *,
    chunk_rows: int,
    valid_rows: int,
    content_type: str | UnknownOriginFact | None = None,
) -> array[int]:
    """Decode one ``time/{i}`` Zarr v2 chunk into strictly increasing UTC epoch seconds."""
    if valid_rows <= 0 or valid_rows > chunk_rows:
        raise UnsupportedSourceStructureError(
            f"Invalid IMO Zarr chunk valid_rows={valid_rows} (chunk_rows={chunk_rows})"
        )
    raw = decode_blosc1_lz4(
        buf,
        expected_typesize=8,
        expected_nbytes=chunk_rows * 8,
        content_type=content_type,
    )
    arr: array[int] = array("q")
    arr.frombytes(raw[: valid_rows * 8])
    if len(arr) > 1:
        prev = arr[0]
        for idx in range(1, len(arr)):
            cur = arr[idx]
            if cur <= prev:
                raise UnsupportedSourceStructureError(
                    f"IMO Zarr time chunk is not strictly monotonic ascending at row {idx}: {prev} -> {cur}"
                )
            prev = cur
    return arr


def decode_data_chunk(
    buf: bytes,
    *,
    chunk_rows: int,
    valid_rows: int,
    content_type: str | UnknownOriginFact | None = None,
) -> array[float]:
    """Decode one ``data/{i}.0`` Zarr v2 chunk into flat ``[val0, qual0, val1, qual1, ...]`` doubles."""
    if valid_rows <= 0 or valid_rows > chunk_rows:
        raise UnsupportedSourceStructureError(
            f"Invalid IMO Zarr chunk valid_rows={valid_rows} (chunk_rows={chunk_rows})"
        )
    raw = decode_blosc1_lz4(
        buf,
        expected_typesize=8,
        expected_nbytes=chunk_rows * 2 * 8,
        content_type=content_type,
    )
    arr: array[float] = array("d")
    arr.frombytes(raw[: valid_rows * 2 * 8])
    return arr


def decode_filter_parquet(
    content: bytes,
    *,
    content_type: str | UnknownOriginFact | None = None,
) -> dict[tuple[str, str, str], FilterLookupEntry]:
    """Decode a live IMO filter Parquet into public ``(station_no, param, ts_shortname) -> FilterLookupEntry``."""
    _reject_html_spa(content, content_type, label="filter Parquet")
    try:
        df = pl.read_parquet(io.BytesIO(content))
    except Exception as error:
        raise UnsupportedSourceStructureError(f"Malformed IMO filter Parquet payload: {error}") from error
    missing = sorted(_FILTER_REQUIRED_COLUMNS - set(df.columns))
    if missing:
        raise UnsupportedSourceStructureError(f"IMO filter Parquet missing required columns: {', '.join(missing)}")

    entries: dict[tuple[str, str, str], FilterLookupEntry] = {}
    pub = df.filter(pl.col("external_web_visible") == True)  # noqa: E712
    for station_no, site_no, param, shortname, unit_symbol in pub.select(
        "station_no",
        "site_no",
        "stationparameter_name",
        "ts_shortname",
        "unit_symbol",
    ).iter_rows():
        if not isinstance(station_no, str) or not station_no.strip():
            continue
        if station_no in EXCLUDED_NON_RIVER_STATIONS:
            continue
        if not isinstance(site_no, str) or not site_no.strip() or not site_no.isascii():
            raise UnsupportedSourceStructureError(
                f"IMO filter Parquet station {station_no!r} has invalid site_no: {site_no!r}"
            )
        if not isinstance(param, str) or not isinstance(shortname, str):
            raise UnsupportedSourceStructureError(
                f"IMO filter Parquet station {station_no!r} has non-string parameter/shortname"
            )
        key = (station_no, param, shortname)
        if key in entries:
            raise UnsupportedSourceStructureError(f"IMO filter Parquet contains duplicate public entry {key!r}")
        unit_str = unit_symbol if isinstance(unit_symbol, str) else None
        entries[key] = FilterLookupEntry(site_no=site_no, unit_symbol=unit_str)
    return entries


def _retrieved_at(payload: Payload) -> datetime | None:
    return payload.origin.retrieved_at if isinstance(payload.origin.retrieved_at, datetime) else None


def _default_scope(payload: Payload, station_id: str, product_id: ProductId) -> SeriesScope:
    return payload.scope or SeriesScope(
        provider_ids=(str(PROVIDER_ID),),
        station_ids=(station_id,),
        product_ids=(str(product_id),),
    )


def parse_zarr_chunk(
    payload: Payload,
    *,
    station_id: str,
    product_id: ProductId,
    times: array[int],
    data_values: array[float],
    req_start_epoch: int,
    req_end_epoch: int,
    window: SeriesWindow,
    emit_outcome: bool = False,
) -> ParsedSeries:
    """Clip one decoded ``(time, data)`` Zarr chunk to ``[req_start_epoch, req_end_epoch]`` and build ``ParsedSeries``."""
    n_rows = len(times)
    if len(data_values) != n_rows * 2:
        raise UnsupportedSourceStructureError(
            f"IMO Zarr data chunk length ({len(data_values) // 2}) disagrees with time chunk length ({n_rows})"
        )

    spec = spec_for_product(str(product_id))
    definition = reuse_known_series(
        source_series(station_id, product_id),
        payload.known_series,
    )
    facts = definition.facts[0]
    scope = _default_scope(payload, station_id, product_id)
    retrieved = _retrieved_at(payload)

    lo = bisect_left(times, req_start_epoch)
    hi = bisect_right(times, req_end_epoch)
    if lo >= hi:
        outcomes: tuple[RetrievalOutcome, ...] = ()
        inventories: tuple[InventorySnapshot, ...] = ()
        if emit_outcome:
            outcome = RetrievalOutcome(
                outcome_id=stable_id(
                    payload.acquisition_id, station_id, str(product_id), definition.series_id, "empty"
                ),
                series_id=definition.series_id,
                station_id=station_id,
                product_id=str(product_id),
                window=window,
                status=OutcomeStatus.EMPTY,
                facts_ids=(facts.facts_id,),
                retrieved_at=retrieved,
                calls=(payload.acquisition_id,),
            )
            inventory = InventorySnapshot(
                snapshot_id=stable_id(payload.acquisition_id, station_id, str(product_id), "empty-inventory"),
                scope=scope,
                members=(definition.series_id,),
                member_facts=((definition.series_id, (facts.facts_id,)),),
                completeness=InventoryCompleteness.COMPLETE,
                access=f"IMO WISKI Web X Zarr {spec.native_id}",
                origin="response",
                acquired_at=retrieved,
                window=window,
                evidence=(f"source-call:{payload.acquisition_id}",),
            )
            outcomes = (outcome,)
            inventories = (inventory,)
        return ParsedSeries(
            rows=pl.DataFrame(schema=RowsSchema.polars_schema),
            series=(definition,),
            inventories=inventories,
            outcomes=outcomes,
            issues=(),
            annotations=AnnotationBundle.empty(),
        )

    slice_len = hi - lo
    slot_epochs = times[lo:hi]
    raw_quals: list[float] = []
    has_nan_val = False
    for idx in range(lo, hi):
        val = data_values[2 * idx]
        qual = data_values[2 * idx + 1]
        if math.isinf(val):
            raise UnsupportedSourceStructureError(
                f"IMO Zarr data value must be finite or NaN, got {val!r} at chunk row {idx}"
            )
        if math.isnan(val):
            has_nan_val = True
        raw_quals.append(qual)

    ann_cols = build_quality_annotation_columns(raw_quals)
    slot_times_series = (pl.Series("time", slot_epochs, dtype=pl.Int64) * 1_000_000).cast(pl.Datetime("us"))

    if not has_nan_val:
        meas_vals = [data_values[2 * idx] for idx in range(lo, hi)]
        rows_df = build_rows_frame(
            station_id=station_id,
            product_id=str(product_id),
            times=slot_times_series,
            values=meas_vals,
            time_zone="+00:00",
            series_id=definition.series_id,
            facts_id=facts.facts_id,
            source_unit=spec.source_unit,
        )
        obs_table = ObservationAnnotationTable.from_measured_rows(
            schema=IS_IMO_QUALITY_SCHEMA,
            rows=rows_df,
            columns=ann_cols.columns,
        )
    else:
        meas_epochs: list[int] = []
        meas_vals = []
        measured_flags: list[bool] = []
        measurement_indices: list[int | None] = []
        for rel_idx in range(slice_len):
            val = data_values[2 * (lo + rel_idx)]
            if math.isnan(val):
                measured_flags.append(False)
                measurement_indices.append(None)
            else:
                measurement_indices.append(len(meas_epochs))
                meas_epochs.append(slot_epochs[rel_idx])
                meas_vals.append(val)
                measured_flags.append(True)

        meas_times_series = (pl.Series("time", meas_epochs, dtype=pl.Int64) * 1_000_000).cast(pl.Datetime("us"))
        rows_df = build_rows_frame(
            station_id=station_id,
            product_id=str(product_id),
            times=meas_times_series,
            values=meas_vals,
            time_zone="+00:00",
            series_id=definition.series_id,
            facts_id=facts.facts_id,
            source_unit=spec.source_unit,
        )
        obs_table = ObservationAnnotationTable.from_slot_rows(
            schema=IS_IMO_QUALITY_SCHEMA,
            series_id=definition.series_id,
            facts_id=facts.facts_id,
            station_id=station_id,
            product_id=str(product_id),
            times=slot_times_series,
            time_zone="+00:00",
            measured=pl.Series("measured", measured_flags, dtype=pl.Boolean),
            measurement_indices=measurement_indices,
            columns=ann_cols.columns,
        )

    annotations = AnnotationBundle(observation_tables={IS_IMO_QUALITY_SCHEMA.schema_id: obs_table})

    outcomes = ()
    inventories = ()
    if emit_outcome:
        status = OutcomeStatus.SUCCESS if rows_df.height > 0 else OutcomeStatus.EMPTY
        outcome = RetrievalOutcome(
            outcome_id=stable_id(
                payload.acquisition_id, station_id, str(product_id), definition.series_id, status.value
            ),
            series_id=definition.series_id,
            station_id=station_id,
            product_id=str(product_id),
            window=window,
            status=status,
            facts_ids=(facts.facts_id,),
            retrieved_at=retrieved,
            calls=(payload.acquisition_id,),
        )
        inventory = InventorySnapshot(
            snapshot_id=stable_id(payload.acquisition_id, station_id, str(product_id), f"{status.value}-inventory"),
            scope=scope,
            members=(definition.series_id,),
            member_facts=((definition.series_id, (facts.facts_id,)),),
            completeness=InventoryCompleteness.COMPLETE,
            access=f"IMO WISKI Web X Zarr {spec.native_id}",
            origin="response",
            acquired_at=retrieved,
            window=window,
            evidence=(f"source-call:{payload.acquisition_id}",),
        )
        outcomes = (outcome,)
        inventories = (inventory,)

    return ParsedSeries(
        rows=rows_df,
        series=(definition,),
        inventories=inventories,
        outcomes=outcomes,
        issues=(),
        annotations=annotations,
    )


def failed_zarr_parsed_series(
    payload: Payload,
    *,
    station_id: str,
    product_id: ProductId,
    window: SeriesWindow,
    reason: str,
    call_refs: tuple[str, ...] = (),
) -> ParsedSeries:
    """Build an authoritative ``FAILED`` ``ParsedSeries`` with a ``source.unsupported_structure`` issue."""
    definition = reuse_known_series(
        source_series(station_id, product_id),
        payload.known_series,
    )
    facts = definition.facts[0]
    scope = _default_scope(payload, station_id, product_id)
    retrieved = _retrieved_at(payload)
    calls = call_refs or (payload.acquisition_id,)
    outcome = RetrievalOutcome(
        outcome_id=stable_id(payload.acquisition_id, station_id, str(product_id), definition.series_id, "failed"),
        series_id=definition.series_id,
        station_id=station_id,
        product_id=str(product_id),
        window=window,
        status=OutcomeStatus.FAILED,
        facts_ids=(facts.facts_id,),
        reason=reason,
        retrieved_at=retrieved,
        calls=calls,
    )
    inventory = InventorySnapshot(
        snapshot_id=stable_id(payload.acquisition_id, station_id, str(product_id), "failed-inventory"),
        scope=scope,
        members=(definition.series_id,),
        member_facts=((definition.series_id, (facts.facts_id,)),),
        completeness=InventoryCompleteness.INCOMPLETE,
        access=f"IMO WISKI Web X Zarr {spec_for_product(str(product_id)).native_id}",
        origin="response",
        acquired_at=retrieved,
        window=window,
        evidence=(f"source-call:{payload.acquisition_id}",),
        reason=reason,
    )
    issue = Issue(
        severity="error",
        code="source.unsupported_structure",
        message=reason,
        details={
            "station_id": station_id,
            "product_id": str(product_id),
            "series_id": definition.series_id,
            "outcome_id": outcome.outcome_id,
        },
        provider_id=PROVIDER_ID,
    )
    return ParsedSeries(
        rows=pl.DataFrame(schema=RowsSchema.polars_schema),
        series=(definition,),
        inventories=(inventory,),
        outcomes=(outcome,),
        issues=(issue,),
        annotations=AnnotationBundle.empty(),
    )


__all__ = [
    "FilterLookupEntry",
    "ZarrArrayMeta",
    "decode_blosc1_lz4",
    "decode_data_chunk",
    "decode_filter_parquet",
    "decode_time_chunk",
    "decode_zarr_array_meta",
    "decode_zarr_group_attrs",
    "failed_zarr_parsed_series",
    "is_html_spa_fallback",
    "parse_zarr_chunk",
]
