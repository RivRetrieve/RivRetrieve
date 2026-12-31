# Provider ports

Turn a source publication into a faithful RivRetrieve integration. Use the code
requirements to guide research: the catalogue supports selection, provider code
requests and reads source data, and the shared engine performs common operations.

Start from the relevant provider issue and current repository state. Treat earlier
research and third-party adapters as leads to recheck, not authority for source
meaning or current access. Identify the intended scope and the next unresolved
step before investigating. Use the [steps below](#provider-steps-and-their-code-targets) for concrete outcomes
and code references; read the references needed for the current work.

## Keep the provider ports tracker current

Check the [provider ports tracker](https://github.com/RivRetrieve/RivRetrieve/issues/870)
before selecting or starting a port. Confirm that the provider is not already
implemented on `main`, marked in progress (`🚧`) by another contributor or agent,
or listed in the externally blocked group awaiting an access or maintainer decision.

Update the tracker entry in place as work progresses. Fetch the latest issue body
immediately before editing (for example with `gh issue view 870 --json body`)
and change only that provider's line so concurrent updates are preserved:

1. **When starting Step 1**, change `- [ ]` to `- [ ] 🚧` and append a short
   status note naming the active branch, such as `*(in progress on port/ee-est, #352)*`.
2. **When pausing on a blocker** (such as awaiting an agency reply or a maintainer
   scope decision): keep `🚧` or move the entry to the blocked group and state what
   it is waiting on in the status note.
3. **When the final pull request merges into `main`**, remove `🚧`, tick `- [x]`,
   and record the merged pull request, such as `*(merged in #900)*`.

When opening a new provider-port issue that is not yet in the tracker, add a `- [ ]`
entry in the matching complexity group linking to the new issue.

## Use a dedicated port branch

Before starting Step 1, check whether the provider has a `port/<provider>`
branch on GitHub. Reuse the existing branch or create it from the latest `main`
and push it to GitHub. A Program-level porting plan may be published to `main`
before Step 1 begins.

Use `port/<provider>` as the base branch for all pull requests in Steps 1–7,
including vision publication and user documentation. Verify the base branch
when opening each pull request.

While a port is in progress on `port/<provider>`, refactors on `main` can
change how providers retrieve data, load their code or package their
catalogues. A shared-engine migration that updates every applicable provider
on `main` can miss a provider still on a port branch, and a clean merge with
passing provider tests can leave that provider using outdated contracts. The
implementing agent is responsible for keeping the port aligned with `main`:

- Before requesting Step 8 review, bring `port/<provider>` up to date with
  `main`. Review changes to the shared engine and this guide since the
  previous alignment review, or since the port branched from `main` for its
  first review. Identify which changes apply and adapt the provider to the
  current contracts.
- Rerun the affected Step 6 verification on the updated branch before handing
  the port to the designated reviewer.
- If changes land on `main` during review that affect the port or its
  verification, repeat the alignment check and affected verification before
  merge.

Track the final manual review in a separate Step 8 issue. Once Steps 1–7 are
complete, the designated reviewer checks the provider, verification results
and user documentation. Keep any review fixes on the port branch. Merge the
port branch into `main` through the final pull request only after the reviewer
explicitly approves the completed port.

## Keep provider ports out of the shared engine

Provider ports must not modify shared-engine code. Keep `port/<provider>` changes
inside the provider's own package (`src/rivretrieve/_internal/providers/<provider>/`,
including its `plugin.py` and `catalogue_build.py` entry points) and the corresponding
tests and documentation. Built-in providers are discovered automatically from
`plugin.py` markers, so adding a provider does not edit central manifest or
certification lists.

When a provider port requires new shared-engine capability or a shared-contract
change:

1. Open a separate GitHub issue describing the shared-engine capability needed.
2. Design, review, and merge the shared-engine change separately on `main`.
3. Align `port/<provider>` with `main` and resume the port against the landed
   shared contract.

Do not add shared-engine features, window-planning hooks, or shared-driver
changes directly on a `port/<provider>` branch.

## Progress through evidence-backed steps

1. Establish source, scope and access.
2. Establish the station catalogue and metadata.
3. Establish series identity and physical meaning.
4. Establish retrieval behavior.
5. Integrate the supported scope with the shared engine.
6. Verify the complete integration against genuine source evidence.
7. Document supported behavior and limitations for users.

These steps organize progressive research and meaningful delivery outcomes. When
planning a Program, use them as candidate Effort boundaries, adapting them to the
actual provider rather than inventing work. Do not research or implement the whole
port simply because this guide was read. Follow the user's requested scope and
existing discovery, planning and review workflows. Reading this guide does not
publish issues, contact an agency or authorize implementation.

Research thoroughly enough to defend each adopted claim. Recheck documentation,
representative responses and relevant exceptions. Validate apparent inconsistencies
before escalating them. Later findings can reopen an earlier conclusion. Evidence
retention, tests and documentation develop throughout, not only in the final steps.

## Keep one continuing research record

Use the private [verification-evidence repository](https://github.com/RivRetrieve/verification-evidence)
for the provider's continuing research document and evidence. Find an existing
record before creating another. Keep established findings, dated checks, supporting
references, corrections, correspondence and open questions together across Efforts.
For each material unknown, explain which implementation or user claim it affects.

Use the archive's existing intake and verification process for original material.
The research document connects evidence; it does not replace original responses or
certify a claim by recording it. Public issues carry safe summaries and handoffs.
Keep private material and correspondence out of public code, issues and artifacts.
Private storage does not establish permission to retain or disclose source material.

## Resolve or expose missing information

Investigate material gaps and prepare focused questions for the institution. Record
what was checked, what was asked and any answer. Obtain authorization before sending
correspondence. Do not treat silence as confirmation or require an answer to every
question before any independent capability can proceed.

- Proceed when required facts are established.
- Preserve unknown facts when the engine can represent them honestly.
- Pause an affected capability when proceeding would require guessing, such as
  assigning an unestablished quantity or unit, or claiming incomplete data is complete.
- Distinguish a missing source fact from a limitation in the shared engine.

When investigation and correspondence cannot resolve a material blocker, present
its consequences to the maintainer. The maintainer decides whether to narrow the
scope, deliver a truthful limited capability, defer it or abandon it. Documentation
cannot make an unsafe interpretation acceptable.

## Finish with a defensible result

Account for the supported scope, evidence behind material claims, completed checks
and remaining limitations. Use the existing [testing guide](testing.md)
and [evidence guide](evidence.md), not a new verification
system. Missing mandatory evidence blocks acceptance; it is not a passing check.
Keep user documentation consistent with the delivered behavior. Stop at the requested
handoff or review boundary.

## Provider steps and their code targets

Paths below lead to the shared contracts and representative implementations. Inspect
current code before copying a pattern. A working adapter is not evidence that its
source interpretations apply to another publication.

### 1. Source, scope and access

**Build toward:** a provider plugin with the appropriate access kind, countries,
credentials, and service policies.

Establish who measures and publishes the data, relevant products and geographical
scope, available routes, access conditions, terms and attribution. Obtain small
genuine examples of metadata and observations. Distinguish unavailable access from
an empty response and from evidence that has not yet been collected.

Retain the source recording for any publisher terms or attribution you plan to quote.
Before marking a `SourceStatement` as `verified_public_recording`, check that its
`exact_text` is copied verbatim from the cited recording in the publisher's original
language. Never put a translation, paraphrase, summary or RivRetrieve-authored note
in `exact_text`.

A terms or licence page that automated tools cannot read, such as one requiring
JavaScript, is not the same as terms that do not exist. Ask a person to open it
directly before drafting external correspondence; a publisher's own data catalogue
often states a licence, in seconds, where a support request would take much
longer.

[`ProviderPlugin`](../../src/rivretrieve/_internal/providers/plugin.py)
declares `provider_id`, `countries`, `catalogue`, `observations`,
`required_credentials`, `optional_credentials`, `credential_headers`
(`CredentialHeaderBinding`), `credential_exchange` (`CredentialExchangeBinding`),
and `service_policies`. Its `observations` field (defined in
[`registration.py`](../../src/rivretrieve/_internal/providers/registration.py))
selects `LiveStages` for on-demand acquisition, `BulkStore` for explicit download
and compilation, or `CatalogueOnly` for discovery without observation retrieval.
“Live” includes historical service requests; it does not mean only current readings.

**Outcome:** a justified source and integration scope, with access and terms questions
recorded. Reachability alone does not establish permission or physical meaning.

### 2. Station catalogue and metadata

**Build toward:** a reproducible catalogue builder and approved packaged artifacts
that support offline discovery.

Establish station identifiers and their connection to observations, coordinates and
reference systems, supported descriptive metadata and station-product associations.
Check whether a field describes a station, sensor or series. Do not infer observation
availability from a station listing or turn unknown coverage into a promise.

Use the [catalogue schemas](../../src/rivretrieve/_internal/catalogues/schemas.py)
and the shared catalogue plugin and publication helpers:

- **Offline catalogue build plugin (`catalogue_build.py`):** every provider defines
  `CATALOGUE_PLUGIN` as a
  [`CatalogueBuildPlugin`](../../src/rivretrieve/_internal/catalogues/plugin.py)
  and publishes through `publish_catalogue_plugin` and
  [`run_catalogue_cli`](../../src/rivretrieve/_internal/catalogues/cli.py).
  Standard `generate_catalogue.py` CLI entry points delegate directly to
  `run_catalogue_cli(CATALOGUE_PLUGIN, argv)`. Providers with extra capture or
  materialization subcommands (for example `de_pegelonline`, `lv_lvgmc`, and
  `no_nve`) wrap `run_catalogue_cli` with a thin CLI shim; `pl_imgw` invokes
  `publish_catalogue_plugin` directly from its own CLI entry point.
  - **Convention defaults:** omit `private_declarations`, `build_code_reference`,
    `builder_declaration`, `origins_declaration`, and `metadata_fields_declaration`
    when the provider follows standard paths. The plugin resolves
    `maintenance/catalogue/<provider>/station_metadata.json` to
    `declarations/<provider>/station_metadata.json` (when listed in
    `declaration_locations`), `catalogue_build.py:CATALOGUE_PLUGIN`,
    `generate_catalogue.py:build_catalogue`,
    `origins.py:build_acquisition_provenance`, and
    `origins.py:STATION_METADATA_FIELDS` automatically. Override only the fields
    that differ.
  - **Lifecycle split:** keep `native_only` (running before archive adoption from
    raw captures alone and writing `native.parquet`), `prepare_inputs` (loading
    verified native and supporting inputs into `PreparedCatalogueInputs`), and
    `verify_inputs_for_publish` (pre-publication checks run only during
    publication) separate. The CLI enforces native table SHA-256 and byte-size
    digests unconditionally whenever `--native` is passed. Use
    `load_verified_selection_declaration` or
    `selection_document_supporting_inputs_resolver` for multi-source
    `supporting_inputs_resolver` hooks instead of duplicating receipt checks.
  - **Source descriptions:** supply `BuiltCatalogue.source_descriptions` directly
    when building in memory, or configure `source_config_loader` and
    `source_mappings_loader` for mapped products. Use `source_describer` only when
    descriptions must be derived from the assembled `PackagedCatalogArtifact`.
  - **Opt-in special-case hooks:** set `EvidenceScopes.adapter_scopes` to override
    the scopes staged when origin-gate adapter tests invoke `prepare_inputs` (for
    example, `us_usgs` staging only its handoff directory). Set
    `EvidenceScopes.recording_scopes` on non-`uses_input_receipt` providers whose
    retained recording directories differ from `certification_scopes` (for example,
    `br_ana` and `fr_hydroportail`; otherwise `recording_scopes` falls back to
    `certification_scopes`). Set `verify_build_inputs` for custom
    `CatalogueBuildInputs` checks before `build`, `governing_support_resolver` for
    archive governing-support bindings, and `project_native_for_origins` when
    origin certification evaluates a projected native table (such as filtering
    fluviometric stations in `br_ana`).
- **Publication and verification:** `publish_catalogue_plugin` delegates to
  `publish_catalogue_dir` and `build_catalogue_metadata(..., extra_files=...)` in
  [`publication.py`](../../src/rivretrieve/_internal/catalogues/publication.py),
  writing format version 4 (`format.json` with `provenance_sha256`), columnar
  discovery and series Parquets (`products.parquet`, `stations.parquet`,
  `station_products.parquet`, `source_series.parquet`, `physical_facts.parquet`,
  `series_claims.parquet`, `station_metadata.parquet`), `metadata_fields.json`,
  `provider.json`, `provenance.json`, the five `provenance_*.parquet` relation
  tables, and `croissant.json`. Use `load_verified_catalogue_json` in
  [`verified_json.py`](../../src/rivretrieve/_internal/catalogues/verified_json.py) to
  read extra packaged JSON files verified against `croissant.json`.
- **Products and input/output guards:** use `product_row` in
  [`products.py`](../../src/rivretrieve/_internal/catalogues/products.py) to project
  admitted `PhysicalFacts` or explicit fields into `products.parquet` rows, and use
  [`inputs.py`](../../src/rivretrieve/_internal/catalogues/inputs.py)
  (`guard_catalogue_output_dir`, `read_selection_document`, `read_original_recording`,
  `read_verified_input_bytes`, `selected_supporting_inputs_from_captures`,
  `verify_terminal_http_receipt`, `read_fixture_json`, and `read_live_json`) for
  verified archive inputs and guarded output directories.
- **Station metadata:** declare native fields in `origins.py` as
  `StationMetadataField` entries using
  [`station_metadata.py`](../../src/rivretrieve/_internal/catalogues/station_metadata.py)
  and omit pass-through `station_metadata.py` wrappers when every declared
  column already exists on `native_table` (`build_catalogue_metadata` builds
  wide `station_metadata.parquet` and `metadata_fields.json` automatically).
  Use `merge_scoped_station_metadata` for multi-scope or multi-source metadata
  partitions. Follow these v4 authoring rules:
  - **Curated subset policy:** `extra=True` exposes a curated subset of each
    agency's published station metadata, omitting redundant or unverified raw
    fields. Expose station-and-basin discovery facts that carry verified
    hydrological, geographic, administrative, basin-hierarchy, regulation, or
    operational station value. Withhold bulk catchment-characterisation tables
    (such as hypsometry percentiles, land-cover fractions, geology, or climate
    normals), statistical flow or flood-frequency summaries, redundant
    projected coordinates, internal surrogate keys, and free-text notes; record
    withheld raw fields with reasons in `declarations/<provider>/station_metadata.json`
    in `verification-evidence`.
  - **Shared core vs. verbatim extra columns:** `core_column` accepts only the
    four targets `station_name`, `water_body_name`, `drainage_area_km2` (total
    or gross catchment area with a convertible `source_unit` only), and
    `elevation_m` (with a convertible `source_unit`). Leave `core_column=None`
    for provider-specific columns, sub-areas, transferred areas, and quantities
    with unknown units; preserve native field names verbatim in original
    spelling and language without adding unit suffixes.
  - **String quantities and vertical datums:** declare `QuantityParseRule` on
    string-encoded `drainage_area_km2` or `elevation_m` fields (for inline unit
    suffixes, decimal or thousands separators, or whitespace stripping); the
    original source string stays verbatim in `extra=True`. Populate core
    `elevation_datum` exclusively via `datum=` (documented constant datum) or
    `datum_field=` (with `datum_dtype=` as `String` or an 8-to-64-bit integer
    dtype) paired with `datum_support=` on an `elevation_m` field; never assign
    `core_column="elevation_datum"` directly.
  - **Types, scope collisions, and `source_scopes`:** declare supported Polars
    scalar dtypes (including `Date` and naive `Datetime`) or single-level
    `List(<scalar>)` for multi-valued native fields. When distinct
    `source_scope` partitions reuse the same `source_field`, extra columns are
    qualified as `<source_scope>.<source_field>`, and partial multi-source
    providers automatically attach `source_scopes: List(String)`.
  - **Provider-column documentation policy:** author a concise plain-English
    convenience summary in `StationMetadataField.description` (never
    placeholder text) and link official agency documentation in
    `StationMetadataField.reference_url` (`http` or `https`) whenever the
    agency documents a field. Leave `description` unset (`None`) when the
    agency publishes no documentation rather than guessing from the field name.
  - **Unified review declaration:** author each provider's station-metadata
    review declaration in the private
    [verification-evidence](https://github.com/RivRetrieve/verification-evidence)
    repository at `declarations/<provider>/station_metadata.json` (staged at
    `maintenance/catalogue/<provider>/station_metadata.json`). Do not embed
    `station_metadata_review` in `catalogue.json`. Follow
    `docs/station-metadata-review.md` in `verification-evidence` for the full
    closed schema.
- **Origins, provenance, and catalogue series:** use
  `SelectedAcquisitionProvenanceSpec` and `build_selected_acquisition_provenance` in
  [`selected_provenance.py`](../../src/rivretrieve/_internal/catalogues/selected_provenance.py)
  for selection-driven `origins.py` modules, and reuse parameterized `FieldConversion`
  subclasses in [`catalogue_origins.py`](../../src/rivretrieve/_internal/catalogue_origins.py)
  (`PyprojCrsConversion`, `NullableFloatConversion`, `ConstantCrsConversion`, and
  `MappedCrsConversion`). Omit thin pass-through `catalogue_series.py` wrappers when
  `build_catalogue_metadata(..., source_config=..., source_mappings=...)`
  ([`publication.py`](../../src/rivretrieve/_internal/catalogues/publication.py)) or
  `describe_mapped_products`, `build_source_descriptions`, or
  `generic_source_descriptions` in
  [`source_descriptions.py`](../../src/rivretrieve/_internal/catalogues/source_descriptions.py)
  suffice. For dynamic 1:N providers whose concrete series identities appear only in
  observation responses, declare product-level offline catalogue placeholders in
  `source_series.parquet` with `identity.origin = "response"` and `published_id = None`
  instead of `origin = "catalogue"`.

The [Denmark VandA catalogue builder](../../src/rivretrieve/_internal/providers/dk_vanda/generate_catalogue.py)
and [origins module](../../src/rivretrieve/_internal/providers/dk_vanda/origins.py)
demonstrate the selection-driven catalogue and provenance stack end to end.

Follow the [catalogue provenance rules](../catalogue-provenance.md#provider-maintenance)
for `provider.json`. Record custom licence clauses verbatim as `kind="terms"`. If the
publisher gives no short licence identifier, leave `license` as `null`. For `citation`,
record the publisher's prescribed citation or its exact instruction about whom to
credit as `kind="citation"`. If neither exists, leave `citation` as `null`. Each
populated field must match `verified_catalogue_terms` verbatim. Never invent a
source statement to make the fields match. `verified_public_recording` `exact_text`
parity against retained recordings is enforced automatically during catalogue builds
and origin certification.

**Outcome:** supported field mappings, catalogue coverage limits and original inputs
needed to reproduce and verify the build. Missing optional metadata need not block
retrieval; an unresolved station-to-observation relationship can.

### 3. Series identity and physical meaning

**Build toward:** definitions that connect source fields and published identities to
RivRetrieve's physical facts without collapsing separate records.

Establish quantities, native units, distinct series, frequency, statistic, time
information, vertical references, missing-value encodings and source statuses.
Look for parallel series and real exceptions to proposed mappings. Do not interpret
quality codes as a ranking or infer a daily mean from cadence or a field name alone.

[`SourceIdentity`, `PhysicalFacts` and admission](../../src/rivretrieve/_internal/source_series.py)
keep identity and physical interpretation separate. Reuse `reuse_known_series` in
[`source_series.py`](../../src/rivretrieve/_internal/source_series.py) instead of
hand-rolling `_fact_signature` or ad-hoc series-reuse helpers.
[`SeriesMapping`](../../src/rivretrieve/_internal/provider_series.py) shares supported
mappings between catalogue publication and parsing, provides value-memoized
`physical_facts()` and `identity()`, supports opt-in `variant`, and carries an opt-in
observation annotation channel (`MappedAnnotationColumns`, `MappedNativeSeries`). Dynamic 1:N providers that establish response-specific identities remain explicit
parsers built from standalone composable helpers.

For response-discovered 1:N providers, product-level offline catalogue placeholders in
`source_series.parquet` must declare `identity.origin = "response"` with
`published_id = None`, because concrete series identifiers are established only when
parsing responses. When filtering `known_series` at runtime to select concrete
response-discovered series for settlement, require both `identity.origin == "response"`
and `identity.published_id is not None` (skip any entry where
`identity.origin != "response"` or `identity.published_id is None`) so response-origin
catalogue placeholders are never treated as concrete series or emitted as empty outcomes.

When a response is malformed or structurally unexpected, raise
`UnsupportedSourceStructureError`
([`provider_series.py`](../../src/rivretrieve/_internal/provider_series.py)) or map it
to `OutcomeStatus.FAILED`
([`source_series.py`](../../src/rivretrieve/_internal/source_series.py)) with an error
issue carrying code `source.unsupported_structure`. Reserve `OutcomeStatus.UNSUPPORTED`
for validly parsed series whose physical facts, unit, datum, or admission rules are not
supported.

Do not generalize provider-wide temporal facts (`time_zone`, `label_time`,
`day_definition`, DST behavior) from a single station or region. For providers
spanning multiple time zones, DST regimes, or federated sub-agencies behind one
national portal, check at least one station per time zone or regional prefix
and across distinct products at the same station before hardcoding a
provider-wide offset or timestamp anchor. Populating a previously unset contract
field (such as `PhysicalFacts.label_time`, which activates strict row validation
in `conversion.py`) is a new provider-wide claim and requires the same
multi-region check rather than reusing single-station evidence.

Preserve observation qualifiers, approval statuses, method notes, unmeasured source
slots, and non-identity series attributes through declared
[`AnnotationSchema`](../../src/rivretrieve/_internal/source_annotations.py) definitions
with plain Polars types, verified descriptions (never placeholders such as
`"unknown"`), and official `http` or `https` `reference_url` links. Build columnar
annotation tables with `ObservationAnnotationTable.from_measured_rows` (for 1:1
measured rows, or sparse measured rows via `measurement_indices`) and
`ObservationAnnotationTable.from_slot_rows` (for single-series mixed measured and
unmeasured slots) in
[`source_annotations.py`](../../src/rivretrieve/_internal/source_annotations.py). Do not
alter `ObservationResult.data`, create stream variants solely for annotation changes, or
emit per-row informational quality-code issues when annotations carry those source
fields.

Distinguish stream selectors, which belong in `SourceSeries.variant`, from
non-identity series attributes, exposed through `rr.series(result, annotations=...)`,
and observation annotations, exposed through `result.to_polars(annotations=...)`.

**Outcome:** each adopted fact has supporting evidence, and remaining unknowns are
explicit. Admission requires established quantity, source unit and valid conversion.
Unknown time zone, temporal support or datum need not prohibit retrieval, but cannot
satisfy filters or claims requiring those facts.

### 4. Retrieval behavior

**Build toward:** request rules and source acquisition that do not silently lose data.

Establish selectors, date boundaries, pagination, response caps, request limits,
empty-response meanings, errors, rolling retention and revisions. Check that a
successful response actually supports the claimed coverage. Preserve differences
between published nulls, absent rows, empty answers and failed requests.

Providers declare windows through [engine types](../../src/rivretrieve/_internal/engine.py).
The [shared planner](../../src/rivretrieve/_internal/window_planning.py) prepares
bounds; providers consume those bounds without shifting them.
[Provider stages](../../src/rivretrieve/_internal/driver/__init__.py) exchange bytes,
source-call origins, rows, identities, inventories, outcomes, and issues, and defer
windowed `COMPLETE` inventory finalization until after per-payload parsing completes
(downgrading overlapping snapshots to `INCOMPLETE` on post-parse failure, unsupported,
or unresolved outcomes).

Implement acquisition planning through
[`request_planning.py`](../../src/rivretrieve/_internal/request_planning.py), using
`SourceRequestPlanner`, `PlannedLookup`, `PlannedObservationRequest`, `ObservationPlan`,
`BatchSelector`, `merge_fetch_windows`, `failure_targets_for_consumers`,
`BatchPaginationSpec`, and `WindowSubdivisionSpec` / `SubdivisionStep`.
`request_planning.py` drives `acquire_pages`
([`page_acquisition.py`](../../src/rivretrieve/_internal/page_acquisition.py)) internally
and narrows consumer payloads automatically for `interpret_group`, `resolve_payload`, and
`BatchPaginationSpec`, attaching context-bound `InterpretedPayload` entries on
`SourceAcquisition.interpretations` and releasing decoded source structures before
returning. `narrow_payload_for_pair`
([`engine.py`](../../src/rivretrieve/_internal/engine.py)) remains public for parsers
that explicitly need per-pair narrowing.

Follow these `BatchPaginationSpec` and subdivision safety invariants:

- `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED` is the default stop policy. When a
  chain stops early, it sanitizes partial page rows, annotations, inventories, and
  success-or-empty outcomes, and emits `UNRESOLVED` for non-failed consumers (suppressing
  duplicate `UNRESOLVED` when `failed_requests` already covers a consumer).
- `PaginationStopPolicy.SANITIZE_ONLY` and `PaginationStopPolicy.PRESERVE_PARTIAL`
  require `finalize_chain` (enforced at construction) and can return `ChainFinalization`
  for selective sanitization.
- Handle pagination cycles through `on_cycle`.
- Return failed `ParsedSeries` (and rely on empty `InterpretedPayload` emission on
  stopped pages) rather than leaving stopped pages unparsed for `provider.parse()`
  fallback.
- Avoid per-request closures on `BatchPaginationSpec` or `WindowSubdivisionSpec` when
  requests can deduplicate by `SourceRequestIdentity`: the planner enforces value
  equality and raises `FatalContractError` on mismatch. Use module-level specs or frozen
  dataclass handlers.

Current fetcher exemplars on `main`:

- **Paginated acquisition (`BatchPaginationSpec`):**
  [`fr_hubeau/fetch.py`](../../src/rivretrieve/_internal/providers/fr_hubeau/fetch.py)
  (default `PaginationStopPolicy.SANITIZE_AND_UNRESOLVED` and `BatchSelector`) and
  [`us_usgs/fetch.py`](../../src/rivretrieve/_internal/providers/us_usgs/fetch.py)
  (`PaginationStopPolicy.SANITIZE_ONLY`, `ChainFinalization`, and
  `ObservationPlan.finalize`).
- **Window subdivision (`WindowSubdivisionSpec`):**
  [`ch_foen/official_fetch.py`](../../src/rivretrieve/_internal/providers/ch_foen/official_fetch.py)
  (frozen dataclass handler).
- **Prerequisite lookup decode:**
  [`at_ehyd/fetch.py`](../../src/rivretrieve/_internal/providers/at_ehyd/fetch.py)
  (`PlannedLookup(..., resolve_payload=...)` and `interpret_group=parse_group`) and
  [`ar_ina/fetch.py`](../../src/rivretrieve/_internal/providers/ar_ina/fetch.py)
  (`PlannedLookup(..., interpret_payload=parse)`).
- **Multi-consumer shared parsing:**
  [`pe_senamhi/fetch.py`](../../src/rivretrieve/_internal/providers/pe_senamhi/fetch.py)
  and [`lt_lhmt/fetch.py`](../../src/rivretrieve/_internal/providers/lt_lhmt/fetch.py)
  (which wires `interpret_group=parse_group` for multi-consumer batches while leaving
  single-product payloads to `parse`).

**Outcome:** a defensible acquisition contract, including failure and completeness
limits. If retrieval requires new shared-engine functionality, stop and handle
it through a separate shared-engine issue and pull request on `main` (see
[Keep provider ports out of the shared engine](#keep-provider-ports-out-of-the-shared-engine))
rather than hiding a workaround in provider code or modifying shared-engine
files on `port/<provider>`.

### 5. Provider integration

**Build toward:** the agreed scope working through the public discovery and retrieval APIs.

Connect catalogue artifacts, configuration, request declarations, `service_policies`
(`PublisherServicePolicy`), `SourceRequestPlanner` / `parse` stages or bulk
download/compile operations, and the provider declaration. Maintained capture and
catalogue CLIs must obtain pooled, policy-bound transport through
`build_publisher_transport(resolve_service_policy(...))` and release it with
`close_transport`; direct HTTP client imports inside provider modules are rejected
by the repository `TID251` lint boundary. Start with a representative end-to-end path
and extend to the agreed products and real source differences. Develop focused tests
alongside implementation. Return to research when code would otherwise encode an
unsupported assumption.

The [plugin example](../../src/rivretrieve/_internal/providers/lt_lhmt/plugin.py)
shows `ProviderPlugin` registration (`PLUGIN = ProviderPlugin(...)`). Built-in
providers are discovered dynamically from `plugin.py` markers via
[`provider_discovery.py`](../../src/rivretrieve/_internal/provider_discovery.py);
no central manifest edit is required. Keep `plugin.py` free of eager `fetch`,
`parse`, `bulk`, `config`, `stage`, or `catalogue_build` imports by passing lazy
callables through `LiveStages(stages_loader=...)` or
`BulkStore(config_loader=...)` so discovery commands load only catalogues and
headers, and keep runtime modules separate from offline maintainer modules
(`catalogue_build.py`, `generate_catalogue.py`, `origins.py`). Legacy module-level
`fetch(...)` wrappers and per-provider `issue_codes.py` modules are retired:
planners expose `SourceRequestPlanner` directly and emit canonical string issue
codes.

Write live parsers using the columnar Polars pattern:

- Build frames with `build_native_frame` and `build_rows_frame` in
  [`provider_series.py`](../../src/rivretrieve/_internal/provider_series.py), using
  empty-input short-circuits and parallel typed column lists instead of `list[dict]`.
- Construct observation annotations column-wise with
  `ObservationAnnotationTable.from_measured_rows`,
  `ObservationAnnotationTable.from_slot_rows`, or `MappedAnnotationColumns`.
- `SeriesMapping` memoizes `physical_facts()` and `identity()` automatically, and static
  `series.py` constructors use bounded `@lru_cache`, so parsers do not need custom
  per-page memoization caches.
- Check live-parser throughput with
  [`tests/benchmarks/live_parsing.py`](../../tests/benchmarks/live_parsing.py).

Choose the parser dispatch path that matches the source structure:

- **Mapped providers:** use `parse_mapped_series` and `parse_mapped_group` in
  [`provider_series.py`](../../src/rivretrieve/_internal/provider_series.py), including
  opt-in `coverage="observations"` when a response establishes only observed rows (for
  example [`ba_fhmzbih/parse.py`](../../src/rivretrieve/_internal/providers/ba_fhmzbih/parse.py)).
- **Dynamic 1:N providers:** implement explicit `parse(...)` (for example
  [`de_pegelonline/parse.py`](../../src/rivretrieve/_internal/providers/de_pegelonline/parse.py),
  [`us_usgs/parse.py`](../../src/rivretrieve/_internal/providers/us_usgs/parse.py),
  and [`ar_ina/parse.py`](../../src/rivretrieve/_internal/providers/ar_ina/parse.py)).
- **Shared multi-consumer payloads outside `parse_mapped_group`:** implement
  `SharedParseProvider` (`parse_group`) from
  [`driver/protocols.py`](../../src/rivretrieve/_internal/driver/protocols.py), as in
  [`nl_rws/parse.py`](../../src/rivretrieve/_internal/providers/nl_rws/parse.py) (dynamic
  1:N) or [`at_ehyd/parse.py`](../../src/rivretrieve/_internal/providers/at_ehyd/parse.py)
  and [`pe_senamhi/parse.py`](../../src/rivretrieve/_internal/providers/pe_senamhi/parse.py)
  (multi-product shared decoding).

Both `parse_mapped_group` and `parse_group` decode source bytes once into independent
per-product `ParsedSeries` results and drop intermediate decoded structures immediately
after parsing, keeping only per-product tables in memory.

For bulk providers, register lazily with `BulkStore(config_loader=...)` and compile
through the shared streaming store pipeline: `compile_store_batches`
([`compiler.py`](../../src/rivretrieve/_internal/store/compiler.py)) and
`certify_store_batches`
([`certification.py`](../../src/rivretrieve/_internal/store/certification.py)), both
re-exported from [`src/rivretrieve/_internal/store/`](../../src/rivretrieve/_internal/store/__init__.py).
Use `compilation_transaction`, `verify_publisher_artifact`, and
`verify_publisher_artifacts` in
[`certification.py`](../../src/rivretrieve/_internal/store/certification.py) for
single-pass certification, and reuse shared bulk I/O helpers in
[`bulk_io.py`](../../src/rivretrieve/_internal/store/bulk_io.py) (`file_sha256`,
`transfer_artifacts_parallel`, `SpillHandlePool`, `SpillClosingIterator`, and
`iter_station_sorted_lines`). See
[`ca_eccc/plugin.py`](../../src/rivretrieve/_internal/providers/ca_eccc/plugin.py)
and [`ca_eccc/bulk.py`](../../src/rivretrieve/_internal/providers/ca_eccc/bulk.py) for a
single-artifact bulk provider, and
[`cl_dga/plugin.py`](../../src/rivretrieve/_internal/providers/cl_dga/plugin.py)
and [`cl_dga/bulk.py`](../../src/rivretrieve/_internal/providers/cl_dga/bulk.py) for a
multi-artifact bulk provider. Reuse shared conversion, clipping, assembly, and storage.

**Outcome:** working provider behavior, including supported source failures alongside
independent successful results. Registration alone is not a completed provider.

### 6. Verification

**Build toward:** evidence that both the code behavior and the adopted source meanings
are correct within the stated scope.

Extend shared contracts and the [all-provider catalogue rebuild](../../tests/test_catalogue_origin_certification.py),
which automatically verifies `verified_public_recording` `exact_text` parity against
retained recordings across every enrolled provider.
Verify genuine retained responses for distinct supported routes and independently
established expected results. Check identities, timestamps and values together.
Verify station metadata parity through the private `verification-evidence`
repository's dynamic per-provider check
(`tests/source/test_station_metadata_sources.py` against
`declarations/<provider>/station_metadata.json`), and run
`uv run python docs/scripts/metadata_fields.py --check` in `RivRetrieve` to
confirm `docs/station-metadata.md` matches the packaged `metadata_fields.json`
catalogs.
Verify relevant cache/store behavior, catalogue lineage, lazy plugin imports,
columnar pushdown contracts in `tests/test_catalogue_lazy_pushdown.py`, and
distribution contents. For source-independent provider and catalogue-plugin tests,
reuse the shared builders in `tests/_synthetic/` (including `RetainedArchiveBuilder`
in [`tests/_synthetic/archive.py`](../../tests/_synthetic/archive.py) for staging
offline mock archives, receipts, support references, and `--native-only` handoffs).
When discovery or catalogue layout changes, also check
cold-process latency and memory in `tests/benchmarks/catalogue_discovery.py`.

For national or federated providers spanning multiple time zones, DST regimes,
or regional/sub-agency prefixes, stratify live probes and retained HTTP
witnesses across those regions and time zones (and across DST transitions where
applicable) rather than drawing all verification scenarios from a single region.

When a suitable published observational dataset is available, usually a regional
CAMELS dataset, require a bounded comparison with values retrieved through
RivRetrieve's public API. Match stations confidently and select overlapping dates.
Use a reproducible random sample without selecting for agreement; ten gauges is a
useful default, not a rigid requirement. Every gauge counted in the comparison
must compare actual numeric observations against actual numeric observations on
aligned timestamps (`n > 0` overlapping non-null pairs): a matched station that
returns no observations or has no overlapping non-null values in the comparison
window is not a comparison and must be reported separately as unavailable or
non-overlapping rather than counted toward the compared sample. Plot both
hydrographs with explicit unit conversion and preserved gaps. Inspect for obvious
errors and investigate meaningful discrepancies without filtering, shifting or
fitting values to force agreement.

A comparison window bounded to a published dataset's coverage, such as a CAMELS
dataset's end date, is not evidence of the source's actual historical reach. Check
each sampled station's own earliest-available-result metadata where the source
publishes one, and test a genuine retrieval against a window near that claimed
depth for at least one long-running station, not only the modern comparison
window. A single failed attempt against a far-back window can be a transient,
cold-query response rather than an absence of data; retry before concluding the
data is not retrievable. Separately, a source may track an older, lower-frequency
product (for example, manually-taken spot measurements) alongside the continuous
product a provider retrieves, reaching further back than the continuous record
does; note this as an open scope question when found, rather than assuming the
continuous product's own history is the source's only route to older data.

Retain the dataset version, station and date selection, comparison method, figures,
findings and limitations through the existing evidence process. If no suitable
dataset is available, record why; that absence alone does not block the port.
This is a sanity check alongside source verification, not proof of identical source
definitions or independent measurement accuracy. Unresolved semantics remain
caveats unless they make the comparison misleading.

Follow the [testing](testing.md) and
[evidence](evidence.md) guides. The private archive
owns intake, retained inputs and source-certification tooling. Review exact code
revisions before execution with private evidence. Synthetic tests, replay, derived
rebuilds and live checks establish different things; none silently replaces another.

**Outcome:** an account of completed checks, exact supporting evidence and remaining
limits. Missing mandatory genuine inputs block acceptance.

### 7. User documentation

**Build toward:** a provider page that explains the delivered capability with a
verified practical example.

Explain who publishes the data, what users can retrieve, access requirements, source
series distinctions, declared source-annotation schemas and fields where applicable,
time and units, availability limits, terms and unresolved facts that affect interpretation.
State consequences clearly rather than publishing the whole investigation. Keep detailed
research and correspondence in the private record.

Use `docs/providers/<provider>.md` for English explanations of the terms and for
RivRetrieve's notes about changes such as unit conversions. Label any citation
that RivRetrieve composes as a suggested citation so readers can distinguish it
from the publisher's own wording.

Follow [documentation guidance](../AGENTS.md) and use existing
[provider pages](../providers/index.md) for scope. Link general usage rather
than repeat it. Do not present a successful example as proof of continuous coverage.

Reuse shared layout verbatim rather than inventing a new shape per provider.
Keep the opening `Station metadata` summary row linking to
`../station-metadata.md#fields-by-provider`. Keep station-metadata body prose
on the provider page short and focused on material hydrological caveats and
limits (such as sentinel codes, elevation reference-point or datum traps,
unknown-unit extra columns, missing concepts, or multi-valued fields), and
direct readers to `rr.metadata_fields("<provider>")`. Do not hand-duplicate
field glossaries already authored on `StationMetadataField` and surfaced
automatically through `rr.metadata_fields()` and the generated field guides in
`docs/station-metadata.md`.

Include a `Request policy` row in the opening summary table (directly after
`Credentials`, mirroring `Station metadata`) stating the one-line source rate-limit
or access-bound fact, the offline inspection call `rr.policy("<provider>")`, and
a link to `[Policies by provider](../request-policies.md#policies-by-provider)`.
Do not repeat RivRetrieve's operating-recommendation defaults
(`minimum_interval_seconds`, `max_in_flight`, `batch_size`, or default window
chunking) or generic quota-wait and logging mechanics in provider prose; keep
provider body prose only for genuine publisher-stated rate limits, auth tiers,
response or window caps, or service terms, and link to `../request-policies.md`
and `rr.policy("<provider>")`.

In particular, the "What you can retrieve" table uses this exact header, in
every provider page that has one, whether or not the data needs every column:

```
| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
```

Before writing a new provider page, grep the other pages in `../providers/`
for the section headers and table shapes you are about to use, and try hard
to follow them. Existing pages already show how to handle a column that does
not obviously apply: `ba_fhmzbih` fills `Frequency`/`Statistic` with
`Unknown` rather than dropping the column. Difficulty fitting one provider's
data into the shared shape is not by itself evidence that the shape is
wrong; look for how another page handled a similar gap before concluding the
table itself needs to change. If you still think it does, raise that for
review rather than quietly adding, removing, or renaming a column on just
the new page.

**Outcome:** users can understand the result and its limits without reconstructing
the investigation. Documentation and implemented behavior agree.

When registering the new provider in `README.md` ("Providers and access" table),
link the agency name directly to `https://rivretrieve.github.io/providers/<provider>/`
and keep the bare `` `<provider>` `` code in the `Provider` column. You do not need
to edit `docs/providers/index.md` (it is populated from `README.md` at docs build
time) or add manual YAML `description` frontmatter to `docs/providers/<provider>.md`
(`docs/hooks.py` derives each provider page's `<meta name="description">` from its
`#` heading and opening summary table, while still honoring an explicit frontmatter
`description` if provided).
