"""Generate factual reference tables from local schemas and packaged catalogues."""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from pathlib import Path

import polars as pl

from rivretrieve._internal.observations import ObservationDataSchema
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS
from rivretrieve._internal.providers.registration import BulkStore, CatalogueOnly, LiveStages, load_manifest
from rivretrieve._internal.request_policy import (
    AuthTier,
    ConstraintBasis,
    EffectiveServicePolicy,
    QuotaAccountingKind,
    QuotaDimension,
    QuotaRule,
    resolve_service_policy,
)
from rivretrieve._internal.selection import QUERY_VOCABULARIES, _series_frame
from rivretrieve._internal.source_annotations import CATALOG_SCHEMA
from rivretrieve._internal.source_series import SeriesScope
from rivretrieve._internal.station_metadata import CORE_METADATA_SCHEMA, METADATA_FIELDS_SCHEMA

SERVICE_POLICIES_START = "<!-- service-policies:start -->"
SERVICE_POLICIES_END = "<!-- service-policies:end -->"
UNIFORM_TRANSPORT_DEFAULTS: dict[str, object] = {
    "timeout_seconds": 60.0,
    "max_attempts": 3,
    "backoff_seconds": (1.0, 2.0),
    "max_retry_delay_seconds": 60.0,
    "max_pending_results": 8,
    "max_quota_wait_seconds": None,
}


def _schema(title: str, schema: pl.Schema) -> str:
    rows = [f"### {title}", "", "| Column | Polars dtype |", "| --- | --- |"]
    rows.extend(f"| `{name}` | `{dtype}` |" for name, dtype in schema.items())
    return "\n".join(rows) + "\n"


def render_tables() -> str:
    """Read local schemas and catalogue facts as deterministic Markdown tables.

    This is the offline composition root. It does not call providers(), whose
    credential-readiness check reads the working directory's .env file.
    """
    parts = [
        "## Supported physical query values\n",
        "These library-wide values apply to `find` and `pick`, including result views. "
        "`quantity` and `statistic` matching is exact and case-sensitive. A supported value "
        "need not be available at every provider or station.\n",
        "| Filter | Supported values |\n| --- | --- |",
        *(
            f"| `{field}` | {', '.join(f'`{value}`' for value in values)} |"
            for field, values in QUERY_VOCABULARIES.items()
        ),
        "| `frequency` | Positive whole-number ISO 8601 duration in one family, reduced within that family (for example `PT15M`, `PT1H`, `P1D`, `P1W`, `P1M`, `P1Y`) |",
        "\n`frequency` accepts positive whole-number ISO 8601 durations across three disjoint "
        "families: elapsed time (`PT...H`/`M`/`S`), calendar weeks and days (`P...W`/`D`), and "
        "calendar years and months (`P...Y`/`M`). Inputs reduce within their own family to the "
        "largest exact single unit (`PT60M` becomes `PT1H`, `P7D` becomes `P1W`, `P12M` becomes "
        "`P1Y`). Family boundaries stay distinct (`P1D` is distinct from `PT24H`, `P1W` from "
        '`PT168H`, and `P1Y` from `P365D`). Legacy aliases such as `"daily"`, negative or '
        "fractional durations, zero durations, and cross-family mixed durations raise `ValueError`.\n",
    ]
    parts.extend(
        (
            "## Frame schemas\n",
            _schema("Series inspection frame", _series_frame((), SeriesScope()).schema),
            "Identity and facts are separate. Nullable facts carry explicit evidence states; "
            "admission and inventory are not completeness scores. Use to_bundle for lossless exports.\n",
            _schema("Station metadata core", CORE_METADATA_SCHEMA),
            _schema("Station metadata fields", METADATA_FIELDS_SCHEMA),
            "See `metadata` and `metadata_fields` above and [station metadata](station-metadata.md) for core harmonization, native extra columns and field provenance.\n",
            _schema("Observation frame", ObservationDataSchema.polars_schema),
            "Only value is nullable. Time precision can vary while remaining Datetime. "
            "The zone belongs to each row, not the timestamp dtype. "
            "See `ObservationResult` above for units and meanings.\n",
            _schema("Annotation catalog frame", pl.Schema(CATALOG_SCHEMA)),
            "Returned by `annotations(value)` when `schema` is omitted. "
            "`unmeasured_count` counts observation-grain source slots with `measured=False`; "
            "series-grain rows report `0`.\n",
        )
    )
    parts.extend(
        (
            "\n## Shipped software capabilities\n",
            "The table uses the built-in manifest and declarations, not source probes. "
            "Credential names list declared required and optional environment variables; "
            "this table is not a readiness or successful-access test. "
            "Bulk retrieval needs explicit `download()` consent before a store exists.\n",
            "Counts describe packaged inventory accounting only. They do not establish "
            "countrywide completeness, continuous history or present-day source access. "
            "Pair counts describe access routes, not concrete source-series counts or admission. "
            "See the [provider handoff](index.md#river-data-and-where-to-find-them) for ownership and coverage qualifications.\n",
            "| Provider | Observation kind | Credential variables | Stations | Available pairs | Unknown pairs | Unavailable pairs |\n"
            "| --- | --- | --- | ---: | ---: | ---: | ---: |",
        )
    )
    products: list[str] = []
    for declared in load_manifest(BUILTIN_PROVIDER_IDS):
        declaration = declared.declaration
        kind = declaration.observations
        if isinstance(kind, LiveStages):
            label = "live"
        elif isinstance(kind, BulkStore):
            label = "bulk store"
        elif isinstance(kind, CatalogueOnly):
            label = "catalogue-only"
        else:
            raise TypeError(f"Unrecognized provider kind: {type(kind)}")
        credential_items = [
            *(f"`{name}`" for name in declaration.required_credentials),
            *(f"`{name}` (optional)" for name in declaration.optional_credentials),
        ]
        credentials = ", ".join(credential_items) or "none"
        stations = pl.read_parquet(declaration.catalogue / "stations.parquet").height
        pairs = pl.read_parquet(declaration.catalogue / "station_products.parquet")
        counts = [
            pairs.filter(pl.col("availability") == state).height for state in ("available", "unknown", "unavailable")
        ]
        parts.append(
            f"| `{declared.provider_id}` | {label} | {credentials} | {stations} | "
            + " | ".join(str(count) for count in counts)
            + " |"
        )
        table = pl.read_parquet(declaration.catalogue / "products.parquet").sort("product_id")
        for row in table.iter_rows(named=True):
            products.append(f"| `{declared.provider_id}` | `{row['product_id']}` | `{row['unit']}` |")
    parts.extend(
        (
            "\n### Packaged access coordinates\n",
            "Access coordinates and declared units come from products.parquet. "
            "These are internal routes, not public physical filters or scientific authority. "
            "A provider listing a route does not imply that every station offers it. "
            "Use physical filters in `find` and inspect `series` for admission, units and facts. "
            "A product route does not select a preferred source variant.\n",
            "| Provider | Product | Canonical unit |\n| --- | --- | --- |",
            *products,
        )
    )
    return "\n".join(parts).rstrip() + "\n"


def _basis_label(basis: ConstraintBasis) -> str:
    if basis is ConstraintBasis.ESTABLISHED_PUBLISHER_RESTRICTION:
        return "publisher"
    if basis is ConstraintBasis.CORRECTNESS_BOUND:
        return "correctness"
    return "recommendation"


def _format_interval(
    recommended: float,
    restriction: tuple[float, ConstraintBasis, str, tuple[str, ...]] | None,
) -> str:
    if restriction is None:
        return f"{recommended:g} s"
    bound, basis, _, _ = restriction
    label = _basis_label(basis)
    if recommended == bound:
        return f"{bound:g} s ({label})"
    return f"{recommended:g} s ({label} min {bound:g} s)"


def _format_concurrency(
    recommended: int,
    restriction: tuple[int, ConstraintBasis, str, tuple[str, ...]] | None,
) -> str:
    if restriction is None:
        return str(recommended)
    bound, basis, _, _ = restriction
    label = _basis_label(basis)
    if recommended == bound:
        return f"{bound} ({label})"
    return f"{recommended} ({label} max {bound})"


def _format_capped_int(
    name: str,
    recommended: int | None,
    restriction: tuple[int, ConstraintBasis, str, tuple[str, ...]] | None,
    *,
    unit: str = "",
) -> str | None:
    if restriction is not None:
        bound, basis, _, _ = restriction
        label = _basis_label(basis)
        if recommended is None:
            return f"{name} max {bound:,}{unit} ({label})"
        if recommended == bound:
            return f"{name} {bound:,}{unit} ({label})"
        return f"{name} {recommended:,}{unit} ({label} max {bound:,}{unit})"
    if recommended is not None:
        return f"{name} {recommended:,}{unit}"
    return None


def _format_period(period_seconds: float) -> str:
    if period_seconds == 60.0:
        return "min"
    if period_seconds == 300.0:
        return "5 min"
    if period_seconds == 3600.0:
        return "h"
    if period_seconds == 86400.0:
        return "day"
    return f"{period_seconds:g} s"


def _format_quota(rule: QuotaRule) -> str:
    dim = "IP" if rule.dimension is QuotaDimension.IP else rule.dimension.value
    label = _basis_label(rule.basis)
    if rule.max_attempts is None or rule.period_seconds is None:
        return f"unpublished per {dim} ({label})"
    period = _format_period(rule.period_seconds)
    accounting = ""
    if rule.accounting is QuotaAccountingKind.ROLLING_WINDOW:
        accounting = ", rolling"
    elif rule.accounting is QuotaAccountingKind.SERVER_HEADER_GUIDED:
        accounting = ", header-guided"
    return f"{rule.max_attempts:,} / {period} per {dim}{accounting} ({label})"


def validate_uniform_transport_defaults(resolved_services: Iterable[EffectiveServicePolicy]) -> None:
    """Verify that transport defaults collapsed into prose remain uniform across built-in services."""
    for service in resolved_services:
        for field_name, expected in UNIFORM_TRANSPORT_DEFAULTS.items():
            actual = getattr(service, field_name)
            if actual != expected:
                raise ValueError(
                    f"Uniform transport default drifted for {service.service_id} ({service.auth_tier.value}): "
                    f"{field_name}={actual!r}, expected {expected!r}. "
                    "Update docs/request-policies.md and scripts/generate_reference.py."
                )


def render_service_policies_table() -> str:
    """Render the built-in cross-provider service-policy Markdown table offline."""
    rows = [
        "| Provider | Service | Tier | Operations | Min interval | Concurrency | Batch / page / window | Quotas |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    resolved_services: list[EffectiveServicePolicy] = []
    for declared in load_manifest(BUILTIN_PROVIDER_IDS):
        provider_id = declared.provider_id
        for service in declared.declaration.service_policies:
            if declared.declaration.required_credentials:
                tiers: tuple[AuthTier, ...] = (AuthTier.KEYED,)
            elif declared.declaration.optional_credentials or service.anonymous_recommendations is not None:
                tiers = (AuthTier.ANONYMOUS, AuthTier.KEYED)
            else:
                tiers = (AuthTier.PUBLIC,)

            for tier in tiers:
                resolved_services.append(
                    resolve_service_policy(
                        service,
                        provider_ids=(provider_id,),
                        auth_tier=tier,
                        env={},
                        dotenv={},
                    )
                )
                rec = (
                    service.anonymous_recommendations
                    if tier is AuthTier.ANONYMOUS and service.anonymous_recommendations is not None
                    else service.recommendations
                )
                operations = ", ".join(f"`{op}`" for op in service.operations)
                interval = _format_interval(rec.minimum_interval_seconds, service.min_interval_restriction)
                concurrency = _format_concurrency(rec.max_in_flight, service.max_in_flight_restriction)

                limits = [
                    item
                    for item in (
                        _format_capped_int("batch", rec.batch_size, service.max_batch_size_restriction),
                        _format_capped_int("page", rec.page_size, service.max_page_size_restriction),
                        _format_capped_int(
                            "window",
                            rec.request_window_days,
                            service.max_window_days_restriction,
                            unit=" d",
                        ),
                        _format_capped_int("window", rec.request_window_years, None, unit=" y"),
                    )
                    if item is not None
                ]
                limits_text = "; ".join(limits) or "none"

                applicable_quotas = [
                    _format_quota(rule)
                    for rule in service.quotas
                    if rule.auth_tier is AuthTier.ALL or rule.auth_tier is tier
                ]
                quotas_text = "; ".join(applicable_quotas) or "none"

                rows.append(
                    f"| [`{provider_id}`](providers/{provider_id}.md) | `{service.service_id}` | {tier.value} "
                    f"| {operations} | {interval} | {concurrency} | {limits_text} | {quotas_text} |"
                )

    validate_uniform_transport_defaults(resolved_services)
    return "\n".join(rows) + "\n"


def update_marked_section(document: str, start_marker: str, end_marker: str, body: str) -> str:
    """Replace the content between explicit start and end markers in a Markdown document."""
    if document.count(start_marker) != 1 or document.count(end_marker) != 1:
        raise ValueError(f"Expected exactly one pair of markers {start_marker!r} and {end_marker!r}")
    start_index = document.index(start_marker)
    end_index = document.index(end_marker)
    if start_index > end_index:
        raise ValueError(f"Marker {start_marker!r} must appear before {end_marker!r}")
    prefix = document[:start_index]
    suffix = document[end_index + len(end_marker) :]
    return f"{prefix}{start_marker}\n{body.rstrip()}\n{end_marker}{suffix}"


def sync_reference_files(reference_tables_path: Path, request_policies_path: Path, *, check: bool) -> list[Path]:
    """Generate or check all generated reference documentation files."""
    reference_text = render_tables()
    if not request_policies_path.exists():
        raise SystemExit(f"Missing request policies guide: {request_policies_path}")
    policies_document = request_policies_path.read_text(encoding="utf-8")
    updated_policies = update_marked_section(
        policies_document,
        SERVICE_POLICIES_START,
        SERVICE_POLICIES_END,
        render_service_policies_table(),
    )
    targets = (
        (reference_tables_path, reference_text),
        (request_policies_path, updated_policies),
    )
    if check:
        drifted = [
            path for path, expected in targets if not path.exists() or path.read_text(encoding="utf-8") != expected
        ]
        if drifted:
            names = ", ".join(str(path) for path in drifted)
            raise SystemExit(f"Reference drift ({names}): run uv run python scripts/generate_reference.py")
        return []
    written: list[Path] = []
    for path, expected in targets:
        path.write_text(expected, encoding="utf-8")
        written.append(path)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the generated reference differs")
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[1]
    reference_tables = repo_root / "docs" / "_generated" / "reference-tables.md"
    request_policies = repo_root / "docs" / "request-policies.md"
    written = sync_reference_files(reference_tables, request_policies, check=args.check)
    if args.check:
        print("Reference is current.")
    else:
        for path in written:
            print(f"Wrote {path}")


if __name__ == "__main__":
    main()
