"""Validate a downloaded HydroNet file before it reaches parsing.

A hosted file is a ``.zip`` holding exactly one ``<file>.csv``. The CSV starts
with ``#key;value`` header lines, including ``#Rows;N``, followed by a
``#``-prefixed column header and then ``N`` data rows. A row without a value is
still a data row. Lines end at ``\n``; the last line may or may not end with one
(genuine empty files end their column header with ``\n``), and any other empty
line counts as a row. Validation reads only that structure, on the raw bytes;
values and their text encoding are parsed later.
"""

from __future__ import annotations

import io
import lzma
import zipfile
import zlib
from enum import StrEnum


class IeEpaFailureReason(StrEnum):
    """Why a downloaded HydroNet file was refused before parsing."""

    CORRUPT_ARCHIVE = "corrupt_archive"
    """The body is not a complete ``.zip`` whose member can be read and decompressed."""
    UNEXPECTED_MEMBERS = "unexpected_members"
    """The archive does not hold exactly one ``<file>.csv``."""
    MALFORMED_CSV = "malformed_csv"
    """The CSV lacks exactly one valid ``#Rows`` header or its column header."""
    ROW_COUNT_MISMATCH = "row_count_mismatch"
    """``#Rows`` differs from the number of data rows."""


class InvalidHostedFile(Exception):  # noqa: N818 - names the refused input, not a generic error
    """A downloaded HydroNet file that must not be handed to parsing."""

    def __init__(self, reason: IeEpaFailureReason, detail: str) -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(detail)


# What reading or decompressing an untrusted archive member can raise: damaged
# deflate data (zlib.error), unsupported methods (NotImplementedError), encrypted
# members (RuntimeError), truncation and CRC mismatches (BadZipFile, EOFError).
_ARCHIVE_ERRORS = (
    zipfile.BadZipFile,
    zipfile.LargeZipFile,
    zlib.error,
    lzma.LZMAError,
    EOFError,
    OSError,
    ValueError,
    NotImplementedError,
    RuntimeError,
)


def hosted_csv(content: bytes, *, file: str) -> bytes:
    """Return the single ``<file>.csv`` member after checking its declared row count.

    Raises
    ------
    InvalidHostedFile
        When the archive is unreadable or truncated, holds any member other than
        exactly one ``<file>.csv``, or its ``#Rows`` header is missing or differs
        from the data rows.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            if names != [f"{file}.csv"]:
                raise InvalidHostedFile(
                    IeEpaFailureReason.UNEXPECTED_MEMBERS,
                    f"archive holds {names!r}, expected exactly ['{file}.csv']",
                )
            raw = archive.read(names[0])
    except _ARCHIVE_ERRORS as error:
        raise InvalidHostedFile(IeEpaFailureReason.CORRUPT_ARCHIVE, f"archive is unreadable: {error}") from error
    _check_rows(raw)
    return raw


def _check_rows(raw: bytes) -> None:
    lines = raw.split(b"\n")
    if lines[-1] == b"":
        lines.pop()  # the last line's terminator, not an empty line
    header_count = 0
    while header_count < len(lines) and lines[header_count].startswith(b"#"):
        header_count += 1
    headers = lines[:header_count]
    if not headers or not headers[-1].startswith(b"#Timestamp;"):
        raise InvalidHostedFile(IeEpaFailureReason.MALFORMED_CSV, "CSV lacks its #Timestamp column header")
    declared = [line.removeprefix(b"#Rows;") for line in headers[:-1] if line.startswith(b"#Rows;")]
    if len(declared) != 1 or not declared[0].isascii() or not declared[0].isdigit():
        raise InvalidHostedFile(IeEpaFailureReason.MALFORMED_CSV, f"CSV has #Rows values {declared!r}")
    rows = len(lines) - header_count
    if int(declared[0]) != rows:
        raise InvalidHostedFile(
            IeEpaFailureReason.ROW_COUNT_MISMATCH, f"#Rows declares {int(declared[0])} rows but the CSV has {rows}"
        )
