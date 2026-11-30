"""Synthetic checks of Ireland EPA HydroNet (`ie_epa`) file acquisition and download validation."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from rivretrieve._internal.engine import (
    RenderedWindow,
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
from rivretrieve._internal.providers.ie_epa.fetch import (
    IeEpaFailureReason,
    StationFiles,
    fetch,
    file_url,
    read_station_files,
)
from rivretrieve._internal.providers.ie_epa.hosted_file import InvalidHostedFile, hosted_csv
from rivretrieve._internal.providers.ie_epa.series import SERIES_DEFINITIONS
from rivretrieve._internal.source_acquisition import SourceRequestTarget, SourceResponseMeaning
from rivretrieve._internal.source_series import OutcomeStatus, SeriesScope, SourceSeries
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


def _files(**stations: tuple[str, tuple[str, ...]]) -> dict[str, StationFiles]:
    return {
        station: StationFiles(site_no=site_no, listed=frozenset(ProductId(item) for item in listed))
        for station, (site_no, listed) in stations.items()
    }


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


def _fetch(
    transport: FileTransport,
    files: dict[str, StationFiles],
    stations: tuple[str, ...],
    products: tuple[ProductId, ...],
    *,
    known_series: tuple[SourceSeries, ...] = (),
    scope: SeriesScope | None = None,
) -> SourceAcquisition:
    rendered: dict[ProductId, tuple[RenderedWindow, ...]] = dict.fromkeys(products, ())
    return fetch(
        stations,
        products,
        rendered,
        FETCH_WINDOW,
        config(),
        transport,
        scope=scope,
        known_series=known_series,
        station_files=files,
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


@pytest.mark.parametrize("value", ["", "CA/S", " CAS", "../x"])
def test_station_files_refuse_unsafe_site_numbers(value: str) -> None:
    with pytest.raises(FatalContractError):
        StationFiles(site_no=value, listed=frozenset())


def test_station_files_read_listing_from_catalogue_availability() -> None:
    pairs = pl.read_parquet(CATALOGUE / "station_products.parquet")
    files = read_station_files(pairs, {"25046": "ATH", "34031": "CAS"})
    # 25046 is level-only: its file list names no Q full-history file.
    assert files["25046"] == StationFiles("ATH", frozenset({ProductId("stage_15min"), ProductId("stage_daily")}))
    assert files["34031"].site_no == "CAS"
    assert ProductId("discharge_daily") in files["34031"].listed


def test_station_files_require_a_site_for_every_requested_station() -> None:
    pairs = pl.read_parquet(CATALOGUE / "station_products.parquet")
    with pytest.raises(FatalContractError):
        read_station_files(pairs, {"99999": "ATH"})


# --- acquisition -------------------------------------------------------------------------------


def test_each_product_downloads_its_full_history_file_once() -> None:
    files = _files(**{"34031": ("CAS", tuple(ALL_PRODUCTS))})
    responses: dict[str, bytes | int | TransportFailureReason] = {
        f"{BASE}/CAS/34031/{parameter}/{name}.zip": _hosted(name)
        for parameter in ("S", "Q")
        for name in ("complete_daymean", "complete_15min")
    }
    transport = FileTransport(responses)

    acquired = _fetch(transport, files, ("34031",), ALL_PRODUCTS)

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


def test_stage_15min_variants_share_one_download() -> None:
    files = _files(**{"15021": ("DUB", ("stage_15min",))})
    url = f"{BASE}/DUB/15021/S/complete_15min.zip"
    transport = FileTransport({url: _hosted("complete_15min")})
    known = _series("15021", "stage_15min")
    assert {item.variant for item in known} == {"relative", "absolute"}

    acquired = _fetch(transport, files, ("15021",), (ProductId("stage_15min"),), known_series=known)

    assert transport.urls == [url]
    (payload,) = acquired.value
    assert set(payload.known_series) == set(known)


def test_failed_shared_stage_download_fails_both_variants() -> None:
    files = _files(**{"15021": ("DUB", ("stage_15min",))})
    url = f"{BASE}/DUB/15021/S/complete_15min.zip"
    transport = FileTransport({url: TransportFailureReason.RETRY_EXHAUSTED})
    known = _series("15021", "stage_15min")

    acquired = _fetch(transport, files, ("15021",), (ProductId("stage_15min"),), known_series=known)

    assert transport.urls == [url]
    assert not acquired.value
    assert {event.series for event in acquired.failed_requests} == set(known)
    assert len({event.call_id for event in acquired.failed_requests}) == 1


def test_each_file_fails_independently() -> None:
    files = _files(**{"34031": ("CAS", tuple(ALL_PRODUCTS))})
    responses: dict[str, bytes | int | TransportFailureReason] = {
        f"{BASE}/CAS/34031/S/complete_daymean.zip": TransportFailureReason.RETRY_EXHAUSTED,
        f"{BASE}/CAS/34031/S/complete_15min.zip": _hosted("complete_15min"),
        f"{BASE}/CAS/34031/Q/complete_daymean.zip": _hosted("complete_daymean"),
        f"{BASE}/CAS/34031/Q/complete_15min.zip": _zip({"wrong.csv": b""}),
    }
    acquired = _fetch(FileTransport(responses), files, ("34031",), ALL_PRODUCTS)

    assert {payload.station_products for payload in acquired.value} == {
        (("34031", ProductId("stage_15min")),),
        (("34031", ProductId("discharge_daily")),),
    }
    assert [(event.series.station_id, event.series.product_id) for event in acquired.failed_requests] == [
        ("34031", "stage_daily")
    ]
    assert {(item.product_id, item.status) for item in acquired.outcomes} == {("discharge_15min", OutcomeStatus.FAILED)}


@pytest.mark.parametrize(
    ("listed", "reason"),
    [((), IeEpaFailureReason.FILE_NOT_LISTED), (("discharge_daily",), IeEpaFailureReason.LISTED_FILE_MISSING)],
)
def test_missing_file_is_a_failure_with_its_listing_reason(listed: tuple[str, ...], reason: IeEpaFailureReason) -> None:
    files = _files(**{"25046": ("ATH", listed)})
    url = f"{BASE}/ATH/25046/Q/complete_daymean.zip"
    transport = FileTransport({url: 404})
    known = _series("25046", "discharge_daily")

    acquired = _fetch(transport, files, ("25046",), (ProductId("discharge_daily"),), known_series=known)

    # The file is requested whatever the catalogue says; the station file list is never fetched.
    assert transport.urls == [url]
    assert not acquired.value
    (event,) = acquired.failed_requests
    assert event.series == known[0]
    assert event.failure.status_code == 404
    # Never a covered empty answer: the engine must not read this 404 as "no observations".
    assert event.meaning is SourceResponseMeaning.UNSPECIFIED
    assert not acquired.outcomes
    (issue,) = acquired.issues
    assert issue.code == f"source.{reason.value}"
    assert issue.details is not None
    assert issue.details["reason"] == reason.value
    assert issue.details["request_url"] == url
    assert issue.details["station_id"] == "25046"
    assert issue.details["product_id"] == "discharge_daily"
    assert issue.details["call_id"] == event.call_id


def test_listing_reasons_have_distinct_wording() -> None:
    url = f"{BASE}/ATH/25046/Q/complete_daymean.zip"
    messages = {}
    for listed in ((), ("discharge_daily",)):
        acquired = _fetch(
            FileTransport({url: 404}),
            _files(**{"25046": ("ATH", listed)}),
            ("25046",),
            (ProductId("discharge_daily"),),
        )
        (issue,) = acquired.issues
        messages[listed] = issue.message
    assert "does not list" in messages[()]
    assert "lists" in messages[("discharge_daily",)] and "missing" in messages[("discharge_daily",)]


def test_unknown_station_product_returns_data_once_published() -> None:
    files = _files(**{"25046": ("ATH", ())})
    url = f"{BASE}/ATH/25046/Q/complete_daymean.zip"
    content = _hosted("complete_daymean")

    acquired = _fetch(FileTransport({url: content}), files, ("25046",), (ProductId("discharge_daily"),))

    (payload,) = acquired.value
    assert payload.content == content
    assert not acquired.issues


def test_other_http_failures_carry_no_listing_reason() -> None:
    files = _files(**{"25046": ("ATH", ())})
    url = f"{BASE}/ATH/25046/Q/complete_daymean.zip"

    acquired = _fetch(FileTransport({url: 500}), files, ("25046",), (ProductId("discharge_daily"),))

    (event,) = acquired.failed_requests
    assert event.failure.status_code == 500
    assert event.series == SourceRequestTarget("25046", "discharge_daily")
    assert not acquired.issues


def test_station_outside_the_catalogue_is_a_contract_error() -> None:
    with pytest.raises(FatalContractError):
        _fetch(FileTransport({}), _files(), ("34031",), (ProductId("discharge_daily"),))


# --- download validation -----------------------------------------------------------------------


def test_hosted_csv_returns_the_single_member() -> None:
    raw = _csv("complete_daymean", ["2020-01-01 00:00:00;0.5;Good"])
    assert hosted_csv(_zip({"complete_daymean.csv": raw}), file="complete_daymean") == raw


def test_hosted_csv_accepts_an_empty_file() -> None:
    raw = _csv("complete_daymean", [], declared=0)
    assert hosted_csv(_zip({"complete_daymean.csv": raw}), file="complete_daymean") == raw


def test_hosted_csv_counts_rows_without_values() -> None:
    raw = _csv("complete_daymean", ["2020-01-01 00:00:00;;", "2020-01-02 00:00:00;;"], declared=2)
    assert hosted_csv(_zip({"complete_daymean.csv": raw}), file="complete_daymean") == raw


_VALID = _hosted("complete_daymean")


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
        (_zip({"complete_daymean.csv": b"#Rows;0\n#Timestamp;Value\n\xff"}), IeEpaFailureReason.MALFORMED_CSV),
    ],
)
def test_invalid_download_is_refused(content: bytes, reason: IeEpaFailureReason) -> None:
    with pytest.raises(InvalidHostedFile) as raised:
        hosted_csv(content, file="complete_daymean")
    assert raised.value.reason is reason


def test_invalid_download_fails_its_series_without_a_payload() -> None:
    files = _files(**{"15021": ("DUB", ("stage_15min",))})
    url = f"{BASE}/DUB/15021/S/complete_15min.zip"
    known = _series("15021", "stage_15min")
    transport = FileTransport({url: _hosted("complete_15min", declared=5)})

    acquired = _fetch(transport, files, ("15021",), (ProductId("stage_15min"),), known_series=known)

    assert not acquired.value
    assert not acquired.failed_requests
    assert {item.series_id for item in acquired.outcomes} == {item.series_id for item in known}
    assert all(item.status is OutcomeStatus.FAILED for item in acquired.outcomes)
    (call,) = acquired.calls
    assert call.url == url
    assert all(item.calls == (call.acquisition_id,) for item in acquired.outcomes)
    assert acquired.call_station_products == ((call.acquisition_id, (("15021", ProductId("stage_15min")),)),)
    (issue,) = acquired.issues
    assert issue.code == f"source.{IeEpaFailureReason.ROW_COUNT_MISMATCH.value}"
    assert issue.severity == "error"
    assert all(item.reason == issue.message for item in acquired.outcomes)
