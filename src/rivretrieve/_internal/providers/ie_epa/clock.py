"""Fixed UTC offsets for HydroNet's Irish clock timestamps.

HydroNet exports write each instant as Irish clock time (``Europe/Dublin``)
without stating an offset. Each label maps to the fixed offset Irish clocks
used at that instant under the historical ``Europe/Dublin`` rules: ``+00:00``
for Greenwich Mean Time and ``+01:00`` for Irish summer time, including the
year-round ``+01:00`` of 1968-71. The repeated autumn hour appears twice in
UTC order; within it, labels are summer time until they step back, and GMT
from that step. A lone label in the repeated hour is taken as the first copy.
Each repeated hour is resolved on its own: leaving one ends its second pass.
Labels in the skipped spring hour, a third pass through a repeated hour, and
labels outside these two offsets do not fit the supported source structure.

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

IRISH_CLOCK = ZoneInfo("Europe/Dublin")
GMT = "+00:00"
IRISH_SUMMER_TIME = "+01:00"
_OFFSETS = {timedelta(0): GMT, timedelta(hours=1): IRISH_SUMMER_TIME}


def _offset(label: datetime, *, fold: int) -> str:
    offset = label.replace(tzinfo=IRISH_CLOCK, fold=fold).utcoffset()
    if offset not in _OFFSETS:
        raise UnsupportedSourceStructureError(
            f"HydroNet label {label} falls outside the Irish clock offsets +00:00/+01:00"
        )
    return _OFFSETS[offset]


def _repeated_hour(label: datetime) -> datetime:
    """Identify the repeated clock hour a label belongs to by its date and hour."""
    return label.replace(minute=0, second=0, microsecond=0)


def label_offsets(labels: Iterable[datetime]) -> tuple[str, ...]:
    """Return the fixed UTC offset of each naive Irish clock label, in file order.

    Parameters
    ----------
    labels : iterable of datetime
        Naive timestamps exactly as published, in the order the file lists them.

    Returns
    -------
    tuple of str
        ``"+00:00"`` or ``"+01:00"`` for each label.

    Raises
    ------
    UnsupportedSourceStructureError
        If a label is in a skipped spring hour, passes through a repeated
        autumn hour more than twice, or lies outside the two offsets.
    """
    offsets: list[str] = []
    previous: datetime | None = None
    second_pass = False
    for label in labels:
        if label.tzinfo is not None:
            raise UnsupportedSourceStructureError("HydroNet labels must be naive Irish clock times")
        first, second = _offset(label, fold=0), _offset(label, fold=1)
        if first == second:
            offsets.append(first)
            previous, second_pass = None, False
            continue
        if first == GMT:
            raise UnsupportedSourceStructureError(f"HydroNet label {label} falls in the skipped spring hour")
        if previous is not None and _repeated_hour(previous) != _repeated_hour(label):
            previous, second_pass = None, False
        if previous is not None and label <= previous:
            if second_pass:
                raise UnsupportedSourceStructureError(f"HydroNet label {label} passes the repeated autumn hour again")
            second_pass = True
        offsets.append(second if second_pass else first)
        previous = label
    return tuple(offsets)
