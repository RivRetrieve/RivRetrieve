"""metadata_fields : PackagedCatalogue -> FieldsByProviderTable & FieldGuides.

Print or update the overview table and collapsible per-provider field guides in
docs/station-metadata.md from the packaged catalogue, so they cannot drift from
what ``rr.metadata_fields()`` returns:

    uv run python docs/scripts/metadata_fields.py            # print generated sections
    uv run python docs/scripts/metadata_fields.py --write    # update the page between its markers
    uv run python docs/scripts/metadata_fields.py --check    # fail if committed sections drifted
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

import polars as pl

import rivretrieve as rr

PAGE = Path(__file__).resolve().parents[1] / "station-metadata.md"
START = "<!-- fields-by-provider:start -->"
END = "<!-- fields-by-provider:end -->"
GUIDES_START = "<!-- field-guides-by-provider:start -->"
GUIDES_END = "<!-- field-guides-by-provider:end -->"
ROLES = (
    ("station_name", "Station name"),
    ("water_body_name", "Water body"),
    ("drainage_area_km2", "Drainage area"),
    ("elevation_m", "Elevation"),
    ("extra", "Extra fields"),
)
_CORE_ROLES = frozenset({"station_name", "water_body_name", "drainage_area_km2", "elevation_m"})


def _row_role(column: str, core_column: str | None) -> str | None:
    if core_column == "elevation_datum":
        return None
    if core_column in _CORE_ROLES:
        return core_column
    if core_column is None and column != "source_scopes":
        return "extra"
    return None


def _escape_cell(text: str) -> str:
    return " ".join(text.split()).replace("|", r"\|")


def _link_cell(url: str | None) -> str:
    if url is None:
        return "-"
    encoded = url.replace("(", "%28").replace(")", "%29").replace("|", "%7C")
    return f"[Agency docs]({encoded})"


def _code_cell(text: str | None) -> str:
    if text is None:
        return "-"
    return f"`{_escape_cell(text)}`"


def _datum_cell(datum: str | None, datum_column: str | None) -> str:
    if datum is not None:
        return _code_cell(datum)
    if datum_column is not None:
        return f"from {_code_cell(datum_column)}"
    return "-"


def cell(rows: pl.DataFrame, role: str) -> str:
    """List a role's fields, grouped by the unit the source publishes for them."""
    units: dict[str, set[str]] = {}
    for column, field, unit, core_column in rows.select(
        "column", "source_field", "source_unit", "core_column"
    ).iter_rows():
        if field is None or _row_role(column, core_column) != role:
            continue
        units.setdefault(field, set())
        if unit is not None:
            units[field].add(unit)
    if not units:
        return "—"
    by_unit: dict[str, list[str]] = {}
    for field in sorted(units):
        by_unit.setdefault(" / ".join(sorted(units[field])), []).append(field)
    parts = []
    for unit, names in by_unit.items():
        listed = ", ".join(f"`{_escape_cell(name)}`" for name in names)
        parts.append(f"{listed} ({_escape_cell(unit)})" if unit else listed)
    return "; ".join(parts)


def table() -> str:
    """Render the cross-provider station metadata overview table."""
    fields = rr.metadata_fields()
    providers = sorted(rr.as_frame(rr.find())["provider_id"].unique())
    lines = [
        "| Provider | " + " | ".join(label for _, label in ROLES) + " |",
        "|" + "---|" * (len(ROLES) + 1),
    ]
    for provider in providers:
        rows = fields.filter(pl.col("provider_id") == provider)
        page = Path(__file__).resolve().parents[1] / "providers" / f"{provider}.md"
        name = f"[`{provider}`](providers/{provider}.md)" if page.exists() else f"`{provider}`"
        lines.append(f"| {name} | " + " | ".join(cell(rows, role) for role, _ in ROLES) + " |")
    return "\n".join(lines)


def render_field_guides(fields: pl.DataFrame, providers: Sequence[str]) -> str:
    """Render collapsible per-provider field guides from a metadata-fields table."""
    blocks: list[str] = []
    for provider in providers:
        rows = fields.filter(pl.col("provider_id") == provider)
        count = rows.height
        count_label = "1 field" if count == 1 else f"{count} fields"
        if count == 0:
            blocks.append(
                "\n".join(
                    [
                        "<details>",
                        f"<summary><code>{provider}</code> (0 fields)</summary>",
                        "",
                        "No provider-specific station metadata fields are declared in the packaged catalogue. "
                        "Core geometry (`latitude`, `longitude`, `crs`) comes from the station catalogue; "
                        "other shared core metadata columns are null.",
                        "",
                        "</details>",
                    ]
                )
            )
            continue

        has_unit = bool(rows["source_unit"].is_not_null().any())
        has_datum = bool(rows["datum"].is_not_null().any() or rows["datum_column"].is_not_null().any())
        has_scope = bool(rows["source_scope"].is_not_null().any())

        headers = ["Column", "Core mapping", "In extra", "Dtype"]
        if has_unit:
            headers.append("Source unit")
        if has_datum:
            headers.append("Datum")
        if has_scope:
            headers.append("Source scope")
        headers.extend(["Summary", "Source docs"])

        table_lines = [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
        ]
        for row in rows.iter_rows(named=True):
            values = [
                _code_cell(row["column"]),
                _code_cell(row["core_column"]),
                "Yes" if row["in_extra"] else "No",
                _code_cell(row["dtype"]),
            ]
            if has_unit:
                values.append(_code_cell(row["source_unit"]))
            if has_datum:
                values.append(_datum_cell(row["datum"], row["datum_column"]))
            if has_scope:
                values.append(_code_cell(row["source_scope"]))
            description = row["description"]
            values.append(_escape_cell(description) if description is not None else "Not documented")
            reference_url = row["reference_url"]
            values.append(_link_cell(reference_url))
            table_lines.append("| " + " | ".join(values) + " |")

        blocks.append(
            "\n".join(
                [
                    "<details>",
                    f"<summary><code>{provider}</code> ({count_label})</summary>",
                    "",
                    *table_lines,
                    "",
                    "</details>",
                ]
            )
        )
    return "\n\n".join(blocks)


def field_guides() -> str:
    """Render collapsible per-provider field guides for all built-in providers."""
    fields = rr.metadata_fields()
    providers = sorted(rr.as_frame(rr.find())["provider_id"].unique())
    return render_field_guides(fields, providers)


def replace_marked_section(
    document: str,
    generated: str,
    page: Path,
    *,
    start: str = START,
    end: str = END,
) -> str:
    """Replace the content between explicit start and end markers in a page."""
    if document.count(start) != 1 or document.count(end) != 1:
        raise SystemExit(f"{page} must contain exactly one ordered pair of {start} and {end} markers")
    start_index = document.index(start)
    end_index = document.index(end)
    if start_index > end_index:
        raise SystemExit(f"{page} must contain exactly one ordered pair of {start} and {end} markers")
    prefix = document[:start_index]
    suffix = document[end_index + len(end) :]
    return f"{prefix}{start}\n{generated}\n{end}{suffix}"


def sync_page(page: Path, *, write: bool = False, check: bool = False) -> None:
    """Verify or update the marked overview table and field guides on a page."""
    if not page.is_file():
        raise SystemExit(f"Missing station metadata page: {page}")
    current = page.read_text(encoding="utf-8")
    expected = replace_marked_section(current, table(), page, start=START, end=END)
    expected = replace_marked_section(expected, field_guides(), page, start=GUIDES_START, end=GUIDES_END)
    if check:
        if current != expected:
            raise SystemExit(
                f"Station metadata fields drifted in {page}: "
                "run uv run python docs/scripts/metadata_fields.py --write"
            )
        return
    if write:
        page.write_text(expected, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Print, check, or update the metadata fields table and per-provider field guides"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="update the marked sections in docs/station-metadata.md")
    mode.add_argument("--check", action="store_true", help="fail if the marked sections drifted")
    args = parser.parse_args()
    if args.check:
        sync_page(PAGE, check=True)
        print("Station metadata fields table and guides are current.")
        return
    if args.write:
        sync_page(PAGE, write=True)
        return
    print(f"{table()}\n\n{field_guides()}")


if __name__ == "__main__":
    main()
