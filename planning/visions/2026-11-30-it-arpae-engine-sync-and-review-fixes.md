# Vision: Italy (`it_arpae`) engine sync, pre-review fixes, and archive intake

- **Issue:** [#1064](https://github.com/RivRetrieve/RivRetrieve/issues/1064) (Step 8 final review)
- **Coordination:** [#881](https://github.com/RivRetrieve/RivRetrieve/issues/881), tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
- **Target branches:**
  - Outcome 1 (standalone Kelvin shared-engine PR): `RivRetrieve` `main`
  - Outcomes 2, 3, and 5 (provider alignment, fixes, tests, and docs): `RivRetrieve` `port/it-arpae`
  - Outcome 4 (retained archive collections, verifiers, research, and acceptance): `RivRetrieve/verification-evidence` `main`
- **Port owner / implementing lead:** Nicolas Lazaro (`@CooperBigFoot`), who assumed ownership of Italy (`it_arpae`) while Frederik Kratzert (`@kratzert`) is away at AGU.
- **Step 8 reviewer and final merger:** Thiago Nascimento (`@thiagovmdon`).
- **Completes #1064:** **no**. This vision makes `port/it-arpae` merge-ready and hands it off on #1064. Do **not** merge `port/it-arpae` into `main` or tick #870; Thiago performs his manual Step 8 verification and finalizes the merge.

## Why this work exists

Steps 1–7 ([#1057](https://github.com/RivRetrieve/RivRetrieve/issues/1057)–[#1063](https://github.com/RivRetrieve/RivRetrieve/issues/1063)) are closed on [`port/it-arpae`](https://github.com/RivRetrieve/RivRetrieve/tree/port/it-arpae) (`d81abf85`, branched from `9dcf7ccf`). The branch already satisfies several core contracts: lazy `LiveStages(stages_loader=...)` in `declaration.py`, `ItArpaeRequestPlanner` in `fetch.py`, three `PublisherServicePolicy` declarations, TID251-clean transport (`build_publisher_transport` / `close_transport`), checksum-verified `station_codes.json`, and runtime `stable_id` parity with `source_series.parquet`.

A pre-review audit on `d81abf85` found three sets of blockers that prevent `port/it-arpae` from being merge-ready:

1. **Bundled shared-engine change:** `port/it-arpae` modifies `engine.py`, `source_series.py`, and `conversion.py` to add `Unit.K` and affine `Admission.offset`. That is a general RivRetrieve improvement and belongs on `main` first (with `Admission.offset` symmetry, updated `docs/reference.md`, and complete engine tests; currently `test_unit_enum_is_exactly_the_current_native_unit_vocabulary` fails).
2. **Engine drift, runtime defects, and missing repo-wide integrations:** `origin/main` (`a1e359e9`) is ahead with `ie_opw` (#1148), `be_wal` (#1149), `nl_rws` (#1162), store/manifest updates (#1163, #1164), and the port-alignment guide (#1157, #1158). In addition, `it_arpae` has confirmed defects in failure isolation, `payload.known_series` reuse, rolling-snapshot cache coverage, canonical `PhysicalFacts` / `ProductConfig` vocabulary, duplicate-timestamp handling, sub-daily Eve windowing, Eve pagination, `dballe_network` annotations, `parse_group` cleanup, catalogue-builder heuristics, user documentation, and missing repo-wide test/doc enrollments.
3. **Missing `verification-evidence` collections and invalid catalogue provenance:** `RivRetrieve/verification-evidence` (`port/it-arpae`, `ebd7a520`) currently contains only `research/it-arpae-source-access.md` (with no retained catalogue inputs, observation recordings, declarations, or verifiers). Meanwhile, `src/rivretrieve/_internal/providers/it_arpae/catalogue/provenance.json` pins RivRetrieve commit `9dcf7ccf` as `archive_revision`, sets `manifest_sha256` equal to `native.parquet`'s own SHA-256, and references a nonexistent `build_catalogue` symbol in `generate_catalogue.py` instead of supporting the standard offline `--evidence-root` / `--input-receipt` rebuild contract.

## Outcome 1: Land standalone shared-engine Kelvin support on `main` first

Extract the Kelvin (`Unit.K`) and affine conversion changes from `port/it-arpae` into a small, self-contained PR targeting `RivRetrieve` `main`, reviewed and merged by Nicolas before syncing `port/it-arpae`, so `port/it-arpae` carries zero core-engine diffs during Thiago's review:

- `src/rivretrieve/_internal/engine.py`: add `Unit.K = "K"`.
- `src/rivretrieve/_internal/source_series.py`:
  - Support affine conversion (`factor`, `offset`) for `K -> degC` (`factor=1.0`, `offset=-273.15`) while preserving the unit-normalization invariant (`source_unit="K"` normalizes to `"K"`, never `"degC"`).
  - Make `Admission.offset` symmetric with `Admission.factor` (`offset: float | None = None`), so `status="unsupported"` returns `offset=None` rather than `0.0`.
  - Remove the redundant `"K": "K"` entry in `_UNIT_SPELLINGS` (already generated from `_UNIT_DIMENSIONS`).
- `src/rivretrieve/_internal/conversion.py`: apply `value * factor + offset` across single- and multi-`facts_id` frames while preserving nulls and float64 precision.
- `docs/reference.md`: add `offset` to the documented `Admission` members list.
- Tests: update `tests/test_internal_engine_declarations.py::test_unit_enum_is_exactly_the_current_native_unit_vocabulary`, and extend `tests/test_internal_conversion.py` and `tests/test_unit_normalization_boundaries.py` to cover `Unit.K`, single- and multi-`facts_id` affine frames, null values in Kelvin, negative `degC` values (`< 273.15 K`), and dimensional mismatches (such as `stage` with `K`).

## Outcome 2: Sync `port/it-arpae` with `origin/main`

After Outcome 1 merges into `main`, merge `origin/main` into `port/it-arpae` and drop the now-upstreamed Kelvin diff so `port/it-arpae` stays strictly provider-scoped.

- Resolve the known conflict points cleanly by combining both sides without dropping either `main` providers or `it_arpae`:
  - `mkdocs.yml`
  - `src/rivretrieve/_internal/catalogue_origins.py`
  - `src/rivretrieve/_internal/catalogues/artifact.py`
  - `src/rivretrieve/_internal/provider_manifest.py`
  - `tests/test_catalogue_lazy_pushdown.py`, `tests/test_frequency.py`, and `tests/test_provider_service_policies.py`
- Update all hardcoded provider, country, and catalogue counts to match `main` at the time of sync (`a1e359e9` has 26 built-in providers across 25 countries and 27 origin-enrolled providers across 26 countries; because Italy is currently in `PLANNED_COUNTRY` rather than `PROVIDER_COUNTRY`, adding `it_arpae` adds 1 built-in provider, 1 origin-enrolled provider, and 1 new country: 26 → 27 built-in, 25 → 26 built-in countries, 27 → 28 origin-enrolled, 26 → 27 origin-enrolled countries; re-check if another port such as `de_pegelonline` #1154 merges before sync).
- Preserve all already-aligned `it_arpae` contracts: lazy `LiveStages(stages_loader=_load_stages)`, `ItArpaeRequestPlanner`, the three `PublisherServicePolicy` entries, TID251-clean transport, checksum-verified `station_codes.json`, and runtime `stable_id` parity.

## Outcome 3: Fix confirmed runtime, contract, and catalogue-builder defects on `port/it-arpae`

Fix these defects on `port/it-arpae` under `src/rivretrieve/_internal/providers/it_arpae/`:

1. **Failure isolation (`parse.py`, `fetch.py`, `declaration.py`):**
   - Catch `UnsupportedSourceStructureError` in `parse()`, `parse_group()`, and the Eve pagination `step_chain` callback so malformed JSON, missing expected fields, invalid timestamps, non-finite values, or `station_id` mismatches return `ParsedSeries` with `OutcomeStatus.UNRESOLVED` and an error `Issue` (matching `ie_opw` and `nl_rws`) rather than crashing `rr.fetch()` across sibling series or earlier pages. Ensure mid-pagination failures preserve `sanitize_on_stop=True` / `emit_unresolved_on_stop=True` semantics on `BatchPaginationSpec`.
   - Update `tests/test_it_arpae.py::test_parse_rejects_malformed_eve_json` to assert the isolated failure contract.
   - Harden `_load_station_codes()` in `declaration.py` so missing keys or invalid types in `station_codes.json` raise `FatalContractError` instead of raw `KeyError`/`ValueError`/`TypeError`.
2. **Reuse `payload.known_series` and keep metadata deterministic (`parse.py`, `declaration.py`):**
   - Inspect `payload.known_series` in `parse()` and `pair_payload.known_series` in `parse_group()` so `rt_data` requests and any fallback parses reuse catalogue `SourceIdentity` (`origin="catalogue"`) and `PhysicalFacts` when present.
   - Populate `member_facts` on `InventorySnapshot`, and remove the non-deterministic `datetime.now(UTC)` fallback when `payload.origin.retrieved_at` is `None`.
3. **Rolling-feed cache correctness (`parse.py`, `config.py`):**
   - Keep `WindowGranularity("none")` for `rt_data` (live probes on 2026-11-30 confirmed `rt_data` accepts multi-year date spans and historical dates with HTTP 200, treating `end_date` as inclusive plus one extra day).
   - For all three rolling streams (`discharge_subdaily_realtime`, `discharge_daily_mean_realtime`, and `water_temperature_subdaily_realtime`), emit `coverage="observations"` with `observation_keys` (following `si_arso/parse.py`) rather than `coverage="interval"` over the full `fetch_window`. This prevents `cache="reuse"` from certifying unserved historical intervals as `EMPTY` or discarding cached days that rolled off the 10–15 day buffer.
4. **Canonical `PhysicalFacts` and `ProductConfig` vocabulary (`series.py`, `config.py`):**
   - Replace `temporal_support="P1D"` on `discharge_daily_mean` and `discharge_daily_mean_realtime` with canonical `"interval"` or `"calendar_day"` (matching DB-All.e `timerange=[0, 0, 86400]` and `products.parquet` conventions).
   - Replace `temporal_support="instant"` with `"instantaneous"`, replace `timestamp_anchor="instant"` with `"measurement_time"`, and switch `_product_semantics()` in `config.py` from `UnknownTemporalSupport()` to `Instant()` for the four instantaneous products.
   - Set `frequency` to `not_established` on `discharge_subdaily_realtime` and `water_temperature_subdaily_realtime` (matching `stage_subdaily_telemetry`), because ARPAE does not publish a frequency metadata field in those endpoints. Remove the hardcoded four-station `wt_freq_by_dballe` lookup and modal-diff timestamp spacing inference from `generate_catalogue.py`.
5. **Duplicate-timestamp guard (`parse.py`):**
   - Replace silent `rows.unique(subset=["time"], keep="last", maintain_order=True)` with duplicate-timestamp detection that fails the affected series cleanly via `UnsupportedSourceStructureError` -> `OutcomeStatus.UNRESOLVED` + `Issue` (matching `ie_opw` and `nl_rws`).
6. **Sub-daily Eve REST windowing (`config.py`):**
   - Change `_EVE_SUBDAILY_WINDOW` from `WindowGranularity("year")` to `WindowGranularity("capped-span")` with an explicit `size` in days (sized so even 5-minute stations stay comfortably below the 50,000-row page limit, e.g. 60–90 days) so short queries do not download an entire calendar year of telemetry.
7. **Eve pagination hardening (`fetch.py`):**
   - Replace `step_page` and the mutable `page_state = {"page": 1}` closure dict with `BatchPaginationSpec(init_chain=..., step_chain=..., ...)` using immutable chain state (note `BatchPaginationSpec` forbids setting both `step_page` and `step_chain`), and check continuation against `_meta.get("max_results") or EVE_MAX_RESULTS` (live-verified on 2026-11-30: Eve REST returns `_meta: {"page": 1, "max_results": 50000}`).
8. **Fix `dballe_network` series annotation (`parse.py`):**
   - In `_build_series_annotations()`, derive `dballe_network` from `water_temperature_dballe_id` for `water_temperature_subdaily_realtime` (mirroring the `portata_istantanea_network` override), fixing stations `5393` and `12479` whose water temperature comes from `simnpr` / `simnbo` rather than `idrost`.
9. **`parse_group` memory release and unmapped-station guard (`parse.py`):**
   - Eagerly `pop` each consumer's bucket from `buckets` and release `buckets` after building `ParsedSeries`.
   - Raise `FatalContractError` (matching `_plan_rt_data_request`) if an expected packaged `station_codes` entry is missing for a requested numeric `station_id`, rather than silently returning `OutcomeStatus.EMPTY`.
10. **Catalogue builder and offline rebuild contract (`generate_catalogue.py`, `origins.py`):**
    - Replace the hardcoded `>= "2026-01-01"` recency filter for `rt_data/archivesummary` with a cutoff relative to `captured.retrieved_at`.
    - Make coordinate-join tie-breaking deterministic (live probes on 2026-11-30 confirmed `meteo_opendata_stazioni` omits `network` and `ident`, so coordinate matching against `rt_data/stations` is required).
    - Implement the standard offline rebuild interface: `build_catalogue(native_table, ...)` and `main()` with `--evidence-root` and `--input-receipt` in `generate_catalogue.py` (following `be_wal` / `nl_rws`), plus `CATALOGUE_BUILD_DECLARATIONS` (required by `tests/test_station_metadata.py` and `tests/test_catalogue_evidence.py`, referencing real executable symbols and `declarations/it_arpae/catalogue.json`) and `CATALOGUE_SUPPORTING_INPUTS` (required by `tests/test_catalogue_origin_certification.py`) in `origins.py`, so `provenance.json` records genuine `archive_revision`, `manifest_sha256`, and reachable build/declaration references.

## Outcome 4: `verification-evidence` archive intake (`main`) and genuine v3 catalogue rebuild

Complete private archive intake and certification in `RivRetrieve/verification-evidence` so `port/it-arpae` has permanent, reproducible provenance:

- Capture fresh genuine ARPAE catalogue inputs (`meteo_opendata_stazioni` pages, `meteo_opendata_stazioni_dataset`, `rt_data/stations`, `rt_data/archivesummary`, `portata_istantanea.json`, and `note_legali.html`) and representative observation recordings across all six admitted products.
- Publish the retained collections, `declarations/it_arpae/catalogue.json`, catalogue and observation verifiers, recorded source tests, and updated `research/it-arpae-source-access.md` (preserving Frederik's Steps 1–7 notes and Nov 30 upstream anomaly audit from VE `port/it-arpae` `ebd7a520`) onto **`RivRetrieve/verification-evidence` `main`** (matching `ie_epa`, `ie_opw`, `be_wal`, `uk_nrfa`, and `si_arso`).
- Run `verify.py --catalogue-inputs` and `verify.py` against explicitly reviewed code and archive SHAs.
- Rebuild and commit the resulting v3 catalogue artifacts (`format.json`, Parquets, `provider.json`, `provenance.json`, `croissant.json`, `station_codes.json`) on `port/it-arpae` and record acceptance in `verification-evidence` `main`.

## Outcome 5: Repo-wide tests, provider tests, user documentation, and generated assets

Bring all repository-wide contracts, provider test coverage, and documentation in line with `main`:

- **Repo-wide test enrollments and contract updates:**
  - Enroll `it_arpae` in explicit per-provider tables/lists across `tests/test_discovery.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_catalogue_origin_certification.py` (`ProviderAdapter`, `DeclarationCase`, `main`, `CATALOGUE_SUPPORTING_INPUTS`), `tests/test_internal_catalogue_origins.py` (`ORIGIN_GATE_ENROLLED_PROVIDERS`), `tests/test_catalogue_evidence.py` (modern-provider sets for historical projection plus lineage checks), `tests/test_boundary_probe_harness.py`, `tests/test_station_metadata_areas.py` (`SOURCE_FIELDS` and native scalar checks), `tests/test_station_metadata.py` (`CATALOGUE_BUILD_DECLARATIONS` / review path), `tests/test_station_metadata_packaging.py`, `tests/test_catalogue_descriptor.py`, `tests/test_package.py`, `tests/test_catalogue_source_series.py`, `tests/test_public_representative_source_series.py`, and `tests/test_live_numeric_values.py`.
  - Update packaged catalogue count checks in `tests/test_catalogue_lazy_pushdown.py` (`test_all_27_packaged_catalogues_v3_and_terms_parity` -> 28, or current count at sync time), and ensure dynamic repo-wide contracts (`tests/_provenance.py`, `tests/test_coverage_map.py`, `tests/test_documentation.py`) pass.
- **Expanded `it_arpae` tests:** Add focused unit, integration, recorded, and documentation contract coverage for end-to-end `rr.fetch` and `cache="reuse"` on rolling vs complete feeds, `payload.known_series` reuse, failure isolation across sibling stations/pages, duplicate-timestamp rejection, `dballe_network` water-temperature annotations, `generate_catalogue` unit tests, recorded HTTP replays, and `docs/providers/it_arpae.md` checks.
- **Repo-wide docs and generated assets:** Update `README.md` (provider table, counts, and remove Italy from "Countries coming soon"), `docs/README.md`, `docs/station-metadata.md`, `docs/catalogue-provenance.md` (certification-boundary provider/country counts), `docs/scripts/coverage_map.py` (`PROVIDER_COUNTRY["it_arpae"] = "ITA"`, remove `"ITA"` from `PLANNED_COUNTRY`), regenerate `docs/_generated/reference-tables.md` (`scripts/generate_reference.py`), and regenerate `docs/assets/coverage-map.png`.
- **Provider documentation (`docs/providers/it_arpae.md`):**
  - Follow `docs/AGENTS.md` (remove em dashes on lines 9 and 68).
  - Correct the co-located *Annali* vs *Telemetry* site count from `122` to `123` (matching `stations.parquet`: 119 numeric pairs plus 4 *Annali* / `fidupo` pairs).
  - Use canonical returned unit strings (`m3/s`, `degC`) in the "What you can retrieve" table, reflect `Unknown` (`not_established`) frequency for `discharge_subdaily_realtime` and `water_temperature_subdaily_realtime`, and remove the hardcoded `PT15M` / `PT30M` cadence claims in the prose above that table (lines 118–119).
  - Add the standard request-pacing note pointing to `rr.policy("it_arpae")`.
  - Verify `VERIFIED_LICENSE` / `VERIFIED_CITATION` in `origins.py` (and `provider.json` / `provenance.json` parity) verbatim against retained `note_legali.html`, align `docs/providers/it_arpae.md` terms prose, and re-check the live Bobbio example.

## Outcome 6: Pre-review handoff to Thiago on #1064 (no merge to `main`)

Once Outcomes 1–5 are verified on `port/it-arpae` and `verification-evidence` `main`, post a concise handoff summary on [#1064](https://github.com/RivRetrieve/RivRetrieve/issues/1064) for Thiago (`@thiagovmdon`). Keep `port/it-arpae` unmerged and leave #1064 open. Include:

- Summary of the upstreamed Kelvin PR, `main` sync, runtime/catalogue fixes, `verification-evidence` intake, and passing verification runs.
- Explicit flags for Thiago's Step 8 judgment and manual checks:
  1. `discharge_subdaily_realtime` and `water_temperature_subdaily_realtime` set to `frequency="not_established"` (noting observed 15/30-minute timestamp spacing without publisher-declared frequency metadata).
  2. `label_time="00:00"` strict validation on daily mean discharge across the 1921–2025 *Annali* archive and `rt_data`, plus `day_definition` left `not_established` while prose describes `[00:00Z, 00:00Z)`.
  3. `river_gauge_datum_m` series annotation currently attached to non-stage products as well as stage products (confirm whether intended).
  4. Pointer to Frederik's private 26-station upstream stage-in-discharge audit in `verification-evidence` (kept out of public docs while awaiting ARPAE's response).
  5. Confirmation that `port/it-arpae` awaits Thiago's manual live verification, final merge approval, and #870 tracker update.

## Scope boundaries and explicit exclusions

- **Bulgaria (`bg_nimh`, #1072):** Excluded; `port/bg-nimh` is not present on GitHub and is skipped for now.
- **Merging `port/it-arpae` into `main`:** Excluded; Nicolas prepares `port/it-arpae` to merge-ready quality, and Thiago executes his manual checks and final merge.
- **Steps 1–4 admitted scope:** Do not alter the six admitted products, 380 flowing-water stations (excluding reservoirs/detention basins, retaining cross-border gauges), co-located dual-`_id` separation, or verbatim DB-All.e end-of-interval `reftime`.
- **Upstream 26-station stage-in-discharge anomaly:** Do **not** document this anomaly in `docs/providers/it_arpae.md`; ARPAE has already been contacted and Frederik kept it in the private record.

## Evidence of success

- Outcome 1 (`Unit.K` + affine `Admission.offset` + `docs/reference.md` + engine tests) is merged into `RivRetrieve` `main` and synced cleanly into `port/it-arpae` with zero shared-engine diff remaining on `port/it-arpae`.
- `RivRetrieve/verification-evidence` `main` holds the retained `it_arpae` catalogue and observation collections, declarations, verifiers, and updated research record.
- On `port/it-arpae`:
  - `uv run pytest --logic-only` passes in full (all 5,200+ repo-wide and `it_arpae` tests, zero skipped required assertions);
  - `uv run ruff format --check`, `uv run ruff check`, and `uv run ty check src` pass cleanly;
  - `uv run python scripts/generate_reference.py --check` passes and `docs/assets/coverage-map.png` is regenerated;
  - `verify.py --catalogue-inputs` and `verify.py` pass in `verification-evidence` against explicitly reviewed code and archive SHAs.
- #1064 has a clear handoff summary flagging remaining judgment calls for Thiago, and `port/it-arpae` remains unmerged pending Thiago's Step 8 approval.

## Open to implementation and risks

- **Open to implementation:** Exact `capped-span` length for `_EVE_SUBDAILY_WINDOW` (e.g., 60–90 days), `"interval"` vs `"calendar_day"` for daily discharge `temporal_support`, and test-module organization / VE collection naming matching `ie_opw`, `be_wal`, and `nl_rws`.
- **Risks:**
  - Another provider port (such as `de_pegelonline` #1154) may merge into `main` while this work is in progress, requiring another sync and count update before Thiago merges `port/it-arpae`.
  - Rolling 10–15 day feeds shift daily, so captured observation recordings and live doc example checks must stay consistent at execution time.
  - Historical 1921–2025 `annali_portata_media_giornaliera` records have not been exhaustively swept for non-`00:00:00 GMT` timestamps (if any exist, `label_time="00:00"` triggers `FatalContractError` in `conversion.py`, which Thiago should be alerted to if encountered).
