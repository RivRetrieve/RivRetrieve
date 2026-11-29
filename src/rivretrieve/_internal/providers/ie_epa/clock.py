"""Fixed UTC offsets for HydroNet's clock-time timestamps.

HydroNet exports state no offset. Their labels follow the historical UK clock
rules (``Europe/London``), which equal Irish clock time from 18 April 1948.
Each label maps to the fixed offset those rules used at that instant:
``+00:00`` for Greenwich Mean Time, ``+01:00`` for summer time (including the
year-round ``+01:00`` of 1968-71) and ``+02:00`` for the double summer time
of 1943-45 and 1947.

A repeated hour appears twice in UTC order. Within it, labels take the earlier
(larger) offset until they step back, and the later offset from that step. A
lone label in a repeated hour is taken as the first copy. Each repeated hour is
resolved on its own: leaving one ends its second pass. Labels in a skipped hour,
a third pass through a repeated hour, and labels outside the three offsets do
not fit the supported source structure.

A parser must take each row's ``time_zone`` and its ``facts_id``
(``SeriesDefinition.facts_for_offset``) from the same ``label_offsets``
result. ``conversion.validate_native_rows`` does not check that a row's
``time_zone`` equals the ``time_zone`` of the segment its ``facts_id`` names.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from rivretrieve._internal.provider_series import UnsupportedSourceStructureError

UK_CLOCK = ZoneInfo("Europe/London")
GMT = "+00:00"
SUMMER_TIME = "+01:00"
DOUBLE_SUMMER_TIME = "+02:00"
_OFFSETS = {timedelta(0): GMT, timedelta(hours=1): SUMMER_TIME, timedelta(hours=2): DOUBLE_SUMMER_TIME}


def _offset(label: datetime, *, fold: int) -> timedelta:
    offset = label.replace(tzinfo=UK_CLOCK, fold=fold).utcoffset()
    if offset not in _OFFSETS:
        raise UnsupportedSourceStructureError(
            f"HydroNet label {label} falls outside the UK clock offsets +00:00/+01:00/+02:00"
        )
    return offset


def _repeated_hour(label: datetime) -> datetime:
    """Identify the repeated clock hour a label belongs to by its date and hour."""
    return label.replace(minute=0, second=0, microsecond=0)


def label_offsets(labels: Iterable[datetime]) -> tuple[str, ...]:
    """Return the fixed UTC offset of each naive HydroNet clock label, in file order.

    Parameters
    ----------
    labels : iterable of datetime
        Naive timestamps exactly as published, in the order the file lists them.

    Returns
    -------
    tuple of str
        ``"+00:00"``, ``"+01:00"`` or ``"+02:00"`` for each label.

    Raises
    ------
    UnsupportedSourceStructureError
        If a label is in a skipped hour, passes through a repeated hour more
        than twice, or lies outside the three offsets.
    """
    offsets: list[str] = []
    previous: datetime | None = None
    second_pass = False
    for label in labels:
        if label.tzinfo is not None:
            raise UnsupportedSourceStructureError("HydroNet labels must be naive clock times")
        # fold=0 is the earlier instant, so a repeated hour has the larger offset first;
        # in a skipped hour fold=0 has the smaller offset.
        first, second = _offset(label, fold=0), _offset(label, fold=1)
        if first == second:
            offsets.append(_OFFSETS[first])
            previous, second_pass = None, False
            continue
        if first < second:
            raise UnsupportedSourceStructureError(f"HydroNet label {label} falls in a skipped clock hour")
        if previous is not None and _repeated_hour(previous) != _repeated_hour(label):
            previous, second_pass = None, False
        if previous is not None and label <= previous:
            if second_pass:
                raise UnsupportedSourceStructureError(f"HydroNet label {label} passes the repeated clock hour again")
            second_pass = True
        offsets.append(_OFFSETS[second if second_pass else first])
        previous = label
    return tuple(offsets)
