"""Test-first unit and planner tests for Iceland IMO (``is_imo``) retrieval behavior."""

from __future__ import annotations

import struct
from array import array
from datetime import UTC, datetime, timedelta

import polars as pl
import pyarrow as pa
import pytest

from rivretrieve._internal.engine import (
    Payload,
    SourceCallOrigin,
    SourceCoordinates,
    StopConvention,
    Unit,
    UnknownTemporalSupport,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    ZoneValue,
    _make_fetch_window,
)
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.provider_series import UnsupportedSourceStructureError
from rivretrieve._internal.source_series import OutcomeStatus, SeriesWindow, TimeAxis
from rivretrieve._internal.transport import TransportRequest, TransportResponse

_LZ4 = pa.Codec("lz4_raw")


def _shuffle_bytes(raw: bytes, typesize: int) -> bytes:
    n_elems = len(raw) // typesize
    out = bytearray(len(raw))
    mv = memoryview(raw)
    for b in range(typesize):
        out[b * n_elems : (b + 1) * n_elems] = mv[b::typesize]
    return bytes(out)


def _encode_blosc1_lz4(
    raw: bytes,
    *,
    typesize: int = 8,
    blocksize: int = 1024,
    reverse_bstarts: bool = False,
    memcpyed: bool = False,
    zero_first_stream: bool = False,
    raw_negative_first_stream: bool = False,
) -> bytes:
    """Build an independent Blosc1-LZ4 wire frame matching IMO Zarr v2 chunks."""
    nbytes = len(raw)
    if memcpyed:
        flags = 0x20 | 0x02  # LZ4 + BLOSC_MEMCPYED
        header = struct.pack("<BBBBIII", 2, 1, flags, typesize, nbytes, blocksize, 16 + nbytes)
        return header + raw

    flags = 0x21  # LZ4 (0x20) + byte shuffle (0x01)
    nblocks = (nbytes + blocksize - 1) // blocksize if nbytes else 0
    order = list(range(nblocks))
    if reverse_bstarts:
        order.reverse()

    encoded_blocks: dict[int, bytes] = {}
    for bidx in range(nblocks):
        block = raw[bidx * blocksize : (bidx + 1) * blocksize]
        blen = len(block)
        shuffled = _shuffle_bytes(block, typesize)
        if blen == blocksize:
            sub_ulen = blen // typesize
            parts: list[bytes] = []
            for s in range(typesize):
                sub = shuffled[s * sub_ulen : (s + 1) * sub_ulen]
                if bidx == 0 and s == 0 and zero_first_stream:
                    parts.append(struct.pack("<i", 0))
                elif bidx == 0 and s == 0 and raw_negative_first_stream:
                    parts.append(struct.pack("<i", -len(sub)) + sub)
                else:
                    comp = _LZ4.compress(sub)
                    if len(comp) >= sub_ulen:
                        parts.append(struct.pack("<i", sub_ulen) + sub)
                    else:
                        parts.append(struct.pack("<i", len(comp)) + comp)
            encoded_blocks[bidx] = b"".join(parts)
        else:
            comp = _LZ4.compress(shuffled)
            if len(comp) >= blen:
                encoded_blocks[bidx] = struct.pack("<i", blen) + shuffled
            else:
                encoded_blocks[bidx] = struct.pack("<i", len(comp)) + comp

    bstarts = [0] * nblocks
    cursor = 16 + 4 * nblocks
    body = bytearray()
    for bidx in order:
        bstarts[bidx] = cursor
        chunk = encoded_blocks[bidx]
        body.extend(chunk)
        cursor += len(chunk)

    header = struct.pack("<BBBBIII", 2, 1, flags, typesize, nbytes, blocksize, cursor)
    bstarts_bytes = struct.pack(f"<{nblocks}i", *bstarts) if nblocks else b""
    return header + bstarts_bytes + bytes(body)


def test_config_and_window_declarations_all_11_products() -> None:
    from rivretrieve._internal.providers.is_imo.config import (
        IsImoZarrCoordinates,
        config,
        window_declarations,
    )

    cfg = config()
    assert cfg.zone == ZoneValue("+00:00")
    assert len(cfg.products) == 11

    wds = window_declarations()
    assert set(wds.products.keys()) == set(cfg.products.keys())

    assert cfg.products[ProductId("Q_U_FULL_STATION")].unit is Unit.M3_S
    assert cfg.products[ProductId("W_U_FULL_STATION")].unit is Unit.M
    assert cfg.products[ProductId("W_L_SK")].unit is Unit.CM
    assert cfg.products[ProductId("W_L_LB_S1")].unit is Unit.CM
    assert cfg.products[ProductId("TWATER_L")].unit is Unit.DEG_C

    for pid, pcfg in cfg.products.items():
        assert isinstance(pcfg.coordinates.value, IsImoZarrCoordinates)
        assert pcfg.coordinates.value.product_id == str(pid)
        assert isinstance(pcfg.semantics, UnknownTemporalSupport)

        wd = wds.products[pid]
        assert wd.granularity == WindowGranularity("iso-instant")
        assert wd.rendering is WindowRenderingVocabulary.ISO_INSTANT
        assert wd.stop_convention is StopConvention.INCLUSIVE
        assert wd.fetch_padding == timedelta(0)


def test_blosc1_lz4_decoder_handles_splits_out_of_order_bstarts_partial_and_memcpy() -> None:
    from rivretrieve._internal.providers.is_imo.parse import (
        decode_blosc1_lz4,
        decode_data_chunk,
        decode_time_chunk,
    )

    # 300 int64 timestamps = 2400 bytes -> with blocksize=1024, two full split blocks + 352-byte trailing block
    chunk_rows = 300
    valid_rows = 210
    times_in = [1_700_000_000 + i * 60 for i in range(valid_rows)] + [0] * (chunk_rows - valid_rows)
    raw_t = struct.pack(f"<{chunk_rows}q", *times_in)

    # Normal + out-of-order bstarts + partial trailing block
    blob_ooo = _encode_blosc1_lz4(raw_t, typesize=8, blocksize=1024, reverse_bstarts=True)
    assert decode_blosc1_lz4(blob_ooo, expected_typesize=8, expected_nbytes=len(raw_t)) == raw_t
    decoded_times = decode_time_chunk(blob_ooo, chunk_rows=chunk_rows, valid_rows=valid_rows)
    assert list(decoded_times) == times_in[:valid_rows]

    # BLOSC_MEMCPYED frame
    blob_mc = _encode_blosc1_lz4(raw_t, typesize=8, blocksize=1024, memcpyed=True)
    assert decode_blosc1_lz4(blob_mc, expected_typesize=8, expected_nbytes=len(raw_t)) == raw_t

    # Zero-filled stream (csize == 0) and incompressible negative csize (< 0)
    raw_zero = b"\x00" * 1024
    blob_zero = _encode_blosc1_lz4(raw_zero, typesize=8, blocksize=1024, zero_first_stream=True)
    assert decode_blosc1_lz4(blob_zero, expected_typesize=8, expected_nbytes=1024) == raw_zero

    blob_neg = _encode_blosc1_lz4(raw_t, typesize=8, blocksize=1024, raw_negative_first_stream=True)
    assert decode_blosc1_lz4(blob_neg, expected_typesize=8, expected_nbytes=len(raw_t)) == raw_t

    # Data chunk [chunk_rows, 2] with trailing fill_value padding truncated to valid_rows
    flat_data = []
    for i in range(valid_rows):
        flat_data.extend([10.5 + i * 0.25, 40.0])
    flat_data.extend([0.0, 0.0] * (chunk_rows - valid_rows))
    raw_d = struct.pack(f"<{chunk_rows * 2}d", *flat_data)
    blob_d = _encode_blosc1_lz4(raw_d, typesize=8, blocksize=1024, reverse_bstarts=True)
    decoded_data = decode_data_chunk(blob_d, chunk_rows=chunk_rows, valid_rows=valid_rows)
    assert len(decoded_data) == valid_rows * 2
    assert decoded_data[0] == 10.5
    assert decoded_data[1] == 40.0


def test_blosc1_lz4_and_zarr_metadata_reject_corruption_and_spa_html() -> None:
    from rivretrieve._internal.providers.is_imo.parse import (
        decode_blosc1_lz4,
        decode_time_chunk,
        decode_zarr_array_meta,
        decode_zarr_group_attrs,
    )

    # CloudFront HTTP 200 text/html SPA fallback rejected everywhere
    html = b"<!doctype html><html><body>WISKI Web</body></html>"
    with pytest.raises(UnsupportedSourceStructureError, match="HTML"):
        decode_zarr_group_attrs(html, content_type="text/html")
    with pytest.raises(UnsupportedSourceStructureError, match="HTML"):
        decode_zarr_array_meta(html, content_type="text/html; charset=utf-8", expected_dtype="<i8", expected_ndim=1)
    with pytest.raises(UnsupportedSourceStructureError, match="HTML"):
        decode_blosc1_lz4(html, expected_typesize=8, expected_nbytes=16, content_type="text/html")

    # Wrong Blosc version / non-LZ4 codec / truncated cbytes / wrong nbytes
    bad_ver = struct.pack("<BBBBIII", 1, 1, 0x21, 8, 16, 16, 16)
    with pytest.raises(UnsupportedSourceStructureError):
        decode_blosc1_lz4(bad_ver, expected_typesize=8, expected_nbytes=16)

    bad_codec = struct.pack("<BBBBIII", 2, 1, 0x61, 8, 16, 16, 16)  # zlib
    with pytest.raises(UnsupportedSourceStructureError):
        decode_blosc1_lz4(bad_codec, expected_typesize=8, expected_nbytes=16)

    raw = struct.pack("<4q", 100, 200, 150, 300)  # non-monotonic!
    blob_nonmono = _encode_blosc1_lz4(raw, typesize=8, blocksize=32)
    with pytest.raises(UnsupportedSourceStructureError, match="monotonic"):
        decode_time_chunk(blob_nonmono, chunk_rows=4, valid_rows=4)

    # Valid empty shape=[0] zarray vs invalid dtype/compressor
    empty_t = (
        b'{"chunks":[250000],"compressor":{"blocksize":0,"clevel":5,"cname":"lz4","id":"blosc","shuffle":1},'
        b'"dtype":"<i8","fill_value":0,"filters":null,"order":"C","shape":[0],"zarr_format":2}'
    )
    meta = decode_zarr_array_meta(empty_t, content_type="binary/octet-stream", expected_dtype="<i8", expected_ndim=1)
    assert meta.shape == (0,)
    assert meta.chunks == (250000,)

    bad_comp = empty_t.replace(b'"lz4"', b'"zstd"')
    with pytest.raises(UnsupportedSourceStructureError, match="lz4"):
        decode_zarr_array_meta(bad_comp, content_type="binary/octet-stream", expected_dtype="<i8", expected_ndim=1)


def test_zarr_meta_rejects_oversized_chunks() -> None:
    from rivretrieve._internal.providers.is_imo.parse import decode_zarr_array_meta

    oversized_time = (
        b'{"chunks":[250000000],"compressor":{"blocksize":0,"clevel":5,"cname":"lz4","id":"blosc","shuffle":1},'
        b'"dtype":"<i8","fill_value":0,"filters":null,"order":"C","shape":[250000000],"zarr_format":2}'
    )
    with pytest.raises(UnsupportedSourceStructureError, match="chunks"):
        decode_zarr_array_meta(
            oversized_time, content_type="binary/octet-stream", expected_dtype="<i8", expected_ndim=1
        )

    oversized_data = (
        b'{"chunks":[250000000,2],"compressor":{"blocksize":0,"clevel":5,"cname":"lz4","id":"blosc","shuffle":1},'
        b'"dtype":"<f8","fill_value":0.0,"filters":null,"order":"C","shape":[250000000,2],"zarr_format":2}'
    )
    with pytest.raises(UnsupportedSourceStructureError, match="chunks"):
        decode_zarr_array_meta(
            oversized_data,
            content_type="binary/octet-stream",
            expected_dtype="<f8",
            expected_ndim=2,
            expected_cols=2,
        )


def test_blosc1_rejects_oversized_nbytes_decompression_bomb() -> None:
    from rivretrieve._internal.providers.is_imo.parse import decode_blosc1_lz4

    bomb_nbytes = 64 * 1024 * 1024 + 8
    bomb_payload = (
        struct.pack("<BBBBIII", 2, 1, 0x20, 8, bomb_nbytes, bomb_nbytes, 24)
        + struct.pack("<i", 20)
        + struct.pack("<i", 0)
    )
    with pytest.raises(UnsupportedSourceStructureError, match="nbytes"):
        decode_blosc1_lz4(bomb_payload, expected_typesize=8, expected_nbytes=bomb_nbytes)


@pytest.mark.parametrize(
    "bad_epochs",
    [
        [10**14],
        [10**14, 10**14 + 60],
        [10**15],
        [-(10**14)],
        [-(10**14), -(10**14) + 60],
        [-62_135_596_801],
        [253_402_300_800],
    ],
)
def test_decode_time_chunk_rejects_out_of_range_epoch_seconds(bad_epochs: list[int]) -> None:
    from rivretrieve._internal.providers.is_imo.parse import decode_time_chunk

    raw = struct.pack(f"<{len(bad_epochs)}q", *bad_epochs)
    blob = _encode_blosc1_lz4(raw, typesize=8, blocksize=len(raw))
    with pytest.raises(UnsupportedSourceStructureError, match="epoch"):
        decode_time_chunk(blob, chunk_rows=len(bad_epochs), valid_rows=len(bad_epochs))


def test_parse_zarr_chunk_measured_and_nan_unmeasured_slot_preservation() -> None:
    from rivretrieve._internal.providers.is_imo.config import IsImoZarrCoordinates
    from rivretrieve._internal.providers.is_imo.parse import parse_zarr_chunk

    t0 = int(datetime(2026, 12, 1, 8, 50, tzinfo=UTC).timestamp())
    t1 = int(datetime(2026, 12, 1, 8, 52, 30, tzinfo=UTC).timestamp())
    t2 = int(datetime(2026, 12, 1, 8, 55, tzinfo=UTC).timestamp())
    t3 = int(datetime(2026, 12, 1, 9, 5, tzinfo=UTC).timestamp())  # outside window

    fw = _make_fetch_window(
        WindowEndpoint.from_datetime(datetime(2026, 12, 1, 8, 50, 0)),
        WindowEndpoint.from_datetime(datetime(2026, 12, 1, 9, 0, 0)),
    )
    payload = Payload(
        source_coordinates=SourceCoordinates(IsImoZarrCoordinates("W_L_LB_S1")),
        station_products=(("V414", ProductId("W_L_LB_S1")),),
        fetch_window=fw,
        content=b"",
        origin=SourceCallOrigin.from_response(
            TransportResponse(
                content=b"",
                status_code=200,
                retrieved_at=datetime(2026, 12, 19, 20, 0, tzinfo=UTC),
                content_type="binary/octet-stream",
                url="https://vedurstofa.wiskiweb.kisters.cloud/internet/timeseries/vhm414/V414/W/Cmd_L_LB_S1/data/28.0",
                request_parameters={},
            )
        ),
        prerequisite_calls=(),
    )
    window = SeriesWindow(
        start=datetime(2026, 12, 1, 8, 50, 0),
        end=datetime(2026, 12, 1, 9, 0, 0),
        axis=TimeAxis.NATIVE,
    )

    # Real V414 chunk 28 pattern: finite 200.0 + IEEE NaN with unmapped quality 255.0 + finite 254.0 (errorValue)
    parsed = parse_zarr_chunk(
        payload,
        station_id="V414",
        product_id=ProductId("W_L_LB_S1"),
        times=array("q", [t0, t1, t2, t3]),
        data_values=array("d", [101.5, 200.0, float("nan"), 255.0, 102.0, 254.0, 105.0, 200.0]),
        req_start_epoch=t0,
        req_end_epoch=int(datetime(2026, 12, 1, 9, 0, tzinfo=UTC).timestamp()),
        window=window,
        emit_outcome=True,
    )

    # Measured rows exclude NaN and out-of-window t3, preserving raw cm values
    assert parsed.rows.height == 2
    assert parsed.rows["value"].to_list() == [101.5, 102.0]
    assert parsed.rows["source_unit"].to_list() == ["cm", "cm"]

    # Annotation table uses slot rows so the NaN timestamp + quality_key=255 is preserved verbatim!
    ann = parsed.annotations.observation_tables["is_imo.quality"]
    assert ann.rows.height == 3
    assert ann.rows["measured"].to_list() == [True, False, True]
    assert ann.rows["quality_key"].to_list() == [200, 255, 254]
    assert ann.rows["quality_code"].to_list() == ["Unchecked", None, "errorValue"]
    assert len(parsed.outcomes) == 1
    assert parsed.outcomes[0].status is OutcomeStatus.SUCCESS

    # +Inf in value column raises UnsupportedSourceStructureError
    with pytest.raises(UnsupportedSourceStructureError, match="finite"):
        parse_zarr_chunk(
            payload,
            station_id="V414",
            product_id=ProductId("W_L_LB_S1"),
            times=array("q", [t0]),
            data_values=array("d", [float("inf"), 200.0]),
            req_start_epoch=t0,
            req_end_epoch=t2,
            window=window,
            emit_outcome=True,
        )


# ---------------------------------------------------------------------------
# Increment 4: IsImoRequestPlanner & BatchPaginationSpec binary-search tests
# ---------------------------------------------------------------------------


class _FakeTransport:
    """Deterministic in-memory Transport recording every GET URL in call order."""

    def __init__(
        self,
        routes: dict[str, tuple[bytes, str] | Exception],
        *,
        fail_on: set[str] | None = None,
    ) -> None:
        self._routes = routes
        self._fail_on = fail_on or set()
        self.requested_urls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        from rivretrieve._internal.transport import TransportFailure, TransportFailureCategory, TransportFailureReason

        self.requested_urls.append(request.url)
        if request.url in self._fail_on:
            raise TransportFailure(
                request,
                TransportFailureReason.RETRY_EXHAUSTED,
                0,
                category=TransportFailureCategory.TIMEOUT,
            )
        entry = self._routes.get(request.url)
        if entry is None:
            # Mirror CloudFront SPA fallback for any missing path!
            return TransportResponse(
                content=b"<!doctype html><html><body>WISKI Web SPA</body></html>",
                status_code=200,
                retrieved_at=datetime(2026, 12, 19, 20, 0, tzinfo=UTC),
                content_type="text/html",
                url=request.url,
                request_parameters={},
            )
        if isinstance(entry, Exception):
            raise entry
        body, ctype = entry
        return TransportResponse(
            content=body,
            status_code=200,
            retrieved_at=datetime(2026, 12, 19, 20, 0, tzinfo=UTC),
            content_type=ctype,
            url=request.url,
            request_parameters={},
        )


def _make_zarr_routes(
    base_url: str,
    *,
    chunk_rows: int,
    chunks_data: list[tuple[list[int], list[tuple[float, float]]]],
    zattrs: bytes = b'{"aggregations":[["P1D",86400000]],"columns":["data","quality"],"ts_spacing":null}',
) -> dict[str, tuple[bytes, str]]:
    total_rows = sum(len(t) for t, _ in chunks_data)
    tz = (
        f'{{"chunks":[{chunk_rows}],"compressor":{{"blocksize":0,"clevel":5,"cname":"lz4","id":"blosc","shuffle":1}},'
        f'"dtype":"<i8","fill_value":0,"filters":null,"order":"C","shape":[{total_rows}],"zarr_format":2}}'
    ).encode()
    dz = (
        f'{{"chunks":[{chunk_rows},2],"compressor":{{"blocksize":0,"clevel":5,"cname":"lz4","id":"blosc","shuffle":1}},'
        f'"dtype":"<f8","fill_value":0.0,"filters":null,"order":"C","shape":[{total_rows},2],"zarr_format":2}}'
    ).encode()
    routes: dict[str, tuple[bytes, str]] = {
        f"{base_url}/.zattrs": (zattrs, "binary/octet-stream"),
        f"{base_url}/time/.zarray": (tz, "binary/octet-stream"),
        f"{base_url}/data/.zarray": (dz, "binary/octet-stream"),
    }
    for idx, (ts, rows) in enumerate(chunks_data):
        pad = chunk_rows - len(ts)
        raw_t = struct.pack(f"<{chunk_rows}q", *(ts + [0] * pad))
        flat_d: list[float] = []
        for v, q in rows:
            flat_d.extend([v, q])
        flat_d.extend([0.0, 0.0] * pad)
        raw_d = struct.pack(f"<{chunk_rows * 2}d", *flat_d)
        routes[f"{base_url}/time/{idx}"] = (
            _encode_blosc1_lz4(raw_t, typesize=8, blocksize=min(1024, len(raw_t))),
            "binary/octet-stream",
        )
        routes[f"{base_url}/data/{idx}.0"] = (
            _encode_blosc1_lz4(raw_d, typesize=8, blocksize=min(1024, len(raw_d))),
            "binary/octet-stream",
        )
    return routes


def _make_need(station: str, product: str, start: datetime, end: datetime):
    from rivretrieve._internal.coverage import RequestedInterval
    from rivretrieve._internal.providers.is_imo.config import window_declarations
    from rivretrieve._internal.request_planning import ConsumerNeed
    from rivretrieve._internal.source_series import SeriesScope
    from rivretrieve._internal.window_planning import plan_windows

    fw = _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))
    wd = window_declarations().products[ProductId(product)]
    rendered = plan_windows(fw, wd)
    return ConsumerNeed(
        station=station,
        product=ProductId(product),
        window=SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE),
        fetch_window=fw,
        rendered=rendered,
        scope=SeriesScope(provider_ids=("is_imo",), station_ids=(station,), product_ids=(product,)),
        known_series=(),
        interval=RequestedInterval(start=start, end=end),
    )


def test_planner_binary_search_29_chunks_prunes_data_and_releases_bytes() -> None:
    from rivretrieve._internal.providers.is_imo.config import config, zarr_store_url
    from rivretrieve._internal.providers.is_imo.fetch import IsImoRequestPlanner
    from rivretrieve._internal.providers.is_imo.series import spec_for_product
    from rivretrieve._internal.request_planning import execute_planned_acquisition

    # 29 chunks x 16 rows each (final chunk 28 has 10 valid rows + 6 padded rows + 1 NaN/255 row)
    base_ts = int(datetime(2020, 1, 1, 0, 0, tzinfo=UTC).timestamp())
    chunk_rows = 16
    chunks_data: list[tuple[list[int], list[tuple[float, float]]]] = []
    for cidx in range(29):
        n = 10 if cidx == 28 else chunk_rows
        ts = [base_ts + (cidx * chunk_rows + r) * 3600 for r in range(n)]
        rows = [(float(cidx * 100 + r), 40.0) for r in range(n)]
        if cidx == 28:
            rows[5] = (float("nan"), 255.0)
        chunks_data.append((ts, rows))

    base_url = zarr_store_url("vhm414", "V414", spec_for_product("W_L_LB_S1"))
    routes = _make_zarr_routes(base_url, chunk_rows=chunk_rows, chunks_data=chunks_data)
    planner = IsImoRequestPlanner(station_codes={"V414": "vhm414"})

    # 1. Early single-chunk window inside chunk 2
    t_start = datetime.fromtimestamp(chunks_data[2][0][3], UTC).replace(tzinfo=None)
    t_end = datetime.fromtimestamp(chunks_data[2][0][7], UTC).replace(tzinfo=None)
    tr1 = _FakeTransport(routes)
    acq1 = execute_planned_acquisition(
        planner,
        (_make_need("V414", "W_L_LB_S1", t_start, t_end),),
        config(),
        tr1,
        retain_bytes=False,
    )
    time_reqs1 = [u for u in tr1.requested_urls if "/time/" in u and not u.endswith(".zarray")]
    data_reqs1 = [u for u in tr1.requested_urls if "/data/" in u and not u.endswith(".zarray")]
    assert len(time_reqs1) <= 6
    assert len(time_reqs1) == len(set(time_reqs1))  # zero duplicate time probes!
    assert data_reqs1 == [f"{base_url}/data/2.0"]
    assert all(p.content == b"" for p in acq1.value)  # retain_bytes=False released every non-data + data page!
    all_rows1 = pl.concat([ip.parsed.rows for ip in acq1.interpretations if not ip.parsed.rows.is_empty()])
    assert all_rows1["value"].to_list() == [203.0, 204.0, 205.0, 206.0, 207.0]
    outcomes1 = [*acq1.outcomes, *(o for ip in acq1.interpretations for o in ip.parsed.outcomes)]
    assert [o.status for o in outcomes1] == [OutcomeStatus.SUCCESS]

    # 2. Boundary-straddling window across chunks 27 and 28 (with NaN/255 in chunk 28)
    t2_start = datetime.fromtimestamp(chunks_data[27][0][14], UTC).replace(tzinfo=None)
    t2_end = datetime.fromtimestamp(chunks_data[28][0][7], UTC).replace(tzinfo=None)
    tr2 = _FakeTransport(routes)
    acq2 = execute_planned_acquisition(
        planner,
        (_make_need("V414", "W_L_LB_S1", t2_start, t2_end),),
        config(),
        tr2,
        retain_bytes=False,
    )
    data_reqs2 = [u for u in tr2.requested_urls if "/data/" in u and not u.endswith(".zarray")]
    assert data_reqs2 == [f"{base_url}/data/27.0", f"{base_url}/data/28.0"]
    all_rows2 = pl.concat([ip.parsed.rows for ip in acq2.interpretations if not ip.parsed.rows.is_empty()])
    # 2 rows from chunk 27 + 7 measured rows from chunk 28 (row 5 is NaN unmeasured slot)
    assert all_rows2.height == 9
    outcomes2 = [*acq2.outcomes, *(o for ip in acq2.interpretations for o in ip.parsed.outcomes)]
    assert [o.status for o in outcomes2] == [OutcomeStatus.SUCCESS, OutcomeStatus.SUCCESS]

    # 3. Out-of-bounds window (after chunk 28) downloads ZERO data chunks -> EMPTY
    t3_start = datetime.fromtimestamp(chunks_data[28][0][-1] + 7200, UTC).replace(tzinfo=None)
    t3_end = datetime.fromtimestamp(chunks_data[28][0][-1] + 14400, UTC).replace(tzinfo=None)
    tr3 = _FakeTransport(routes)
    acq3 = execute_planned_acquisition(
        planner,
        (_make_need("V414", "W_L_LB_S1", t3_start, t3_end),),
        config(),
        tr3,
        retain_bytes=False,
    )
    assert [u for u in tr3.requested_urls if "/data/" in u and not u.endswith(".zarray")] == []
    assert [o.status for o in acq3.outcomes] == [OutcomeStatus.EMPTY]


def test_planner_empty_shape_zero_cloudfront_html_non_monotonic_and_mid_chain_failure() -> None:
    from rivretrieve._internal.providers.is_imo.config import config, zarr_store_url
    from rivretrieve._internal.providers.is_imo.fetch import IsImoRequestPlanner
    from rivretrieve._internal.providers.is_imo.series import spec_for_product
    from rivretrieve._internal.request_planning import execute_planned_acquisition

    start = datetime(2025, 1, 1, 0, 0)
    end = datetime(2025, 1, 2, 0, 0)
    planner = IsImoRequestPlanner(station_codes={"V669": "VHM669", "V543": "vhm107"})

    # 1. Empty shape=[0] store settles EMPTY with zero chunk calls
    empty_url = zarr_store_url("VHM669", "V669", spec_for_product("Q_U_FULL_STATION"))
    empty_routes = _make_zarr_routes(empty_url, chunk_rows=250000, chunks_data=[])
    tr_empty = _FakeTransport(empty_routes)
    acq_empty = execute_planned_acquisition(
        planner,
        (_make_need("V669", "Q_U_FULL_STATION", start, end),),
        config(),
        tr_empty,
        retain_bytes=False,
    )
    assert tr_empty.requested_urls == [
        f"{empty_url}/.zattrs",
        f"{empty_url}/time/.zarray",
        f"{empty_url}/data/.zarray",
    ]
    assert [o.status for o in acq_empty.outcomes] == [OutcomeStatus.EMPTY]

    # 2. Catalogued station requesting unoffered product -> CloudFront HTTP 200 text/html -> FAILED, NO duplicate UNRESOLVED
    tr_spa = _FakeTransport({})
    acq_spa = execute_planned_acquisition(
        planner,
        (_make_need("V669", "W_L_RD", start, end),),
        config(),
        tr_spa,
        retain_bytes=False,
    )
    assert len(tr_spa.requested_urls) == 1  # short-circuited on .zattrs HTML!
    all_outcomes_spa = [*acq_spa.outcomes, *(o for ip in acq_spa.interpretations for o in ip.parsed.outcomes)]
    assert [o.status for o in all_outcomes_spa] == [OutcomeStatus.FAILED]
    assert any(iss.code == "source.unsupported_structure" for iss in acq_spa.issues) or any(
        iss.code == "source.unsupported_structure" for ip in acq_spa.interpretations for iss in ip.parsed.issues
    )

    # 3. Cross-chunk non-monotonic timestamps -> FAILED, NO duplicate UNRESOLVED
    t0 = int(datetime(2025, 1, 1, 0, 0, tzinfo=UTC).timestamp())
    bad_url = zarr_store_url("vhm107", "V543", spec_for_product("W_U_FULL_STATION"))
    bad_routes = _make_zarr_routes(
        bad_url,
        chunk_rows=4,
        chunks_data=[
            ([t0, t0 + 3600, t0 + 7200, t0 + 10800], [(1.0, 40.0)] * 4),
            ([t0 + 7200, t0 + 14400, t0 + 18000, t0 + 21600], [(2.0, 40.0)] * 4),  # overlaps/goes backward!
        ],
    )
    tr_bad = _FakeTransport(bad_routes)
    acq_bad = execute_planned_acquisition(
        planner,
        (_make_need("V543", "W_U_FULL_STATION", start, end),),
        config(),
        tr_bad,
        retain_bytes=False,
    )
    all_outcomes_bad = [*acq_bad.outcomes, *(o for ip in acq_bad.interpretations for o in ip.parsed.outcomes)]
    assert [o.status for o in all_outcomes_bad] == [OutcomeStatus.FAILED]

    # 4. Mid-chain transport failure on data/1.0 sanitizes partial rows from data/0.0 and records FailedSourceRequest
    good_routes = _make_zarr_routes(
        bad_url,
        chunk_rows=4,
        chunks_data=[
            ([t0, t0 + 3600, t0 + 7200, t0 + 10800], [(1.0, 40.0)] * 4),
            ([t0 + 14400, t0 + 18000, t0 + 21600, t0 + 25200], [(2.0, 40.0)] * 4),
        ],
    )
    tr_fail = _FakeTransport(good_routes, fail_on={f"{bad_url}/data/1.0"})
    acq_fail = execute_planned_acquisition(
        planner,
        (_make_need("V543", "W_U_FULL_STATION", start, end),),
        config(),
        tr_fail,
        retain_bytes=False,
    )
    assert len(acq_fail.failed_requests) == 1
    assert all(ip.parsed.rows.is_empty() for ip in acq_fail.interpretations)
    assert all(
        o.status not in (OutcomeStatus.SUCCESS, OutcomeStatus.EMPTY)
        for o in [*acq_fail.outcomes, *(o for ip in acq_fail.interpretations for o in ip.parsed.outcomes)]
    )


def test_planner_uncatalogued_deduplicated_filter_parquet_fallback_and_exclusions() -> None:
    import io

    from rivretrieve._internal.providers.is_imo.config import IMO_FILTERS_BASE_URL, config, zarr_store_url
    from rivretrieve._internal.providers.is_imo.fetch import IsImoRequestPlanner
    from rivretrieve._internal.providers.is_imo.series import spec_for_product
    from rivretrieve._internal.request_planning import execute_planned_acquisition

    start = datetime(2025, 6, 1, 0, 0)
    end = datetime(2025, 6, 1, 2, 0)
    t0 = int(datetime(2025, 6, 1, 0, 0, tzinfo=UTC).timestamp())

    filter_df = pl.DataFrame(
        [
            {
                "station_no": "V901",
                "site_no": "vhm901",
                "external_web_visible": True,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "cm",
            },
            {
                "station_no": "V902_HIDDEN",
                "site_no": "vhm902",
                "external_web_visible": False,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "cm",
            },
            {
                "station_no": "V903_BAD_UNIT",
                "site_no": "vhm903",
                "external_web_visible": True,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "m",  # contradicts W_L_SK's expected 'cm'!
            },
            {
                "station_no": "V904_BLANK_UNIT",
                "site_no": "vhm904",
                "external_web_visible": True,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "   ",
            },
            {
                "station_no": "V459",
                "site_no": "vhm459",
                "external_web_visible": True,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "cm",
            },
        ]
    )
    buf = io.BytesIO()
    filter_df.write_parquet(buf)
    filter_url = f"{IMO_FILTERS_BASE_URL}/surface_water_level.parquet"

    v901_url = zarr_store_url("vhm901", "V901", spec_for_product("W_L_SK"))
    routes = {
        filter_url: (buf.getvalue(), "binary/octet-stream"),
        **_make_zarr_routes(v901_url, chunk_rows=4, chunks_data=[([t0, t0 + 3600], [(55.0, 200.0), (56.0, 200.0)])]),
    }

    planner = IsImoRequestPlanner(station_codes={})
    needs = (
        _make_need("V459", "W_L_SK", start, end),  # excluded non-river -> NO_MATCH (zero HTTP)
        _make_need("V901", "W_L_SK", start, end),  # public valid -> SUCCESS
        _make_need("V902_HIDDEN", "W_L_SK", start, end),  # hidden -> NO_MATCH
        _make_need("V903_BAD_UNIT", "W_L_SK", start, end),  # same-dim 'm' on cm -> UNSUPPORTED
        _make_need("V904_BLANK_UNIT", "W_L_SK", start, end),  # blank unit -> FAILED
        _make_need("V999_ABSENT", "W_L_SK", start, end),  # absent -> NO_MATCH
    )
    tr = _FakeTransport(routes)
    acq = execute_planned_acquisition(planner, needs, config(), tr, retain_bytes=False)

    # Filter Parquet downloaded EXACTLY ONCE across all 5 uncatalogued stations!
    assert tr.requested_urls.count(filter_url) == 1

    all_outcomes = [*acq.outcomes, *(o for ip in acq.interpretations for o in ip.parsed.outcomes)]
    by_station = {o.station_id: o.status for o in all_outcomes}
    assert by_station == {
        "V459": OutcomeStatus.NO_MATCH,
        "V901": OutcomeStatus.SUCCESS,
        "V902_HIDDEN": OutcomeStatus.NO_MATCH,
        "V903_BAD_UNIT": OutcomeStatus.UNSUPPORTED,
        "V904_BLANK_UNIT": OutcomeStatus.FAILED,
        "V999_ABSENT": OutcomeStatus.NO_MATCH,
    }

    # Known excluded station alone makes ZERO HTTP calls
    tr_excl = _FakeTransport(routes)
    acq_excl = execute_planned_acquisition(
        planner,
        (_make_need("V416", "W_L_SK", start, end),),
        config(),
        tr_excl,
        retain_bytes=False,
    )
    assert tr_excl.requested_urls == []
    assert [o.status for o in acq_excl.outcomes] == [OutcomeStatus.NO_MATCH]


def test_planner_gap_empty_all_nan_slot_html_filter_and_station_codes_verification(tmp_path) -> None:
    import hashlib
    import json

    from rivretrieve._internal.issues import FatalContractError
    from rivretrieve._internal.providers.is_imo.config import IMO_FILTERS_BASE_URL, config, zarr_store_url
    from rivretrieve._internal.providers.is_imo.declaration import load_station_codes
    from rivretrieve._internal.providers.is_imo.fetch import IsImoRequestPlanner, _on_zarr_cycle
    from rivretrieve._internal.providers.is_imo.series import spec_for_product
    from rivretrieve._internal.request_planning import execute_planned_acquisition

    t0 = int(datetime(2025, 3, 1, 0, 0, tzinfo=UTC).timestamp())
    base_url = zarr_store_url("vhm107", "V543", spec_for_product("W_U_FULL_STATION"))
    routes = _make_zarr_routes(
        base_url,
        chunk_rows=4,
        chunks_data=[
            ([t0, t0 + 7200, t0 + 10800], [(48.1, 40.0), (float("nan"), 255.0), (48.2, 40.0)]),
        ],
    )
    planner = IsImoRequestPlanner(station_codes={"V543": "vhm107"})

    # 1. Window sits strictly inside a gap between t0 and t0+7200 -> EMPTY
    tr_gap = _FakeTransport(routes)
    acq_gap = execute_planned_acquisition(
        planner,
        (
            _make_need(
                "V543",
                "W_U_FULL_STATION",
                datetime(2025, 3, 1, 0, 30),
                datetime(2025, 3, 1, 1, 30),
            ),
        ),
        config(),
        tr_gap,
        retain_bytes=False,
    )
    assert [o.status for o in acq_gap.outcomes] == [OutcomeStatus.EMPTY]
    assert [u for u in tr_gap.requested_urls if "/data/" in u and not u.endswith(".zarray")] == []

    # 2. Window covers ONLY the IEEE NaN slot at t0+7200 -> 0 measured rows, preserved unmeasured slot, outcome EMPTY
    tr_nan = _FakeTransport(routes)
    acq_nan = execute_planned_acquisition(
        planner,
        (
            _make_need(
                "V543",
                "W_U_FULL_STATION",
                datetime(2025, 3, 1, 1, 55),
                datetime(2025, 3, 1, 2, 5),
            ),
        ),
        config(),
        tr_nan,
        retain_bytes=False,
    )
    outcomes_nan = [*acq_nan.outcomes, *(o for ip in acq_nan.interpretations for o in ip.parsed.outcomes)]
    assert [o.status for o in outcomes_nan] == [OutcomeStatus.EMPTY]
    assert all(ip.parsed.rows.is_empty() for ip in acq_nan.interpretations)
    ann_tables = [
        ip.parsed.annotations.observation_tables["is_imo.quality"]
        for ip in acq_nan.interpretations
        if "is_imo.quality" in ip.parsed.annotations.observation_tables
    ]
    assert len(ann_tables) == 1
    assert ann_tables[0].rows["measured"].to_list() == [False]
    assert ann_tables[0].rows["quality_key"].to_list() == [255]

    # 3. CloudFront HTML fallback on live filter Parquet -> FAILED (source.unsupported_structure)
    tr_html_filter = _FakeTransport(
        {f"{IMO_FILTERS_BASE_URL}/surface_water_level.parquet": (b"<html>SPA</html>", "text/html")}
    )
    acq_html_filter = execute_planned_acquisition(
        IsImoRequestPlanner(station_codes={}),
        (_make_need("V999", "W_L_SK", datetime(2025, 3, 1, 0, 0), datetime(2025, 3, 1, 1, 0)),),
        config(),
        tr_html_filter,
        retain_bytes=False,
    )
    assert [o.status for o in acq_html_filter.outcomes] == [OutcomeStatus.FAILED]
    assert any(iss.code == "source.unsupported_structure" for iss in acq_html_filter.issues)

    # 4. Cycle handler returns structured unsupported_structure issue
    reason, cycle_issues = _on_zarr_cycle(
        (_make_need("V543", "W_U_FULL_STATION", datetime(2025, 3, 1, 0, 0), datetime(2025, 3, 1, 1, 0)),)
    )
    assert "cycle" in reason.lower()
    assert len(cycle_issues) == 1
    assert cycle_issues[0].code == "source.unsupported_structure"

    # 5. Verified station_codes.json loader accepts valid digest and rejects invalid site_no or digest mismatch
    valid_bytes = b'{"V543":"vhm107","V669":"VHM669"}\n'
    (tmp_path / "station_codes.json").write_bytes(valid_bytes)
    (tmp_path / "croissant.json").write_text(
        json.dumps(
            {"distribution": [{"contentUrl": "station_codes.json", "sha256": hashlib.sha256(valid_bytes).hexdigest()}]}
        ),
        encoding="utf-8",
    )
    loaded = load_station_codes(tmp_path)
    assert dict(loaded) == {"V543": "vhm107", "V669": "VHM669"}

    bad_bytes = b'{"V543":"bad/site"}\n'
    (tmp_path / "station_codes.json").write_bytes(bad_bytes)
    (tmp_path / "croissant.json").write_text(
        json.dumps(
            {"distribution": [{"contentUrl": "station_codes.json", "sha256": hashlib.sha256(bad_bytes).hexdigest()}]}
        ),
        encoding="utf-8",
    )
    with pytest.raises(FatalContractError, match="invalid site_no"):
        load_station_codes(tmp_path)


def test_pre_1970_date_end_subsecond_start_and_empty_subsecond_window() -> None:
    from rivretrieve._internal.providers.is_imo.config import config, zarr_store_url
    from rivretrieve._internal.providers.is_imo.fetch import IsImoRequestPlanner
    from rivretrieve._internal.providers.is_imo.series import spec_for_product
    from rivretrieve._internal.request_planning import execute_planned_acquisition

    t_1965_01_02 = int(
        (datetime(1965, 1, 2, 0, 0, 0, tzinfo=UTC) - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(seconds=1)
    )
    t_2025_01_01 = int(
        (datetime(2025, 1, 1, 0, 0, 0, tzinfo=UTC) - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(seconds=1)
    )
    base_url = zarr_store_url("vhm10", "V10", spec_for_product("Q_U_FULL_STATION"))
    routes = _make_zarr_routes(
        base_url,
        chunk_rows=4,
        chunks_data=[([t_1965_01_02, t_2025_01_01, t_2025_01_01 + 60], [(5.0, 40.0), (6.0, 40.0), (7.0, 40.0)])],
    )
    planner = IsImoRequestPlanner(station_codes={"V10": "vhm10"})

    # 1. Pre-1970 date-only window 1965-01-01T00:00:00..1965-01-01T23:59:59.999999 must exclude 1965-01-02T00:00:00Z!
    tr1 = _FakeTransport(routes)
    acq1 = execute_planned_acquisition(
        planner,
        (
            _make_need(
                "V10", "Q_U_FULL_STATION", datetime(1965, 1, 1, 0, 0, 0), datetime(1965, 1, 1, 23, 59, 59, 999999)
            ),
        ),
        config(),
        tr1,
        retain_bytes=False,
    )
    assert [o.status for o in acq1.outcomes] == [OutcomeStatus.EMPTY]
    assert [u for u in tr1.requested_urls if "/data/" in u and not u.endswith(".zarray")] == []

    # 2. Post-1970 sub-second start 2025-01-01T00:00:00.500000 excludes 2025-01-01T00:00:00Z
    tr2 = _FakeTransport(routes)
    acq2 = execute_planned_acquisition(
        planner,
        (_make_need("V10", "Q_U_FULL_STATION", datetime(2025, 1, 1, 0, 0, 0, 500000), datetime(2025, 1, 1, 0, 1, 0)),),
        config(),
        tr2,
        retain_bytes=False,
    )
    rows2 = pl.concat([ip.parsed.rows for ip in acq2.interpretations if not ip.parsed.rows.is_empty()])
    assert rows2["value"].to_list() == [7.0]

    # 3. Sub-second window containing no integer second short-circuits to EMPTY with ZERO chunk calls
    tr3 = _FakeTransport(routes)
    acq3 = execute_planned_acquisition(
        planner,
        (
            _make_need(
                "V10",
                "Q_U_FULL_STATION",
                datetime(2025, 1, 1, 0, 0, 0, 200000),
                datetime(2025, 1, 1, 0, 0, 0, 800000),
            ),
        ),
        config(),
        tr3,
        retain_bytes=False,
    )
    assert [o.status for o in acq3.outcomes] == [OutcomeStatus.EMPTY]
    assert [u for u in tr3.requested_urls if "/time/" in u and not u.endswith(".zarray")] == []


def test_filter_parquet_unsafe_site_no_wrong_product_mid_chain_failed_and_blosc_edges() -> None:
    import io

    from rivretrieve._internal.providers.is_imo.config import IMO_FILTERS_BASE_URL, config, zarr_store_url
    from rivretrieve._internal.providers.is_imo.fetch import IsImoRequestPlanner
    from rivretrieve._internal.providers.is_imo.parse import (
        decode_blosc1_lz4,
        decode_zarr_array_meta,
    )
    from rivretrieve._internal.providers.is_imo.series import spec_for_product
    from rivretrieve._internal.request_planning import execute_planned_acquisition

    start = datetime(2025, 6, 1, 0, 0)
    end = datetime(2025, 6, 1, 10, 0)
    filter_url = f"{IMO_FILTERS_BASE_URL}/surface_water_level.parquet"

    # 1. URL-unsafe site_no in live filter Parquet settles FAILED (never FatalContractError!)
    bad_site_df = pl.DataFrame(
        [
            {
                "station_no": "V910",
                "site_no": "bad/site",
                "external_web_visible": True,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "cm",
            }
        ]
    )
    b1 = io.BytesIO()
    bad_site_df.write_parquet(b1)
    acq_bad_site = execute_planned_acquisition(
        IsImoRequestPlanner(station_codes={}),
        (_make_need("V910", "W_L_SK", start, end),),
        config(),
        _FakeTransport({filter_url: (b1.getvalue(), "binary/octet-stream")}),
        retain_bytes=False,
    )
    assert [o.status for o in acq_bad_site.outcomes] == [OutcomeStatus.FAILED]
    assert any(iss.code == "source.unsupported_structure" for iss in acq_bad_site.issues)

    # 2. Non-boolean external_web_visible settles FAILED (never Polars InvalidOperationError)
    bad_vis_df = pl.DataFrame(
        [
            {
                "station_no": "V911",
                "site_no": "vhm911",
                "external_web_visible": "yes",
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "cm",
            }
        ]
    )
    b2 = io.BytesIO()
    bad_vis_df.write_parquet(b2)
    acq_bad_vis = execute_planned_acquisition(
        IsImoRequestPlanner(station_codes={}),
        (_make_need("V911", "W_L_SK", start, end),),
        config(),
        _FakeTransport({filter_url: (b2.getvalue(), "binary/octet-stream")}),
        retain_bytes=False,
    )
    assert [o.status for o in acq_bad_vis.outcomes] == [OutcomeStatus.FAILED]

    # 3. Uncatalogued station present in filter Parquet ONLY under a different product -> NO_MATCH with retrieved_at
    other_prod_df = pl.DataFrame(
        [
            {
                "station_no": "V912",
                "site_no": "vhm912",
                "external_web_visible": True,
                "stationparameter_name": "W",
                "ts_shortname": "Cmd_L_SK",
                "unit_symbol": "cm",
            }
        ]
    )
    b3 = io.BytesIO()
    other_prod_df.write_parquet(b3)
    acq_other = execute_planned_acquisition(
        IsImoRequestPlanner(station_codes={}),
        (_make_need("V912", "W_L_RD", start, end),),
        config(),
        _FakeTransport({filter_url: (b3.getvalue(), "binary/octet-stream")}),
        retain_bytes=False,
    )
    assert [o.status for o in acq_other.outcomes] == [OutcomeStatus.NO_MATCH]
    assert acq_other.outcomes[0].retrieved_at is not None

    # 4. Mid-chain non-transport FAILED stop on data/1.0 after data/0.0 succeeded:
    #    sanitizes partial data/0.0 rows, preserves INCOMPLETE inventory, emits single FAILED (zero UNRESOLVED)!
    t0 = int(datetime(2025, 6, 1, 0, 0, tzinfo=UTC).timestamp())
    base_url = zarr_store_url("vhm107", "V543", spec_for_product("W_U_FULL_STATION"))
    mid_routes = _make_zarr_routes(
        base_url,
        chunk_rows=4,
        chunks_data=[
            ([t0, t0 + 3600, t0 + 7200, t0 + 10800], [(1.0, 40.0)] * 4),
            ([t0 + 14400, t0 + 18000, t0 + 21600, t0 + 25200], [(2.0, 40.0)] * 4),
        ],
    )
    mid_routes[f"{base_url}/data/1.0"] = (b"<!doctype html><html>SPA</html>", "text/html")
    acq_mid = execute_planned_acquisition(
        IsImoRequestPlanner(station_codes={"V543": "vhm107"}),
        (_make_need("V543", "W_U_FULL_STATION", start, end),),
        config(),
        _FakeTransport(mid_routes),
        retain_bytes=False,
    )
    assert [o.status for o in acq_mid.outcomes] == [OutcomeStatus.FAILED]
    assert len(acq_mid.inventories) == 1
    assert acq_mid.inventories[0].completeness.value == "incomplete"
    assert all(ip.parsed.rows.is_empty() for ip in acq_mid.interpretations)
    assert all(ip.parsed.outcomes == () for ip in acq_mid.interpretations)

    # 5. Blosc1 & Zarr edge-case rejections: truncated cbytes, corrupt LZ4, memcpy trailing bytes, dimension_separator='/'
    raw = struct.pack("<4q", 1, 2, 3, 4)
    good_mc = _encode_blosc1_lz4(raw, typesize=8, blocksize=32, memcpyed=True)
    # Trailing byte on memcpyed chunk (cbytes bumped to match len(buf) so it tests exact nbytes check)
    bad_mc = struct.pack("<BBBBIII", 2, 1, 0x22, 8, len(raw), 32, 16 + len(raw) + 1) + raw + b"\x00"
    with pytest.raises(UnsupportedSourceStructureError, match="MEMCPYED"):
        decode_blosc1_lz4(bad_mc, expected_typesize=8, expected_nbytes=len(raw))
    assert decode_blosc1_lz4(good_mc, expected_typesize=8, expected_nbytes=len(raw)) == raw

    with pytest.raises(UnsupportedSourceStructureError, match="cbytes"):
        decode_blosc1_lz4(good_mc[:-2], expected_typesize=8, expected_nbytes=len(raw))

    corrupt_lz4 = (
        struct.pack("<BBBBIII", 2, 1, 0x21, 8, 32, 64, 16 + 4 + 4 + 3) + struct.pack("<ii", 20, 3) + b"\xff\xff\xff"
    )
    with pytest.raises(UnsupportedSourceStructureError, match="Corrupt Blosc1-LZ4"):
        decode_blosc1_lz4(corrupt_lz4, expected_typesize=8, expected_nbytes=32)

    bad_sep = (
        b'{"chunks":[250000],"compressor":{"blocksize":0,"clevel":5,"cname":"lz4","id":"blosc","shuffle":1},'
        b'"dimension_separator":"/","dtype":"<i8","fill_value":0,"filters":null,"order":"C","shape":[0],"zarr_format":2}'
    )
    with pytest.raises(UnsupportedSourceStructureError, match="dimension_separator"):
        decode_zarr_array_meta(bad_sep, content_type="binary/octet-stream", expected_dtype="<i8", expected_ndim=1)
