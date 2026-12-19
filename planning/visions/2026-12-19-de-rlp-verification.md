# Germany (Rhineland-Palatinate) LfU RLP Wasserportal (`de_rlp`) — Step 6: Verification

- **Effort issue:** [RivRetrieve/RivRetrieve#1357](https://github.com/RivRetrieve/RivRetrieve/issues/1357) — **implementing and verifying this vision completes `#1357`**.
- **Parent Program:** [RivRetrieve/RivRetrieve#1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302) (do **not** close `#1302` or modify its assignee).
- **Target branches:** **`port/de-rlp`** (**never `main`**) for `RivRetrieve/RivRetrieve`, and **`main`** for `RivRetrieve/verification-evidence`.
- **Workflow references:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#6-verification), [`docs/maintenance/testing.md`](../../docs/maintenance/testing.md), and [`docs/maintenance/evidence.md`](../../docs/maintenance/evidence.md) (Step 6 of 8; Step 8 `#1359` remains the manual-review stop gate).

---

## 1. Desired Outcome and Why It Matters

Establish independent, reproducible verification evidence that the integrated `de_rlp` provider on `port/de-rlp` (`7b28615e`) behaves accurately end-to-end across its admitted scope (`PTM_Q`, `PTM_W`, `P15_Q`, `P15_W`) without introducing new features or silent semantic promotions:

1. Genuine live end-to-end retrieval through RivRetrieve's public `rr.find()` / `rr.pick()` / `rr.fetch(..., cache="reuse")` API works cleanly across a reproducible 10-gauge stratified sample (covering all 4 products, both active stage `vertical_datum` states `DHHN2016` and `SOURCE_SILENT`, actual rolling reach boundaries, negative stage, explicit `P15` nulls, `HTTP 404` non-caching, `rr.to_utc()` refusal, and 0-HTTP cache reuse), with the 4 zero-product `DHHN92` catalogue gauges verified offline via `rr.find()`/`rr.series()`/`rr.metadata()` (and an optional live `404` check).
2. Formal static-benchmark absence (`CAMELS-DE`, `E-STREAMS`, `GRDC`/`Caravan-GRDC`, `LamaH-CE` have `0` overlapping dates with REST v01's rolling buffer) is documented transparently alongside two live sanity cross-checks (paired `https://hochwasser.rlp.de/api/v1/index` comparison and internal `PTM` vs `P15` daily-mean consistency) archived with figure(s) and retained HTTP captures in `RivRetrieve/verification-evidence`.
3. Public recorded-replay coverage (`tests/test_de_rlp_recorded_public.py`), all-provider offline catalogue rebuild (`tests/test_catalogue_origin_certification.py`), wheel/sdist packaging and isolation checks, cold-process discovery latency/memory (`tests/benchmarks/catalogue_discovery.py`), and controlled `verify.py` certification all pass cleanly on `port/de-rlp`.

---

## 2. Established Baseline from Steps 1–5

Steps 1–5 are merged on `port/de-rlp` (`7b28615e`) and `RivRetrieve/verification-evidence` (`main`, `f65eb8c`):

- **Prior visions:**
  - Step 1 (`#1352`): [`2026-12-18-de-rlp-source-scope-and-access.md`](./2026-12-18-de-rlp-source-scope-and-access.md)
  - Step 2 (`#1353`): [`2026-12-18-de-rlp-station-catalogue-and-metadata.md`](./2026-12-18-de-rlp-station-catalogue-and-metadata.md)
  - Step 3 (`#1354`): [`2026-12-18-de-rlp-series-identity-and-physical-meaning.md`](./2026-12-18-de-rlp-series-identity-and-physical-meaning.md)
  - Step 4 (`#1355`): [`2026-12-19-de-rlp-retrieval-behavior.md`](./2026-12-19-de-rlp-retrieval-behavior.md)
  - Step 5 (`#1356`): [`2026-12-19-de-rlp-provider-integration.md`](./2026-12-19-de-rlp-provider-integration.md)
- **Live provider state on `port/de-rlp` (`7b28615e`):**
  - `declaration.py`: lazy `LiveStages(stages_loader=_load_stages)`, `_RESTDIENSTE_POLICY` (`service_id="de_rlp.restdienste"`, `operations=("observations", "catalogue_capture")`, `minimum_interval_seconds=1.0`, `max_in_flight=1`, `timeout_seconds=60.0`).
  - Certified format-v3 `catalogue/`: `138` gauges, `4` admitted products (`PTM_Q`, `PTM_W`, `P15_Q`, `P15_W`), `552` `station_products` rows (`501` `available`, `51` `unknown`, `0` `unavailable`), all `552` series `admission="supported"` (`m³/s` → `m3/s` `1.0`, `cm` → `m` `0.01`, `time_zone`/`day_definition`/`temporal_support`/`timestamp_anchor` = `SOURCE_SILENT`, `P15` `statistic` = `SOURCE_SILENT`, per-station stage `vertical_datum`: `128` `DHHN2016`, `4` `DHHN92`, `6` `SOURCE_SILENT`).
  - Already enrolled in `tests/test_catalogue_origin_certification.py` (offline rebuild + verbatim `exact_text` parity), `tests/test_packaging_carries_catalogues.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_boundary_probe_harness.py`, `tests/test_provider_service_policies.py`, and synthetic public API suite `tests/test_de_rlp_public.py`.
- **Published private archive collections (`RivRetrieve/verification-evidence` `main` at `f65eb8c`):**
  - `de_rlp-access-2026-12-18-v1`, `de_rlp-catalogue-2026-12-18-v1`, `de_rlp-catalogue-native-2026-12-18-v1`, `de_rlp-series-meaning-2026-12-18-v1`, and `de_rlp-retrieval-2026-12-19-v1` (release `488986815`, 13 acquisitions / 26 members), bound in `archive/test_bindings.py` and wired into `verify.py` (`de_rlp`, `de_rlp_retrieval`).

---

## 3. Settled Step 6 Verification Scope

### 3.1 Formal Static-Benchmark Absence (`CAMELS-DE`, `E-STREAMS`, `GRDC`, `LamaH-CE`)
- `de_rlp` REST v01 serves only a rolling trailing window (`PTM`: ~2 years / ~729 days, e.g., `2024-12-20..2026-12-18`; `P15`: ~91 days, e.g., `2026-09-19..2026-12-19`).
- All candidate static published observational datasets end before `de_rlp`'s rolling buffer:
  - **`CAMELS-DE` v1.0.0** (`doi:10.5281/zenodo.13837553`, Loritz et al., 2024): ends `2020-12-31` (`0` overlapping days).
  - **`E-STREAMS`** (Nascimento et al., 2024, accessed Dec 2023): ends `2023-08-19` (`0` overlapping days).
  - **`GRDC` / `Caravan-GRDC` and `LamaH-CE`**: likewise end years before the live rolling window (`0` overlapping days).
- Spatial cross-check against federal WSV **`de_pegelonline`** (`764` gauges) confirms `0` spatial station overlaps (`< 500 m`) with `de_rlp`'s `138` state Landespegel.
- Following [`provider-ports.md#6-verification`](../../docs/maintenance/provider-ports.md#6-verification) and `de_pegelonline` (`#1021`), record this absence and its reason clearly in `research/de-rlp-benchmark-comparison.md` in `RivRetrieve/verification-evidence` (and note LfU RLP's excluded email-only historical archive `AKSAM` as an open scope reminder rather than a REST v01 defect).

### 3.2 Reproducible 10-Gauge Live `rr.fetch()` Verification & Live Sanity Cross-Checks
1. **Stratified reproducible 10-gauge sample (not selected for agreement):**
   - Draw a reproducible 10-gauge sample (`random.Random(<explicit seed>)`) from active `de_rlp` gauges stratified across distinct Rhineland-Palatinate river basins/watersheds and spanning all four products (`PTM_Q`, `PTM_W`, `P15_Q`, `P15_W`) plus both active per-station stage `vertical_datum` states (`DHHN2016` [126 active gauges] and `SOURCE_SILENT` [3 active gauges: `2377050700`, `2378050000`, `2544070800`]).
   - Because all four `DHHN92` gauges (`2392060000`, `2393030800`, `2540080400`, `2546060200`) are zero-product (`availability == "unknown"` across all 4 products in the catalogue), verify `DHHN92` via offline `rr.find()`/`rr.series()`/`rr.metadata()` checks (plus an optional live parameterless `PTM/W` `HTTP 404` probe on one of them unless it has since resumed live telemetry).
   - Include targeted edge-case live verification checks for:
     - Negative stage below Pegelnullpunkt (`2541057900` *Idar*, `PTM_W`).
     - Explicit JSON `"Value": null` slots (`2541057900`, `P15_Q`).
     - Inactive / no-recent-telemetry parameterless `HTTP 404` (`GET /PTM/Q/2372060000`, matching `DeRlpRequestPlanner`'s exact URL shape) proving `NO_OBSERVATIONS` non-caching on repeat `rr.fetch(..., cache="reuse")`.
2. **Real live public API checks (respecting `de_rlp.restdienste` `1.0 s`, `max_in_flight = 1`, `User-Agent: RivRetrieve`):**
   - Execute real live `rr.find()` / `rr.pick()` / `rr.fetch(..., cache="reuse")` calls across the sampled gauges and products:
     - Verify actual rolling reach back to the earliest available date (`~2 years` / `~729 days` on `PTM`; `~91 days` on `P15`) and disjoint `OutcomeStatus.UNRESOLVED` outcomes when requesting windows extending before retention or into the future.
     - Verify second-call offline cache reuse (`0` outbound HTTP requests) on a repeat query strictly inside already-covered `[covered_start, covered_end]` bounds (respecting `parse.py`'s safe retention/past margins) and non-caching on `HTTP 404`.
     - Verify `time_zone == "unknown"` and `rr.to_utc(result)` raising `FatalContractError`.
3. **Two live sanity cross-checks (without shifting, filtering, or fitting):**
   - **Secondary official channel (`https://hochwasser.rlp.de/api/v1/index`):** Capture a paired live snapshot of `hochwasser.rlp.de/api/v1/index` and compare overlapping `P15_W` (converting `m` ↔ `cm` explicitly) and `P15_Q` (`m³/s`) numeric observations on aligned timestamps (`n > 0` per compared gauge; report any gauges absent or non-overlapping on `hochwasser.rlp.de` separately rather than counting them toward the compared sample).
   - **Internal `PTM` vs `P15` daily-mean consistency:** On overlapping complete 96-row `P15` calendar days within the live sample, compare live `rr.fetch()` `PTM_Q`/`PTM_W` daily means against the arithmetic mean of `P15_Q`/`P15_W` readings, preserving gaps and reporting per-gauge overlap `n`, MAE, RMSE, bias, Pearson `r`, and max absolute difference (`|dQ|`, `|dW|`). Investigate any meaningful discrepancy transparently.
4. **Retained private evidence & figures (`RivRetrieve/verification-evidence` → `main`):**
   - Archive the bounded Step 6 live verification captures (paired `hochwasser.rlp.de` snapshot plus live verification receipts/bodies if not already covered by `de_rlp-retrieval-2026-12-19-v1`) as `de_rlp-verification-<capture-date>-v1`, register in `inventory/collections.json`, bind in `archive/test_bindings.py`, update `tests/test_de_rlp_catalogue_evidence.py`'s `COLLECTIONS` set, pass `archive validate`, and confirm byte-identical retrieval via independent `archive fetch`.
   - Generate and retain comparison figure(s) under `research/assets/` (e.g., `research/assets/de-rlp-live-crosscheck.png`) showing clear units (`m³/s`, `m`/`cm`) and preserved gaps, write up the full methodology, seed, station table, metrics, rolling reach findings, and static-benchmark absence in `research/de-rlp-benchmark-comparison.md`, and cross-link it from `research/de-rlp-source-access.md`.

### 3.3 Public Recorded-Replay, Packaging, Discovery, and Controlled Certification (`RivRetrieve/RivRetrieve` → `port/de-rlp`)
1. **Add `tests/test_de_rlp_recorded_public.py`:**
   - Marked `@pytest.mark.recorded("maintenance/observations/de_rlp/retrieval")` (matching `tests/test_ie_opw_recorded_public.py`, `tests/test_at_ehyd_recorded_public.py`, and `tests/test_co_ideam_recorded_public.py` on `port/de-rlp`).
   - Replays genuine retained captures from `de_rlp-retrieval-2026-12-19-v1` (bound at `maintenance/observations/de_rlp/retrieval/retrieval_web`) end-to-end through `rr.find()` / `rr.pick()` / `rr.fetch(..., cache="reuse")`, checking identities, timestamps, canonical values (`cm -> m`, negative stage `-1.89 m`, explicit `P15` `null`s), `provenance.citation_not_established` (`info`, since `provider.json["citation"]` is `null`), `time_zone == "unknown"` and `rr.to_utc()` refusal, rolling `pre-gap`/`post-gap` `UNRESOLVED` bounds, `HTTP 404` non-caching (matching the planner's parameterless URL cleanly), and 0-HTTP second-call cache reuse directly inside `RivRetrieve`'s own test suite.
2. **Packaging, distribution isolation, and cold-process discovery:**
   - Run `tests/test_packaging_carries_catalogues.py`, `tests/test_packaging_excludes_catalogue_build_inputs.py`, `tests/test_distribution_isolation.py`, and `tests/test_station_metadata_packaging.py` to confirm `de_rlp`'s packaged catalogue ships cleanly in built distributions, works offline, and excludes private/build inputs.
   - Run `tests/benchmarks/catalogue_discovery.py` on `port/de-rlp` and record cold-process latency, peak RSS, and zero-provenance-touch verification in the Step 6 record.
3. **Controlled `verify.py` certification:**
   - Run `RivRetrieve/verification-evidence`'s `verify.py` against exact reviewed commits in both repositories covering:
     - `tests/test_catalogue_origin_certification.py` (offline `de_rlp` catalogue rebuild + verbatim `verified_public_recording` `exact_text` parity),
     - `tests/test_de_rlp_recorded_public.py` (which activates the `de_rlp_retrieval` private cohort in `verify.py`), and
     - `RivRetrieve/verification-evidence` `tests/source/test_de_rlp_catalogue.py` and `tests/source/test_de_rlp_retrieval.py`.
   - Confirm `ruff check`, `ruff format --check`, `ty check`, `scripts/generate_reference.py --check`, `docs/scripts/metadata_fields.py --check`, and `pytest --logic-only` pass cleanly on `port/de-rlp`.

---

## 4. Straight-Through Gate, Explicit Exclusions, and Hard Invariants

- **Straight-through gate (settled):** If all automated checks, packaging/discovery checks, live `rr.fetch()` checks, secondary `hochwasser.rlp.de` + `PTM`-vs-`P15` sanity cross-checks, and controlled `verify.py` certification pass with zero unexplained discrepancies or code defects, proceed straight through independent PR review, merge, post-merge verification, and closing `#1357` (leaving visual inspection of archived figures for Step 8 `#1359`). If any genuine bug or unexplained discrepancy appears, pause and report it clearly before merging.
- **No silent semantic promotion:** Never promote `time_zone`, `day_definition`, `temporal_support`, `timestamp_anchor`, or `P15` `statistic` from `SOURCE_SILENT` to `KNOWN` based on live cross-check agreement.
- **Verification, not new features:** Do not modify `de_rlp` runtime modules (`config.py`, `fetch.py`, `parse.py`, `series.py`, `declaration.py`, `generate_catalogue.py`) unless Step 6 uncovers a genuine defect.
- **Deferred to later steps:**
  - Step 7 (`#1358`): User documentation (`docs/providers/de_rlp.md`, `docs/README.md`, `tests/test_de_rlp_documentation.py`) and any `tests/benchmarks/live_parsing.py` decision.
  - Step 8 (`#1359`): Manual-review stop gate before merging `port/de-rlp` into `main`.
- **Hard invariants:**
  - Every `RivRetrieve/RivRetrieve` PR targets **`port/de-rlp`**, never `main`.
  - Never commit raw private HTTP bodies, receipts, `native.parquet`, or local filesystem paths into the public `RivRetrieve` repository, public PRs, or public issues.
  - Never include GitHub auto-closing keywords targeting `#1357` or `#1302` in PR titles, bodies, commit messages, or merge payloads; close `#1357` manually only after post-merge verification on both target branches.
  - No external agency correspondence without explicit maintainer authorization.

---

## 5. Externally Observable Evidence of Success

1. **Private verification archive & comparison record (`RivRetrieve/verification-evidence`, merged to `main`):**
   - `de_rlp-verification-<capture-date>-v1` published, registered in `inventory/collections.json`, bound in `archive/test_bindings.py`, added to `tests/test_de_rlp_catalogue_evidence.py`, passing `archive validate` and independent byte-identical `archive fetch`.
   - `research/de-rlp-benchmark-comparison.md` (with `research/assets/` comparison figure(s)) documents static-benchmark absence, 10-gauge live `rr.fetch()` reach/cache checks, `hochwasser.rlp.de` cross-check metrics, `PTM`-vs-`P15` daily-mean metrics, cold-process discovery results, and limitations, cross-linked from `research/de-rlp-source-access.md`.
2. **Public recorded replay & certification (`RivRetrieve/RivRetrieve`, merged to `port/de-rlp`):**
   - `tests/test_de_rlp_recorded_public.py` merged to `port/de-rlp`.
   - Controlled `verify.py` passes against final reviewed commits of both repositories covering `tests/test_catalogue_origin_certification.py`, `tests/test_de_rlp_recorded_public.py`, `tests/source/test_de_rlp_catalogue.py`, and `tests/source/test_de_rlp_retrieval.py`.
   - Packaging/distribution checks (`test_packaging_carries_catalogues.py`, `test_packaging_excludes_catalogue_build_inputs.py`, `test_distribution_isolation.py`, `test_station_metadata_packaging.py`), `tests/benchmarks/catalogue_discovery.py`, `pytest --logic-only`, `ruff check`, `ruff format --check`, `ty check`, `scripts/generate_reference.py --check`, and `docs/scripts/metadata_fields.py --check` all pass cleanly.
3. **Review, tracking, and handoff:**
   - Independent review approves both PRs before merge; CI is green and GitHub `closingIssuesReferences` is empty on both PRs.
   - Tracking issue `#870` updated (`Step 6 #1357 complete; ready for Step 7 #1358`, keeping `- [ ] 🚧`), safe public completion summary posted on `#1357`, `#1357` closed as `COMPLETED`, `#1302` left `OPEN`, disposable worktrees/branches cleaned up, and retained `port/de-rlp` checkout fast-forwarded cleanly for `/grill-me 1358`.
