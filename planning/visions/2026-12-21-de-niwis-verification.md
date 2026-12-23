# Germany (Nationwide): BfG/LAWA NIWIS (`de_niwis`) — verification

Verify the completed Germany BfG/LAWA NIWIS (`de_niwis`) integration
end-to-end against genuine retained source evidence across **all 15 German
jurisdictions** (`WSV` Federal `DEXX` + 14 *Länder*) and against the external
`E-STREAMS` daily streamflow benchmark, wiring `de_niwis_retrieval` into
`RivRetrieve/verification-evidence` (`main`) and running controlled
`verify.py`, packaging, origin-certification, and benchmark checks on
`port/de-niwis` (never `main`).

Verified completion of the Step 6 work below completes
[#1442](https://github.com/RivRetrieve/RivRetrieve/issues/1442), Step 6 of
[Program #1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 6 of the provider-port guide](../../docs/maintenance/provider-ports.md#6-verification),
[docs/maintenance/testing.md](../../docs/maintenance/testing.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed Steps 1–5 visions on `port/de-niwis`:
- [Step 1: source, scope and access](2026-12-20-de-niwis-source-scope-and-access.md) ([#1437](https://github.com/RivRetrieve/RivRetrieve/issues/1437))
- [Step 2: station catalogue and metadata](2026-12-20-de-niwis-station-catalogue-and-metadata.md) ([#1438](https://github.com/RivRetrieve/RivRetrieve/issues/1438))
- [Step 3: series identity and physical meaning](2026-12-20-de-niwis-series-identity-and-physical-meaning.md) ([#1439](https://github.com/RivRetrieve/RivRetrieve/issues/1439))
- [Step 4: retrieval behavior](2026-12-20-de-niwis-retrieval-behavior.md) ([#1440](https://github.com/RivRetrieve/RivRetrieve/issues/1440))
- [Step 5: provider integration](2026-12-21-de-niwis-provider-integration.md) ([#1441](https://github.com/RivRetrieve/RivRetrieve/issues/1441))

In `RivRetrieve/RivRetrieve`, target **`port/de-niwis`** as the base branch
for all PRs in Steps 1–7 (**never `main`**). In
`RivRetrieve/verification-evidence`, target **`main`** and follow that
repository's archive-intake and `verify.py` conventions. Keep private evidence
recordings, local dataset paths, and benchmark figures inside
`RivRetrieve/verification-evidence`; public PRs and issues carry public-safe
summaries only.

## Why this step matters and scope boundaries

Steps 1–5 delivered the 395-station Format v4 catalogue, admitted
`PhysicalFacts` (`abfluss` in `m³/s` → `m3/s`, `wasserstand` in `cm` → `m`
above `gauge_zero` with 16 verbatim German `hoehensystem` datums),
`ObservationAnnotationTable` (`flag`), 14,000-day inclusive `capped-span`
request planning, columnar Polars `parse.py`, and lazy `LiveStages` wired into
`rr.fetch(...)`. Step 6 proves that the delivered public API matches genuine
source responses across **every German jurisdiction** (avoiding single-region
bias or undetected regional day-boundary/calendar-date shifts), reaches
NIWIS's claimed `1991-01-01` historical depth, agrees with an independent
published hydrological benchmark (`E-STREAMS`), and passes controlled
`verify.py` source certification and distribution checks.

- **In scope for Step 6 (`#1442`):**
  - **Private evidence (`RivRetrieve/verification-evidence` → `main`):**
    - Stratified live `rr.fetch` verification batch across all 15 German
      jurisdictions + earliest `1991-01-01` historical reach + stratified
      `E-STREAMS` comparison captures, archived in a new collection
      **`de_niwis-verification-2026-12-21-v1`** via `archive intake` +
      `archive publish` and registered in `inventory/collections.json`.
    - `E-STREAMS` daily mean discharge comparison report
      (`research/de-niwis-estreams-comparison.md`) and multi-panel hydrograph
      figure (`research/assets/de-niwis-estreams-comparison.png`).
    - Independent retrieval verifier and source-certification cohort:
      `verification/de_niwis/retrieval.py`,
      `tests/source/test_de_niwis_retrieval.py`, plus `de_niwis_retrieval`
      wiring in `archive/test_bindings.py` (using non-colliding targets
      `maintenance/observations/de_niwis/retrieval/retrieval_web` for Step 4
      and `maintenance/observations/de_niwis/retrieval/verification_web` for
      Step 6), `verify.py`, `tests/test_verify.py`, and
      `tests/test_de_niwis_catalogue_evidence.py` (updating `COLLECTIONS` to
      include `de_niwis-retrieval-2026-12-20-v1` and
      `de_niwis-verification-2026-12-21-v1`).
    - Continuing research record update in `research/de-niwis-source-access.md`.
  - **Public repository (`RivRetrieve/RivRetrieve` → `port/de-niwis`, never `main`):**
    - Recorded-replay public tests in `tests/test_de_niwis_recorded.py` marked
      with `@pytest.mark.recorded("maintenance/observations/de_niwis/retrieval")`
      (matching `tests/test_it_bolzano_recorded.py`: skipped under `--logic-only`
      and triggering `verify.py`'s `de_niwis_retrieval` cohort automatically).
    - Controlled `verify.py --catalogue-inputs --reviewed-declaration-sha <SHA>`
      execution covering BOTH `de_niwis` (catalogue) and `de_niwis_retrieval`
      cohorts against the permanent merged `verification-evidence` `main`
      commit.
    - All-provider catalogue rebuild & origin certification
      (`tests/test_catalogue_origin_certification.py`), lazy pushdown
      (`tests/test_catalogue_lazy_pushdown.py`), distribution/packaging
      (`tests/test_packaging_carries_catalogues.py`,
      `tests/test_station_metadata_packaging.py` — adding concise `de_niwis`
      packaged station-metadata spot assertions), discovery benchmark check
      (`tests/benchmarks/catalogue_discovery.py`), and a standalone 13,137-row
      `de_niwis.parse` timing/heap sanity check following
      `tests/benchmarks/live_parsing.py`'s methodology (`de_niwis` is not in
      `live_parsing.py`'s `ALL_WORKLOADS` list).
    - Any defect discovered during verification fixed cleanly on
      `port/de-niwis` (with regression tests) before closing `#1442`.
- **Explicitly deferred to Steps 7–8:**
  - Complete user-facing provider guide (`docs/providers/de_niwis.md`) and
    final `docs/assets/coverage-map.png` refresh belong to Step 7
    ([#1443](https://github.com/RivRetrieve/RivRetrieve/issues/1443)).
  - Final alignment with `main` and manual review/merge into `main` belong to
    Step 8 ([#1444](https://github.com/RivRetrieve/RivRetrieve/issues/1444)).

## Settled Step 6 verification plan

### 1. Stratified `E-STREAMS` observational benchmark comparison (at least 1 gauge per matched federal state)

Use the open `E-STREAMS` daily streamflow dataset (`estreams_gauging_stations.csv`
and `estreams_timeseries_streamflow_v02.csv`, daily mean discharge `m3/s`,
matching RivRetrieve's canonical `m3/s` unit with zero conversion):

- **Exhaustive cohort reconciliation across all 15 NIWIS jurisdictions:**
  - Reconcile all `395` packaged `de_niwis` surface-water gauges against
    `E-STREAMS`'s `2,093` German gauges (`gauge_country == "DE"`), matching by
    station code + coordinate proximity (`<= 5 km`) and checking state-specific
    code formats (including `DETH` and `DEBW` alongside the `229` already
    identified exact matches across `DEBY`, `DENW`, `DESN`, `DEST`, `DERP`,
    `DEXX`, `DEBB`, `DEHE`, `DESH`, `DENI`, `DEBE`).
  - Record exact matched counts per jurisdiction and report any jurisdictions
    absent from `E-STREAMS` (e.g. `DEMV`, `DESL`, or any unmatched state)
    separately — never count unmatched or zero-overlap stations toward the
    compared sample.
- **Reproducible stratified sampling (at least 1 gauge per matched federal state / jurisdiction):**
  - Filter matched gauges to those with `abfluss` available in `de_niwis` and
    non-null `E-STREAMS` observations in the overlapping multi-year comparison
    window (target a finalized 5-year window such as `2012-01-01..2016-12-31`,
    `1,827` calendar days, avoiding post-2017 provisional-data filtering
    artifacts previously observed in `E-STREAMS` for `DE_BY`).
  - Draw reproducibly with a fixed seed (`random.Random(20261221)`), picking
    **at least 1 gauge from every matched German jurisdiction** (yielding one
    gauge per matched federal state / WSV authority, ~11–13 gauges total),
    never selecting or adjusting for agreement.
  - Every gauge counted in the comparison must compare actual numeric
    observations against actual numeric observations on aligned dates (`n > 0`
    overlapping non-null pairs).
- **Live public-API retrieval & quantitative checks (no shifting, filtering, or fitting):**
  - Retrieve every sampled gauge through RivRetrieve's public `rr.find` /
    `rr.pick` / `rr.fetch` API with `receipts=True` (or via a thin
    receipt-capturing transport wrapper bound to `de_niwis.api`'s verified
    `0.5 s` / `max_in_flight=2` policy) so exact HTTP bytes and receipts are
    archived in `de_niwis-verification-2026-12-21-v1`.
  - Compute per-gauge: `rr.fetch` non-null count, `E-STREAMS` non-null count,
    overlapping `n`, exact (`|dQ| == 0.000`), near-exact (`<= 0.01 m3/s`),
    bias, MAE, RMSE, max `|dQ|`, Pearson `r`, **and a lag `-1 / 0 / +1` day
    Pearson `r` alignment check for every federal state** (confirming lag `0`
    strictly dominates lag `±1` across every jurisdiction, ruling out regional
    date-shift or day-boundary bugs).
  - Generate a multi-panel hydrograph figure preserving gaps (no interpolation
    across missing days) saved to
    `RivRetrieve/verification-evidence/research/assets/de-niwis-estreams-comparison.png`,
    and document dataset version, matching rules, sampling seed, metrics,
    lag-0 check, and any genuine discrepancies (e.g. agency rating-curve
    revisions or precision rounding) in
    `RivRetrieve/verification-evidence/research/de-niwis-estreams-comparison.md`.

### 2. Stratified 15-jurisdiction live `rr.fetch` witnesses & earliest `1991-01-01` reach

Archive a bounded live verification batch in
**`de_niwis-verification-2026-12-21-v1`** covering every jurisdiction and
behavioral corner of the delivered integration (using `de_niwis.api`'s verified
`0.5 s` / `max_in_flight=2` pacing):

1. **All 15 German jurisdictions covered live (`DEXX` + all 14 *Länder*):**
   - Ensure every jurisdiction not already fetched in the `E-STREAMS` sample
     (explicitly including `DEMV`, `DESL`, and any other unmatched state) has
     live `rr.fetch` captures archived for both `abfluss` and `wasserstand`
     (where available), and ensure multiple distinct `hoehensystem` vertical
     datums (e.g. `DHHN2016`, `DHHN12`, `NHN`, `NN`, `DHHN92`, `HN`, `SNN76`)
     are witnessed end-to-end with `cm` → `m` (`×0.01`) conversion and intact
     `vertical_reference="gauge_zero"`.
2. **Domain edge-case witnesses via public `rr.fetch`:**
   - **Genuine negative stage (`< 0 cm` → `< 0 m`):** Retrieve a gauge
     verified in Step 3 to hold genuine negative `wasserstand` values (e.g.
     down to `-15.0 cm` → `-0.15 m`) and verify `flag=None` and exact unit
     conversion without falsely masking it as `-777.0`.
   - **All three `-777.0` sentinel `flag` labels (`Fehlwert`, `BfGAdded`,
     `BfGUnplausibel`):** Retrieve genuine windows witnessing all three flags,
     confirming `-777.0` is masked from `result.data`, preserved with
     `measured=False` in `rr.annotations(result, schema="de_niwis.daily_observations")`,
     and absent from `result.to_polars(annotations=True)` measured rows;
     include at least one all-sentinel span verifying `OutcomeStatus.EMPTY`
     with preserved `flag` annotations.
   - **Dotted Mecklenburg-Vorpommern station ID (`DESM_DEMV04803.5`):** Live
     `rr.fetch` witness confirming URL encoding, parsing, and `cc by-sa 3.0`
     metadata parity.
3. **Earliest-available historical reach (`1991-01-01` depth):**
   - Test genuine multi-year retrieval near NIWIS's claimed `1991-01-01` floor
     (`1991-01-01..1995-12-31`, `1,826` calendar days including leap year
     `1992`) for at least 3 long-running gauges spanning distinct authorities
     (federal WSV `DEXX` + at least 2 distinct *Länder*, covering both
     `abfluss` and `wasserstand`), verifying non-null numeric observations back
     to `1991-01-01` and retrying if any transient cold-query error occurs.

### 3. Controlled source certification (`RivRetrieve/verification-evidence` → `main`)

- Publish `de_niwis-verification-2026-12-21-v1` via `archive intake` +
  `archive publish`, register in `inventory/collections.json` (`collections` +
  `collection_providers`), and confirm `archive validate` plus independent
  `archive fetch` byte-for-byte parity across 100% of members.
- Add `verification/de_niwis/retrieval.py` (independent receipt/SHA-256/host
  verifier and JSON observation payload auditor) and
  `tests/source/test_de_niwis_retrieval.py` marked with
  `@pytest.mark.governing("maintenance/observations/de_niwis/retrieval")`
  certifying:
  - SHA-256, byte size, host allowlist (`niwis-online.de`), and HTTP status
    across 100% of staged Step 4 (`de_niwis-retrieval-2026-12-20-v1`, 15
    captures) and Step 6 (`de_niwis-verification-2026-12-21-v1`) captures;
  - Independent payload audits (strict descending dates, 5-key schema, uniform
    `einheit`, `-777.0`/`flag` invariants, `1991-01-01` floor);
  - Offline end-to-end public API replays (`rr.find`, `rr.pick`, `rr.fetch`,
    `rr.annotations`, `to_polars(annotations=True)`, `rr.to_utc` refusal on
    `time_zone="unknown"`, `cache="reuse"` returning identical frames with
    zero HTTP calls, `OutcomeStatus.EMPTY` on all-sentinel windows,
    `OutcomeStatus.UNRESOLVED` on `HTTP 200 []` and lagging tails, and
    `OutcomeStatus.FAILED` on `HTTP 400`/`500` without poisoning cache).
- Wire `de_niwis_retrieval` across all four private-repo test/verification hooks:
  - `archive/test_bindings.py`: add two `TestBinding` entries with
    `requirement="maintenance/observations/de_niwis/retrieval"`, `source="web"`,
    and non-colliding target subdirectories:
    - `de_niwis-retrieval-2026-12-20-v1` → `maintenance/observations/de_niwis/retrieval/retrieval_web`
    - `de_niwis-verification-2026-12-21-v1` → `maintenance/observations/de_niwis/retrieval/verification_web`
  - `verify.py`: add `"de_niwis_retrieval": ("de_niwis", ("test_de_niwis_retrieval.py",))`
    to `PRIVATE_TESTS` AND add the matching
    `if "maintenance/observations/de_niwis/retrieval" in public_requirements: private_cohorts.add("de_niwis_retrieval")`
    branch.
  - `tests/test_verify.py`: update the expected `set(verify.PRIVATE_TESTS)`
    assertion and add `de_niwis_retrieval` to
    `test_private_source_cohorts_do_not_invent_governing_prerequisites`.
  - `tests/test_de_niwis_catalogue_evidence.py`: update `COLLECTIONS` to
    include `de_niwis-retrieval-2026-12-20-v1` and
    `de_niwis-verification-2026-12-21-v1` (matching
    `test_de_rlp_catalogue_evidence.py` / `test_is_imo_catalogue_evidence.py`).
- Extend `research/de-niwis-source-access.md` with a dated Step 6 section
  linking `research/de-niwis-estreams-comparison.md` and summarizing completed
  checks, archived collection metadata, and remaining caveats.

### 4. Public repo verification & checks (`RivRetrieve/RivRetrieve` → `port/de-niwis`, never `main`)

- Add `tests/test_de_niwis_recorded.py` marked with
  `@pytest.mark.recorded("maintenance/observations/de_niwis/retrieval")`
  (matching `tests/test_it_bolzano_recorded.py`: skipped under `--logic-only`,
  replaying genuine staged captures through `ReplayTransport` + `rr.fetch` +
  `rr.annotations` + `rr.to_utc` refusal + `cache="reuse"` and triggering
  `verify.py`'s `de_niwis_retrieval` cohort).
- Add concise `de_niwis` packaged station-metadata spot assertions (e.g.
  `DESM_DERP2375010200` and dotted `DESM_DEMV04803.5` verifying core
  `elevation_m`, `elevation_datum`, `drainage_area_km2`, `crs="unknown"`, and
  extra `lizenz`/`landcode`) to `tests/test_station_metadata_packaging.py`,
  and add any regression tests or fixes warranted by Step 6 findings.
- Run and record outcomes for:
  1. Controlled `verify.py --catalogue-inputs --reviewed-declaration-sha <SHA>`
     against the permanent merged `verification-evidence` `main` SHA selecting
     `tests/test_catalogue_origin_certification.py` (`-k de_niwis` or full
     file) AND `tests/test_de_niwis_recorded.py` — ensuring `verify.py`
     actually stages and executes BOTH `de_niwis` (catalogue) and
     `de_niwis_retrieval` private cohorts alongside the public recorded and
     certification tests (removing temporary `verify_*` scratch directories
     immediately after inspecting logs to preserve disk space).
  2. Public contract and packaging suites (`--logic-only`):
     - `tests/test_de_niwis_*.py`
     - `tests/test_catalogue_origin_certification.py`
     - `tests/test_catalogue_lazy_pushdown.py`
     - `tests/test_packaging_carries_catalogues.py`
     - `tests/test_station_metadata_packaging.py`
     - `tests/test_provider_architecture_contracts.py`
     - `tests/test_provider_declaration.py`
     - `tests/test_provider_service_policies.py`
     - `tests/test_coverage_map.py`, `tests/test_documentation.py`,
       `tests/test_reference_contracts.py`
  3. Performance sanity checks:
     - `tests/benchmarks/catalogue_discovery.py` (confirming cold-process
       discovery latency/memory remain healthy with `de_niwis` live);
     - Standalone timed columnar parsing sanity check for `de_niwis.parse` on
       a realistic 13,137-row full-history NIWIS JSON payload following
       `tests/benchmarks/live_parsing.py`'s median wall-clock and `tracemalloc`
       peak-heap methodology (without modifying `live_parsing.py`'s
       `ALL_WORKLOADS`).
  4. `uv run ruff check`, `uv run ty check`,
     `scripts/generate_reference.py --check`, and
     `docs/scripts/metadata_fields.py --check`.

## Acceptance and reconciliation

1. **`RivRetrieve/verification-evidence` PR → `main`:**
   - Independent review approved, `archive validate` + `pytest` green, merged
     to `main` (`closingIssuesReferences: []`).
2. **`RivRetrieve/RivRetrieve` PR → `port/de-niwis` (never `main`)** (if any
   public test/code changes are needed, such as `test_station_metadata_packaging.py`
   assertions or verification-discovered fixes):
   - Independent review approved, CI Lockfile check green, controlled
     `verify.py` green against the permanent merged `verification-evidence`
     `main` SHA, merged to `port/de-niwis` (`closingIssuesReferences: []`).
3. **Issue reconciliation & cleanup:**
   - Comment on `#1442` with a public-safe account of all completed checks,
     stratified 15-jurisdiction results, `E-STREAMS` comparison summary
     (without leaking private local paths), controlled `verify.py` commit SHAs,
     and remaining caveats, then close `#1442` as `completed`.
   - Update `#870` `de_niwis` progress note (`Step 6 #1442 complete; next Step
     7 #1443`), keeping `- [ ] 🚧` unticked until Step 8 merges into `main`.
   - Remove disposable Step 6 worktrees and temporary `verify_*`/`fetched`/
     `prepared` scratch directories.
