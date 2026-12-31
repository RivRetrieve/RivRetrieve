---
description: "Architecture of RivRetrieve: stage contracts, physical fact harmonisation, source fidelity boundaries, and provider plugin responsibilities."
---

# Architecture

RivRetrieve gives river-gauge observations a common access path while preserving
what their publishers establish. It harmonises identity, units and established
physical representations. Scientific quality, the meaning of source quality codes
and suitability for a study remain outside that responsibility. Matching quantities
and units alone do not establish scientific comparability.

The [usage guide](usage.md) explains selection and retrieval. The
[API reference](reference.md) specifies individual interfaces.

## Physical facts and published identity

Quantity, frequency, statistic, temporal support and vertical reference are separate
facts. Establishing discharge and its unit does not establish a daily mean or a time
zone. Admission requires a known quantity, source unit and dimensionally valid
conversion; other facts can remain unknown. This permits useful retrieval without
inventing meaning. An explicit physical predicate matches only established matching
facts.

Published identity is separate from physical description. Several source series can
share the same physical facts. RivRetrieve preserves each matching supported identity
rather than choosing a preferred series or inferring a quality ranking. Physical-fact
segments describe changes or distinctions within a series without losing its identity.

Discovery reads packaged columnar catalogues offline without importing provider
fetch or bulk pipelines, or reading archival `provenance.json` tables. A
selection records physical constraints, source-identity restrictions, matching
catalogue rows, and each referenced provider's `catalogue_provenance_sha256`
fingerprint. Physical filters push down into lazy Parquet scans so only
matching series remain in the selection; an unrestricted selection retains the
intent to include all matches, including identities discovered during
retrieval. The packaged snapshot therefore supports discovery without claiming
an exhaustive historical inventory.

## Shared engine and source responsibilities

Public composition resolves configuration, credentials, paths and resources. Lower-level
operations receive the dependencies they need. This keeps application state out of
parsing and physical conversion.

Providers declare source facts and implement source-specific access. Built-in
providers are discovered from `plugin.py` markers (`ProviderPlugin`), which
distinguish live services (`LiveStages`), compiled bulk sources (`BulkStore`), and
catalogue-only sources (`CatalogueOnly`), alongside country codes, required or
optional credentials, and `PublisherServicePolicy` entries. Live providers fetch
bytes and parse native rows. Bulk providers download and compile publisher
artifacts for the shared store reader. Catalogue-only providers support discovery
and refuse observation retrieval.

Runtime discovery and retrieval modules stay isolated behind a strict import wall
from offline maintainer modules (`catalogue_build.py`, `generate_catalogue.py`,
`origins.py`). Offline catalogue publication runs through each provider's
`CatalogueBuildPlugin` (`catalogue_build.py`) and the shared CLI and publication
pipeline (`catalogues/cli.py`, `catalogues/plugin.py`, `catalogues/publication.py`).

The shared engine owns whole-selection request planning, window arithmetic, unit
conversion, clipping, and assembly. Providers consume its rendered request bounds
without shifting them. Keeping these operations shared prevents providers from
developing incompatible interpretations of the same request.

The stages preserve distinct responsibilities:

- **Plan and Fetch** turn uncached station, product, and window selections into
  bounded HTTP requests, returning immutable bytes and source-call origins.
- **Parse** establishes native rows, series definitions, scoped inventories, outcomes,
  and issues from source responses.
- **Convert** validates rows, applies declared unit conversions, and clips to the
  requested window.
- **Assemble** combines observations with the information needed to interpret and
  trace them, including outcomes without rows.

Providers that implement `PlannedAcquisitionProvider` expose a `SourceRequestPlanner`
so the engine plans prerequisite lookups (`PlannedLookup`) and observation requests
(`PlannedObservationRequest`) across the full provider selection. Identical prerequisite
metadata calls run once per identity and supply resolved mappings to dependent requests.
Shared execution mechanisms handle multi-station or multi-series selector batching within
publisher limits (`BatchSelector`) while keeping consumer attribution separate, cursor
pagination (`BatchPaginationSpec`, with `PaginationStopPolicy` defaults and cycle
handling), and dynamic window subdivision (`WindowSubdivisionSpec`) when a publisher caps
response size or time range.

Publisher access rules resolve once through the shared
[request policy](reference.md#requestpolicy) layer before execution begins. Service
declarations (`PublisherServicePolicy`) record established publisher restrictions,
correctness bounds, and operating recommendations, while callers supply preferences
and explicit account allowances in `RequestPolicy`. At runtime, `build_publisher_transport`
attaches pooled HTTP transport to the process-local `ProcessQuotaCoordinator` so
live retrieval, bulk downloads, and maintained capture commands share host/account
pacing and bounded concurrency within one Python process without cross-process
persistence; during observation acquisition, the shared execution scheduler enforces
`max_pending_results` backpressure. Bulk downloads stream through hidden temporary
files and commit verified outputs atomically.

When a planner supplies `interpret_group`, `resolve_payload`, or `BatchPaginationSpec`,
`request_planning.py` narrows each consumer payload and attaches context-bound
`InterpretedPayload` entries automatically, then releases intermediate decoded structures
before returning. The engine reuses matching interpretations, falls back to **Parse** or
`parse_group` (`SharedParseProvider`) when effective parsing inputs differ, and drops
unretained response bytes once every remaining consumer plan has an interpretation.
Windowed `COMPLETE` inventories emitted during acquisition are deferred until per-payload
parsing finishes and downgraded to `INCOMPLETE` if an overlapping post-parse failure,
unsupported, or unresolved outcome occurs.

Typed contracts and runtime validation check the boundaries between these stages.
A fetch window must contain its requested window; converted rows must remain within
the requested bounds. Contract violations raise because invalid stage output cannot
form a valid result.

## Time and incomplete results

Native wall-clock timestamps travel with their established time-zone information.
Unknown zones remain unknown. A midnight label does not establish daily temporal
support, and coordinates do not establish a station's time zone. Daily calendar
clipping and timestamp clipping follow the established physical facts. Conversion to
UTC is a separate operation with its own information requirements.

A null value, an absent row, a successful empty answer and a failed request carry
different meanings. Outcomes retain the requested scope and reason even when no
concrete series identity can be established. Source failures remain attached to partial
results so independent series and independently exhaustive intervals can still return.
Malformed or structurally unexpected source payloads (such as those raising
`UnsupportedSourceStructureError`) map to `failed` with an error issue carrying
`source.unsupported_structure`. The `unsupported` status is reserved for validly parsed
source series whose physical facts, unit, datum or admission rules are not supported. Caller issue policy controls reporting, not classification or
retention. Provider-defined empty responses wholly within request padding can remain in
provenance without a requested-data warning; other failures remain diagnostic.

Results retain one provider identity, license and citation. Multi-provider retrieval
returns separate results because station identifiers can overlap and source terms must
remain attributable.

## Native storage and traceability

Stores retain native values and native wall-clock labels. Live retrieval and store
reads use the same conversion stage, which avoids double conversion and keeps physical
interpretation consistent. Compiled stores preserve declared source columns and value
states from publisher artifacts. Bulk compilation streams batches through
`compile_store_batches` and `certify_store_batches` (`src/rivretrieve/_internal/store/`),
verifying written data in a single read-back pass against compile-pass row-group digests
before atomic publication. Accumulated stores retain parsed observations and the evidence
needed to decide whether a later request can reuse them.

Provider-scoped observation annotations and unmeasured source slots are stored alongside
observations in native-year Parquet partitions (`annotations=<schema_id>/rows.parquet`),
while non-identity series annotations are stored once in `manifest.json`. `ObservationResult.data`
retains its ten canonical columns, while `annotations()`, `to_polars(annotations=...)`,
`to_pandas(annotations=...)`, and `series(..., annotations=...)` expose declared source
annotations across live retrieval, store reuse, manual refresh, `pick`, `to_utc`, and bundles.

Reuse requires both knowledge of the matching series and successful interval coverage.
The decision is made per station and access route. An uncovered route is reacquired
while another can be served locally. Coverage is separate from observation density:
a successful empty answer can cover an interval, while a rolling snapshot can establish
only the rows it contains. Failed reacquisition retains held successful observations at
their original retrieval time alongside the new diagnostics. Storage details, revisions
and replacement rules belong to the [observation-store contract](design/observation-store-layout.md).

Provenance identifies source calls independently of optional receipt retention.
When one acquisition requires another, retained evidence includes that explicit
dependency and both original calls. A local read preserves their original request
details and retrieval times. It does not make the observations newly acquired.
Publisher receipts preserve bytes at the parse boundary. Store-excerpt receipts encode
selected stored rows and cannot reconstruct discarded publisher content. This distinction
makes the available evidence explicit without promising reproducibility from a checksum
or URL alone. Credential transport restricts supplied secrets to declared source origins;
receipt origins exclude request headers.

## Catalogue storage, provenance and station metadata

Packaged catalogues use format version 4 (`format.json` recording `catalogue_format_version: 4`
and `provenance_sha256`). Each provider directory stores columnar discovery and
series tables (`products.parquet`, `stations.parquet`, `station_products.parquet`,
`source_series.parquet`, `physical_facts.parquet`, `series_claims.parquet`, and
wide `station_metadata.parquet` with its `metadata_fields.json` catalog),
provider terms in `provider.json`, the Croissant descriptor `croissant.json`,
and Profile 3 provenance (`provenance.json` and five normalized
`provenance_*.parquet` relation tables).

Provider plugins register lazily via `LiveStages(stages_loader=...)` and
`BulkStore(config_loader=...)` so discovery verbs (`providers`, `policy`,
`products`, `find`, `metadata`, `metadata_by_provider`, `metadata_fields`) read
only lightweight JSON headers and Parquet tables without importing observation
stages, bulk storage code, or offline catalogue builders. Optional credentials
(`optional_credentials` on `ProviderPlugin`) attach declared headers when present
and fall back to the anonymous request-policy tier when absent. `find` reads
`physical_facts.parquet` to resolve matching `facts_id` keys and prune
providers, then pushes predicates down through Polars `scan_parquet` scans across
`stations.parquet`, `source_series.parquet`, and `station_products.parquet`,
materializing a Polars-backed `_Selection` that retains only matching series when
physical filters are given and all known series for station- or provider-only
selections. Runtime discovery reads `license` and `citation` scalars directly from
`provider.json`, whose exact parity with `verified_catalogue_terms` is enforced
in CI and by `rr.provenance(provider)`.

Full Profile 3 catalogue provenance is decoupled from discovery and loaded on
demand:

- `rr.provenance(provider)` loads and validates `provenance.json`, verifies its
  digest against `format.json`, checks all five relation tables, verifies DAG
  closure and row locators, and checks `provider.json` term parity.
- `rr.to_bundle(..., include_provenance=False)` writes export bundles in format
  version 6 using Parquet tables and the `catalogue_provenance_sha256`
  fingerprint; pass `include_provenance=True` to archive the full Profile 3
  provenance files inside the bundle for offline inspection with
  `rr.bundle_provenance(bundle_bytes)`.
- `rr.describe(provider)` reads the packaged Croissant descriptor offline.

Catalogue builds check canonical columns against declared origins and acquisition
evidence. Canonical station columns describe identity and geometry, not harmonised
names, river labels, or quality judgements. Native tables are verified archive
inputs supplied to catalogue builds. They are not a public wheel API.
`metadata` reads the packaged wide `station_metadata.parquet` table and its
`metadata_fields.json` catalog at provider-station grain. By default it returns
a fixed ten-column shared core table combining canonical geometry with
single-valued `station_name` and `water_body_name`, total or gross
`drainage_area_km2` converted to `km²`, `elevation_m` converted to `m`, and
verbatim `elevation_datum`. When a concept is absent, has an unknown unit, is
multi-valued, or conflicts across fields at a gauge, the core value stays null.
Passing `extra=True` or explicit column names on a single-provider selection
attaches verbatim typed provider-specific columns (scalars and single-level
`List(<scalar>)`), omitting lossless 1:1 copies of core-mapped fields,
qualifying intra-provider scope collisions as `<source_scope>.<source_field>`,
and attaching `source_scopes` on partial multi-source providers.
`metadata_by_provider` groups per-provider frames for multi-provider selections
(defaulting to `extra=True`), and `metadata_fields` exposes the 14-column field
guide with native names, core mappings, Polars dtypes, units, datums, scopes,
support-fact links, convenience summaries, and official agency documentation
links. See [station metadata](station-metadata.md) for interpretation.

## Evidence and verification

RivRetrieve owns library behavior, catalogue transformations, synthetic fixtures and
approved runtime products. The private source archive owns retained inputs, reviewed
evidence ledgers, source-certification tools and tests of those tools. Safe provenance
references identify the actual repository and reviewed revision of each declaration
and executable. Historical acquisition paths remain identities, not local lookup paths.

Source-independent tests check shared contracts and failure behavior. Source-backed
tests replay genuine inputs through the transport boundary and refuse unmatched
requests. These checks establish behavior against retained evidence, not current
service availability. The [testing guide](maintenance/testing.md) explains the test
strategy; the [evidence guide](maintenance/evidence.md) governs genuine-input checks.
