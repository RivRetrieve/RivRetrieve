# Vision: Germany (`de_pegelonline`) engine sync, review fixes, and merge into `main`

- **Issue:** [#1023](https://github.com/RivRetrieve/RivRetrieve/issues/1023) (Step 8 final review)
- **Coordination and review:** [#874](https://github.com/RivRetrieve/RivRetrieve/issues/874), tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870), open PR [#1154](https://github.com/RivRetrieve/RivRetrieve/pull/1154)
- **Prior handoff vision:** [2026-11-30-de-pegelonline-final-review-alignment-and-handoff.md](2026-11-30-de-pegelonline-final-review-alignment-and-handoff.md) (merged via [#1150](https://github.com/RivRetrieve/RivRetrieve/pull/1150); this vision supersedes its pre-review handoff boundary and addresses all review findings on PR #1154)
- **Target branch:** `port/de-pegelonline`. All fixes land on `port/de-pegelonline`; once delivered and verified, PR #1154 merges `port/de-pegelonline` into `main`.
- **Owner and Step 8 reviewer:** Nicolas Lazaro (`@CooperBigFoot`), taking Step 8 final-review sign-off. He approves merging `port/de-pegelonline` into `main` on the condition that all outcomes below are delivered and verified.
- **Completes #1023:** yes, once `port/de-pegelonline` with these changes merges into `main` through PR #1154 and the Germany (`de_pegelonline`) entry in #870 is ticked with #1154.

## Why this work exists

Steps 1–7 (#1016–#1022) are closed on `port/de-pegelonline` (`6b23dd6e`), and PR #1154 opened for final review. At `6b23dd6e`, `port/de-pegelonline` already adopted several shared-engine contracts (`PegelOnlineRequestPlanner` from #1094, `PublisherServicePolicy` from #1128/#1130, shared publisher transport in `generate_catalogue.py` from #1133, and lazy `LiveStages(stages_loader=...)` with a v3 columnar catalogue from #1134/#1146). Live numerical retrieval and vertical-datum scaling were also verified on 2026-11-30 with `0.0` maximum absolute difference across 9,525 observations.

The port still cannot merge into `main`, for three reasons:

1. **`main` moved ahead and PR #1154 conflicts.** `port/de-pegelonline` last synced with `main` at `d3e92818`. Since then, `origin/main` advanced to `1dcb088f`, including `nl_rws` (#1162, bringing `main` to 26 built-in providers and 25 countries), the provider-port alignment guide update (#1158), store canonicalization and single-pass manifest inspection (#1163, #1164), and Kelvin affine conversion (#1166).
2. **Frederik Kratzert's critical review on PR #1154 found blocking soundness and hygiene defects.** These cover silent malformed-response failure (`B1`), broken observation caching (`B2`), a `+1h`/`+2h` request-window shift (`B3`), corrupted station elevation metadata (`B4`), committed raw corpus and missing offline catalogue rebuild certification (`B5`), dead/defensive annotation gaps (`H1`), missing `m+NN`/`m+PNP` and timestamp verification (`H2`), a station-count and terms-record contradiction (`H3`), missed core-engine performance contracts, and seven user-documentation defects.
3. **Final Step 8 ownership transferred to merge into `main`.** The owner approves merging `port/de-pegelonline` into `main` once every item in this vision is fixed, certified against genuine archive inputs, documented accurately, and verified live.

## Repository facts established at authoring time

- **Station catalogue snapshot (`stations.json` on `port/de-pegelonline`):** 787 stations total. Exactly 23 stations publish only non-hydrological parameters (`DFH`, `GRU`, `HL`, `LT`, `WG`, `TR`, `WR`, `TRM_DFH`, `SW`, `MAXH`, `SIGH`, `TP`) and zero in-scope products (`W`, `Q`, `WT`, `TRM`, `TRM_WT`); **764 stations** publish at least one in-scope product (**711** with `EPSG:4326` coordinates and **53** without coordinates, `crs="unknown"`; 4 of the 23 dropped stations also lack coordinates). Zero stations publish duplicate in-scope `shortname`s.
- **Gauge-zero elevation metadata:** Across `W` timeseries in the snapshot, 644 stations publish `gaugeZero.value` paired with a non-empty `gaugeZero.unit` (`m. ü. NHN` [597], `m. ü. NN` [38], `m ü. A.` [8], `mü.M.` [1]); zero non-null values lack `gaugeZero.unit`, and 94 `W` series lack `gaugeZero`.
- **Series `longname` and `comment` metadata:** `stations.json` `timeseries[].longname` distinguishes raw vs edited streams (`ABFLUSS` [22] vs `ABFLUSS_ROHDATEN` [74]; `WASSERSTAND` [2] vs `WASSERSTAND ROHDATEN` [736]; `WASSERTEMPERATUR` [21] vs `WASSERTEMPERATUR ROHDATEN` [121]), and 12 in-scope timeseries carry operational `comment` notes. However, `measurements.json` returns neither `longname` nor `comment`, and `DE_PEGELONLINE_SERIES_SCHEMA` in `annotations.py` is completely unused outside its own unit test.
- **Private archive state (`RivRetrieve/verification-evidence`):**
  - `de_pegelonline-2026-11-25-v1` retains `terms.html` and derived `native.parquet`, but omits the raw `stations.json` corpus (currently committed in `RivRetrieve/tests/test_data/de_pegelonline_stations.json`, alongside `de_pegelonline_terms.html` and `catalogue/native.parquet`).
  - `de_pegelonline-verification-2026-11-26-v1` holds 11 recordings captured under the shifted B3 request bounds and default `±2`-day padding, and omits `m+NN` and `m+PNP` stage stations.
  - `declarations/station_metadata/review.json` has no `de_pegelonline` entry.
  - `archive/test_bindings.py` lacks bindings for `tests/test_data/de_pegelonline_stations.json` and `catalogue/native.parquet` referenced by `tests/test_de_pegelonline_live_catalogue_figures.py`.
  - `research/de-pegelonline-source-access.md` still records the superseded Step 1 per-issuer terms conclusion that contradicts PR #1030 and the shipped catalogue.

## Outcome 1: Sync with `main` and finish core-engine alignment

### Sync `port/de-pegelonline` with `origin/main`

Merge fresh `origin/main` into `port/de-pegelonline` and resolve all conflicts cleanly, preserving both `de_pegelonline` and all providers already on `main`. Check whether any other port (for example `it_arpae`) merged into `main` first, and align all hardcoded provider and country counts and enrolled provider sets to `main` at the time of sync (relative to `1dcb088f`: **27 built-in providers / 26 countries** in `README.md` and built-in checks, and **28 enrolled providers / 27 countries** including `za_dws` in `docs/catalogue-provenance.md` and `ORIGIN_GATE_ENROLLED_PROVIDERS`):

- `tests/test_frequency.py`
- `tests/test_provider_service_policies.py`
- `tests/test_catalogue_lazy_pushdown.py` (`test_all_<n>_packaged_catalogues_v3_and_terms_parity`, directory count, and `builtin_count`)
- `tests/test_discovery.py`
- `tests/test_package.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_catalogue_source_series.py`, `tests/test_catalogue_evidence.py`, `tests/test_boundary_probe_harness.py`, `tests/test_internal_catalogue_origins.py`
- `README.md`, `docs/README.md`, `docs/catalogue-provenance.md`, `docs/scripts/coverage_map.py`, and `mkdocs.yml`

Regenerate `docs/_generated/reference-tables.md`, `docs/station-metadata.md` (reference tables), and `docs/assets/coverage-map.png`.

### Verify existing alignment and adopt shared engine patterns

- **Lazy declaration and service policy:** Keep `LiveStages(stages_loader=...)` free of eager stage imports, ensure the stages object exposes `PegelOnlineRequestPlanner` and `parse` with no legacy `fetch` attribute, retain `PublisherServicePolicy` (`de_pegelonline.rest_v2`, `0.25 s`, `max_in_flight=2`), and keep `generate_catalogue.py` on shared publisher transport (`TID251` compliant).
- **Zero fetch padding (`WindowDeclaration.fetch_padding`):** Once B3 fixes exact `Europe/Berlin` wall-clock bounds, set `fetch_padding=timedelta(0)` on `WindowDeclaration` in `src/rivretrieve/_internal/providers/de_pegelonline/config.py`, matching the shared engine contract in `src/rivretrieve/_internal/engine.py` (`br_ana`, `ee_est`, `ie_opw`, `si_arso`). This eliminates 4 wasted padded days on every request without altering public clipping.
- **Columnar frame construction in `parse.py`:** Replace per-row Python dictionary construction in `src/rivretrieve/_internal/providers/de_pegelonline/parse.py` (`_parse_records`) with columnar extraction and `pl.repeat(..., eager=True)` for constant columns (`station_id`, `product_id`, `time_zone` or per-row offset series, `series_id`, `facts_id`, `source_unit`), matching modern `main` providers (`be_wal`, `co_ideam`, `ee_est`, `ie_opw`, `si_arso`) alongside #953 while preserving identical strict JSON, offset, and numeric validation.

## Outcome 2: Fix soundness, caching, time-window, metadata, and annotation defects

### B1. Malformed responses fail explicitly (`on_issue="raise"` raises)

In `src/rivretrieve/_internal/providers/de_pegelonline/parse.py::_failed_parsed`:

- Emit `Issue(severity="error", code="source.unsupported_structure", message=reason, details={"station_id": station, "product_id": str(product), "outcome_id": outcome_id}, provider_id=ProviderId("de_pegelonline"))`, matching other modern providers (`at_ehyd`, `au_bom`, `be_wal`, `co_ideam`, `ie_opw`).
- Populate `retrieved_at` from `payload.origin.retrieved_at` when it is a `datetime`, matching `_parse_records`.
- Use `"failed"` (not `"unsupported"`) in `outcome_id`.
- Add end-to-end `rr.fetch(..., on_issue="raise")` and `on_issue="ignore"` tests proving malformed `measurements.json` raises on `"raise"` and returns `OutcomeStatus.FAILED` plus the error issue on `"ignore"`.

### B2. Sound observation caching for rolling 31-day series

In `src/rivretrieve/_internal/providers/de_pegelonline/parse.py`:

- Because each `/stations/{uuid}/{shortname}/measurements.json` route returns at most one known `SourceSeries` (`shortname` is unique per station), emit `InventoryCompleteness.COMPLETE` (with `member_facts=((definition.series_id, (fact.facts_id,)),)`) when the response covers observations honestly, so unrestricted `rr.find(...)` queries accumulate and reuse cached observations via `cache="reuse"`.
- Never claim `coverage="interval"` for `HTTP 200 []` or unretained/future rolling-window bounds. Follow the established `ie_opw` / `ch_foen` / `si_arso` rolling-window pattern so empty rolling responses emit `OutcomeStatus.UNRESOLVED` (or observation-bounded coverage that never poisons future or expired windows in `manifest.json`) and explicit `rr.pick(series_id=...)` queries do not permanently cache 0 rows for dates that have not yet occurred or fall outside live retention.
- Replace the misleading `test_no_declared_cache_means_reuse_still_genuinely_refetches` test in `tests/test_de_pegelonline_observations.py` with focused tests verifying:
  1. `rr.fetch(..., cache="refresh")` followed by `rr.fetch(..., cache="reuse")` serves `rr.find(...)` from cache without extra network requests;
  2. an empty `[]` response on a future or unretained window does not poison a subsequent `cache="reuse"` fetch via `rr.pick(series_id=...)` once observations exist.

### B3. Unshifted `Europe/Berlin` wall-clock request windows

In `src/rivretrieve/_internal/providers/de_pegelonline/fetch.py::_local_offset_isoformat` and `PegelOnlineRequestPlanner.plan_observations`:

- Interpret each naive `WindowEndpoint` as `Europe/Berlin` wall-clock time (per `src/rivretrieve/_internal/engine.py`), not UTC.
- Pass `fold=0` for `start` and `fold=1` for `end`, and advance nonexistent spring-forward local times consistently to the first valid post-gap local instant (so `start <= end` always holds without producing a nonexistent `+01:00` time). Verify exact behavior across CET (`+01:00`), CEST (`+02:00`), the autumn DST fallback transition (`2026-10-25` `02:00`–`03:00`), and a spring-forward transition (`2026-03-29`).
- Update `tests/test_de_pegelonline_fetch.py` to replace the UTC-shifted assertions with exact unshifted `Europe/Berlin` assertions for CET, CEST, autumn fallback, and spring forward, and also verify `fetch_padding == timedelta(0)` and `OutcomeStatus.UNRESOLVED` on empty rolling-window responses (under B2).

### B4. Correct and retain station elevation metadata

- **Origins (`src/rivretrieve/_internal/providers/de_pegelonline/origins.py`):** Update `STATION_METADATA_FIELDS` so `elevation` maps `w_gauge_zero_value` with `source_unit="m"` and `datum_field="w_gauge_zero_unit"` (with `support_facts` and `datum_support` resolving to adopted direct facts in `build_inputs.inputs`, such as `source.station.gauge_zero`), removing the obsolete Step 2 `datum_field="w_unit"` shortcut.
- **Notice (`STATION_METADATA_NOTICE`):** State clearly that `elevation` exposes each station's gauge-zero altitude (*Pegelnullpunkt*) in metres above the published geodetic vertical datum (`w_gauge_zero_unit`: `m. ü. NHN`, `m. ü. NN`, `m ü. A.`, or `mü.M.`), not ground elevation.
- **Archive declaration and tests:** Register `de_pegelonline` in `verification-evidence/declarations/station_metadata/review.json`, add `"de_pegelonline"` to the `STATION_METADATA_NOTICE` parity check list in `tests/test_station_metadata_packaging.py`, update `tests/test_de_pegelonline_generate_catalogue.py`'s elevation datum/unit assertions, and regenerate `docs/station-metadata.md` via `scripts/generate_reference.py` so the `de_pegelonline` row reports `w_gauge_zero_value (m)`.

### H1. Annotation schema cleanup and defensive `TRM` handling

- Remove the unused `DE_PEGELONLINE_SERIES_SCHEMA` from `src/rivretrieve/_internal/providers/de_pegelonline/annotations.py` and its unit test from `tests/test_de_pegelonline_annotations.py`.
- Retain `DE_PEGELONLINE_TRM_SCHEMA` (`de_pegelonline.trm`, field `difference` with `Float64` dtype, `AnnotationScope.OBSERVATION`), and update `difference`'s `description` to state explicitly that `difference` is reported in native centimetres (`cm`) while `ObservationResult.data["value"]` is converted to metres (`m`).
- In `parse.py`, handle an absent `"difference"` key defensively on `TRM_WT` (emitting `None` when absent rather than failing the whole response, since no non-empty `TRM_WT` row has ever been observed live). Add a unit test covering `TRM_WT` rows without `"difference"`.

## Outcome 3: Align 764-station scope, repository hygiene, and archive certification

### H3a. Enforce 764 hydrological stations consistently

Drop the 23 non-hydrological-only stations (which publish zero `W`, `Q`, `WT`, `TRM`, or `TRM_WT` timeseries) when deriving `native.parquet` from the archived raw 787-station `stations.json` snapshot. Keeping the raw 787-station JSON intact in `verification-evidence` while filtering at native-table derivation preserves `enforce_catalogue_origins`'s row-parity check between `native.parquet` and `stations.parquet`. Update all counts, coordinate expectations (`711` `EPSG:4326` and `53` `crs="unknown"`), and tests (`README.md`, `docs/providers/de_pegelonline.md`, `#870`, `origins.py`'s `CrsFromCoordinatePresenceConversion` docstring, `tests/test_de_pegelonline_documentation.py`, and `tests/test_de_pegelonline_live_catalogue_figures.py`, retaining `787` only for raw `stations.json` checks if kept) consistently to **764 stations**.

### H3b. Reconcile private terms research with PR #1030

Retain site-wide `DL-DE->Zero-2.0` as PEGELONLINE's published statement. Update `verification-evidence/research/de-pegelonline-source-access.md` to record PR #1030's reading of `/gast/nutzungsbedingungen` (including Section 3 *Urheberrecht* `"sofern nicht anders angegeben"` context and the Step 8 decision to reproduce PEGELONLINE's site-wide statement without claiming independent verification of third-party originators' rights) so the private research record no longer contradicts the shipped provenance and documentation.

### B5. Public repo hygiene and offline catalogue rebuild certification

- **Remove committed evidence artifacts from `RivRetrieve`:** Delete `tests/test_data/de_pegelonline_stations.json`, `tests/test_data/de_pegelonline_terms.html`, and `src/rivretrieve/_internal/providers/de_pegelonline/catalogue/native.parquet` from the public repository.
- **Keep `--logic-only` tests self-contained without deleted fixtures:**
  - Update `tests/test_de_pegelonline_series.py` (which currently reads `tests/test_data/de_pegelonline_stations.json` at import time) to use inline synthetic station/timeseries dicts copied from the attested examples.
  - Update `tests/test_de_pegelonline_catalogue_publication.py` (which currently reads `tests/test_data/de_pegelonline_stations.json` and `de_pegelonline_terms.html` directly without `retained_evidence_root` or archive markers) to either use synthetic payloads (testing the 764-station behavior) or read through `retained_evidence_root` with `@pytest.mark.recorded`/`@pytest.mark.derived` bindings in `verification-evidence/archive/test_bindings.py`.
- **Archive raw inputs in `verification-evidence`:** Intake and publish the genuine raw 787-station `stations.json` corpus (alongside `terms.html` and the 764-station derived `native.parquet`) in `RivRetrieve/verification-evidence` through its archive workflow.
- **Enroll in offline certification and fix provenance parity:**
  - Add `NATIVE_TABLE_ACQUISITION_IDS`, `CATALOGUE_BUILD_DECLARATIONS`, and `CATALOGUE_SUPPORTING_INPUTS` to `src/rivretrieve/_internal/providers/de_pegelonline/origins.py` (matching `nl_rws/origins.py` so `tests/conftest.py::catalogue_build_inputs` works), and update `generate_catalogue.py::main()` to accept `--evidence-root`, `--input-receipt`, `--build-inputs`, and `--out` and emit the full packaged v3 catalogue (all 15 files, matching `nl_rws/generate_catalogue.py`).
  - Add `de_pegelonline` to `test_native_composition_root_rebuilds_committed_artifacts_without_network`, `_adapter()`, and `EXPECTED_CRS_COUNTS` (`53` unknown / `711` `EPSG:4326`) in `tests/test_catalogue_origin_certification.py`, and add `de_pegelonline`'s archive `native.parquet` path to `tests/test_catalogue_descriptor.py::test_native_material_identity_matches_committed_provenance_and_bytes`.
  - Fix `generate_catalogue.py::describe_station_products` sort key to include `facts_id` (alongside `(product_id, namespace, published_id)`) so segment ordering is deterministic.
  - Ensure `origins.py::build_acquisition_provenance` includes `_SERIES_EVIDENCE_FACTS` (`source.station.timeseries_entry`, `source.station.gauge_zero`, `source.station.timeseries_equidistance`) in `build_inputs.inputs[0].facts` alongside the other native-table facts.
  - Bind every `de_pegelonline` `@pytest.mark.recorded`, `@pytest.mark.derived`, and `@pytest.mark.governing` path (including `tests/test_de_pegelonline_live_catalogue_figures.py` and the new recordings) in `verification-evidence/archive/test_bindings.py` so `verify.py --tests` passes with zero unbound paths.
  - Rebuild the packaged v3 catalogue (`format.json` v3, `croissant.json`, Parquets, `provenance.json`) from the archived inputs pinned to the updated `RivRetrieve` and `verification-evidence` revisions (including the `declarations/station_metadata/review.json` revision containing `de_pegelonline`).

### H2. Capture fresh recordings and close verification gaps

- Capture a fresh recording collection in `verification-evidence` using the fixed B3 `Europe/Berlin` request bounds and `fetch_padding=timedelta(0)`, including:
  - Genuine **`m+NN`** stage observations (for example `WALTROP W` or `WASSERBILLIG W`) and **`m+PNP`** stage observations (for example `DIEMELTALSPERRE W` or `EDERTALSPERRE W`), alongside `cm`, `Q`, `WT`, `TRM`, `TRM_WT` (empty if still empty live), and future/expired empty rolling responses.
- Update `tests/test_de_pegelonline_observations.py` and `tests/test_de_pegelonline_documentation.py` so that:
  - Every recorded observation test asserts **timestamps (`time` and `time_zone`) and values together** (following `docs/maintenance/testing.md`), and `test_pegelonline_page_example_matches_recorded_response` stays aligned with the fresh `Q` recording and updated doc example.
  - End-to-end `rr.fetch()` tests verify conversion, clipping, caching, and `de_pegelonline.trm` annotations (`rr.annotations()` / `to_polars(annotations=True)`) across `W` (`cm` scaled `÷ 100`, `m+NN` unscaled, `m+PNP` unscaled), `Q`, `WT`, and `TRM` (`difference` retained in native `cm`).
- Clean up stale docstrings in `tests/test_de_pegelonline_declaration.py` ("not yet built-in"), `generate_catalogue.py` (`source_series.json`), `origins.py` (missing `includeTrmTimeseries=true` in module docstring), and `parse.py` (stale claim that `fetch.py` calls `parse_records` directly).

## Outcome 4: Accurate user documentation and live verification

Update `docs/providers/de_pegelonline.md` following `docs/AGENTS.md` and `docs/maintenance/provider-ports.md` §7:

1. **Retrieval table and frequencies:** Populate the exact `Frequency` column per product from the catalogue's published regular intervals (`W`: `PT1M`, `PT5M`, `PT10M`, `PT15M`; `Q`: `PT10M`, `PT15M`; `WT`: `PT1M`, `PT5M`, `PT15M`, `PT1H`) rather than `Unknown`; explain that `rr.find(..., frequency=...)` filters these regular series while `TRM` and `TRM_WT` remain `Unknown` because they are scheduled readings.
2. **Raw telemetry vs scheduled readings:** Explain that `W`, `Q`, and `WT` publish unchecked raw telemetry (*ungeprüfte Rohdaten*; noting a minority of stations carry edited `longname` labels such as `ABFLUSS` alongside `ABFLUSS_ROHDATEN`), whereas `TRM` and `TRM_WT` are scheduled plausibilized readings (*Terminwerte*, 1–3 fixed local times/day) and `TRM_WT` currently returns empty responses in live checks.
3. **Declared observation annotations (`de_pegelonline.trm`):** Document `de_pegelonline.trm` (`difference`, `Float64`), show how to retrieve it (`rr.annotations(result)` / `result.to_polars(annotations=True)`), and state explicitly that `difference` is in native `cm` while `value` is in `m`.
4. **Time, time zone, and DST:** Add a section explaining `Europe/Berlin` legal time, per-row `+01:00` and `+02:00` offsets, distinct autumn DST fallback hours, and `rr.to_utc()`.
5. **Summary table and elevation explanation:** Set station count to 764, list `elevation` alongside station name and water-body name (matching `docs/station-metadata.md`), and explain clearly what `elevation` represents (gauge-zero altitude *Pegelnullpunkt* in metres above the station's published vertical datum, not ground elevation).
6. **Station identity, coastal gauges, and missingness:** Document `uuid` station IDs (distinct from *Pegelnummer* `number`), stations with null coordinates (`crs="unknown"`), open-sea and lagoon tide gauges (`NORDSEE`, `OSTSEE`, `JADE`, `OSPH`) mapped under `stage`, absent rows (`W`/`Q`/`WT`) vs published `null`s (`TRM`) vs valid `0.0`/negative readings vs failed requests, and `cache="reuse"` for locally accumulating rolling 31-day observations.
7. **Terms, cross-border mirrors, and style:** Reproduce PEGELONLINE's site-wide `DL-DE->Zero-2.0` statement faithfully without claiming independent verification of third-party originators' underlying rights (matching `docs/providers/*.md` conventions), mention the 6 Czech Povodí Labe gauges alongside Rhine and Danube mirrors, remove the em dash on line 116, unify British spelling (`neighbouring`, `licence`, `metres`), and backtick `de_pegelonline`.

Re-run the practical example in `docs/providers/de_pegelonline.md` live against PEGELONLINE REST API v2 and update its date and output. Also refresh and execute the live verification notebook (kept outside `RivRetrieve` — never commit notebooks to `RivRetrieve`; push to `rivretrieve-review-notebooks` if push access is available, otherwise retain in a local review checkout and summarize the live raw-JSON spot-checks on PR #1154).

## Outcome 5: Final verification and merge into `main`

- Run full offline checks (`pytest --logic-only`, `ruff format --check`, `ruff check`, `ty check src`, `scripts/generate_reference.py --check`) and private archive verification (`verify.py --catalogue-inputs` and `verify.py --tests` covering `de_pegelonline`) on the final `port/de-pegelonline` commit.
- Update PR #1154 (convert from draft to ready for review) with a concise summary of all fixes and verification results. If `main` advances before merge, repeat the sync, count updates, and affected verification.
- Merge `port/de-pegelonline` into `main` via PR #1154, verify `origin/main` passes post-merge checks, tick the Germany (`de_pegelonline`) entry in #870 with PR #1154, and complete #1023 (leave #1024 open and untouched).

## Out of scope

- Implementing #1024 (`/gast/download/prepare` undocumented browser download flow).
- Adding new products beyond `W`, `Q`, `WT`, `TRM`, `TRM_WT` or changing station identity away from `uuid`.
- Wiring `DE_PEGELONLINE_SERIES_SCHEMA` (`longname`, `comment_short`, `comment_long`) via per-station lookups.
- Rewriting Step 1–7 visions or altering `docs/maintenance/provider-ports.md`.

## Evidence of success

- `port/de-pegelonline` includes current `origin/main` with clean conflict resolution and accurate built-in provider and country counts.
- On the final `port/de-pegelonline` revision:
  - `uv run pytest --logic-only` passes in full;
  - `uv run ruff format --check`, `uv run ruff check`, and `uv run ty check src` pass;
  - `uv run python scripts/generate_reference.py --check` passes and `docs/assets/coverage-map.png` is regenerated.
- Private archive verification (`verify.py --catalogue-inputs` and `verify.py --tests` for `de_pegelonline`) passes against genuine retained inputs with zero unbound paths, including `test_native_composition_root_rebuilds_committed_artifacts_without_network`, `test_station_metadata_packaging.py`, and all recorded tests (with timestamps and `m+NN`/`m+PNP` recordings). If mandatory private evidence is unavailable, report it as blocked rather than weakening any check.
- Focused tests fail before each fix (`B1`, `B2`, `B3`, `B4`, `H1`) and pass after it.
- `docs/providers/de_pegelonline.md` and `docs/station-metadata.md` match delivered behavior, the documentation example was re-verified live, and the live review notebook was refreshed and executed.
- PR #1154 merges `port/de-pegelonline` into `main` cleanly, `origin/main` passes post-merge checks, #870 is ticked with PR #1154, and #1023 is completed.

## Risks and open facts

- `TRM_WT` returned empty (`[]`) in all live checks so far; defensive handling of absent `"difference"` is a safety guard rather than witnessed schema behavior.
- Because PEGELONLINE REST API v2 serves only a rolling ~31-day window, no CAMELS-DE temporal overlap exists and live spot-checks/notebook outputs expire after ~31 days.
- Updating `RivRetrieve/verification-evidence` (raw `stations.json`, derived 764-station `native.parquet`, `review.json`, fresh recordings, `test_bindings.py`, and reconciled `research/de-pegelonline-source-access.md`) requires write access to the private archive repository.
- If another provider port merges into `main` before PR #1154, repeat the `origin/main` sync, count updates, and affected verification prior to merge.
