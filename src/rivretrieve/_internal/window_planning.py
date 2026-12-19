"""plan_windows : FetchWindow × WindowDeclaration → tuple[RenderedWindow, ...]."""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from rivretrieve._internal.engine import (
    CalendarLabelConvention,
    FetchWindow,
    RenderedWindow,
    StopConvention,
    WindowDeclaration,
    WindowEndpoint,
    WindowRenderingVocabulary,
    _make_fetch_window,
)

__all__ = ("plan_windows",)

type _Planner = Callable[[FetchWindow, WindowDeclaration], tuple[RenderedWindow, ...]]


def _require(declaration: WindowDeclaration, valid: bool, requirement: str) -> None:
    if not valid:
        raise ValueError(f"window granularity '{declaration.granularity}' requires {requirement}")


def _datetime_from_endpoint(window: FetchWindow, endpoint: str) -> datetime:
    value = window.start if endpoint == "start" else window.end
    return datetime(
        value.year,
        value.month,
        value.day,
        value.hour,
        value.minute,
        value.second,
        value.microsecond,
    )


def _closed_bounds(start: datetime, stop: datetime) -> FetchWindow:
    return _make_fetch_window(WindowEndpoint.from_datetime(start), WindowEndpoint.from_datetime(stop))


_FIXED_OFFSET_RE = re.compile(r"^[+-](?:[01]\d|2[0-3]):[0-5]\d$")


def _iso_z(value: datetime) -> str:
    return f"{value.isoformat()}Z"


def _format_millisecond_naive(value: datetime) -> str:
    return (
        f"{value.year:04d}-{value.month:02d}-{value.day:02d}"
        f"T{value.hour:02d}:{value.minute:02d}:{value.second:02d}"
        f".{value.microsecond // 1000:03d}"
    )


def _iana_offset_isoformat(
    value: datetime,
    zone: ZoneInfo,
    *,
    fold: Literal[0, 1],
    millisecond_precision: bool,
) -> str:
    local = value.replace(tzinfo=zone, fold=fold)
    roundtripped = local.astimezone(UTC).astimezone(zone)
    if roundtripped.replace(tzinfo=None) != value:
        low_utc = value.replace(tzinfo=zone, fold=1).astimezone(UTC)
        high_utc = value.replace(tzinfo=zone, fold=0).astimezone(UTC)
        post_offset = high_utc.astimezone(zone).utcoffset()
        span_us = (high_utc - low_utc) // timedelta(microseconds=1)
        lo, hi = 0, span_us
        while lo < hi:
            mid = (lo + hi) // 2
            candidate = low_utc + timedelta(microseconds=mid)
            if candidate.astimezone(zone).utcoffset() == post_offset:
                hi = mid
            else:
                lo = mid + 1
        resolved = (low_utc + timedelta(microseconds=lo)).astimezone(zone)
    else:
        resolved = local
    if millisecond_precision:
        return resolved.isoformat(timespec="milliseconds")
    return resolved.isoformat()


def _render_iso_instant(value: datetime, declaration: WindowDeclaration, *, fold: Literal[0, 1]) -> str:
    zone = declaration.render_zone
    if zone is None:
        if declaration.millisecond_precision:
            return f"{_format_millisecond_naive(value)}Z"
        return _iso_z(value)
    if _FIXED_OFFSET_RE.match(zone):
        if declaration.millisecond_precision:
            return f"{_format_millisecond_naive(value)}{zone}"
        return f"{value.isoformat()}{zone}"
    return _iana_offset_isoformat(
        value,
        ZoneInfo(zone),
        fold=fold,
        millisecond_precision=declaration.millisecond_precision,
    )


def _render_date_stop(value: datetime, convention: StopConvention) -> str:
    if convention is StopConvention.EXCLUSIVE:
        value += timedelta(days=1)
    return value.date().isoformat()


def _plan_iso_instant(fetch_window: FetchWindow, declaration: WindowDeclaration) -> tuple[RenderedWindow, ...]:
    _require(
        declaration,
        declaration.size is None and declaration.rendering is WindowRenderingVocabulary.ISO_INSTANT,
        "size None and iso-instant rendering",
    )
    start = _datetime_from_endpoint(fetch_window, "start")
    stop = _datetime_from_endpoint(fetch_window, "end")
    if declaration.stop_convention is StopConvention.EXCLUSIVE:
        stop += timedelta(microseconds=1)
    if declaration.timestamp_precision is not None:
        precision = declaration.timestamp_precision
        epoch = datetime(1970, 1, 1)
        start = epoch + ((start - epoch) // precision) * precision
        steps, remainder = divmod(stop - epoch, precision)
        stop = epoch + (steps + bool(remainder)) * precision
        fetch_window = _closed_bounds(start, stop - timedelta(microseconds=1))
    rendered_stop = stop + declaration.stop_extension if declaration.stop_extension is not None else stop
    return (
        RenderedWindow(
            _render_iso_instant(start, declaration, fold=0),
            _render_iso_instant(rendered_stop, declaration, fold=1),
            fetch_window,
        ),
    )


def _plan_date(fetch_window: FetchWindow, declaration: WindowDeclaration) -> tuple[RenderedWindow, ...]:
    _require(
        declaration,
        declaration.size is None
        and declaration.rendering in (WindowRenderingVocabulary.DATE, WindowRenderingVocabulary.DATE_DMY),
        "size None and date rendering",
    )
    start = _datetime_from_endpoint(fetch_window, "start").replace(hour=0, minute=0, second=0, microsecond=0)
    stop = _datetime_from_endpoint(fetch_window, "end").replace(hour=0, minute=0, second=0, microsecond=0)
    rendered_stop = _render_date_stop(stop, declaration.stop_convention)
    if declaration.rendering is WindowRenderingVocabulary.DATE_DMY:
        rendered_stop = datetime.fromisoformat(rendered_stop).strftime("%d/%m/%Y")
        return (RenderedWindow(start.strftime("%d/%m/%Y"), rendered_stop),)
    return (RenderedWindow(start.date().isoformat(), rendered_stop),)


def _plan_year(fetch_window: FetchWindow, declaration: WindowDeclaration) -> tuple[RenderedWindow, ...]:
    _require(
        declaration,
        declaration.size is None
        and declaration.rendering in (WindowRenderingVocabulary.YEAR, WindowRenderingVocabulary.DATE),
        "size None and year or date rendering",
    )
    first = _datetime_from_endpoint(fetch_window, "start")
    final = _datetime_from_endpoint(fetch_window, "end")
    month = declaration.year_start_month
    start_year = first.year - (first.month < month)
    end_year = final.year - (final.month < month)
    windows = []
    for year in range(start_year, end_year + 1):
        start = datetime(year, month, 1)
        stop = datetime(year + 1, month, 1) - timedelta(days=1)
        bounds = _closed_bounds(start, datetime.combine(stop.date(), time.max))
        if declaration.rendering is WindowRenderingVocabulary.YEAR:
            windows.append(RenderedWindow(str(year), None, bounds))
        else:
            windows.append(
                RenderedWindow(start.date().isoformat(), _render_date_stop(stop, declaration.stop_convention), bounds)
            )
    return tuple(windows)


def _plan_year_month(fetch_window: FetchWindow, declaration: WindowDeclaration) -> tuple[RenderedWindow, ...]:
    _require(
        declaration,
        declaration.size is None
        and declaration.rendering in (WindowRenderingVocabulary.YEAR_MONTH, WindowRenderingVocabulary.DATE),
        "size None and year-month or date rendering",
    )
    cursor = _datetime_from_endpoint(fetch_window, "start").replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    final = _datetime_from_endpoint(fetch_window, "end").replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    windows = []
    while cursor <= final:
        stop = cursor.replace(day=monthrange(cursor.year, cursor.month)[1])
        if declaration.calendar_labels is CalendarLabelConvention.HOURS_1_TO_24:
            # The first day starts at 1時; the final day's 24時 is next-day midnight.
            # Open-left, closed-right bounds partition adjacent source label domains.
            bounds = _closed_bounds(cursor + timedelta(microseconds=1), stop + timedelta(days=1))
        else:
            bounds = _closed_bounds(cursor, datetime.combine(stop.date(), time.max))
        if declaration.rendering is WindowRenderingVocabulary.YEAR_MONTH:
            windows.append(RenderedWindow(f"{cursor.year:04d}-{cursor.month:02d}", None, bounds))
        else:
            windows.append(
                RenderedWindow(
                    cursor.date().isoformat(),
                    _render_date_stop(stop, declaration.stop_convention),
                    bounds,
                )
            )
        if cursor.month == 12:
            cursor = cursor.replace(year=cursor.year + 1, month=1)
        else:
            cursor = cursor.replace(month=cursor.month + 1)
    return tuple(windows)


def _plan_n_year_chunk(fetch_window: FetchWindow, declaration: WindowDeclaration) -> tuple[RenderedWindow, ...]:
    _require(
        declaration,
        declaration.size is not None
        and declaration.rendering in (WindowRenderingVocabulary.DATE, WindowRenderingVocabulary.YEAR),
        "a positive size and date or year rendering",
    )
    size = declaration.size
    assert size is not None
    if declaration.rendering is WindowRenderingVocabulary.YEAR:
        _require(
            declaration,
            declaration.stop_convention is StopConvention.INCLUSIVE,
            "an inclusive stop for year rendering",
        )
        cursor_year = fetch_window.start.year
        final_year = fetch_window.end.year
        windows = []
        while cursor_year <= final_year:
            stop_year = min(cursor_year + size - 1, final_year)
            bounds = _closed_bounds(
                datetime(cursor_year, 1, 1),
                datetime(stop_year, 12, 31, 23, 59, 59, 999999),
            )
            windows.append(RenderedWindow(str(cursor_year), str(stop_year), bounds))
            cursor_year = stop_year + 1
        return tuple(windows)
    cursor = _datetime_from_endpoint(fetch_window, "start").replace(hour=0, minute=0, second=0, microsecond=0)
    final = _datetime_from_endpoint(fetch_window, "end").replace(hour=0, minute=0, second=0, microsecond=0)
    windows = []
    while cursor <= final:
        stop = min(datetime(cursor.year + size - 1, 12, 31), final)
        windows.append(
            RenderedWindow(
                cursor.date().isoformat(),
                _render_date_stop(stop, declaration.stop_convention),
            )
        )
        cursor = stop + timedelta(days=1)
    return tuple(windows)


def _plan_capped_span(fetch_window: FetchWindow, declaration: WindowDeclaration) -> tuple[RenderedWindow, ...]:
    _require(
        declaration,
        declaration.size is not None
        and declaration.rendering
        in (
            WindowRenderingVocabulary.DATE,
            WindowRenderingVocabulary.DATE_DMY,
            WindowRenderingVocabulary.ISO_INSTANT,
        ),
        "a positive size and date, date-dmy, or iso-instant rendering",
    )
    size = declaration.size
    assert size is not None
    if (
        declaration.rendering is WindowRenderingVocabulary.ISO_INSTANT
        and declaration.stop_convention is StopConvention.INCLUSIVE
    ):
        cursor = _datetime_from_endpoint(fetch_window, "start")
        final = _datetime_from_endpoint(fetch_window, "end")
        extension = declaration.stop_extension or timedelta(0)
        windows = []
        tick = timedelta(microseconds=1)
        while cursor <= final:
            stop = min(cursor + timedelta(days=size) - tick, final)
            windows.append(
                RenderedWindow(
                    _render_iso_instant(cursor, declaration, fold=0),
                    _render_iso_instant(stop + extension, declaration, fold=1),
                    _closed_bounds(cursor, stop),
                )
            )
            cursor = stop + tick
        return tuple(windows)
    cursor = _datetime_from_endpoint(fetch_window, "start").replace(hour=0, minute=0, second=0, microsecond=0)
    final = _datetime_from_endpoint(fetch_window, "end").replace(hour=0, minute=0, second=0, microsecond=0)
    start_extension = declaration.start_extension or timedelta(0)
    windows = []
    while cursor <= final:
        stop = min(cursor + timedelta(days=size - 1), final)
        rendered_start = cursor - start_extension
        rendered_stop = stop + timedelta(days=1) if declaration.stop_convention is StopConvention.EXCLUSIVE else stop
        bounds = _closed_bounds(cursor, datetime.combine(stop.date(), time.max))
        if declaration.rendering is WindowRenderingVocabulary.ISO_INSTANT:
            windows.append(
                RenderedWindow(
                    _render_iso_instant(cursor, declaration, fold=0),
                    _render_iso_instant(rendered_stop, declaration, fold=1),
                    bounds,
                )
            )
        elif declaration.rendering is WindowRenderingVocabulary.DATE_DMY:
            windows.append(RenderedWindow(cursor.strftime("%d/%m/%Y"), rendered_stop.strftime("%d/%m/%Y"), bounds))
        else:
            windows.append(RenderedWindow(rendered_start.date().isoformat(), rendered_stop.date().isoformat(), bounds))
        cursor = stop + timedelta(days=1)
    return tuple(windows)


def _plan_fixed_backward_span(fetch_window: FetchWindow, declaration: WindowDeclaration) -> tuple[RenderedWindow, ...]:
    """Cover fetch dates by disjoint, fixed-size inclusive spans ending at the final fetch date.

    Each rendered span contains exactly ``size`` whole calendar days. Only the earliest
    span may extend outward, by fewer than ``size`` days before the fetch start date.
    Stops are ``size`` days apart; chronological output never overlaps. The provider
    can use each stop as a backward-range anchor without computing or clipping dates.
    """
    _require(
        declaration,
        declaration.size is not None
        and declaration.rendering is WindowRenderingVocabulary.DATE
        and declaration.stop_convention is StopConvention.INCLUSIVE,
        "a positive size, date rendering and an inclusive stop",
    )
    size = declaration.size
    assert size is not None
    first = _datetime_from_endpoint(fetch_window, "start").replace(hour=0, minute=0, second=0, microsecond=0)
    stop = _datetime_from_endpoint(fetch_window, "end").replace(hour=0, minute=0, second=0, microsecond=0)
    windows = []
    while stop >= first:
        start = stop - timedelta(days=size - 1)
        windows.append(
            RenderedWindow(
                start.date().isoformat(),
                stop.date().isoformat(),
                _closed_bounds(start, datetime.combine(stop.date(), time.max)),
            )
        )
        if start <= first:
            break
        stop = start - timedelta(days=1)
    return tuple(reversed(windows))


def _month_from_index(month_index: int) -> datetime:
    year, zero_month = divmod(month_index, 12)
    return datetime(year, zero_month + 1, 1)


def _plan_capped_month_span(fetch_window: FetchWindow, declaration: WindowDeclaration) -> tuple[RenderedWindow, ...]:
    """Cover fetch dates by disjoint whole-month spans of at most ``size`` calendar months."""
    _require(
        declaration,
        declaration.size is not None
        and declaration.rendering is WindowRenderingVocabulary.DATE
        and declaration.stop_convention is StopConvention.INCLUSIVE,
        "a positive size, date rendering and an inclusive stop",
    )
    size = declaration.size
    assert size is not None
    start_dt = _datetime_from_endpoint(fetch_window, "start")
    end_dt = _datetime_from_endpoint(fetch_window, "end")
    cursor_index = start_dt.year * 12 + (start_dt.month - 1)
    final_index = end_dt.year * 12 + (end_dt.month - 1)
    windows = []
    while cursor_index <= final_index:
        span_end_index = min(cursor_index + size - 1, final_index)
        cursor = _month_from_index(cursor_index)
        span_end_month = _month_from_index(span_end_index)
        stop = span_end_month.replace(day=monthrange(span_end_month.year, span_end_month.month)[1])
        bounds = _closed_bounds(cursor, datetime.combine(stop.date(), time.max))
        windows.append(
            RenderedWindow(
                cursor.date().isoformat(),
                _render_date_stop(stop, declaration.stop_convention),
                bounds,
            )
        )
        cursor_index = span_end_index + 1
    return tuple(windows)


def _plan_none(fetch_window: FetchWindow, declaration: WindowDeclaration) -> tuple[RenderedWindow, ...]:
    _require(
        declaration,
        declaration.size is None and declaration.rendering is WindowRenderingVocabulary.NONE,
        "size None and none rendering",
    )
    return ()


_GRANULARITY_PLANNERS: dict[str, _Planner] = {
    "iso-instant": _plan_iso_instant,
    "date": _plan_date,
    "year": _plan_year,
    "year-month": _plan_year_month,
    "n-year-chunk": _plan_n_year_chunk,
    "capped-span": _plan_capped_span,
    "capped-month-span": _plan_capped_month_span,
    "fixed-backward-span": _plan_fixed_backward_span,
    "none": _plan_none,
}


def plan_windows(
    fetch_window: FetchWindow,
    declaration: WindowDeclaration,
) -> tuple[RenderedWindow, ...]:
    if not isinstance(fetch_window, FetchWindow):
        raise TypeError("window planning requires a FetchWindow")
    if not isinstance(declaration, WindowDeclaration):
        raise TypeError("window planning requires a WindowDeclaration")
    try:
        planner = _GRANULARITY_PLANNERS[declaration.granularity]
    except KeyError as error:
        raise ValueError(
            f"unknown window granularity '{declaration.granularity}'; the only extension point is "
            "src/rivretrieve/_internal/window_planning.py"
        ) from error
    return planner(fetch_window, declaration)


def subdivide_window(window: RenderedWindow, *, precision: timedelta) -> tuple[RenderedWindow, ...]:
    """Bisect exclusive UTC bounds on an established source timestamp grid.

    ``precision`` is supplied from source evidence, not nominal observation
    frequency. An empty tuple means no interior grid boundary remains. Closed
    engine bounds use its microsecond resolution; source requests remain disjoint
    half-open intervals.
    """
    if precision <= timedelta(0):
        raise ValueError("Source timestamp precision must be positive")
    if window.bounds is None or window.stop is None:
        raise ValueError("Subdivision requires bounded exclusive UTC windows")
    start = _datetime_from_endpoint(window.bounds, "start")
    stop = _datetime_from_endpoint(window.bounds, "end") + timedelta(microseconds=1)
    if window.start != _iso_z(start) or window.stop != _iso_z(stop):
        raise ValueError("Subdivision requires rendered bounds to match exclusive UTC bounds")
    steps = (stop - start) // precision
    if steps < 2:
        return ()
    middle = start + (steps // 2) * precision
    tick = timedelta(microseconds=1)
    return (
        RenderedWindow(_iso_z(start), _iso_z(middle), _closed_bounds(start, middle - tick)),
        RenderedWindow(_iso_z(middle), _iso_z(stop), _closed_bounds(middle, stop - tick)),
    )
