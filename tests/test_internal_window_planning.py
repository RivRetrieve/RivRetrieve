from __future__ import annotations

from dataclasses import fields
from datetime import datetime

import pytest

from rivretrieve._internal import engine, window_planning
from rivretrieve._internal.primitives import ProductId


def _fetch(start: datetime, end: datetime) -> engine.FetchWindow:
    return engine._make_fetch_window(
        engine.WindowEndpoint.from_datetime(start), engine.WindowEndpoint.from_datetime(end)
    )


def _declaration(
    granularity: str,
    rendering: engine.WindowRenderingVocabulary,
    stop: engine.StopConvention = engine.StopConvention.INCLUSIVE,
    size: int | None = None,
) -> engine.WindowDeclaration:
    return engine.WindowDeclaration(engine.WindowGranularity(granularity), rendering, stop, size)


def _pairs(windows: tuple[engine.RenderedWindow, ...]) -> tuple[tuple[str, str | None], ...]:
    return tuple((window.start, window.stop) for window in windows)


@pytest.mark.parametrize(
    ("case", "start", "end", "declaration", "expected"),
    [
        (
            "ba_fhmzbih",
            datetime(2020, 7, 1, 0, 30),
            datetime(2020, 7, 1, 23),
            _declaration("none", engine.WindowRenderingVocabulary.NONE),
            (),
        ),
        (
            "ch_foen",
            datetime(2020, 1, 1, 12, 34, 56),
            datetime(2021, 1, 1, 23, 45),
            _declaration(
                "capped-span", engine.WindowRenderingVocabulary.ISO_INSTANT, engine.StopConvention.EXCLUSIVE, 366
            ),
            (("2020-01-01T00:00:00Z", "2021-01-01T00:00:00Z"), ("2021-01-01T00:00:00Z", "2021-01-02T00:00:00Z")),
        ),
        (
            "cz_chmi",
            datetime(2019, 12, 20),
            datetime(2021, 1, 10),
            _declaration("year", engine.WindowRenderingVocabulary.YEAR),
            (("2019", None), ("2020", None), ("2021", None)),
        ),
        (
            "fr_hubeau",
            datetime(2021, 1, 1, 12),
            datetime(2022, 1, 1, 13),
            _declaration("capped-span", engine.WindowRenderingVocabulary.DATE, size=365),
            (("2021-01-01", "2021-12-31"), ("2022-01-01", "2022-01-01")),
        ),
        (
            "fr_hydroportail",
            datetime(2021, 1, 1, 12),
            datetime(2022, 1, 1, 13),
            _declaration("capped-span", engine.WindowRenderingVocabulary.DATE_DMY, size=365),
            (("01/01/2021", "31/12/2021"), ("01/01/2022", "01/01/2022")),
        ),
        (
            "year_month_date",
            datetime(2019, 12, 20),
            datetime(2020, 1, 10),
            _declaration("year-month", engine.WindowRenderingVocabulary.DATE),
            (("2019-12-01", "2019-12-31"), ("2020-01-01", "2020-01-31")),
        ),
        (
            "year_date",
            datetime(2019, 12, 20),
            datetime(2020, 1, 10),
            _declaration("year", engine.WindowRenderingVocabulary.DATE),
            (("2019-01-01", "2019-12-31"), ("2020-01-01", "2020-12-31")),
        ),
        (
            "lt_lhmt",
            datetime(2019, 12, 20),
            datetime(2020, 1, 10),
            _declaration("year-month", engine.WindowRenderingVocabulary.YEAR_MONTH),
            (("2019-12", None), ("2020-01", None)),
        ),
        (
            "pl_imgw",
            datetime(2020, 7, 1, 0, 30),
            datetime(2020, 7, 1, 23),
            _declaration("none", engine.WindowRenderingVocabulary.NONE),
            (),
        ),
        (
            "th_thaiwater",
            datetime(2021, 1, 1, 12),
            datetime(2022, 1, 1, 13),
            _declaration("capped-span", engine.WindowRenderingVocabulary.DATE, size=365),
            (("2021-01-01", "2021-12-31"), ("2022-01-01", "2022-01-01")),
        ),
        (
            "n_year_chunk_date_20y",
            datetime(2010, 7, 15),
            datetime(2031, 2, 3),
            _declaration("n-year-chunk", engine.WindowRenderingVocabulary.DATE, size=20),
            (("2010-07-15", "2029-12-31"), ("2030-01-01", "2031-02-03")),
        ),
        (
            "n_year_chunk_date_1y",
            datetime(2010, 7, 15),
            datetime(2012, 2, 3),
            _declaration("n-year-chunk", engine.WindowRenderingVocabulary.DATE, size=1),
            (("2010-07-15", "2010-12-31"), ("2011-01-01", "2011-12-31"), ("2012-01-01", "2012-02-03")),
        ),
    ],
)
def test_surveyed_provider_window_renderings_are_byte_exact(
    case: str,
    start: datetime,
    end: datetime,
    declaration: engine.WindowDeclaration,
    expected: tuple[tuple[str, str | None], ...],
) -> None:
    windows = window_planning.plan_windows(_fetch(start, end), declaration)
    assert _pairs(windows) == expected


def test_product_window_declarations_keep_product_variants_separate_from_product_config() -> None:
    hourly = _declaration("year-month", engine.WindowRenderingVocabulary.DATE)
    daily = _declaration("year", engine.WindowRenderingVocabulary.DATE)
    point = _declaration("n-year-chunk", engine.WindowRenderingVocabulary.DATE, size=1)
    daily_chunks = _declaration("n-year-chunk", engine.WindowRenderingVocabulary.DATE, size=20)
    jp = engine.ProductWindowDeclarations(
        {ProductId("stage_hourly_mean"): hourly, ProductId("discharge_daily_mean"): daily}
    )
    za = engine.ProductWindowDeclarations(
        {
            ProductId("discharge_instantaneous"): point,
            ProductId("discharge_daily_mean"): daily_chunks,
        }
    )

    assert jp.products[ProductId("stage_hourly_mean")] is hourly
    assert jp.products[ProductId("discharge_daily_mean")] is daily
    assert za.products[ProductId("discharge_instantaneous")] is point
    assert za.products[ProductId("discharge_daily_mean")] is daily_chunks
    assert _pairs(window_planning.plan_windows(_fetch(datetime(2019, 12, 20), datetime(2020, 1, 10)), hourly)) == (
        ("2019-12-01", "2019-12-31"),
        ("2020-01-01", "2020-01-31"),
    )
    assert _pairs(window_planning.plan_windows(_fetch(datetime(2010, 7, 15), datetime(2012, 2, 3)), point)) == (
        ("2010-07-15", "2010-12-31"),
        ("2011-01-01", "2011-12-31"),
        ("2012-01-01", "2012-02-03"),
    )
    with pytest.raises(TypeError):
        jp.products[ProductId("new")] = hourly  # type: ignore[index]
    assert tuple(field.name for field in fields(engine.ProductConfig)) == (
        "coordinates",
        "unit",
        "semantics",
    )


def test_inclusive_and_exclusive_stop_rendering_are_exact() -> None:
    day = _fetch(datetime(2020, 2, 29, 12), datetime(2020, 2, 29, 12))
    assert _pairs(window_planning.plan_windows(day, _declaration("date", engine.WindowRenderingVocabulary.DATE))) == (
        ("2020-02-29", "2020-02-29"),
    )
    assert _pairs(
        window_planning.plan_windows(
            day,
            _declaration("date", engine.WindowRenderingVocabulary.DATE, engine.StopConvention.EXCLUSIVE),
        )
    ) == (("2020-02-29", "2020-03-01"),)
    instant = _fetch(datetime(2020, 2, 29, 12), datetime(2020, 2, 29, 12, 0, 0, 1))
    assert _pairs(
        window_planning.plan_windows(instant, _declaration("iso-instant", engine.WindowRenderingVocabulary.ISO_INSTANT))
    ) == (("2020-02-29T12:00:00Z", "2020-02-29T12:00:00.000001Z"),)
    assert _pairs(
        window_planning.plan_windows(
            instant,
            _declaration(
                "iso-instant",
                engine.WindowRenderingVocabulary.ISO_INSTANT,
                engine.StopConvention.EXCLUSIVE,
            ),
        )
    ) == (("2020-02-29T12:00:00Z", "2020-02-29T12:00:00.000002Z"),)


def test_unknown_window_granularity_is_refused() -> None:
    declaration = _declaration("fortnightly", engine.WindowRenderingVocabulary.DATE)
    with pytest.raises(ValueError, match="unknown window granularity 'fortnightly'"):
        window_planning.plan_windows(_fetch(datetime(2020, 1, 1), datetime(2020, 1, 2)), declaration)


@pytest.mark.parametrize(
    ("declaration", "requirement"),
    [
        (_declaration("iso-instant", engine.WindowRenderingVocabulary.DATE), "size None and iso-instant rendering"),
        (_declaration("date", engine.WindowRenderingVocabulary.YEAR), "size None and date rendering"),
        (_declaration("year", engine.WindowRenderingVocabulary.YEAR_MONTH), "size None and year or date rendering"),
        (
            _declaration("year-month", engine.WindowRenderingVocabulary.YEAR),
            "size None and year-month or date rendering",
        ),
        (
            _declaration("n-year-chunk", engine.WindowRenderingVocabulary.DATE),
            "a positive size and date or year rendering",
        ),
        (
            _declaration("capped-span", engine.WindowRenderingVocabulary.YEAR, size=2),
            "a positive size and date, date-dmy, or iso-instant rendering",
        ),
        (_declaration("none", engine.WindowRenderingVocabulary.NONE, size=1), "size None and none rendering"),
    ],
)
def test_recognized_declarations_fail_loudly_on_wrong_shape(
    declaration: engine.WindowDeclaration, requirement: str
) -> None:
    with pytest.raises(ValueError) as exc:
        window_planning.plan_windows(_fetch(datetime(2020, 1, 1), datetime(2020, 1, 2)), declaration)
    assert str(exc.value) == f"window granularity '{declaration.granularity}' requires {requirement}"


def test_window_planning_carrier_type_diagnostics_are_exact() -> None:
    window = _fetch(datetime(2020, 1, 1), datetime(2020, 1, 2))
    declaration = _declaration("date", engine.WindowRenderingVocabulary.DATE)
    with pytest.raises(TypeError, match="^window planning requires a FetchWindow$"):
        window_planning.plan_windows(object(), declaration)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="^window planning requires a WindowDeclaration$"):
        window_planning.plan_windows(window, object())  # type: ignore[arg-type]

    invalid: list[tuple[object, str]] = [
        (
            lambda: engine.WindowDeclaration(
                "", engine.WindowRenderingVocabulary.DATE, engine.StopConvention.INCLUSIVE
            ),
            "window granularity must be a non-empty string",
        ),
        (
            lambda: engine.WindowDeclaration(engine.WindowGranularity("date"), "date", engine.StopConvention.INCLUSIVE),
            "window rendering must be WindowRenderingVocabulary",
        ),
        (
            lambda: engine.WindowDeclaration(
                engine.WindowGranularity("date"), engine.WindowRenderingVocabulary.DATE, "inclusive"
            ),
            "window stop convention must be StopConvention",
        ),
        (
            lambda: engine.WindowDeclaration(
                engine.WindowGranularity("date"),
                engine.WindowRenderingVocabulary.DATE,
                engine.StopConvention.INCLUSIVE,
                True,
            ),
            "window granularity size must be a positive integer or None",
        ),
        (lambda: engine.ProductWindowDeclarations([]), "product window declarations must be a mapping"),
        (
            lambda: engine.ProductWindowDeclarations({"": declaration}),
            "product window declaration keys must be non-empty ProductId values",
        ),
        (
            lambda: engine.ProductWindowDeclarations({ProductId("x"): object()}),
            "product window declaration values must be WindowDeclaration values",
        ),
        (lambda: engine.RenderedWindow("", None), "rendered window start must be a non-empty string"),
        (lambda: engine.RenderedWindow("start", ""), "rendered window stop must be a non-empty string or None"),
    ]
    for factory, message in invalid:
        with pytest.raises(TypeError) as exc:
            factory()  # type: ignore[operator]
        assert str(exc.value) == message


@pytest.mark.parametrize("days", [1, 2, 29, 30, 31, 59, 60, 61, 365, 366])
@pytest.mark.parametrize("end", [datetime(2024, 1, 4, 12, 30), datetime(2024, 3, 1), datetime(2025, 1, 1)])
@pytest.mark.parametrize("size", [1, 7, 30])
def test_fixed_backward_spans_cover_whole_fetch_dates_without_overlap(days: int, end: datetime, size: int) -> None:
    from datetime import timedelta

    start = end - timedelta(days=days - 1)
    windows = window_planning.plan_windows(
        _fetch(start, end),
        _declaration("fixed-backward-span", engine.WindowRenderingVocabulary.DATE, size=size),
    )
    bounds = [(datetime.fromisoformat(w.start), datetime.fromisoformat(w.stop)) for w in windows if w.stop]
    assert len(bounds) == (days + size - 1) // size
    assert bounds[-1][1].date() == end.date()
    assert 0 <= (start.date() - bounds[0][0].date()).days < size
    for left, right in bounds:
        assert (right - left).days == size - 1
    for previous, current in zip(bounds, bounds[1:], strict=False):
        assert current[0] - previous[1] == timedelta(days=1)


@pytest.mark.parametrize(
    "declaration",
    [
        _declaration("fixed-backward-span", engine.WindowRenderingVocabulary.DATE),
        _declaration("fixed-backward-span", engine.WindowRenderingVocabulary.ISO_INSTANT, size=30),
        _declaration("fixed-backward-span", engine.WindowRenderingVocabulary.DATE, engine.StopConvention.EXCLUSIVE, 30),
    ],
)
def test_fixed_backward_span_refuses_unsupported_declarations(declaration: engine.WindowDeclaration) -> None:
    with pytest.raises(ValueError, match="requires"):
        window_planning.plan_windows(_fetch(datetime(2024, 1, 1), datetime(2024, 1, 2)), declaration)


@pytest.mark.parametrize("rendering", [engine.WindowRenderingVocabulary.YEAR, engine.WindowRenderingVocabulary.DATE])
def test_annual_bounds_cover_closed_calendar_years(rendering):
    windows = window_planning.plan_windows(
        _fetch(datetime(2020, 6, 1), datetime(2021, 2, 1)), _declaration("year", rendering)
    )
    assert [window.bounds for window in windows] == [
        _fetch(datetime(year, 1, 1), datetime(year, 12, 31, 23, 59, 59, 999999)) for year in (2020, 2021)
    ]


@pytest.mark.parametrize("convention", list(engine.StopConvention))
@pytest.mark.parametrize(
    "rendering", [engine.WindowRenderingVocabulary.DATE, engine.WindowRenderingVocabulary.DATE_DMY]
)
def test_capped_date_bounds_do_not_include_exclusive_stop(convention, rendering):
    windows = window_planning.plan_windows(
        _fetch(datetime(2020, 2, 28), datetime(2020, 3, 2)),
        _declaration("capped-span", rendering, convention, 2),
    )
    assert [window.bounds for window in windows] == [
        _fetch(datetime(2020, 2, 28), datetime(2020, 2, 29, 23, 59, 59, 999999)),
        _fetch(datetime(2020, 3, 1), datetime(2020, 3, 2, 23, 59, 59, 999999)),
    ]


def test_inclusive_instant_bounds_preserve_microsecond_partition():
    windows = window_planning.plan_windows(
        _fetch(datetime(2020, 2, 28, 12), datetime(2020, 3, 1, 12)),
        _declaration("capped-span", engine.WindowRenderingVocabulary.ISO_INSTANT, size=2),
    )
    assert [window.bounds for window in windows] == [
        _fetch(datetime(2020, 2, 28, 12), datetime(2020, 3, 1, 11, 59, 59, 999999)),
        _fetch(datetime(2020, 3, 1, 12), datetime(2020, 3, 1, 12)),
    ]


def test_backward_bounds_include_outward_earliest_days():
    windows = window_planning.plan_windows(
        _fetch(datetime(2020, 2, 29), datetime(2020, 3, 2)),
        _declaration("fixed-backward-span", engine.WindowRenderingVocabulary.DATE, size=2),
    )
    assert [window.bounds for window in windows] == [
        _fetch(datetime(2020, 2, 28), datetime(2020, 2, 29, 23, 59, 59, 999999)),
        _fetch(datetime(2020, 3, 1), datetime(2020, 3, 2, 23, 59, 59, 999999)),
    ]


def test_published_hours_one_to_twenty_four_shift_only_monthly_label_bounds():
    declaration = engine.WindowDeclaration(
        engine.WindowGranularity("year-month"),
        engine.WindowRenderingVocabulary.DATE,
        engine.StopConvention.INCLUSIVE,
        calendar_labels=engine.CalendarLabelConvention.HOURS_1_TO_24,
    )
    windows = window_planning.plan_windows(_fetch(datetime(2020, 1, 3), datetime(2020, 2, 3)), declaration)
    assert _pairs(windows) == (("2020-01-01", "2020-01-31"), ("2020-02-01", "2020-02-29"))
    assert [window.bounds for window in windows] == [
        _fetch(datetime(2020, 1, 1, 0, 0, 0, 1), datetime(2020, 2, 1)),
        _fetch(datetime(2020, 2, 1, 0, 0, 0, 1), datetime(2020, 3, 1)),
    ]


def test_hourly_calendar_label_convention_requires_monthly_date_requests():
    with pytest.raises(ValueError, match="monthly date"):
        engine.WindowDeclaration(
            engine.WindowGranularity("year"),
            engine.WindowRenderingVocabulary.YEAR,
            engine.StopConvention.INCLUSIVE,
            calendar_labels=engine.CalendarLabelConvention.HOURS_1_TO_24,
        )


def test_overflow_subdivision_partitions_source_precision_without_overlap() -> None:
    from datetime import timedelta

    parent = engine.RenderedWindow(
        "2025-02-01T00:00:00Z",
        "2025-02-01T00:00:04Z",
        _fetch(datetime(2025, 2, 1), datetime(2025, 2, 1, 0, 0, 3, 999999)),
    )
    children = window_planning.subdivide_window(parent, precision=timedelta(seconds=1))
    assert _pairs(children) == (
        ("2025-02-01T00:00:00Z", "2025-02-01T00:00:02Z"),
        ("2025-02-01T00:00:02Z", "2025-02-01T00:00:04Z"),
    )
    assert children[0].bounds == _fetch(datetime(2025, 2, 1), datetime(2025, 2, 1, 0, 0, 1, 999999))
    assert children[1].bounds == _fetch(datetime(2025, 2, 1, 0, 0, 2), datetime(2025, 2, 1, 0, 0, 3, 999999))
    leaf = engine.RenderedWindow(
        "2025-02-01T00:00:00Z",
        "2025-02-01T00:00:01Z",
        _fetch(datetime(2025, 2, 1), datetime(2025, 2, 1, 0, 0, 0, 999999)),
    )
    assert window_planning.subdivide_window(leaf, precision=timedelta(seconds=1)) == ()


def test_iso_filter_precision_rounds_outward_before_rendering():
    from datetime import timedelta

    declaration = engine.WindowDeclaration(
        engine.WindowGranularity("iso-instant"),
        engine.WindowRenderingVocabulary.ISO_INSTANT,
        engine.StopConvention.EXCLUSIVE,
        timestamp_precision=timedelta(milliseconds=1),
    )
    windows = window_planning.plan_windows(
        _fetch(datetime(2025, 1, 1, 0, 0, 0, 100), datetime(2025, 1, 1, 0, 0, 0, 2100)),
        declaration,
    )
    assert _pairs(windows) == (("2025-01-01T00:00:00Z", "2025-01-01T00:00:00.003000Z"),)
    assert windows[0].bounds == _fetch(datetime(2025, 1, 1), datetime(2025, 1, 1, 0, 0, 0, 2999))


def test_stop_extension_extends_rendered_stop_without_shifting_partition_bounds() -> None:
    from datetime import timedelta

    monthly = engine.WindowDeclaration(
        engine.WindowGranularity("iso-instant"),
        engine.WindowRenderingVocabulary.ISO_INSTANT,
        engine.StopConvention.INCLUSIVE,
        stop_extension=timedelta(days=31, hours=1),
    )
    single = window_planning.plan_windows(
        _fetch(datetime(2023, 12, 30), datetime(2024, 1, 4)),
        monthly,
    )
    assert _pairs(single) == (("2023-12-30T00:00:00Z", "2024-02-04T01:00:00Z"),)
    assert single[0].bounds == _fetch(datetime(2023, 12, 30), datetime(2024, 1, 4))

    daily_chunks = engine.WindowDeclaration(
        engine.WindowGranularity("capped-span"),
        engine.WindowRenderingVocabulary.ISO_INSTANT,
        engine.StopConvention.INCLUSIVE,
        size=2,
        stop_extension=timedelta(hours=25),
    )
    spans = window_planning.plan_windows(
        _fetch(datetime(2024, 2, 28, 12), datetime(2024, 3, 2, 12)),
        daily_chunks,
    )
    assert _pairs(spans) == (
        ("2024-02-28T12:00:00Z", "2024-03-02T12:59:59.999999Z"),
        ("2024-03-01T12:00:00Z", "2024-03-03T13:00:00Z"),
    )
    assert [span.bounds for span in spans] == [
        _fetch(datetime(2024, 2, 28, 12), datetime(2024, 3, 1, 11, 59, 59, 999999)),
        _fetch(datetime(2024, 3, 1, 12), datetime(2024, 3, 2, 12)),
    ]


def test_start_extension_extends_rendered_start_without_shifting_partition_bounds() -> None:
    from datetime import timedelta

    subdaily_chunks = engine.WindowDeclaration(
        engine.WindowGranularity("capped-span"),
        engine.WindowRenderingVocabulary.DATE,
        engine.StopConvention.INCLUSIVE,
        size=31,
        start_extension=timedelta(days=1),
        fetch_padding=timedelta(0),
    )
    single_month = window_planning.plan_windows(
        _fetch(datetime(2024, 5, 1), datetime(2024, 5, 31, 23, 59, 59, 999999)),
        subdaily_chunks,
    )
    assert _pairs(single_month) == (("2024-04-30", "2024-05-31"),)
    assert single_month[0].bounds == _fetch(datetime(2024, 5, 1), datetime(2024, 5, 31, 23, 59, 59, 999999))

    multi_chunk = window_planning.plan_windows(
        _fetch(datetime(2024, 5, 1), datetime(2024, 7, 1, 23, 59, 59, 999999)),
        subdaily_chunks,
    )
    assert _pairs(multi_chunk) == (
        ("2024-04-30", "2024-05-31"),
        ("2024-05-31", "2024-07-01"),
    )
    assert [span.bounds for span in multi_chunk] == [
        _fetch(datetime(2024, 5, 1), datetime(2024, 5, 31, 23, 59, 59, 999999)),
        _fetch(datetime(2024, 6, 1), datetime(2024, 7, 1, 23, 59, 59, 999999)),
    ]


def test_start_extension_rejects_invalid_types_and_incompatible_declarations() -> None:
    from datetime import timedelta

    with pytest.raises(TypeError, match="^window start extension must be a timedelta or None$"):
        engine.WindowDeclaration(
            engine.WindowGranularity("capped-span"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            size=31,
            start_extension=1,  # type: ignore[arg-type]
        )
    for bad in (
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("capped-span"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            size=31,
            start_extension=timedelta(0),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("capped-span"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            size=31,
            start_extension=timedelta(days=-1),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("capped-span"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            size=31,
            start_extension=timedelta(hours=12),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("capped-span"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            size=31,
            start_extension=timedelta(days=1, hours=1),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("capped-span"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.EXCLUSIVE,
            size=31,
            start_extension=timedelta(days=1),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("capped-span"),
            engine.WindowRenderingVocabulary.DATE_DMY,
            engine.StopConvention.INCLUSIVE,
            size=31,
            start_extension=timedelta(days=1),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("capped-span"),
            engine.WindowRenderingVocabulary.ISO_INSTANT,
            engine.StopConvention.INCLUSIVE,
            size=31,
            start_extension=timedelta(days=1),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("date"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            start_extension=timedelta(days=1),
        ),
    ):
        with pytest.raises(ValueError, match="Start extension requires positive whole-day inclusive date capped-span"):
            bad()


def test_stop_extension_rejects_invalid_types_and_incompatible_declarations() -> None:
    from datetime import timedelta

    with pytest.raises(TypeError, match="^window stop extension must be a timedelta or None$"):
        engine.WindowDeclaration(
            engine.WindowGranularity("iso-instant"),
            engine.WindowRenderingVocabulary.ISO_INSTANT,
            engine.StopConvention.INCLUSIVE,
            stop_extension=3600,  # type: ignore[arg-type]
        )
    for bad in (
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("iso-instant"),
            engine.WindowRenderingVocabulary.ISO_INSTANT,
            engine.StopConvention.INCLUSIVE,
            stop_extension=timedelta(0),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("iso-instant"),
            engine.WindowRenderingVocabulary.ISO_INSTANT,
            engine.StopConvention.EXCLUSIVE,
            stop_extension=timedelta(hours=1),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("date"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            stop_extension=timedelta(hours=1),
        ),
        lambda: engine.WindowDeclaration(
            engine.WindowGranularity("capped-span"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            size=30,
            stop_extension=timedelta(hours=1),
        ),
    ):
        with pytest.raises(ValueError, match="Stop extension requires positive inclusive ISO-instant bounds"):
            bad()


@pytest.mark.parametrize(
    ("start", "end", "years"),
    [
        (datetime(2024, 2, 29, 12), datetime(2024, 2, 29, 13), (2023,)),
        (datetime(2024, 8, 31, 23), datetime(2024, 9, 1), (2023, 2024)),
        (datetime(2024, 9, 1), datetime(2025, 8, 31, 23, 59), (2024,)),
    ],
)
def test_hydrological_years_cover_september_boundaries_and_leap_day(start, end, years):
    declaration = engine.WindowDeclaration(
        engine.WindowGranularity("year"),
        engine.WindowRenderingVocabulary.DATE,
        engine.StopConvention.INCLUSIVE,
        year_start_month=9,
    )
    windows = window_planning.plan_windows(_fetch(start, end), declaration)
    assert _pairs(windows) == tuple((f"{year}-09-01", f"{year + 1}-08-31") for year in years)
    assert [window.bounds for window in windows] == [
        _fetch(datetime(year, 9, 1), datetime(year + 1, 8, 31, 23, 59, 59, 999999)) for year in years
    ]


@pytest.mark.parametrize("month", [0, 13, True])
def test_year_start_month_rejects_invalid_month(month):
    with pytest.raises(ValueError, match="year start month"):
        engine.WindowDeclaration(
            engine.WindowGranularity("year"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            year_start_month=month,
        )


def test_noncalendar_year_requires_annual_date_rendering():
    for granularity, rendering in (
        ("year-month", engine.WindowRenderingVocabulary.DATE),
        ("year", engine.WindowRenderingVocabulary.YEAR),
    ):
        with pytest.raises(ValueError, match="year start month"):
            engine.WindowDeclaration(
                engine.WindowGranularity(granularity),
                rendering,
                engine.StopConvention.INCLUSIVE,
                year_start_month=9,
            )


@pytest.mark.parametrize(
    ("start", "end", "size", "expected"),
    [
        (datetime(2024, 1, 10), datetime(2024, 1, 20), 12, (("2024-01-01", "2024-01-31"),)),
        (datetime(2024, 1, 30), datetime(2024, 2, 2), 12, (("2024-01-01", "2024-02-29"),)),
        (datetime(2020, 1, 1), datetime(2020, 12, 31), 12, (("2020-01-01", "2020-12-31"),)),
        (
            datetime(2025, 11, 20),
            datetime(2026, 11, 20),
            12,
            (("2025-11-01", "2026-10-31"), ("2026-11-01", "2026-11-30")),
        ),
        (
            datetime(2022, 1, 3),
            datetime(2024, 3, 15),
            12,
            (
                ("2022-01-01", "2022-12-31"),
                ("2023-01-01", "2023-12-31"),
                ("2024-01-01", "2024-03-31"),
            ),
        ),
        (
            datetime(2024, 1, 15),
            datetime(2024, 6, 1),
            2,
            (
                ("2024-01-01", "2024-02-29"),
                ("2024-03-01", "2024-04-30"),
                ("2024-05-01", "2024-06-30"),
            ),
        ),
        (datetime(9999, 11, 15), datetime(9999, 12, 31), 12, (("9999-11-01", "9999-12-31"),)),
    ],
)
def test_capped_month_span_aligns_whole_months_within_cap(
    start: datetime,
    end: datetime,
    size: int,
    expected: tuple[tuple[str, str], ...],
) -> None:
    declaration = _declaration("capped-month-span", engine.WindowRenderingVocabulary.DATE, size=size)
    windows = window_planning.plan_windows(_fetch(start, end), declaration)
    assert _pairs(windows) == expected
    assert windows[0].bounds is not None and windows[-1].bounds is not None
    assert datetime.fromisoformat(windows[0].bounds.start.isoformat()) <= start
    assert datetime.fromisoformat(windows[-1].bounds.end.isoformat()) >= end
    for window in windows:
        assert window.stop is not None and window.bounds is not None
        left = datetime.fromisoformat(window.start)
        right = datetime.fromisoformat(window.stop)
        assert left.day == 1
        assert window.bounds == _fetch(left, datetime(right.year, right.month, right.day, 23, 59, 59, 999999))
        if size == 12:
            assert (right - left).days + 1 <= 366


@pytest.mark.parametrize(
    "declaration",
    [
        _declaration("capped-month-span", engine.WindowRenderingVocabulary.DATE),
        _declaration("capped-month-span", engine.WindowRenderingVocabulary.YEAR_MONTH, size=12),
        _declaration("capped-month-span", engine.WindowRenderingVocabulary.ISO_INSTANT, size=12),
        _declaration("capped-month-span", engine.WindowRenderingVocabulary.DATE, engine.StopConvention.EXCLUSIVE, 12),
    ],
)
def test_capped_month_span_refuses_unsupported_declarations(declaration: engine.WindowDeclaration) -> None:
    with pytest.raises(ValueError, match="requires"):
        window_planning.plan_windows(_fetch(datetime(2024, 1, 1), datetime(2024, 1, 2)), declaration)


def test_window_declaration_fetch_padding_validation() -> None:
    from datetime import timedelta

    default = _declaration("date", engine.WindowRenderingVocabulary.DATE)
    assert default.fetch_padding is None
    zero = engine.WindowDeclaration(
        engine.WindowGranularity("date"),
        engine.WindowRenderingVocabulary.DATE,
        engine.StopConvention.INCLUSIVE,
        fetch_padding=timedelta(0),
    )
    assert zero.fetch_padding == timedelta(0)
    positive = engine.WindowDeclaration(
        engine.WindowGranularity("date"),
        engine.WindowRenderingVocabulary.DATE,
        engine.StopConvention.INCLUSIVE,
        fetch_padding=timedelta(days=1),
    )
    assert positive.fetch_padding == timedelta(days=1)
    for bad in (0, 1, True, "0"):
        with pytest.raises(TypeError, match="^window fetch padding must be a timedelta or None$"):
            engine.WindowDeclaration(
                engine.WindowGranularity("date"),
                engine.WindowRenderingVocabulary.DATE,
                engine.StopConvention.INCLUSIVE,
                fetch_padding=bad,  # type: ignore[arg-type]
            )
    with pytest.raises(ValueError, match="^window fetch padding must be non-negative$"):
        engine.WindowDeclaration(
            engine.WindowGranularity("date"),
            engine.WindowRenderingVocabulary.DATE,
            engine.StopConvention.INCLUSIVE,
            fetch_padding=timedelta(microseconds=-1),
        )


def test_n_year_chunk_year_rendering_covers_whole_calendar_years_and_leap_years() -> None:
    decl_25 = _declaration("n-year-chunk", engine.WindowRenderingVocabulary.YEAR, size=25)
    windows = window_planning.plan_windows(_fetch(datetime(1867, 4, 1), datetime(2026, 11, 23, 23, 59, 59)), decl_25)
    assert _pairs(windows) == (
        ("1867", "1891"),
        ("1892", "1916"),
        ("1917", "1941"),
        ("1942", "1966"),
        ("1967", "1991"),
        ("1992", "2016"),
        ("2017", "2026"),
    )
    assert windows[0].bounds == _fetch(datetime(1867, 1, 1), datetime(1891, 12, 31, 23, 59, 59, 999999))
    assert windows[-1].bounds == _fetch(datetime(2017, 1, 1), datetime(2026, 12, 31, 23, 59, 59, 999999))

    single = window_planning.plan_windows(_fetch(datetime(2024, 2, 29), datetime(2024, 2, 29)), decl_25)
    assert _pairs(single) == (("2024", "2024"),)
    assert single[0].bounds == _fetch(datetime(2024, 1, 1), datetime(2024, 12, 31, 23, 59, 59, 999999))

    exact_size = window_planning.plan_windows(
        _fetch(datetime(2000, 1, 1), datetime(2024, 12, 31)),
        decl_25,
    )
    assert _pairs(exact_size) == (("2000", "2024"),)

    exclusive = _declaration(
        "n-year-chunk", engine.WindowRenderingVocabulary.YEAR, engine.StopConvention.EXCLUSIVE, size=25
    )
    with pytest.raises(ValueError, match="inclusive stop for year rendering"):
        window_planning.plan_windows(_fetch(datetime(2020, 1, 1), datetime(2024, 1, 1)), exclusive)


def test_iso_instant_fixed_offset_and_millisecond_precision_rendering() -> None:
    from rivretrieve._internal.providers.nl_rws.config import window_declarations as nl_windows

    decl = next(iter(nl_windows().products.values()))
    windows = window_planning.plan_windows(
        _fetch(datetime(2025, 7, 1, 0, 0, 0), datetime(2025, 7, 2, 23, 59, 59, 999999)),
        decl,
    )
    assert len(windows) == 1
    assert windows[0].start == "2025-07-01T00:00:00.000+01:00"
    assert windows[0].stop == "2025-07-02T23:59:59.999+01:00"


def test_iso_instant_iana_zone_dst_fold_and_spring_forward_gap_rendering() -> None:
    from rivretrieve._internal.primitives import ProductId
    from rivretrieve._internal.providers.de_pegelonline.config import window_declarations as de_windows

    decl = de_windows().products[ProductId("W")]
    fallback = window_planning.plan_windows(
        _fetch(datetime(2025, 10, 26, 2, 30, 0), datetime(2025, 10, 26, 2, 30, 0)),
        decl,
    )
    assert _pairs(fallback) == (("2025-10-26T02:30:00+02:00", "2025-10-26T02:30:00+01:00"),)

    spring_gap = window_planning.plan_windows(
        _fetch(datetime(2025, 3, 30, 2, 30, 0), datetime(2025, 3, 30, 3, 15, 0)),
        decl,
    )
    assert _pairs(spring_gap) == (("2025-03-30T03:00:00+02:00", "2025-03-30T03:15:00+02:00"),)


def test_it_arpae_rt_data_declares_date_window_rendering() -> None:
    from rivretrieve._internal.primitives import ProductId
    from rivretrieve._internal.providers.it_arpae.config import window_declarations as arpae_windows

    decls = arpae_windows().products
    rt_decl = decls[ProductId("water_temperature_subdaily_realtime")]
    assert rt_decl.granularity == engine.WindowGranularity("date")
    assert rt_decl.rendering is engine.WindowRenderingVocabulary.DATE
    assert rt_decl.stop_convention is engine.StopConvention.INCLUSIVE
    windows = window_planning.plan_windows(
        _fetch(datetime(2026, 11, 20), datetime(2026, 11, 25, 23, 59, 59)),
        rt_decl,
    )
    assert _pairs(windows) == (("2026-11-20", "2026-11-25"),)
    portata_decl = decls[ProductId("discharge_subdaily_realtime")]
    assert portata_decl.granularity == engine.WindowGranularity("none")
