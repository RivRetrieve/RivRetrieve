# Ireland EPA HydroNet: verification

Verify that the delivered `ie_epa` provider correctly exposes EPA HydroNet data
through RivRetrieve's public APIs. Use genuine HydroNet files and two independent
published discharge datasets. Finish with an account of:

- the checks completed;
- the exact evidence behind them;
- the limits that remain.

This is Step 6, [#1105](https://github.com/RivRetrieve/RivRetrieve/issues/1105), of
[Program #875](https://github.com/RivRetrieve/RivRetrieve/issues/875). Implementing
this vision completes #1105 once the maintainer has confirmed the comparison
hydrographs (below). Publishing the vision does not complete it.

Follow [Step 6 of the provider-port guide](../../docs/maintenance/provider-ports.md#6-verification),
the [testing guide](../../docs/maintenance/testing.md), the
[evidence guide](../../docs/maintenance/evidence.md) and the
[Program plan](2026-11-27-ireland-epa-hydronet-porting-plan.md). Use the existing
private archive process, not a new verification framework. Work on `port/ie-epa`
and target it with every pull request for this Effort. Do not merge provider code
into `main`.

## Starting point

- **Library.** `port/ie-epa` at `33f7d378` holds the Step 5 integration
  ([#1182](https://github.com/RivRetrieve/RivRetrieve/pull/1182), vision
  [2026-12-01-ireland-epa-hydronet-provider-integration.md](2026-12-01-ireland-epa-hydronet-provider-integration.md)).
  - `ie_epa` is declared with `LiveStages`.
  - The catalogue has 385 stations and four products: `discharge_daily`,
    `discharge_15min`, `stage_daily` and `stage_15min`. `stage_15min` returns
    `relative` and `absolute` variants from one file.
  - Coverage follows the Step 5 rule, including the recent-days cut for daily files.
- **Tests.** Every `ie_epa` retrieval and public-API test uses synthetic files. No
  genuine HydroNet file has yet passed through `rr.find`/`rr.fetch`.
  - `ie_epa` is enrolled in `test_package.py`,
    `test_packaging_carries_catalogues.py`, `test_boundary_probe_harness.py` and
    the catalogue origin certification.
  - `ie_epa` is not enrolled in `test_public_representative_source_series.py` or
    `test_live_numeric_values.py`.
- **Archive.** The continuing research record is
  `research/ie-epa-source-access.md` in
  [verification-evidence](https://github.com/RivRetrieve/verification-evidence).
  - **Retained collections.** Steps 1–4 captured
    `ie_epa-series-meaning-2026-11-29-v1` and
    `ie_epa-retrieval-behavior-2026-11-30-v1`. Between them they hold:
    - a census of daily files for all 385 stations;
    - 70 full-history 15-minute files at 37 stations across all 7 regions;
    - `#Rows;0` files, 404s, files ending in rows without values;
    - one revision round of 65 files at 21 stations.
  - **Tooling.** Verifiers for Steps 2–4 are under `verification/ie_epa/`, with
    their acceptance folders.
  - **Not yet in the archive.** A Step 6 collection, a benchmark comparison and a
    Step 6 acceptance folder.
- **Template.** The closest precedent is the Ireland OPW port (`ie_opw`, #985). See
  `research/ie-opw-estreams-comparison.md` and
  `acceptance/2026-11-23-ie-opw-verification/` in the archive.
  - Its replay tests are `test_ie_opw_recorded_public.py`,
    `test_ie_opw_retrieval_recorded.py` and `test_ie_opw_verification.py`.
  - They exist only on `origin/main`, because `port/ie-epa` forked before
    `ie_opw` merged. Read them with `git show origin/main:tests/<file>`.
  - Replay tests on this branch for other providers follow the same
    `*_recorded_public.py`/`*_retrieval_recorded.py` convention with
    `tests/_recorded_payload.py`.

Items earlier steps passed to Step 6:

- the longer revision study (Step 4 vision). It is declined here in favour of the
  checks under [Revisions](#revisions);
- repeating the carriage-return check across the Step 3 files (research record);
- verification against genuine retained responses and historical reach (Step 3
  and Step 5 visions).

## Benchmark comparison

No CAMELS dataset covers Ireland. Use two benchmarks; together they cover what
neither covers alone.

**EStreams: random sample, monthly.**

- **Dataset.** EStreams (do Nascimento et al., 2024) lists 184 `IE_EPA` gauges
  (`IEEP*`) with zero-padded official codes, so stations match exactly. It does
  not redistribute daily values, only weekly, monthly, seasonal and yearly indices
  in mm/day.
- **Version and provenance.** The EStreams streamflow catalogue (v1.4) records
  `IE_EPA` data as last accessed 2023-06-27.
  - `ie_opw` used v1.0, which is CC BY 4.0; v1.4 is CC BY-NC 4.0.
  - Prefer v1.0. If another version is used, respect its licence in any figure
    published publicly.
  - Record the version used and its licence.
- **Method.** Follow the `ie_opw` method:
  1. Match every `IE_EPA` gauge to the `ie_epa` catalogue.
  2. From the matched gauges with streamflow, draw 10 with `random.Random(42)`,
     sampling over a sorted list.
  3. Convert EStreams monthly means to m³/s with
     `Q = mm_per_day * area_estreams / 86.4`.
  4. Compare them with monthly means of `discharge_daily` from `rr.fetch`.

**IHRN v2: all EPA stations, daily.**

- **Dataset.** The Irish hydrometric reference network
  ([10.5281/zenodo.13943987](https://doi.org/10.5281/zenodo.13943987), CC BY 4.0,
  data to 2022-12-31) publishes daily observed flows in `Observed_Flows.txt`, kept
  separate from its modelled and infilled files. Its metadata names 12 EPA
  stations: `06030`, `24030`, `25038`, `26029`, `26058`, `30020`, `30021`,
  `31002`, `32012`, `33001`, `34024` and `39006`. All 12 are in the `ie_epa`
  catalogue.
- **Method.** Use all 12; sampling 10 of 12 adds nothing.
  - Convert mm/day to m³/s with the stated `Area (km^2)`, allowing for rounding
    in that conversion.
  - Compare day by day with `discharge_daily`.
  - Test day alignment explicitly: lag 0 against ±1 day. The +01:00 and +02:00
    labels on daily segments make an off-by-one day the main risk.

**Rules for both.**

- **Counting.** Count a gauge only when it has more than zero overlapping non-null
  pairs. Report matched gauges with no observations or no overlap separately.
- **Unavailable benchmark.** If a benchmark cannot be obtained, record why. Its
  absence alone does not block the port.
- **Fetching.** Fetch through `rr.find` and `rr.fetch` on genuine downloads and
  retain those downloads.
- **Integrity.** Never filter, shift or fit values to force agreement.
- **Figures.** Plot hydrographs with explicit unit conversion and gaps preserved.
- **Discrepancies.** Investigate meaningful ones. Fix code defects on `port/ie-epa`
  within this Effort.
- **Files.** Do not commit benchmark files to either repository. Record dataset
  versions, DOIs, the station and date selection, and the method.
- **Caveats to state:**
  - Both datasets derive from HydroNet, so agreement checks extraction, units and
    calendar alignment, not measurement accuracy.
  - IHRN is a curated reference network, not a random sample.
  - Neither dataset has stage, so water-level products are verified against source
    files only.

## Revisions

There is no dedicated revision study. Detect revisions with existing material:

- **Long baseline.** Differences between today's values and the benchmarks (EStreams
  as of 2023, IHRN to 2022) can show revisions of older values over several years.
  Distinguish them from conversion and aggregation effects before calling them
  revisions.
- **Short baseline.** Compare the new captures with the 2026-11-29 and 2026-11-30
  captures of the same files.

Report what is found. If revisions of older values are confirmed, record it in the
research record and on the provider page. The page currently says that saved values
are not updated when HydroNet revises older values, without saying whether it
does. Further work on revisions is a later maintainer decision.

## 15-minute against daily cross-check

Neither benchmark covers stage or the 15-minute products. As an internal check,
for a few stations per region:

1. Fetch the `absolute` variant of `stage_15min`, and `stage_daily`, through
   `rr.fetch`. `stage_daily` is the published daily mean of `Absolute Value`, so
   the `relative` variant is not comparable.
2. Compute the time-weighted (linear) mean over 00:00–24:00 UTC on fully
   covered days. This is the Step 3 method, recorded in the "Daily means"
   section of the research record. A simple mean of the day's rows matches far
   less often (about 59% for stage) and is not the comparison.
3. Compare those means with the published daily stage, within half a step of the
   published precision.

Include both summer-time changes. Step 3 found that published daily stage matches
by this method on about 98% of days. That is the reference, and the main defect
this would expose is wrong clock-offset handling.

Daily discharge matches by the same method on only about 86% of days, a known
source effect (#1100). Report the discharge comparison where it is run, but do not
count it as a failure. This is a verification check only. RivRetrieve does not
compute daily means as a product.

## Genuine replay, reach and shared contracts

- **Verification collection.** Take a small new collection of genuine captures,
  spread across:
  - all 7 regions;
  - all four products;
  - summer and winter clock offsets;
  - the known edge cases: `#Rows;0`, 404, files ending in rows without values,
    inactive stations and the deepest history.

  Reuse retained Step 3 and Step 4 captures wherever they already cover a case.
- **Replay tests.** Replay genuine files through the public API, as
  `ie_opw`/`ee_est` replay tests do. Check together:
  - station and series identities;
  - timestamps, time zones and fact segments;
  - values and annotations;
  - coverage outcomes, including the recent-days cut with `retrieved_at` fixed.

  Include a regression test on genuine files for the store-reuse defect across
  clock-offset segments found during #1104 review.
- **Cache and store.** Check `rr.cache_status`, `audit_cache` and a bundle
  round-trip.
- **Live path.** Run a fresh live download through the public API with an isolated
  store.
- **Historical reach.** Retrieve windows near the oldest records through the API:
  daily from 1943 and 15-minute from 1945 in the Step 3 sample. Check each sampled
  station's published record start where the catalogue or file gives one. Retry
  before concluding that a far-back window has no data. Spot gaugings reach
  further back but remain an open scope question; do not resolve them here.
- **Line endings.** Repeat the carriage-return check across the Step 3 files. The
  parser refuses carriage returns because they were never seen in genuine files.
- **Shared contracts.** Enrol `ie_epa` in
  `test_public_representative_source_series.py` and
  `test_live_numeric_values.py`, and confirm distribution contents.
- **Controlled checks.** Run, at exact reviewed revisions with private evidence:
  - the archive source tests and verifiers;
  - `verify.py --catalogue-inputs`, narrowed to the provider;
  - the catalogue origin certification.

  Run the origin certification on its own: it collides with other runs under
  `RIVRETRIEVE_CATALOGUE_PRODUCT_OUTPUT`. Use temporary cache and store roots, and
  keep output outside checkouts.

## EPA questions

Do not contact the EPA during this Effort. The research record holds prepared
questions that have not been sent, covering:

- the revision mechanism and regeneration schedule;
- the partial-day discharge rule;
- earlier datums and the `KIK/17001` datum;
- the export time convention;
- pre-1948 rules;
- daily-mean recomputation and rate limits.

At the end, update the list with what verification established. Drop answered
questions and sharpen the rest. Bring the list to the maintainer for a send
decision.

## Deliverables and completion

- **In RivRetrieve:** replay and verification tests, and shared-contract
  enrolment.
- **In the archive:**
  - the verification collection, source tests and verifiers;
  - an acceptance folder for the controlled checks;
  - a comparison write-up with figures, modelled on the `ie_opw` file. It covers
    both benchmarks, the 15-minute against daily check, historical reach and
    revision findings;
  - additions to the research record, including the updated EPA question list.
- **Public summary.** Post a safe summary on #1105. Keep controlled material and
  private correspondence out of this repository, public issues and artifacts.

The maintainer must look at the comparison hydrographs and confirm them before
#1105 closes. Present the figures with the summary and wait for that confirmation.

## Boundaries

- Step 7 ([#1103](https://github.com/RivRetrieve/RivRetrieve/issues/1103)) owns
  the full user guide. Change `docs/providers/ie_epa.md` here only to correct a
  statement that verification shows is wrong.
- No scope changes: spot gaugings, lakes, springs and discharge-only stations stay
  open questions.
- No shared-engine change. If one proves necessary, raise it with the maintainer
  as its own pull request with the all-provider checks.

Left to the implementing agent:

- comparison tolerances and statistics;
- figure layout;
- capture selection beyond the strata above;
- test structure and acceptance-folder layout.
