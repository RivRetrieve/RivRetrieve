# Vision: Bulgaria NIMH (`bg_nimh`) engine sync, pre-review fixes, and archive intake

- **Issue:** [#1072](https://github.com/RivRetrieve/RivRetrieve/issues/1072) (Step 8 final review)
- **Coordination:** [#882](https://github.com/RivRetrieve/RivRetrieve/issues/882), tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
- **Existing PRs:** [RivRetrieve#1169](https://github.com/RivRetrieve/RivRetrieve/pull/1169) (`port/bg-nimh -> main`), [verification-evidence#199](https://github.com/RivRetrieve/verification-evidence/pull/199) (`port/bg-nimh -> main`)
- **Target branches:**
  - Archive intake, declarations, verifiers, and updated research record: `RivRetrieve/verification-evidence` `main` (landed before final catalogue rebuild and Thiago's review)
  - Provider alignment, runtime/catalogue fixes, tests, and documentation: `RivRetrieve` `port/bg-nimh` (keeping PR #1169 updated, conflict-free, and green)
- **Port preparation lead:** Nicolas Lazaro (`@CooperBigFoot`)
- **Step 8 reviewer and final merger:** Thiago Nascimento (`@thiagovmdon`)
- **Completes #1072:** **no**. This vision prepares `port/bg-nimh` (PR #1169) and `verification-evidence` `main` to merge-ready quality and posts a handoff summary on #1072. Do **not** merge `port/bg-nimh` into `main` or tick #870; Thiago performs manual Step 8 checks and finalizes the merge.

## Why this work exists

Steps 1–7 ([#1065](https://github.com/RivRetrieve/RivRetrieve/issues/1065)–[#1071](https://github.com/RivRetrieve/RivRetrieve/issues/1071)) are closed on `port/bg-nimh` (`7895c82c`, branched from `9dcf7ccf`). The branch already meets several current core-engine requirements: lazy `LiveStages(stages_loader=_load_stages)` in `declaration.py` with no legacy `fetch` attribute on `_Stages`, `BgNimhRequestPlanner` coalescing co-requested stations and products into one daily CSV request per calendar day (`interpret_group=parse_group` when `len(consumers) > 1`), `PublisherServicePolicy` (`bg_nimh.opendata`), columnar v3 catalogue tables, zero residual Latin homoglyphs in `station_metadata.parquet`, and zero shared-engine diffs (only provider manifest/origin/artifact registrations).

A pre-review audit on `7895c82c` identified four sets of blockers preventing `port/bg-nimh` from being ready for Thiago's manual review:

1. **Branch drift and missing repo-wide enrollments:** `origin/main` (`1dcb088f` at authoring time) is ahead with `ie_opw` (#1148), `be_wal` (#1149), `nl_rws` (#1162), store path canonicalization (#1163), single-pass manifest inspection (#1164), and Kelvin/affine conversion (#1166). PR #1169 currently has 12 merge conflicts, and `bg_nimh` is not yet enrolled in `test_catalogue_origin_certification.py` or several shared catalogue/recorded suites, nor have `docs/_generated/reference-tables.md`, `docs/assets/coverage-map.png`, or `docs/catalogue-provenance.md` been updated.
2. **Missing `verification-evidence` archive intake and invalid catalogue provenance:** `RivRetrieve/verification-evidence` PR #199 (`031bd89e`) contains only `research/bg-nimh-source-access.md` — no retained originals, no archive collection/release, no `declarations/bg_nimh/catalogue.json` or `selection.json`, and no verifiers. Meanwhile, `bg_nimh/catalogue/provenance.json` pins a nonexistent collection (`bg_nimh-catalogue-2026-11-25-v1`), nonexistent `declarations/bg_nimh/catalogue.json` at `031bd89e`, and stale RivRetrieve commit `fd2f7f05` (while `origins.py` references `maintenance/catalogue/bg_nimh/official/selection.json`).
3. **Non-verbatim `license` and `citation` statements in catalogue provenance:** `provenance.json` marks authored English summaries (including `"Stage values converted by RivRetrieve from native centimetres (cm) to metres (m)."`) as `SourceStatement.exact_text` with `verification_status="verified_public_recording"` attributed to NIMH's Bulgarian `consent.js`. Neither string appears verbatim in `consent.js` (follow-up policy issue: [#1172](https://github.com/RivRetrieve/RivRetrieve/issues/1172)).
4. **Runtime parsing, testing, and documentation defects:**
   - `_decode_daily_csv` in `bg_nimh/parse.py` parses `H`, `Q`, and `dH` for all 68 stations up front, so a single malformed cell in an unrequested station row (or in `Q` when only `H` is requested) fails every requested station and product on that day.
   - `bg_nimh/generate_catalogue.py` lacks the standard offline rebuild `main()` CLI (`--evidence-root`, `--selection`, `--input-receipt`, `--native-only`, `--build-inputs`, `--out`).
   - `tests/test_bg_nimh_provider.py` lacks end-to-end `rr.fetch(...)` integration tests (conversion, clipping, `cache="reuse"`, annotations, 404 warnings) and genuine retained-response replay tests.
   - `docs/providers/bg_nimh.md` misstates `HTTP 404` behavior (implying silent empty results rather than `source.http_not_found` warnings + `OutcomeStatus.FAILED`), omits `## Sources` and `rr.policy("bg_nimh")` pacing notes, and uses em dashes against `docs/AGENTS.md`.

## Outcome 1: Sync `port/bg-nimh` with `origin/main` and enroll repo-wide contracts

Bring `port/bg-nimh` up to date with the latest `origin/main` (combining `bg_nimh` with all providers and core changes landed on `main`; never drop either side). Compute provider and country counts against `main` at sync time, since other ports (such as `it_arpae` or `de_pegelonline`) may merge before this work runs.

Update and verify all repo-wide registrations, counts, tests, and generated assets:

- Resolve conflicts in `README.md`, `docs/scripts/coverage_map.py` (`BGR` in `PROVIDER_COUNTRY`, removed from `RESEARCHED_COUNTRY`), `docs/station-metadata.md`, `src/rivretrieve/_internal/catalogue_origins.py`, `src/rivretrieve/_internal/catalogues/artifact.py`, `src/rivretrieve/_internal/provider_manifest.py`, `tests/test_catalogue_lazy_pushdown.py` (including `test_all_<n>_packaged_catalogues_v3_and_terms_parity` and directory count), `tests/test_discovery.py`, `tests/test_internal_catalogue_origins.py`, `tests/test_package.py`, `tests/test_packaging_carries_catalogues.py`, and `tests/test_station_metadata_packaging.py`.
- Enroll `bg_nimh` in the missing shared contract and recorded suites:
  - `tests/test_catalogue_origin_certification.py` (note `bg_nimh`'s `CatalogueSources` / `build_catalogue` uses `station_metadata=sources.station_metadata` with no `associations`, like `cl_dga`, plus `selection_path="maintenance/catalogue/bg_nimh/official/selection.json"`)
  - `tests/test_catalogue_descriptor.py`
  - `tests/test_catalogue_evidence.py` (enroll `bg_nimh` as a selected-original provider in `test_catalogue_evidence.py` rather than relying on `tests/_provenance.py` historical projection shims)
  - `tests/test_catalogue_source_series.py`
  - `tests/test_provider_service_policies.py` (update covered-provider count assertion)
  - `tests/test_station_metadata.py` (map `"bg_nimh"` to `"maintenance/catalogue/bg_nimh/official/selection.json"`)
  - `tests/test_public_representative_source_series.py`
- Update provider/country counts in `README.md` and both spelled-out count locations in `docs/catalogue-provenance.md` (which include deferred `za_dws`).
- Regenerate `docs/_generated/reference-tables.md` (`uv run python scripts/generate_reference.py`, verified with `--check`) and `docs/assets/coverage-map.png`.

## Outcome 2: Fresh `verification-evidence` archive intake, verbatim terms, and certified v3 catalogue rebuild

Land the complete `bg_nimh` archive intake on `RivRetrieve/verification-evidence` `main` (updating and merging or superseding PR #199) **before** rebuilding the packaged catalogue on `port/bg-nimh` and handing off to Thiago:

1. **Fresh acquisition and archive publication (`verification-evidence` `main`):**
   - Acquire fresh copies of all official public sources with full HTTP receipts (URL, UTC timestamp, status, content type, `Last-Modified`, byte size, SHA-256):
     - `Registar_XMC_NIMH_2025.pdf` (`https://hydro.bg/bg/data/Registar_XMC_NIMH_2025.pdf`)
     - `rekiDataConstB.txt` (`https://info.meteo.bg/openData/static/rekiDataConstB.txt`)
     - `consent.js` (`https://info.meteo.bg/openData/js/consent.js`)
     - `tablRekiB2017.html` (`https://hydro.bg/bg/t1.php?ime=&gr=data/&gn=tablRekiB2017`)
     - Genuine multi-day `WEB_stations_HYDRO{YYYYMMDD}.csv` recordings exercising normal readings, negative stage (`51880`), diversion canal blank `condition1` (`51371`/`71801`), and unmeasured `n.a.` rows, plus a retention-boundary `404` vs `200` pair for recorded replay tests
     - Fresh ICPDR `DanubeHIS` (`https://www.danubehis.org/results/BG{ID}_HYDRO`) verification witnesses for overlapping gauges (`16850`, `18850`, `21800`, `22800`, `23850`, `31830`, checking `H` and `Q` where published)
     - Materialized `native.parquet` verified identical to `station_native_table(...)` from the retained PDF and `rekiDataConstB.txt`.
   - Publish the archive collection(s), add `declarations/bg_nimh/catalogue.json` (and align `origins.py` `CATALOGUE_BUILD_DECLARATIONS` and `generate_catalogue.py` selection path consistently), add `verification/bg_nimh/` verifiers and source/catalogue evidence tests matching `be_wal`/`ie_opw`/`nl_rws`, and update `research/bg-nimh-source-access.md` with the fresh receipts and verification record.
2. **Verbatim Bulgarian terms in provenance and `provider.json`:**
   - Read the freshly retained `consent.js` and record **only** exact verbatim Bulgarian source text in `SourceStatement.exact_text` (`verification_status="verified_public_recording"`). Never store translated, summarized, or RivRetrieve-authored text in `exact_text`.
   - Derive `provider.json` `license` and `citation` from `provenance` / `verified_source_terms` rather than hardcoding English constants in `generate_catalogue.py` or unconditionally requiring `"source.provider.license"` / `"source.provider.citation"` in `origins.py` (compare `be_wal/origins.py`): leave `license` as `None` (since NIMH states custom Bulgarian PSI Open Data Terms rather than a short SPDX licence name), record verbatim Bulgarian clause(s) as `kind="terms"`, and populate `citation` only if `consent.js` contains a clean standalone verbatim Bulgarian attribution statement (otherwise leave `provider.json` `citation` as `None`). Update `tests/test_package.py` expected terms to match.
   - Keep the practical English explanation of NIMH Open Data Terms, mandatory attribution, `cm -> m` transformation notice, and suggested citation in `docs/providers/bg_nimh.md`.
3. **Content-identified `facts_id`, offline rebuild CLI, and certified rebuild:**
   - Align `bg_nimh/series.py::physical_facts()` (and `generate_catalogue.py`) with the shared content-identified `facts_id` contract (`stable_id(facts.model_dump_json(exclude={"facts_id"}))`, checked by `tests/test_catalogue_source_series.py`) so runtime `physical_facts(...)` and packaged `physical_facts.parquet` / `source_series.parquet` share identical IDs.
   - Add the standard `main()` / `__main__` offline rebuild CLI to `src/rivretrieve/_internal/providers/bg_nimh/generate_catalogue.py` (`--evidence-root`, `--selection`, `--input-receipt`, `--native-only`, `--build-inputs`, `--out`, rejecting existing paths or outputs inside source checkouts or retained inputs, following `be_wal`/`ie_opw`).
   - Rebuild `src/rivretrieve/_internal/providers/bg_nimh/catalogue/` offline via `verify.py --catalogue-inputs` against explicitly reviewed `RivRetrieve` and `verification-evidence` `main` SHAs, and commit the certified v3 artifacts (`format.json`, `provider.json`, Parquets, `provenance.json`, `provenance_*.parquet`, `croissant.json`, `station_metadata.parquet`).

## Outcome 3: Runtime fixes and service policy alignment

1. **Per-station and per-product CSV error isolation (`bg_nimh/parse.py`):**
   - Keep file-level structural validation strict: invalid UTF-8, empty body, header mismatch against `("N", "H", "Q", "dH", "condition1", "condition2")`, wrong column count on any row, blank station code `N`, or duplicate station code `N` still fail every requested pair for that day with `source.unsupported_structure` and `OutcomeStatus.FAILED`.
   - Defer cell value parsing (`H`, `Q`, `dH`) to only the requested `(station, product)` pairs:
     - Malformed cells in **unrequested** station rows must not affect requested stations.
     - At a requested station, `H` and `Q` parse independently (a malformed `Q` fails only `discharge_daily_instantaneous` while `stage_daily_instantaneous` succeeds, and vice versa).
     - A malformed `dH` annotation on a requested station fails that station's affected requested pair(s) with `source.unsupported_structure` rather than silently dropping the annotation or failing unrelated stations.
2. **Keep `HTTP 404` engine semantics (`bg_nimh/fetch.py`):**
   - Retain `_DAILY_CSV_RESPONSE_MEANINGS = {404: SourceResponseMeaning.NO_OBSERVATIONS}` without intercepting `404` into `OutcomeStatus.EMPTY`. In the shared driver, in-window `404` days emit `warning` `source.http_not_found` and `OutcomeStatus.FAILED` while independent `200` days succeed, `on_issue="raise"` raises, and `cache="reuse"` does not permanently cache an ungenerated morning file as empty.
3. **Core-engine request pacing (`bg_nimh/declaration.py`):**
   - Keep `fetch.py` completely unthrottled so the shared `RequestScheduler` and `QuotaCoordinator` handle all pacing.
   - Update `_NIMH_OPENDATA_POLICY` in `bg_nimh/declaration.py` to `OperatingRecommendation(minimum_interval_seconds=0.25, max_in_flight=2, ...)` with zero hard restrictions (`quotas=()`, `min_interval_restriction=None`, `max_in_flight_restriction=None`) and a clear note that NIMH publishes no numeric rate limit and callers can adjust pacing via `RequestPolicy` / `ServicePolicyOverride` / `RIVRETRIEVE_MAX_IN_FLIGHT`.

## Outcome 4: Tests and accurate user documentation

1. **Focused unit, integration, and recorded replay tests (test-first):**
   - Add end-to-end `rr.fetch(...)` integration tests covering:
     - `cm -> m` stage conversion, negative stage preservation (`51880`), `08:00 Europe/Sofia` timestamps, and `ClippingAxis.SOURCE_TIMESTAMP` clipping;
     - cross-station and cross-product coalescing (1 HTTP GET per calendar day);
     - `result.to_polars(annotations=True)` (including unmeasured `n.a.` rows retained with `measured=False`) and `rr.series(result, annotations=True)` (`provisional_rating_curve`, `sediment_unreliable_flag`);
     - `HTTP 404` mixed with `HTTP 200` days (`source.http_not_found` warning + `OutcomeStatus.FAILED` for the `404` day, healthy data for `200` days, `on_issue="raise"` behavior, and `cache="reuse"` re-requesting a previously `404` day rather than caching it as empty);
     - CSV error isolation (malformed unrequested station ignored; malformed `Q` isolated from `H` at the same station; malformed `dH` isolated to the requested station; file-level header/column/duplicate-ID errors failing all requested pairs);
     - exact `series_id` and `facts_id` parity between runtime `source_series(...)` / `physical_facts(...)` and packaged `source_series.parquet` / `physical_facts.parquet`.
   - Add `-m recorded` replay tests exercising genuine retained NIMH daily CSVs (including enrollment in `tests/test_public_representative_source_series.py`).
2. **User documentation (`docs/providers/bg_nimh.md`):**
   - Correct the `HTTP 404` explanation so it accurately describes `source.http_not_found` warnings and `OutcomeStatus.FAILED` for expired or pre-publication days alongside successful days (and why `cache="reuse"` does not cache missing `404` days as empty).
   - Keep the clear English summary of NIMH Open Data Terms (`consent.js`), mandatory attribution, `cm -> m` transformation notice, and suggested citation, noting that verbatim Bulgarian terms are recorded in `rr.provenance("bg_nimh")`.
   - Add the standard request-pacing note referencing `rr.policy("bg_nimh")` (`0.25 s`, `max_in_flight=2`, caller-adjustable via `RequestPolicy`).
   - Add a `## Sources` section matching recent provider pages (`nl_rws.md`, `be_wal.md`, `ie_opw.md`).
   - Remove em dashes (`—`) and check all prose against `docs/AGENTS.md`.
   - Re-run the `16850` practical example live after code changes and update its dates and output if changed.

## Outcome 5: Clean `port/bg-nimh` branch and handoff on #1072 (no merge to `main`)

Land all `RivRetrieve` changes onto `port/bg-nimh` via a reviewable PR targeting `port/bg-nimh` so PR #1169 (`port/bg-nimh -> main`) is conflict-free and green on CI. Then post a concise handoff summary on [#1072](https://github.com/RivRetrieve/RivRetrieve/issues/1072) for Thiago (`@thiagovmdon`) covering completed alignment/fixes/verification and explicitly flagging these settled Step 1–3 items for his Step 8 judgment:

1. `sediment_unreliable_flag` is hardcoded to station `51880` from the retained `hydro.bg` `**` footnote snapshot rather than carried in the daily CSV.
2. `EPSG:4326` horizontal CRS is adopted from statutory Bulgarian BGS2005 equivalence and 6-station ICPDR `DanubeHIS` coordinate checks.
3. `vertical_reference="gauge_zero"` (with `vertical_datum=SOURCE_SILENT`) is backed by `hydro.bg` staff-gauge semantics.
4. `bulk_observations` wording in `provider.json` (retained from Frederik's Step 2/5 work; confirm whether preferred as-is or `"none"`).
5. Confirmation that `RivRetrieve/verification-evidence` `main` holds the certified collections/verifiers and that `port/bg-nimh` (PR #1169) awaits Thiago's manual verification, merge approval, and `#870` tracker update.

## Scope boundaries and explicit exclusions

- **Merging `port/bg-nimh` into `main` or ticking #870:** Excluded; Thiago executes final manual checks and merge.
- **Bulgaria Danube (`bg_appd`, #886):** Excluded; separate agency and port.
- **Provider ports guide updates (#1172):** Excluded from this branch; tracked separately in [#1172](https://github.com/RivRetrieve/RivRetrieve/issues/1172).
- **Settled Steps 1–3 hydrological scope:** Do not alter the two products (`discharge_daily_instantaneous`, `stage_daily_instantaneous`), 68 operational stations (66 natural rivers + 2 diversion canals `51371`, `71801`), `08:00 Europe/Sofia` instantaneous semantics (`P1D`, `label_time="08:00"`, `ClippingAxis.SOURCE_TIMESTAMP`), `cm -> m` conversion preserving negative stages, or the declared `bg_nimh.daily_csv` and `bg_nimh.series` annotation schemas.

## Evidence of success

- `RivRetrieve/verification-evidence` `main` contains the fresh retained `bg_nimh` catalogue and observation collections, `declarations/bg_nimh/catalogue.json`, verifiers, source tests, and updated `research/bg-nimh-source-access.md` (with PR #199 merged or superseded).
- `port/bg-nimh` contains current `origin/main` with zero conflicts on PR #1169 and zero core-engine diffs.
- On `port/bg-nimh`:
  - `uv run --frozen pytest --logic-only` passes in full (including all new `bg_nimh` integration/isolation tests and updated repo-wide suites);
  - `uv run --frozen ruff format --check`, `uv run --frozen ruff check`, and `uv run --frozen ty check src` pass with zero diagnostics;
  - `uv run --frozen python scripts/generate_reference.py --check` passes and `docs/assets/coverage-map.png` is regenerated;
  - `verify.py --catalogue-inputs` and `verify.py` in `RivRetrieve/verification-evidence` pass against explicitly reviewed `RivRetrieve` and `verification-evidence` SHAs (covering `test_catalogue_origin_certification.py`, `test_catalogue_descriptor.py`, `test_public_representative_source_series.py`, and recorded `bg_nimh` replay tests);
  - `docs/providers/bg_nimh.md` live example is verified against NIMH.
- [#1072](https://github.com/RivRetrieve/RivRetrieve/issues/1072) carries the handoff summary for Thiago, remains open, PR #1169 remains unmerged, and `#870` remains unticked.

## Open to implementation and risks

- **Open to implementation:** Exact archive collection naming/split in `verification-evidence`, exact test module layout (`test_bg_nimh_*.py`), whether `consent.js` contains a clean standalone verbatim Bulgarian `citation` clause or leaves `provider.json` `citation` as `None`, and whether `provider.json` `bulk_observations` stays descriptive or aligns to `"none"`.
- **Risks:**
  - Other open ports (such as `it_arpae` or `de_pegelonline`) may merge into `main` while this work is in progress, requiring another sync and count refresh before handoff.
  - Because NIMH retains only the current calendar month plus three prior months (~90–122 days) on a monthly purge boundary, fresh observation recordings and live example dates must be chosen inside the currently served window (note month rollover from November to December purges August files).
