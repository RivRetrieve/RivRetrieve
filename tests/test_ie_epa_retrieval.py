"""Synthetic checks of Ireland EPA HydroNet (`ie_epa`) request planning, acquisition and download validation."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import struct
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.coverage import RequestedInterval
from rivretrieve._internal.engine import (
    SourceAcquisition,
    StopConvention,
    WindowEndpoint,
    WindowGranularity,
    WindowRenderingVocabulary,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.ie_epa.config import (
    IeEpaFileCoordinates,
    config,
    window_declarations,
)
from rivretrieve._internal.providers.ie_epa.declaration import declaration as ie_epa_declaration
from rivretrieve._internal.providers.ie_epa.fetch import HYDRONET_SERVICE_ID, IeEpaRequestPlanner, file_url
from rivretrieve._internal.providers.ie_epa.hosted_file import IeEpaFailureReason, InvalidHostedFile, hosted_csv
from rivretrieve._internal.providers.ie_epa.series import SERIES_DEFINITIONS
from rivretrieve._internal.providers.ie_epa.station_sites import load_station_sites
from rivretrieve._internal.request_planning import ConsumerNeed, execute_planned_acquisition
from rivretrieve._internal.source_acquisition import SourceRequestTarget, SourceResponseMeaning
from rivretrieve._internal.source_series import OutcomeStatus, SeriesScope, SeriesWindow, SourceSeries, TimeAxis
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)

BASE = "https://epawebapp.epa.ie/Hydronet/output/internet/stations"
RETRIEVED_AT = datetime(2026, 11, 30, 14, 0, tzinfo=UTC)
FETCH_WINDOW = _make_fetch_window(
    WindowEndpoint.from_datetime(datetime(2020, 1, 1)),
    WindowEndpoint.from_datetime(datetime(2020, 12, 31, 23, 59)),
)
CATALOGUE = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers/ie_epa/catalogue"
ALL_PRODUCTS = tuple(
    ProductId(product) for product in ("discharge_15min", "discharge_daily", "stage_15min", "stage_daily")
)


def _csv(file: str, rows: list[str], *, declared: int | None = None, rows_header: bool = True) -> bytes:
    header = [
        "#Station Name;EXAMPLE",
        "#Station Number;34031",
        "#Station Parameter Name;River Discharge",
        "#Timeseries Name;Day.Mean",
        "#Unit Symbol;m³/s",
    ]
    if rows_header:
        header.append(f"#Rows;{len(rows) if declared is None else declared}")
    header.append("#Timestamp;Value;Quality Code Name")
    return "\n".join([*header, *rows]).encode()


def _zip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _hosted(file: str, rows: list[str] | None = None, **kwargs: object) -> bytes:
    rows = ["2020-01-01 00:00:00;0.5;Good", "2020-01-02 00:00:00;;"] if rows is None else rows
    return _zip({f"{file}.csv": _csv(file, rows, **kwargs)})  # type: ignore[arg-type]


class FileTransport:
    """Serve authored responses by URL: bytes for 200, an int status, or a transport reason."""

    def __init__(self, responses: dict[str, bytes | int | TransportFailureReason]) -> None:
        self.responses = responses
        self.urls: list[str] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.urls.append(request.url)
        response = self.responses.get(request.url, 404)
        if isinstance(response, TransportFailureReason):
            raise TransportFailure(request, response, 3)
        if isinstance(response, int):
            failed = TransportResponse(
                content=b"<html>404</html>",
                status_code=response,
                retrieved_at=RETRIEVED_AT,
                content_type="text/html",
                url=request.url,
                request_parameters={},
            )
            raise TransportFailure(
                request, TransportFailureReason.HTTP_STATUS, 1, status_code=response, response=failed
            )
        return TransportResponse(
            content=response,
            status_code=200,
            retrieved_at=RETRIEVED_AT,
            content_type="application/zip",
            url=request.url,
            request_parameters={},
        )


def _series(station: str, product: str) -> tuple[SourceSeries, ...]:
    return tuple(
        SourceSeries(
            series_id=f"{station}-{product}-{definition.variant}",
            provider_id="ie_epa",
            station_id=station,
            product_id=product,
            identity=definition.identity(),
            variant=definition.variant,
            facts=definition.segments(),
        )
        for definition in SERIES_DEFINITIONS
        if definition.product_id == product
    )


def _needs(
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    *,
    known_series: tuple[SourceSeries, ...] = (),
) -> tuple[ConsumerNeed, ...]:
    start = datetime.fromisoformat(FETCH_WINDOW.start.isoformat())
    end = datetime.fromisoformat(FETCH_WINDOW.end.isoformat())
    return tuple(
        ConsumerNeed(
            station=station,
            product=product,
            scope=SeriesScope(provider_ids=("ie_epa",), station_ids=(station,), product_ids=(str(product),)),
            known_series=tuple(
                item for item in known_series if item.station_id == station and item.product_id == str(product)
            ),
            interval=RequestedInterval(start, end, axis=TimeAxis.NATIVE),
            window=SeriesWindow(start=start, end=end, axis=TimeAxis.NATIVE),
            fetch_window=FETCH_WINDOW,
            rendered=(),
        )
        for station in stations
        for product in products
    )


def _fetch(
    transport: FileTransport,
    sites: dict[str, str],
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    *,
    known_series: tuple[SourceSeries, ...] = (),
) -> SourceAcquisition:
    """Acquire through the provider's request planner and the shared planned-acquisition executor."""
    return execute_planned_acquisition(
        IeEpaRequestPlanner(sites), _needs(stations, products, known_series=known_series), config(), transport
    )


# --- configuration -----------------------------------------------------------------------------


def test_products_read_only_full_history_files() -> None:
    coordinates = {product: item.coordinates.value for product, item in config().products.items()}
    assert coordinates == {
        "discharge_15min": IeEpaFileCoordinates("Q", "complete_15min"),
        "discharge_daily": IeEpaFileCoordinates("Q", "complete_daymean"),
        "stage_15min": IeEpaFileCoordinates("S", "complete_15min"),
        "stage_daily": IeEpaFileCoordinates("S", "complete_daymean"),
    }


@pytest.mark.parametrize(
    ("parameter", "file"),
    [("Q", "1year_daymean"), ("S", "3_months"), ("Q", "complete_gaugings"), ("T", "complete_daymean")],
)
def test_file_coordinates_refuse_rolling_and_unsupported_files(parameter: str, file: str) -> None:
    with pytest.raises(FatalContractError):
        IeEpaFileCoordinates(parameter, file)  # type: ignore[arg-type]


def test_every_product_has_a_source_fixed_window() -> None:
    declarations = window_declarations().products
    assert set(declarations) == set(config().products)
    for declaration in declarations.values():
        assert declaration.granularity == WindowGranularity("none")
        assert declaration.rendering is WindowRenderingVocabulary.NONE
        assert declaration.stop_convention is StopConvention.INCLUSIVE


def test_file_url_uses_the_regional_folder() -> None:
    assert file_url("CAS", "34031", IeEpaFileCoordinates("Q", "complete_daymean")) == (
        f"{BASE}/CAS/34031/Q/complete_daymean.zip"
    )
    assert file_url("DUB", "15021", IeEpaFileCoordinates("S", "complete_15min")) == (
        f"{BASE}/DUB/15021/S/complete_15min.zip"
    )


@pytest.mark.parametrize(
    "value",
    ["", "CA/S", " CAS", "..", "../x", "CAS?x", "CAS#", "C%41S", "CÁS", "CAS\n", "C.S"],
    ids=[
        "empty",
        "slash",
        "leading-space",
        "parent",
        "parent-path",
        "query",
        "fragment",
        "percent-escape",
        "non-ascii",
        "newline",
        "dot",
    ],
)
def test_file_url_refuses_anything_but_plain_path_segments(value: str) -> None:
    coordinates = IeEpaFileCoordinates("Q", "complete_daymean")
    with pytest.raises(FatalContractError):
        file_url(value, "34031", coordinates)
    with pytest.raises(FatalContractError):
        file_url("CAS", value, coordinates)


def test_file_url_accepts_lettered_station_numbers() -> None:
    assert file_url("CAS", "34109A", IeEpaFileCoordinates("S", "complete_15min")).endswith(
        "/CAS/34109A/S/complete_15min.zip"
    )


# --- acquisition -------------------------------------------------------------------------------


def test_each_product_downloads_its_full_history_file_once() -> None:
    sites = {"34031": "CAS"}
    responses: dict[str, bytes | int | TransportFailureReason] = {
        f"{BASE}/CAS/34031/{parameter}/{name}.zip": _hosted(name)
        for parameter in ("S", "Q")
        for name in ("complete_daymean", "complete_15min")
    }
    transport = FileTransport(responses)

    acquired = _fetch(transport, sites, ("34031",), ALL_PRODUCTS)

    assert sorted(transport.urls) == sorted(responses)
    assert not any("index.json" in url or "1year" in url or "3_months" in url for url in transport.urls)
    assert {payload.station_products for payload in acquired.value} == {
        (("34031", product),) for product in ALL_PRODUCTS
    }
    for payload in acquired.value:
        # Parsing receives the publisher's validated bytes unchanged.
        assert payload.content == responses[payload.origin.url]
        assert payload.source_coordinates == config().products[payload.station_products[0][1]].coordinates
    assert not acquired.failed_requests
    assert not acquired.issues
    assert not acquired.outcomes


def test_every_request_is_bound_to_the_hydronet_service() -> None:
    plan = IeEpaRequestPlanner({"34031": "CAS"}).plan_observations(_needs(("34031",), ALL_PRODUCTS), {}, config())

    assert len(plan.requests) == len(ALL_PRODUCTS)
    assert {request.service_id for request in plan.requests} == {HYDRONET_SERVICE_ID}
    assert {request.request.url for request in plan.requests} == {
        f"{BASE}/CAS/34031/{parameter}/{name}.zip"
        for parameter in ("S", "Q")
        for name in ("complete_daymean", "complete_15min")
    }


def test_stage_15min_variants_share_one_download() -> None:
    sites = {"15021": "DUB"}
    url = f"{BASE}/DUB/15021/S/complete_15min.zip"
    transport = FileTransport({url: _hosted("complete_15min")})
    known = _series("15021", "stage_15min")
    assert {item.variant for item in known} == {"relative", "absolute"}

    acquired = _fetch(transport, sites, ("15021",), (ProductId("stage_15min"),), known_series=known)

    assert transport.urls == [url]
    (payload,) = acquired.value
    assert set(payload.known_series) == set(known)


def test_failed_shared_stage_download_fails_both_variants() -> None:
    sites = {"15021": "DUB"}
    url = f"{BASE}/DUB/15021/S/complete_15min.zip"
    transport = FileTransport({url: TransportFailureReason.RETRY_EXHAUSTED})
    known = _series("15021", "stage_15min")

    acquired = _fetch(transport, sites, ("15021",), (ProductId("stage_15min"),), known_series=known)

    assert transport.urls == [url]
    assert not acquired.value
    assert {event.series for event in acquired.failed_requests} == set(known)
    assert len({event.call_id for event in acquired.failed_requests}) == 1


def test_each_file_fails_independently() -> None:
    sites = {"34031": "CAS"}
    responses: dict[str, bytes | int | TransportFailureReason] = {
        f"{BASE}/CAS/34031/S/complete_daymean.zip": TransportFailureReason.RETRY_EXHAUSTED,
        f"{BASE}/CAS/34031/S/complete_15min.zip": _hosted("complete_15min"),
        f"{BASE}/CAS/34031/Q/complete_daymean.zip": _hosted("complete_daymean"),
        f"{BASE}/CAS/34031/Q/complete_15min.zip": _zip({"wrong.csv": b""}),
    }
    acquired = _fetch(FileTransport(responses), sites, ("34031",), ALL_PRODUCTS)

    assert {payload.station_products for payload in acquired.value} == {
        (("34031", ProductId("stage_15min")),),
        (("34031", ProductId("discharge_daily")),),
    }
    assert [(event.series.station_id, event.series.product_id) for event in acquired.failed_requests] == [
        ("34031", "stage_daily")
    ]
    assert {(item.product_id, item.status) for item in acquired.outcomes} == {("discharge_15min", OutcomeStatus.FAILED)}


def test_missing_file_is_a_failure_never_an_empty_answer() -> None:
    sites = {"25046": "ATH"}
    url = f"{BASE}/ATH/25046/Q/complete_daymean.zip"
    transport = FileTransport({url: 404})
    known = _series("25046", "discharge_daily")

    acquired = _fetch(transport, sites, ("25046",), (ProductId("discharge_daily"),), known_series=known)

    # The file is requested even when the catalogue marks it unknown; the station file list is never fetched.
    assert transport.urls == [url]
    assert not acquired.value
    (event,) = acquired.failed_requests
    assert event.series == known[0]
    assert event.failure.status_code == 404
    # The engine must not read this 404 as "no observations", which would cover the window.
    assert event.meaning is SourceResponseMeaning.UNSPECIFIED
    assert not acquired.outcomes


def test_unknown_station_product_returns_data_once_published() -> None:
    sites = {"25046": "ATH"}
    url = f"{BASE}/ATH/25046/Q/complete_daymean.zip"
    content = _hosted("complete_daymean")

    acquired = _fetch(FileTransport({url: content}), sites, ("25046",), (ProductId("discharge_daily"),))

    (payload,) = acquired.value
    assert payload.content == content
    assert not acquired.issues


def test_unestablished_series_fails_as_its_request_target() -> None:
    sites = {"25046": "ATH"}
    url = f"{BASE}/ATH/25046/Q/complete_daymean.zip"

    acquired = _fetch(FileTransport({url: 500}), sites, ("25046",), (ProductId("discharge_daily"),))

    (event,) = acquired.failed_requests
    assert event.failure.status_code == 500
    assert event.series == SourceRequestTarget("25046", "discharge_daily")


def test_station_outside_the_catalogue_is_a_contract_error() -> None:
    with pytest.raises(FatalContractError):
        _fetch(FileTransport({}), {}, ("34031",), (ProductId("discharge_daily"),))


# --- download validation -----------------------------------------------------------------------


def test_hosted_csv_returns_the_single_member() -> None:
    raw = _csv("complete_daymean", ["2020-01-01 00:00:00;0.5;Good"])
    assert hosted_csv(_zip({"complete_daymean.csv": raw}), file="complete_daymean") == raw


def test_hosted_csv_accepts_an_empty_file() -> None:
    raw = _csv("complete_daymean", [], declared=0)
    assert hosted_csv(_zip({"complete_daymean.csv": raw}), file="complete_daymean") == raw


def test_hosted_csv_accepts_a_terminated_last_line() -> None:
    # Genuine empty files end their column header with a newline.
    raw = _csv("complete_daymean", [], declared=0) + b"\n"
    assert hosted_csv(_zip({"complete_daymean.csv": raw}), file="complete_daymean") == raw
    raw = _csv("complete_daymean", ["2020-01-01 00:00:00;0.5;Good"]) + b"\n"
    assert hosted_csv(_zip({"complete_daymean.csv": raw}), file="complete_daymean") == raw


def test_hosted_csv_counts_only_newline_separated_rows() -> None:
    # Unicode line separators inside a row do not split it.
    rows = ["2020-01-01 00:00:00;0.5;Good\u2028x", "2020-01-02 00:00:00;0.6;Good\x85\x1c"]
    raw = _csv("complete_daymean", rows)
    assert hosted_csv(_zip({"complete_daymean.csv": raw}), file="complete_daymean") == raw


def test_hosted_csv_counts_rows_without_values() -> None:
    raw = _csv("complete_daymean", ["2020-01-01 00:00:00;;", "2020-01-02 00:00:00;;"], declared=2)
    assert hosted_csv(_zip({"complete_daymean.csv": raw}), file="complete_daymean") == raw


_VALID = _hosted("complete_daymean")
_STORED_CSV = _csv("complete_daymean", ["2020-01-01 00:00:00;0.5;Good"])


def _stored(member: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("complete_daymean.csv", member)
    return buffer.getvalue()


_STORED = _stored(_STORED_CSV)


def _data_offset(content: bytes) -> int:
    """Offset of the first member's data, after its local file header."""
    name_length, extra_length = struct.unpack_from("<HH", content, 26)
    return 30 + name_length + extra_length


def _damaged_deflate_block(content: bytes) -> bytes:
    damaged = bytearray(content)
    damaged[_data_offset(content)] = 0b111  # final block with the reserved block type 3
    return bytes(damaged)


def _flipped_compressed_bytes(content: bytes) -> bytes:
    damaged = bytearray(content)
    start = _data_offset(content)
    for offset in range(start + 2, start + 12):
        damaged[offset] ^= 0xFF
    return bytes(damaged)


def _with_member_header(content: bytes, *, method: int | None = None, flags: int | None = None) -> bytes:
    """Rewrite the compression method or flags in both the local and central headers."""
    patched = bytearray(content)
    central = content.index(b"PK\x01\x02")
    for flags_at, method_at in ((6, 8), (central + 8, central + 10)):
        if flags is not None:
            struct.pack_into("<H", patched, flags_at, flags)
        if method is not None:
            struct.pack_into("<H", patched, method_at, method)
    return bytes(patched)


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"<html>maintenance</html>", IeEpaFailureReason.CORRUPT_ARCHIVE),
        (_VALID[: len(_VALID) // 2], IeEpaFailureReason.CORRUPT_ARCHIVE),
        (_VALID[:-10], IeEpaFailureReason.CORRUPT_ARCHIVE),
        (_zip({}), IeEpaFailureReason.UNEXPECTED_MEMBERS),
        (_zip({"complete_15min.csv": _csv("complete_15min", [])}), IeEpaFailureReason.UNEXPECTED_MEMBERS),
        (
            _zip({"complete_daymean.csv": _csv("complete_daymean", []), "notes.txt": b"x"}),
            IeEpaFailureReason.UNEXPECTED_MEMBERS,
        ),
        (_hosted("complete_daymean", declared=3), IeEpaFailureReason.ROW_COUNT_MISMATCH),
        (_hosted("complete_daymean", declared=1), IeEpaFailureReason.ROW_COUNT_MISMATCH),
        (_hosted("complete_daymean", declared=0), IeEpaFailureReason.ROW_COUNT_MISMATCH),
        (_hosted("complete_daymean", rows_header=False), IeEpaFailureReason.MALFORMED_CSV),
        (_zip({"complete_daymean.csv": b"#Rows;x\n#Timestamp;Value\n"}), IeEpaFailureReason.MALFORMED_CSV),
        (_zip({"complete_daymean.csv": b"#Rows;0\n"}), IeEpaFailureReason.MALFORMED_CSV),
        (_zip({"complete_daymean.csv": b"#Rows;\xff\n#Timestamp;Value\n"}), IeEpaFailureReason.MALFORMED_CSV),
        (_zip({"complete_daymean.csv": b"#Rows;0\n#Rows;0\n#Timestamp;Value\n"}), IeEpaFailureReason.MALFORMED_CSV),
        # A blank line after the rows is an extra row, not a line terminator.
        (
            _zip({"complete_daymean.csv": _csv("complete_daymean", ["2020-01-01 00:00:00;0.5;Good"]) + b"\n\n"}),
            IeEpaFailureReason.ROW_COUNT_MISMATCH,
        ),
        # Damaged member data: invalid deflate block, flipped compressed bytes,
        # an unsupported compression method and an encrypted member.
        (_damaged_deflate_block(_VALID), IeEpaFailureReason.CORRUPT_ARCHIVE),
        (_flipped_compressed_bytes(_VALID), IeEpaFailureReason.CORRUPT_ARCHIVE),
        (_with_member_header(_STORED, method=1), IeEpaFailureReason.CORRUPT_ARCHIVE),
        (_with_member_header(_STORED, flags=0x1), IeEpaFailureReason.CORRUPT_ARCHIVE),
    ],
    ids=[
        "html-body",
        "half-archive",
        "truncated-archive",
        "no-member",
        "other-member",
        "extra-member",
        "rows-overstated",
        "rows-understated",
        "rows-zero-with-data",
        "no-rows-header",
        "rows-not-integer",
        "no-column-header",
        "rows-not-ascii",
        "rows-repeated",
        "trailing-blank-line",
        "invalid-deflate-block",
        "flipped-compressed-bytes",
        "unsupported-compression",
        "encrypted-member",
    ],
)
def test_invalid_download_is_refused(content: bytes, reason: IeEpaFailureReason) -> None:
    with pytest.raises(InvalidHostedFile) as raised:
        hosted_csv(content, file="complete_daymean")
    assert raised.value.reason is reason


def test_invalid_download_fails_its_series_without_a_payload() -> None:
    sites = {"15021": "DUB"}
    url = f"{BASE}/DUB/15021/S/complete_15min.zip"
    known = _series("15021", "stage_15min")
    transport = FileTransport({url: _hosted("complete_15min", declared=5)})

    acquired = _fetch(transport, sites, ("15021",), (ProductId("stage_15min"),), known_series=known)

    assert not acquired.value
    assert not acquired.failed_requests
    assert {item.series_id for item in acquired.outcomes} == {item.series_id for item in known}
    assert all(item.status is OutcomeStatus.FAILED for item in acquired.outcomes)
    # The failed series are defined alongside their outcomes, so the store can record them.
    assert set(acquired.series) == set(known)
    (call,) = acquired.calls
    assert call.url == url
    assert all(item.calls == (call.acquisition_id,) for item in acquired.outcomes)
    assert acquired.call_station_products == ((call.acquisition_id, (("15021", ProductId("stage_15min")),)),)
    (issue,) = acquired.issues
    assert issue.code == f"source.{IeEpaFailureReason.ROW_COUNT_MISMATCH.value}"
    assert issue.severity == "error"
    assert all(item.reason == issue.message for item in acquired.outcomes)


def test_invalid_download_without_an_established_series_fails_its_request_target() -> None:
    sites = {"15021": "DUB"}
    url = f"{BASE}/DUB/15021/S/complete_15min.zip"
    transport = FileTransport({url: _hosted("complete_15min", declared=5)})

    acquired = _fetch(transport, sites, ("15021",), (ProductId("stage_15min"),))

    assert not acquired.value
    assert not acquired.failed_requests
    # No series is established, so the failure names the station-product and defines no series.
    assert not acquired.series
    (outcome,) = acquired.outcomes
    assert outcome.series_id is None
    assert (outcome.station_id, outcome.product_id) == ("15021", "stage_15min")
    assert outcome.status is OutcomeStatus.FAILED
    (call,) = acquired.calls
    assert call.url == url
    assert outcome.calls == (call.acquisition_id,)
    (issue,) = acquired.issues
    assert issue.code == f"source.{IeEpaFailureReason.ROW_COUNT_MISMATCH.value}"
    assert outcome.reason == issue.message


def test_damaged_file_fails_only_its_series() -> None:
    sites = {"34031": "CAS"}
    daily = f"{BASE}/CAS/34031/Q/complete_daymean.zip"
    instant = f"{BASE}/CAS/34031/Q/complete_15min.zip"
    transport = FileTransport({daily: _damaged_deflate_block(_VALID), instant: _hosted("complete_15min")})
    products = (ProductId("discharge_daily"), ProductId("discharge_15min"))

    acquired = _fetch(transport, sites, ("34031",), products)

    (payload,) = acquired.value
    assert payload.station_products == (("34031", ProductId("discharge_15min")),)
    (outcome,) = acquired.outcomes
    assert (outcome.product_id, outcome.status) == ("discharge_daily", OutcomeStatus.FAILED)
    (issue,) = acquired.issues
    assert issue.code == f"source.{IeEpaFailureReason.CORRUPT_ARCHIVE.value}"


# --- packaged regional folders -----------------------------------------------------------------


def _catalogue_with_sites(tmp_path: Path, sites: dict[str, str] | None = None, *, record_digest: bool = True) -> Path:
    """Copy the packaged catalogue and add an authored ``station_sites.json`` with its descriptor digest."""
    catalogue = tmp_path / "catalogue"
    shutil.copytree(CATALOGUE, catalogue)
    (catalogue / "station_sites.json").unlink(missing_ok=True)
    stations = pl.read_parquet(catalogue / "stations.parquet")["station_id"].to_list()
    if sites is None:
        sites = dict.fromkeys(stations, "ATH") | {"34031": "CAS"}
    content = (json.dumps(sites, sort_keys=True, separators=(",", ":")) + "\n").encode()
    (catalogue / "station_sites.json").write_bytes(content)
    descriptor = json.loads((catalogue / "croissant.json").read_bytes())
    descriptor["distribution"] = [
        item for item in descriptor["distribution"] if item.get("contentUrl") != "station_sites.json"
    ]
    if record_digest:
        descriptor["distribution"].append(
            {"contentUrl": "station_sites.json", "sha256": hashlib.sha256(content).hexdigest()}
        )
    (catalogue / "croissant.json").write_text(json.dumps(descriptor))
    return catalogue


def test_packaged_sites_load_for_every_catalogue_station(tmp_path: Path) -> None:
    sites = load_station_sites(_catalogue_with_sites(tmp_path))

    assert set(sites) == set(pl.read_parquet(CATALOGUE / "stations.parquet")["station_id"])
    assert sites["34031"] == "CAS"
    assert sites["25046"] == "ATH"


def test_tampered_station_sites_are_refused(tmp_path: Path) -> None:
    catalogue = _catalogue_with_sites(tmp_path)
    path = catalogue / "station_sites.json"
    path.write_bytes(path.read_bytes().replace(b'"CAS"', b'"DUB"'))
    with pytest.raises(FatalContractError, match="checksum"):
        load_station_sites(catalogue)


def test_station_sites_need_a_descriptor_digest(tmp_path: Path) -> None:
    with pytest.raises(FatalContractError, match="digest"):
        load_station_sites(_catalogue_with_sites(tmp_path, record_digest=False))


@pytest.mark.parametrize(
    "change",
    [
        lambda sites: sites.pop("34031"),
        lambda sites: sites.update({"99999": "ATH"}),
        lambda sites: sites.update({"34031": "CA/S"}),
        lambda sites: sites.update({"34031": 7}),
    ],
    ids=["missing-station", "extra-station", "unsafe-folder", "non-string-folder"],
)
def test_station_sites_must_cover_exactly_the_catalogue_with_safe_folders(tmp_path: Path, change) -> None:
    stations = pl.read_parquet(CATALOGUE / "stations.parquet")["station_id"].to_list()
    sites: dict = dict.fromkeys(stations, "ATH")
    change(sites)
    with pytest.raises(FatalContractError):
        load_station_sites(_catalogue_with_sites(tmp_path, sites))


def test_planner_uses_the_packaged_regional_folder(tmp_path: Path) -> None:
    url = f"{BASE}/CAS/34031/Q/complete_daymean.zip"
    transport = FileTransport({url: _hosted("complete_daymean")})
    planner = IeEpaRequestPlanner(load_station_sites(_catalogue_with_sites(tmp_path)))

    acquired = execute_planned_acquisition(
        planner, _needs(("34031",), (ProductId("discharge_daily"),)), config(), transport
    )

    assert transport.urls == [url]
    (payload,) = acquired.value
    assert payload.origin.url == url


def test_declared_stages_plan_from_the_packaged_regional_folders() -> None:
    stages = ie_epa_declaration.observations.stages
    packaged = json.loads((CATALOGUE / "station_sites.json").read_bytes())

    plan = stages.request_planner.plan_observations(_needs(("34031",), (ProductId("discharge_daily"),)), {}, config())

    (request,) = plan.requests
    assert request.request.url == f"{BASE}/{packaged['34031']}/34031/Q/complete_daymean.zip"
    assert not hasattr(stages, "fetch")
