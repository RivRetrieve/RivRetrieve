"""metadata_fields : PackagedCatalogue → FieldsByProviderTable.

Print or update the "Fields by provider" table in docs/station-metadata.md from the packaged
catalogue, so it cannot drift from what `rr.metadata_fields()` returns:

    uv run python docs/scripts/metadata_fields.py            # print the table
    uv run python docs/scripts/metadata_fields.py --write    # update the page between its markers
    uv run python docs/scripts/metadata_fields.py --check    # fail if the committed table drifted

Each cell lists the native field names behind one role, in the source's own spelling, with the
unit the source publishes, where one is established. A dash means the provider exposes no field
for that role. Field meanings are not stated here; the agency's definition decides.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl

import rivretrieve as rr

PAGE = Path(__file__).resolve().parents[1] / "station-metadata.md"
START = "<!-- fields-by-provider:start -->"
END = "<!-- fields-by-provider:end -->"
ROLES = (
    ("station_name", "Station name"),
    ("water_body_name", "Water body"),
    ("drainage_area", "Drainage area"),
    ("elevation", "Elevation"),
)
_CORE_TO_ROLE = {
    "station_name": "station_name",
    "water_body_name": "water_body_name",
    "drainage_area_km2": "drainage_area",
    "elevation_m": "elevation",
}


def _row_role(core_column: str | None, support_fact: str | None) -> str | None:
    if core_column == "elevation_datum":
        return None
    if core_column in _CORE_TO_ROLE:
        return _CORE_TO_ROLE[core_column]
    if support_fact is not None and support_fact.startswith("metadata."):
        candidate = support_fact.split(".", 2)[1]
        if candidate in _CORE_TO_ROLE.values():
            return candidate
    return None


def cell(rows: pl.DataFrame, role: str) -> str:
    """List a role's fields, grouped by the unit the source publishes for them."""
    units: dict[str, set[str]] = {}
    for field, unit, core_column, support_fact in rows.select(
        "source_field", "source_unit", "core_column", "support_fact"
    ).iter_rows():
        if _row_role(core_column, support_fact) != role:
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
        listed = ", ".join(f"`{name}`" for name in names)
        parts.append(f"{listed} ({unit})" if unit else listed)
    return "; ".join(parts)


def table() -> str:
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


def replace_marked_section(document: str, generated: str, page: Path) -> str:
    """Replace the content between the explicit start and end markers in a page."""
    if document.count(START) != 1 or document.count(END) != 1:
        raise SystemExit(f"{page} must contain exactly one ordered pair of {START} and {END} markers")
    start_index = document.index(START)
    end_index = document.index(END)
    if start_index > end_index:
        raise SystemExit(f"{page} must contain exactly one ordered pair of {START} and {END} markers")
    prefix = document[:start_index]
    suffix = document[end_index + len(END) :]
    return f"{prefix}{START}\n{generated}\n{END}{suffix}"


def sync_page(page: Path, *, write: bool = False, check: bool = False) -> None:
    """Verify or update the marked fields-by-provider table on a page."""
    if not page.is_file():
        raise SystemExit(f"Missing station metadata page: {page}")
    current = page.read_text(encoding="utf-8")
    expected = replace_marked_section(current, table(), page)
    if check:
        if current != expected:
            raise SystemExit(
                f"Station metadata fields table drifted in {page}: "
                "run uv run python docs/scripts/metadata_fields.py --write"
            )
        return
    if write:
        page.write_text(expected, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Print, check, or update the metadata fields by provider table")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help=f"replace the text between {START} and {END}")
    mode.add_argument("--check", action="store_true", help=f"fail if the text between {START} and {END} drifted")
    args = parser.parse_args()
    if args.check:
        sync_page(PAGE, check=True)
        print("Station metadata fields table is current.")
        return
    if args.write:
        sync_page(PAGE, write=True)
        return
    print(table())


if __name__ == "__main__":
    main()
