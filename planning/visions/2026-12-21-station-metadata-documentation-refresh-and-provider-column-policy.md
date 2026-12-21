# Station Metadata Documentation Refresh and Provider-Column Policy

- **Associated issue:** [RivRetrieve/RivRetrieve#1427](https://github.com/RivRetrieve/RivRetrieve/issues/1427)
- **Program:** [RivRetrieve/RivRetrieve#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423) (settles open question #3 from [#602](https://github.com/RivRetrieve/RivRetrieve/issues/602); follows merged Efforts [#1424](https://github.com/RivRetrieve/RivRetrieve/issues/1424), [#1425](https://github.com/RivRetrieve/RivRetrieve/issues/1425), and [#1426](https://github.com/RivRetrieve/RivRetrieve/issues/1426))
- **Verified baselines:**
  - `RivRetrieve` on `origin/main` at `17f35224616b423558cc0ac4098975c58d9f6922` (all 31 built-in providers cut over to `CATALOGUE_FORMAT_VERSION = 4`, v3 shims removed)
  - `verification-evidence` on `origin/main` at `00de190b5cace3864cf17da57d4f421c6039d375` (unified `declarations/<provider>/station_metadata.json` across all 31 built-in providers, legacy `declarations/station_metadata/review.json` retired, maintainer contract at `docs/station-metadata-review.md`)
- **Completion statement:** Implementing and verifying this vision completes `#1427` and unblocks Phase 3 metadata audits (`#1428`–`#1431`) and paused colleague port alignment (`#1432`) against authoritative v4 guidance. Publishing this vision leaves `#1427` open.

## Problem and Desired Outcome

The v4 station metadata redesign is now live on `main`: `rr.metadata(selection, extra=...)` returns a fixed 10-column shared core table (with optional verbatim typed provider-specific columns), `rr.metadata_by_provider(selection, extra=...)` handles multi-provider extra columns, `rr.metadata_fields(target)` replaces the retired `view="source"`, packaged catalogues use format version `4` (`station_metadata.parquet` + `metadata_fields.json`), and `verification-evidence` enforces one uniform `declarations/<provider>/station_metadata.json` contract across all 31 built-in providers.

User and maintainer documentation on `main` (`17f35224`), however, still reflects the retired v3 contract in multiple places, and the policy for documenting provider-specific extra columns (`#602` open question #3) remains unsettled:

1. **User documentation is broken or stale across the docs site.** `docs/station-metadata.md` retains v3 prose and tables (`water_body_name_value`, `drainage_area_value`, `json.loads`, `view="source"`, `state="no_metadata"`) directly beside the v4 code blocks and 5-role table. `docs/reference.md` omits `metadata_by_provider` and `metadata_fields`. `docs/usage.md` keeps v3 prose beneath a v4 snippet. `docs/examples/camels-us.md` runs a broken `meta.select(..., "drainage_area_value", "drainage_area_unit")` example that fails under v4. Fourteen provider pages still reference retired v3 APIs, column names, or summary-view semantics.
2. **Architecture, provenance, and evidence docs still describe format v3.** `docs/architecture.md`, `docs/catalogue-provenance.md`, and `docs/catalogue-evidence.md` still describe `catalogue_format_version: 3`, omit `metadata_fields.json`, describe the v3 14-column EAV `station_metadata.parquet` (`metadata.<attribute_role>.<source_field>`, `no_metadata` rows, `view="source"`), and retain stale provider counts (`30` instead of `31` in `docs/catalogue-provenance.md`).
3. **Maintainer porting guidance lacks complete v4 station-metadata rules.** `docs/maintenance/provider-ports.md` mentions `format version 4`, `metadata_fields.json`, and `StationMetadataField`, but does not yet document the v4 authoring rules (`core_column` vs. verbatim `core_column=None` extra columns, `QuantityParseRule`, `datum`/`datum_field`/`datum_dtype`, `List(<scalar>)`, `source_scopes`, the provider-column documentation policy, uniform `declarations/<provider>/station_metadata.json` review declarations, Step 6 parity checks, or Step 7 provider-page rules). `docs/maintenance/evidence.md` retains minor v3 phrasing around area-field baseline comparisons.

**Desired outcome:** Settle and apply the provider-specific column documentation policy (`#602` open question #3), refresh all affected user and maintainer documentation on `main` so the entire docs site is accurate and copy-pasteable under v4, add an auto-generated collapsible field guide to the website backed by `rr.metadata_fields()`, and verify all documentation scripts, tests, and MkDocs hooks pass cleanly.

## Verified Repository Facts (`origin/main` at `17f35224`)

- **Public station metadata API (`src/rivretrieve/__init__.py`, `src/rivretrieve/_internal/discovery.py`, `src/rivretrieve/_internal/station_metadata.py`):**
  - `rr.metadata(selection, *, extra: bool | str | Sequence[str] = False) -> pl.DataFrame`: 10-column `CORE_METADATA_SCHEMA` (`provider_id`, `station_id`, `station_name`, `water_body_name`, `latitude`, `longitude`, `crs`, `drainage_area_km2`, `elevation_m`, `elevation_datum`). Passing `extra=True` or column name(s) requires a single-provider selection (raises `MultiProviderSelectionError` otherwise), omits lossless 1:1 copies of core-mapped fields, includes non-core and non-lossless native columns verbatim (or `<scope>.<field>` on intra-provider collisions), and includes `source_scopes: List(String)` on partial multi-source providers.
  - `rr.metadata_by_provider(selection, *, extra: bool | str | Sequence[str] = True) -> dict[str, pl.DataFrame]`: multi-provider companion defaulting to `extra=True`.
  - `rr.metadata_fields(target: _Selection | str | None = None) -> pl.DataFrame`: 14-column `METADATA_FIELDS_SCHEMA` (`provider_id`, `column`, `source_field`, `core_column`, `in_extra`, `dtype`, `source_unit`, `datum`, `datum_column`, `source_scope`, `support_fact`, `datum_support_fact`, `description`, `reference_url`). All declared `StationMetadataField` entries currently have `description=None` and `reference_url=None` (to be populated during Phase 3 `#1428`–`#1431`); `_build_from_scoped_rows` (`src/rivretrieve/_internal/catalogues/station_metadata.py:456`) synthesizes one `source_scopes` row with `description="Source scopes containing this station record."` for 5 multi-scope providers (`at_ehyd`, `ch_foen`, `fr_hubeau`, `si_arso`, `usgs_nwis`). Because `fr_hydroportail` and `th_thaiwater` declare zero fields (`metadata_fields.json` is `[]`), `rr.metadata_fields()` currently emits rows for 29 of the 31 built-in providers.
- **v4 publication, Croissant, and provenance contract (`src/rivretrieve/_internal/catalogues/station_metadata.py`, `artifact.py`, `publication.py`, `descriptor.py`):**
  - `CATALOGUE_FORMAT_VERSION = 4` (`format.json`). Packaged files include wide `station_metadata.parquet` and `metadata_fields.json` (while Profile 3 provenance itself remains **schema version 3** — do not conflate catalogue format version `4` with Profile 3 evidence schema version `3`).
  - v4 support fact naming is `metadata.<source_field>` or `metadata.<source_scope>.<source_field>` (with `.datum` suffix for datum support), stored in `metadata_fields.json` rather than repeated on every station row. In `croissant.json` (`descriptor.py:222-227, 385-418`), `metadata_fields.json` is listed in `distribution`, and each supported column's `cr:Field` in the `station_metadata` RecordSet carries `subjectOf` CreativeWork fact locators pointing to `provenance_facts.parquet`.
  - `StationMetadataField.core_column` accepts only the 4 targets (`station_name`, `water_body_name`, `drainage_area_km2`, `elevation_m`); `elevation_datum` is populated exclusively via `datum=` or `datum_field=` (with `datum_dtype=` and `datum_support=`) on an `elevation_m` field. `StationMetadataField` validates `description` (rejecting blank or placeholder strings in `_PLACEHOLDER_DESCRIPTIONS`) and `reference_url` (HTTP/HTTPS URLs).
- **Documentation scripts, hooks, and tests:**
  - `docs/hooks.py` runs `scripts/generate_reference.py --check` and `docs/scripts/metadata_fields.py --check` in `on_pre_build`, and automatically adds `markdown="1"` to `<details>` tags in `on_page_markdown` so Python-Markdown parses inner Markdown tables cleanly.
  - `docs/scripts/metadata_fields.py` currently generates the marked `<!-- fields-by-provider:start -->` ... `<!-- fields-by-provider:end -->` 5-role table in `docs/station-metadata.md`.
  - `tests/test_documentation.py` enforces:
    - `test_documentation_local_links_and_python_syntax` across `PAGES` + all `docs/providers/*.md` (including `#fragment` heading anchors); note that `docs/maintenance/provider-ports.md` is not currently in `PAGES`, so links edited there should either be verified explicitly or covered by adding `docs/maintenance/provider-ports.md` to `PAGES`;
    - `test_station_metadata_examples_match_documented_output`, executing every Python code block in `docs/station-metadata.md` sequentially in one shared scope and matching stdout against `# ` comment lines;
    - `test_generated_reference_is_current` and `test_documentation_home_keeps_interactive_map_link` (which asserts `on_pre_build` runs `generate_reference.py --check` and `metadata_fields.py --check`).
  - Existing external and internal links depend on these four anchors in `docs/station-metadata.md`: `#columns-at-a-glance` (`docs/reference.md`, `docs/usage.md`), `#fields-by-provider` (`README.md` and all 31 `docs/providers/*.md`), `#interpret-elevations` (`docs/examples/camels-us.md`), and `#data-rights` (`README.md`).
- **Exact stale v3 touchpoints verified across `docs/` on `17f35224`:**
  - `docs/station-metadata.md`: stale v3 columns table, list-column explanation, `json.loads` prose, `view="source"` section, and `state` (`value`/`source_null`/`no_metadata`) table.
  - `docs/reference.md`: missing `metadata_by_provider` and `metadata_fields`; stale "both views" sentence under `metadata` (note: `## Public functions` is not strictly alphabetical today — `metadata` sits at lines 45–51 between `download` and `fetch`).
  - `docs/architecture.md`: format version `3`, omitted `metadata_fields.json`, v3 aligned-list / inline-unit / source-view summary prose.
  - `docs/catalogue-provenance.md`: omitted `metadata_fields.json` (and `station_codes.json` alongside USGS's `monitoring_locations.json`) in committed-files list; stale `thirty` provider counts at lines 74 and 115 (31 enrolled providers across 28 countries: 28 live + 3 bulk); preserve `schema-v3 evidence` at line 27.
  - `docs/catalogue-evidence.md`: `format.json` version `3` (preserve `schema-version-3 header` at line 27), omitted `metadata_fields.json`, and v3 `station_metadata.parquet` / `view="source"` / `metadata.<attribute_role>.<source_field>` / column-link / `no_metadata` section.
  - `docs/usage.md`: v3 list-column and "source view" prose at lines 96–102 (beneath the updated v4 snippet at lines 86–93).
  - `docs/examples/camels-us.md`: broken `meta.select(..., "drainage_area_value", "drainage_area_unit")` example and list-of-JSON-string explanation (lines 130–162).
  - 14 provider pages with stale v3 metadata references: `docs/providers/ar_ina.md`, `at_ehyd.md`, `be_wal.md`, `cl_dga.md`, `co_ideam.md` (body and line 13 summary row: `Altitud` has unknown unit so it is an extra column in v4 while `elevation_m` is `null`), `de_pegelonline.md`, `ee_est.md`, `ie_opw.md`, `it_arpae.md`, `it_bolzano.md` (lines 138–139 "summary view" / "canonical summary metadata"), `it_piemonte.md`, `pl_imgw.md` (lines 191–195: core `elevation_m` is `Float64` with `ND` as `null`, while raw strings and `ND` live in `extra=True` `gauge_altitude`), `si_arso.md`, and `uk_nrfa.md` (plus verify `br_ana.md` line 12 summary row since `Area_Drenagem` and `Altitude` are unknown-unit extra columns in v4).
  - `docs/maintenance/provider-ports.md`: Steps 2, 6, and 7 need complete steady-state v4 station metadata, review declaration, and provider-page policy rules.
  - `docs/maintenance/evidence.md`: lines 65–67 ("Compare existing area fields with their approved baseline without changing scalar values, units or absence states") need v4 alignment (core unit conversion alongside verbatim native extra columns); verify Hub'Eau and USGS rebuild paragraphs match current v4 code.

## Settled Decisions

### 1. Provider-Specific Station Metadata Documentation Policy (`#602` Open Question #3)

- **Source-backed summaries + official agency links, never guesses:**
  - Whenever an agency documents a station metadata field (API schema, field dictionary, or official docs), contributors author a concise plain-English summary in `StationMetadataField.description` and link the official agency documentation in `StationMetadataField.reference_url`.
  - When an agency provides no documentation for a field, leave `description` unset (`None`) rather than inventing or guessing a meaning from the field name.
- **Explicit non-authoritative notice:**
  - State clearly near the top of `docs/station-metadata.md` (and on the auto-generated website field guide) that RivRetrieve's field descriptions are plain-English convenience summaries of agency documentation, not official agency definitions, and that the linked agency documentation is authoritative.
- **Single source of truth with auto-generated website field guides:**
  - Author each field's summary and agency documentation link once on `StationMetadataField` in `origins.py` (packaged into `metadata_fields.json` and read offline by `rr.metadata_fields()`).
  - Keep `docs/providers/<provider>.md` pages short and caveat-focused: retain the opening `Station metadata` summary row linking to `station-metadata.md#fields-by-provider`, document material hydrological caveats (for example, sentinel codes like ARSO `88888.88`, elevation reference-point / datum traps, unknown-unit extra fields, missing concepts, or multi-valued fields), and direct readers to `rr.metadata_fields("<provider>")` rather than hand-maintaining duplicate field glossaries.
  - Auto-generate collapsible per-provider field guides inside `docs/station-metadata.md` directly from `rr.metadata_fields()`, verified against drift by `docs/scripts/metadata_fields.py --check` (and therefore automatically checked by `docs/hooks.py` on MkDocs builds, while also rendering cleanly on GitHub). Each provider's collapsible guide surfaces its fields' column names, shared core mappings, Polars dtypes, source units/datums/scopes where applicable, plain-English summaries (with a clean indicator when undocumented), and clickable source documentation links, covering all 31 built-in providers (handling zero-field providers cleanly). Before Phase 3 populates descriptions and links across the 31 providers, empty summary/link cells render cleanly and fill in automatically as Phase 3 waves merge.

### 2. User Documentation Refresh

- **Rewrite `docs/station-metadata.md`** onto v4 while keeping the four externally/internally linked anchors (`#columns-at-a-glance`, `#fields-by-provider`, `#interpret-elevations`, `#data-rights`) intact:
  - Explain `rr.metadata(selection)` (fixed 10-column shared core across 1..31 providers, `drainage_area_km2` as total/gross catchment area converted to `km²`, `elevation_m` converted to `m`, verbatim `elevation_datum`, `null` on unknown units, conflicts, or multi-valued fields).
  - Explain `rr.metadata(selection, extra=...)` (`extra=True` non-lossless deduplication, explicit column selection, `MultiProviderSelectionError` on >1 provider) and `rr.metadata_by_provider(selection, extra=...)`.
  - Explain `rr.metadata_fields(target)` (the 14-column field guide replacing retired `view="source"`), including the upfront non-authoritative-summary notice.
  - Explain verbatim native extra columns: supported typed scalars including `Date` and naive `Datetime`, single-level `List(<scalar>)` for multi-valued fields, `<scope>.<field>` qualification on intra-provider scope collisions (illustrated with `fr_hubeau`), `source_scopes` distinguishing sub-source absence from `source_null`, and how provider-level absence is represented (column absent from schema / `rr.metadata_fields()`).
  - Keep all Python code examples live-verified and compatible with `tests/test_documentation.py::test_station_metadata_examples_match_documented_output`.
  - Include both the overview `Fields by provider` table and the auto-generated collapsible per-provider field guides driven by `docs/scripts/metadata_fields.py`.
- **Update `docs/reference.md`:**
  - Add `### metadata_by_provider` and `### metadata_fields` (matching the existing `mkdocstrings` directives, grouped cleanly alongside `### metadata`).
  - Update the note under `### metadata` so it references the v4 core and extra columns rather than "both views".
  - Check public docstrings for `metadata`, `metadata_by_provider`, and `metadata_fields` in `src/rivretrieve/_internal/discovery.py` against `docs/AGENTS.md` and polish if needed for accurate `mkdocstrings` rendering (without changing runtime behavior or signatures).
- **Update `docs/architecture.md`, `docs/catalogue-provenance.md`, and `docs/catalogue-evidence.md`:**
  - Update packaged format version from `3` to `4` (keeping Profile 3 evidence schema version `3` untouched) and include `metadata_fields.json` (plus `station_codes.json` alongside USGS's `monitoring_locations.json` where listed) in packaged/committed file inventories.
  - Replace v3 EAV / aligned-list / `view="source"` / `no_metadata` / `metadata.<attribute_role>.<source_field>` / column-link descriptions with the v4 wide `station_metadata.parquet`, `metadata_fields.json`, `metadata.<source_field>` / `metadata.<source_scope>.<source_field>` support facts, Croissant `subjectOf` fact locators, and `metadata` / `metadata_by_provider` / `metadata_fields` runtime contracts.
  - Update `docs/catalogue-provenance.md` provider counts (`30` -> `31` enrolled providers across `28` countries: `28` live and `3` bulk).
- **Clean up stale/broken v3 metadata references across the rest of the docs site:**
  - `docs/usage.md`: rewrite the station-metadata explanation at lines 96–102 to match v4 (`extra=True`, `rr.metadata_by_provider`, `rr.metadata_fields`).
  - `docs/examples/camels-us.md`: update the `rr.metadata(camels)` snippet, output table, and prose to v4 (`drainage_area_km2` in core, `drain_area_va` / `contrib_drain_area_va` in `extra=True`), and optionally verify its offline metadata block in `tests/test_documentation.py` so it cannot silently rot again.
  - Surgical v4 accuracy fixes on the 14 affected `docs/providers/*.md` pages (`ar_ina`, `at_ehyd`, `be_wal`, `cl_dga`, `co_ideam`, `de_pegelonline`, `ee_est`, `ie_opw`, `it_arpae`, `it_bolzano`, `it_piemonte`, `pl_imgw`, `si_arso`, `uk_nrfa`, plus verifying `br_ana`'s summary row): replace retired `view="source"`, `water_body_name_value`, `drainage_area_*`, `elevation_*`, `["Ordnance Datum"]`, `state="no_metadata"`, `source_null`, and "summary view" wording with accurate v4 behavior while keeping existing hydrological caveats intact.

### 3. Maintainer Documentation Refresh (Steady-State v4)

- **`docs/maintenance/provider-ports.md`** stays strictly **steady-state v4** (no temporary v3-to-v4 migration box; port-branch migration checklists belong in `#1432`):
  - **Step 2 (Station catalogue and metadata):**
    - Document `StationMetadataField` authoring rules: the 4 allowed `core_column` targets (`station_name`, `water_body_name`, `drainage_area_km2` for total/gross catchment area only, `elevation_m`), verbatim native `core_column=None` extra columns (original spelling and language, no unit suffixes added), `QuantityParseRule` for string-encoded quantities, populating core `elevation_datum` exclusively via `datum=` or `datum_field=` (plus `datum_dtype=` and `datum_support=`) on an `elevation_m` field, supported Polars scalar and single-level `List(<scalar>)` dtypes, `<scope>.<field>` collision rules, and `source_scopes` on partial multi-source providers.
    - State the settled provider-column documentation policy: author concise, source-backed `description` and official `reference_url` on `StationMetadataField` whenever the agency documents a field; leave `description` unset (`None`) when undocumented rather than guessing.
    - Document the unified per-provider review declaration in `verification-evidence` at `declarations/<provider>/station_metadata.json` (staged at `maintenance/catalogue/<provider>/station_metadata.json`), explicitly noting not to embed `station_metadata_review` in `catalogue.json`, and referencing `verification-evidence`'s `docs/station-metadata-review.md` for the full closed schema rather than duplicating it.
  - **Step 6 (Verification):**
    - Document verifying station metadata parity through the private `verification-evidence` repository's dynamic per-provider check (`tests/source/test_station_metadata_sources.py` against `declarations/<provider>/station_metadata.json`), alongside `docs/scripts/metadata_fields.py --check` in `RivRetrieve`.
  - **Step 7 (User documentation):**
    - State the provider-page rule for station metadata: keep the opening `Station metadata` summary row linking to `../station-metadata.md#fields-by-provider`, keep body prose focused on hydrological caveats and limits, and do not hand-duplicate field glossaries already authored on `StationMetadataField` and surfaced via `rr.metadata_fields()` and the generated website field guide.
- **`docs/maintenance/evidence.md`:**
  - Align remaining v3 wording (such as the area-field baseline sentence) with v4 core unit conversion + verbatim native preservation, and verify Hub'Eau and USGS catalogue rebuild instructions accurately describe current v4 entry points and behavior.

## Scope Boundaries and Exclusions

- **In scope (`#1427`):**
  - Settling and documenting the provider-column documentation policy (`#602` open question #3).
  - Refreshing `docs/station-metadata.md`, `docs/reference.md`, `docs/architecture.md`, `docs/catalogue-provenance.md`, `docs/catalogue-evidence.md`, `docs/usage.md`, `docs/examples/camels-us.md`, `docs/maintenance/provider-ports.md`, `docs/maintenance/evidence.md`, and surgical v4 accuracy fixes on the 14 affected `docs/providers/*.md` pages (plus checking `br_ana.md`).
  - Updating `docs/scripts/metadata_fields.py` (and `docs/hooks.py` / `tests/test_documentation.py` as needed) to generate and drift-check the collapsible per-provider field guides alongside the overview table.
  - Minor `docs/AGENTS.md` docstring alignment for `rr.metadata` / `rr.metadata_by_provider` / `rr.metadata_fields` only if needed for accurate `docs/reference.md` rendering.
- **Out of scope (owned by sibling Efforts):**
  - `#1428`–`#1431` — auditing upstream APIs and backfilling net-new extra columns, `description`, and `reference_url` across the 31 built-in providers.
  - `#1432` — verifying and aligning the 7 paused in-flight colleague port branches (`de_bayern`, `de_niwis`, `de_rlp`, `ie_epa`, `il_iwa`, `is_imo`, `uk_ea`) onto v4.
  - Any changes to packaged catalogues, `CATALOGUE_FORMAT_VERSION`, runtime metadata query behavior/schemas, or `verification-evidence` repository files.

## Hard Constraints

- **Documentation style (`docs/AGENTS.md`):** Follow every rule in `docs/AGENTS.md` across all edited documentation and docstrings — write for an educated hydrologist with basic Python knowledge, use a factual explanatory voice, **no em dashes**, no rhetorical contrastive negation (`not merely X, but Y`), consistent terminology, exact API names, verified outputs, and no internal verification jargon in user-facing prose.
- **Source fidelity:** Preserve units, datums, unknowns, and the distinction between null values, absent columns/sub-sources, and failed requests. Never invent field meanings or translations where the agency is silent.
- **Anchor and test preservation:** Preserve `#columns-at-a-glance`, `#fields-by-provider`, `#interpret-elevations`, and `#data-rights` in `docs/station-metadata.md` (all linked from `README.md`, `docs/reference.md`, `docs/usage.md`, `docs/examples/camels-us.md`, and all 31 provider pages). Keep `docs/hooks.py`'s `--check` contract and `tests/test_documentation.py` passing. Do not modify or suppress `tests/typecheck/nominal_window_misuse.py`.
- **Evidence security:** Keep controlled source material, private paths, and credentials out of public documentation, examples, logs, and artifacts.

## Open to Implementation

- Exact Markdown structure, marker names, and table column layout/compaction of the auto-generated collapsible per-provider field guides in `docs/station-metadata.md` (for example, omitting empty `datum`/`source_scope` columns per provider so tables stay readable in MkDocs, and handling zero-field providers cleanly), provided both GitHub Markdown and MkDocs render them cleanly and `docs/scripts/metadata_fields.py --check` catches drift automatically.
- Whether the top `Fields by provider` overview table in `docs/station-metadata.md` keeps listing extra field names verbatim or shows a compact extra-field count once the collapsible per-provider field guides sit beneath it.
- Exact wording of the non-authoritative summary notice and choice of live-verified built-in examples in `docs/station-metadata.md`.
- Adding focused unit tests in `tests/test_documentation.py` (for example, adding `docs/maintenance/provider-ports.md` to `PAGES`, verifying the `docs/examples/camels-us.md` offline `rr.metadata` block, and covering the new `docs/scripts/metadata_fields.py` collapsible-guide drift check).

## Externally Observable Evidence of Success

1. **Zero stale v3 metadata references across user and maintainer docs:** No remaining references to retired `view="source"`, `water_body_name_field`/`water_body_name_value`, `drainage_area_field`/`drainage_area_value`/`drainage_area_unit`, `elevation_field`/`elevation_value`/`elevation_unit`, `state="no_metadata"`, `state="source_null"`, `json.loads` on metadata values, or `catalogue_format_version: 3` across `docs/` and `README.md`.
2. **Complete v4 public API and architecture coverage:** `docs/reference.md` documents `metadata`, `metadata_by_provider`, and `metadata_fields`; `docs/station-metadata.md`, `docs/usage.md`, `docs/examples/camels-us.md`, `docs/architecture.md`, `docs/catalogue-provenance.md`, `docs/catalogue-evidence.md`, and the 14 affected provider pages accurately describe v4 behavior and examples (while preserving Profile 3 provenance schema version `3`).
3. **Provider-column documentation policy applied and auto-generated website guide live:** `docs/station-metadata.md` carries the upfront non-authoritative-summary notice and the auto-generated collapsible per-provider field guide backed by `rr.metadata_fields()`; `docs/maintenance/provider-ports.md` documents the steady-state v4 authoring, review declaration, verification, and provider-page policy across Steps 2, 6, and 7; `docs/maintenance/evidence.md` aligns cleanly with v4.
4. **All automated checks and MkDocs build hooks pass cleanly:**
   - `uv run --frozen python docs/scripts/metadata_fields.py --check`
   - `uv run --frozen python scripts/generate_reference.py --check`
   - `uv run --frozen pytest --logic-only` (including all `tests/test_documentation.py` link, anchor, hook, and live-example output assertions)
   - `uv run --frozen ruff format --check`, `uv run --frozen ruff check`, `uv run --frozen ty check src`
   - MkDocs strict build verification (`uv run --frozen mkdocs build --strict` with required prepared assets, or verifying `docs/hooks.py` + `mkdocs` config/build cleanly without warnings).
