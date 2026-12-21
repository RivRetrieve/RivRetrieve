"""fi_syke retrieval behavior (#756): nextLink pagination, empty answers, Lippu flags."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import MappingProxyType

import polars as pl
import pytest

from rivretrieve._internal.catalogues.source_series import catalogue_series
from rivretrieve._internal.conversion import convert, validate_native_rows
from rivretrieve._internal.engine import (
    Daily,
    DailyLabelTime,
    DayDefinition,
    FetchWindow,
    Payload,
    RenderedWindow,
    RequestedWindow,
    SourceCallOrigin,
    UnknownTemporalSupport,
    WindowEndpoint,
    _make_fetch_window,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProductId
from rivretrieve._internal.providers.fi_syke.config import config
from rivretrieve._internal.providers.fi_syke.fetch import FiSykeRequestPlanner
from rivretrieve._internal.providers.fi_syke.generate_catalogue import station_native_table
from rivretrieve._internal.providers.fi_syke.parse import parse
from rivretrieve._internal.providers.fi_syke.series import describe_series
from rivretrieve._internal.source_series import (
    ClippingAxis,
    EvidenceState,
    OutcomeStatus,
    SeriesScope,
    admission,
    stable_id,
)
from rivretrieve._internal.transport import (
    TransportFailure,
    TransportFailureCategory,
    TransportFailureReason,
    TransportRequest,
    TransportResponse,
)
from tests._catalogue import catalogue_reader
from tests._planner_helpers import execute_planner_fetch

_RETRIEVED_AT = datetime(2026, 11, 8, 12, 0, 0, tzinfo=UTC)
_DISCHARGE = ProductId("discharge_reported")
_STAGE = ProductId("stage_reported")
_TEMPERATURE = ProductId("water_temperature_reported")


def _window(start: datetime, end: datetime) -> FetchWindow:
    return _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(end))


def _rendered(product: ProductId, fetch_window: FetchWindow) -> MappingProxyType:
    return MappingProxyType(
        {
            product: (
                RenderedWindow(fetch_window.start.isoformat() + "Z", fetch_window.end.isoformat() + "Z", fetch_window),
            )
        }
    )


def _row(paikka_id: int, day: int, value: object, *, flag: int | None = None) -> dict[str, object]:
    return {
        "Paikka_Id": paikka_id,
        "Aika": f"1959-01-{day:02d}T00:00:00",
        "Arvo": value,
        "ArvoMin": None,
        "ArvoMax": None,
        "Lippu_id": flag,
        "huomautus": None,
    }


def _page(rows: list[dict[str, object]], *, next_skip: int | None = None) -> bytes:
    document: dict[str, object] = {"odata.metadata": "x", "value": rows}
    if next_skip is not None:
        document["odata.nextLink"] = (
            "https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata/Virtaama"
            f"?$filter=Paikka_Id%20eq%20894%20and%20Aika%20ge%20datetime%271959-01-01T00%3A00%3A00Z%27"
            f"%20and%20Aika%20le%20datetime%271959-01-10T00%3A00%3A00Z%27&$orderby=Aika%20asc&$skip={next_skip}"
        )
    return json.dumps(document).encode()


class _PagedTransport:
    def __init__(self, pages: list[bytes]) -> None:
        self._pages = list(pages)
        self.requests: list[TransportRequest] = []

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        content = self._pages.pop(0)
        return TransportResponse(
            content, 200, _RETRIEVED_AT, "application/json", request.url, dict(request.params or {})
        )


def test_fetch_follows_nextlink_across_pages_and_never_sets_top() -> None:
    pages = [
        _page([_row(894, i, f"{i}.0") for i in range(1, 6)], next_skip=5),
        _page([_row(894, i, f"{i}.0", flag=1 if i == 9 else None) for i in range(6, 10)]),
    ]
    transport = _PagedTransport(pages)
    fetch_window = _window(datetime(1959, 1, 1), datetime(1959, 1, 10))
    result = execute_planner_fetch(
        FiSykeRequestPlanner(),
        "fi_syke",
        ("894",),
        (_DISCHARGE,),
        _rendered(_DISCHARGE, fetch_window),
        fetch_window,
        config(),
        transport,
    )

    assert len(result.value) == 2
    assert not result.failed_requests
    assert all("$top" not in (payload.origin.request_parameters or {}) for payload in result.value)
    assert all("$top" not in request.params for request in transport.requests)

    combined = pl.concat([parse(payload, config()).rows for payload in result.value])
    assert combined.height == 9
    assert combined["value"].to_list() == [float(i) for i in range(1, 10)]

    parsed_pages = [parse(payload, config()) for payload in result.value]
    assert [issue for parsed in parsed_pages for issue in parsed.issues] == []
    flags = [
        flag
        for parsed in parsed_pages
        for flag in parsed.annotations.observation_tables["fi_syke.observations"].rows["Lippu_id"].to_list()
    ]
    assert flags == [None] * 8 + [1]


def test_fetch_never_follows_a_nextlink_to_a_different_entity_set() -> None:
    malicious = json.dumps(
        {
            "odata.metadata": "x",
            "value": [_row(894, 1, "1.0")],
            "odata.nextLink": "https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata/Vedenkorkeus?$skip=5",
        }
    ).encode()
    transport = _PagedTransport([malicious])
    fetch_window = _window(datetime(1959, 1, 1), datetime(1959, 1, 10))
    result = execute_planner_fetch(
        FiSykeRequestPlanner(),
        "fi_syke",
        ("894",),
        (_DISCHARGE,),
        _rendered(_DISCHARGE, fetch_window),
        fetch_window,
        config(),
        transport,
    )

    # The one genuine page is kept; paging simply stops rather than following
    # a nextLink that changes the entity set.
    assert len(result.value) == 1
    assert len(transport.requests) == 1
    assert any(issue.severity == "error" and issue.code == "source.unsupported_structure" for issue in result.issues)
    assert [outcome.status for outcome in result.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert all(ip.parsed.rows.is_empty() for ip in result.interpretations)
    assert all(ip.parsed.inventories == () for ip in result.interpretations)


def _payload(content: bytes, *, product: ProductId = _DISCHARGE) -> Payload:
    fetch_window = _window(datetime(1959, 1, 1), datetime(1959, 1, 10))
    response = TransportResponse(
        content,
        200,
        _RETRIEVED_AT,
        "application/json",
        "https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata/Virtaama",
        {},
    )
    return Payload(
        source_coordinates=config().products[product].coordinates,
        station_products=(("894", product),),
        fetch_window=fetch_window,
        content=content,
        origin=SourceCallOrigin.from_response(response),
        prerequisite_calls=(),
    )


def test_parse_malformed_payload_emits_failed_outcome_and_unsupported_structure_issue() -> None:
    parsed = parse(_payload(b"{not-valid-json"), config())
    assert parsed.rows.is_empty()
    assert parsed.inventories == ()
    assert [outcome.status for outcome in parsed.outcomes] == [OutcomeStatus.FAILED]
    assert len(parsed.issues) == 1
    assert parsed.issues[0].severity == "error"
    assert parsed.issues[0].code == "source.unsupported_structure"


def test_fetch_stops_immediately_on_malformed_page_and_sanitizes_prior_pages() -> None:
    malformed_page = json.dumps(
        {
            "odata.metadata": "x",
            "value": [{"Paikka_Id": 894, "Aika": "not-a-timestamp", "Arvo": "1.0", "Lippu_id": None}],
            "odata.nextLink": (
                "https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata/Virtaama"
                "?$filter=Paikka_Id%20eq%20894%20and%20Aika%20ge%20datetime%271959-01-01T00%3A00%3A00Z%27"
                "%20and%20Aika%20le%20datetime%271959-01-10T00%3A00%3A00Z%27&$orderby=Aika%20asc&$skip=10"
            ),
        }
    ).encode()
    pages = [
        _page([_row(894, 1, "1.0")], next_skip=5),
        malformed_page,
        _page([_row(894, 2, "2.0")]),
    ]
    transport = _PagedTransport(pages)
    fetch_window = _window(datetime(1959, 1, 1), datetime(1959, 1, 10))
    result = execute_planner_fetch(
        FiSykeRequestPlanner(),
        "fi_syke",
        ("894",),
        (_DISCHARGE,),
        _rendered(_DISCHARGE, fetch_window),
        fetch_window,
        config(),
        transport,
    )

    assert len(transport.requests) == 2
    assert len(result.value) == 2
    assert all(ip.parsed.rows.is_empty() for ip in result.interpretations)
    assert all(ip.parsed.inventories == () for ip in result.interpretations)
    all_outcomes = [*result.outcomes, *(o for ip in result.interpretations for o in ip.parsed.outcomes)]
    assert [outcome.status for outcome in all_outcomes] == [OutcomeStatus.UNRESOLVED]
    structure_issues = [issue for issue in result.issues if issue.code == "source.unsupported_structure"]
    assert len(structure_issues) == 1
    assert structure_issues[0].severity == "error"


def test_fetch_cursor_cycle_stops_with_error_issue_and_unresolved_outcome() -> None:
    pages = [
        _page([_row(894, 1, "1.0")], next_skip=5),
        _page([_row(894, 2, "2.0")], next_skip=5),
    ]
    transport = _PagedTransport(pages)
    fetch_window = _window(datetime(1959, 1, 1), datetime(1959, 1, 10))
    result = execute_planner_fetch(
        FiSykeRequestPlanner(),
        "fi_syke",
        ("894",),
        (_DISCHARGE,),
        _rendered(_DISCHARGE, fetch_window),
        fetch_window,
        config(),
        transport,
    )

    assert len(transport.requests) == 2
    assert all(ip.parsed.rows.is_empty() for ip in result.interpretations)
    assert [outcome.status for outcome in result.outcomes] == [OutcomeStatus.UNRESOLVED]
    assert len(result.issues) == 1
    assert result.issues[0].severity == "error"
    assert result.issues[0].code == "source.acquisition_incomplete"


@pytest.mark.parametrize("bad_value", [True, False])
def test_parse_rejects_boolean_arvo(bad_value: bool) -> None:
    parsed = parse(_payload(_page([_row(894, 1, bad_value)])), config())
    assert parsed.rows.is_empty()
    assert [outcome.status for outcome in parsed.outcomes] == [OutcomeStatus.FAILED]
    assert len(parsed.issues) == 1
    assert parsed.issues[0].code == "source.unsupported_structure"


@pytest.mark.parametrize(
    "overrides",
    [
        {"Paikka_Id": True},
        {"Suure_Id": True},
        {"Tila_Id": True},
        {"KoordErTmIta": True},
        {"KoordErTmPohj": False},
    ],
)
def test_station_native_table_rejects_boolean_integer_fields(overrides: dict[str, object]) -> None:
    row: dict[str, object] = {
        "Paikka_Id": 894,
        "Suure_Id": 1,
        "Nro": "1234",
        "Nimi": "Test",
        "KuntaNimi": "Test",
        "VesalNimi": "Test",
        "PaaVesalNimi": "Test",
        "KoordErTmIta": 385000,
        "KoordErTmPohj": 6670000,
        "KoordYkIta": 3385000,
        "KoordYkPohj": 6670000,
        "KoordLat": "60.1",
        "KoordLong": "24.9",
        **overrides,
    }
    with pytest.raises(FatalContractError):
        station_native_table([row], retrieved_at=_RETRIEVED_AT)


def test_fetch_reports_a_transport_failure_without_crashing() -> None:
    class _FailingTransport:
        def send(self, request: TransportRequest) -> TransportResponse:
            raise TransportFailure(
                request,
                TransportFailureReason.HTTP_STATUS,
                1,
                status_code=503,
                category=TransportFailureCategory.HTTP_STATUS,
            )

    fetch_window = _window(datetime(1959, 1, 1), datetime(1959, 1, 10))
    result = execute_planner_fetch(
        FiSykeRequestPlanner(),
        "fi_syke",
        ("894",),
        (_DISCHARGE,),
        _rendered(_DISCHARGE, fetch_window),
        fetch_window,
        config(),
        _FailingTransport(),
    )
    assert not result.value
    assert len(result.failed_requests) == 1
    assert result.failed_requests[0].series.station_id == "894"


@pytest.mark.parametrize("product", [_DISCHARGE, _STAGE, _TEMPERATURE])
def test_parse_empty_response_is_an_empty_outcome_not_a_failure(product: ProductId) -> None:
    transport = _PagedTransport([_page([])])
    fetch_window = _window(datetime(2030, 1, 1), datetime(2030, 1, 10))
    result = execute_planner_fetch(
        FiSykeRequestPlanner(),
        "fi_syke",
        ("894",),
        (product,),
        _rendered(product, fetch_window),
        fetch_window,
        config(),
        transport,
    )
    parsed = parse(result.value[0], config())
    assert parsed.rows.height == 0
    assert parsed.outcomes[0].status is OutcomeStatus.EMPTY


@pytest.mark.parametrize(
    ("product", "expected_unit", "expected_target", "expected_factor"),
    [
        (_DISCHARGE, "m3/s", "m3/s", 1.0),
        (_STAGE, "cm", "m", 0.01),
        (_TEMPERATURE, "°C", "degC", 1.0),
    ],
)
def test_admission_supports_all_three_products_with_correct_native_unit_and_factor(
    product: ProductId, expected_unit: str, expected_target: str, expected_factor: float
) -> None:
    series = describe_series("894", str(product))
    fact = series.facts[0]
    assert fact.source_unit.value == expected_unit
    result = admission(fact)
    assert result.status == "supported"
    assert result.target_unit == expected_target
    assert result.factor == expected_factor


def test_stage_series_carries_above_sea_level_vertical_reference_others_do_not() -> None:
    stage = describe_series("1721", str(_STAGE)).facts[0]
    discharge = describe_series("894", str(_DISCHARGE)).facts[0]
    temperature = describe_series("1685", str(_TEMPERATURE)).facts[0]
    assert stage.vertical_reference.value == "above_sea_level"
    assert discharge.vertical_reference.state == "not_established"
    assert temperature.vertical_reference.state == "not_established"


@pytest.mark.parametrize(
    ("station_id", "product"),
    [
        ("894", _DISCHARGE),
        ("1721", _STAGE),
        ("1685", _TEMPERATURE),
    ],
)
def test_describe_series_matches_packaged_catalogue_series_id_and_facts(station_id: str, product: ProductId) -> None:
    artifact = catalogue_reader("fi_syke").artifact
    materialized, _ = catalogue_series(
        artifact,
        scope=SeriesScope(provider_ids=("fi_syke",), station_ids=(station_id,), product_ids=(str(product),)),
    )
    assert len(materialized) == 1
    cat_series = materialized[0]

    parsed_series = describe_series(station_id, str(product))

    assert parsed_series.series_id == cat_series.series_id
    assert parsed_series.series_id == stable_id("fi_syke", station_id, f"fi_syke/{product}", None)
    assert parsed_series.facts == cat_series.facts
    assert parsed_series.facts[0].facts_id == cat_series.facts[0].facts_id
    assert parsed_series.facts[0].facts_id == stable_id(parsed_series.facts[0].model_dump_json(exclude={"facts_id"}))


def test_water_temperature_facts_and_semantics_allow_non_midnight_timestamps() -> None:
    temp_fact = describe_series("1664", str(_TEMPERATURE)).facts[0]
    assert temp_fact.frequency.state is EvidenceState.SOURCE_SILENT
    assert temp_fact.frequency.value is None
    assert temp_fact.clipping_axis is ClippingAxis.SOURCE_TIMESTAMP
    assert temp_fact.label_time is None
    assert config().products[_TEMPERATURE].semantics == UnknownTemporalSupport()

    for product in (_DISCHARGE, _STAGE):
        fact = describe_series("894", str(product)).facts[0]
        assert fact.frequency.state is EvidenceState.KNOWN
        assert fact.frequency.value == "P1D"
        assert fact.clipping_axis is ClippingAxis.CALENDAR_DATE
        assert fact.label_time == "00:00:00"
        assert config().products[product].semantics == Daily(DayDefinition("unknown"), DailyLabelTime("00:00:00"))


def test_parse_and_convert_preserve_mixed_non_midnight_water_temperature_rows() -> None:
    rows = [
        {"Paikka_Id": 1664, "Aika": "2014-10-25T00:00:00", "Arvo": "4.4"},
        {"Paikka_Id": 1664, "Aika": "2014-10-26T00:00:00", "Arvo": "2.5"},
        {"Paikka_Id": 1664, "Aika": "2014-10-26T07:00:00", "Arvo": "2.6"},
        {"Paikka_Id": 1664, "Aika": "2014-10-26T08:00:00", "Arvo": "2.4"},
        {"Paikka_Id": 1664, "Aika": "2014-10-27T07:00:00", "Arvo": "5.0"},
        {"Paikka_Id": 1664, "Aika": "2014-10-27T08:00:00", "Arvo": "5.1"},
    ]
    fetch_window = _window(datetime(2014, 10, 23, 0, 0), datetime(2014, 10, 29, 23, 59, 59, 999999))
    response = TransportResponse(
        _page(rows),
        200,
        _RETRIEVED_AT,
        "application/json",
        "https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata/LampoPintavesi",
        {},
    )
    payload = Payload(
        source_coordinates=config().products[_TEMPERATURE].coordinates,
        station_products=(("1664", _TEMPERATURE),),
        fetch_window=fetch_window,
        content=response.content,
        origin=SourceCallOrigin.from_response(response),
        prerequisite_calls=(),
    )
    parsed = parse(payload, config())
    assert parsed.issues == ()
    validate_native_rows(parsed.rows, config().products, series=parsed.series)

    requested = RequestedWindow(
        WindowEndpoint.from_datetime(datetime(2014, 10, 25, 0, 0, 0)),
        WindowEndpoint.from_datetime(datetime(2014, 10, 27, 23, 59, 59, 999999)),
    )
    converted = convert(parsed.rows, config(), requested, series=parsed.series)
    assert converted.issues == ()
    sorted_rows = converted.value.sort("time")
    assert sorted_rows["unit"].unique().to_list() == ["degC"]
    assert sorted_rows["time_zone"].unique().to_list() == ["unknown"]
    assert list(zip(sorted_rows["time"].to_list(), sorted_rows["value"].to_list(), strict=True)) == [
        (datetime(2014, 10, 25, 0, 0), 4.4),
        (datetime(2014, 10, 26, 0, 0), 2.5),
        (datetime(2014, 10, 26, 7, 0), 2.6),
        (datetime(2014, 10, 26, 8, 0), 2.4),
        (datetime(2014, 10, 27, 7, 0), 5.0),
        (datetime(2014, 10, 27, 8, 0), 5.1),
    ]


@pytest.mark.parametrize("product", [_DISCHARGE, _STAGE])
def test_validate_native_rows_still_rejects_non_midnight_discharge_and_stage(product: ProductId) -> None:
    row = {
        "Paikka_Id": 894,
        "Aika": "2014-10-26T07:00:00",
        "Arvo": "12.0",
        "ArvoMin": None,
        "ArvoMax": None,
        "Lippu_id": None,
        "huomautus": None,
    }
    parsed = parse(_payload(_page([row]), product=product), config())
    with pytest.raises(FatalContractError, match="timestamp anchor 00:00:00"):
        validate_native_rows(parsed.rows, config().products, series=parsed.series)
