# Sweden: SMHI Hydrological Observations (`se_smhi`) — verification

Independently verify the complete Sweden *Sveriges meteorologiska och
hydrologiska institut* (`SMHI`) Hydrological Observations (`se_smhi`)
integration on `port/se-smhi` under
[Effort #1489](https://github.com/RivRetrieve/RivRetrieve/issues/1489) and
[Program #359](https://github.com/RivRetrieve/RivRetrieve/issues/359) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)) against
genuine live and retained SMHI source evidence, close the remaining shared
packaging and station-metadata verification contracts, prove earliest-available
historical reach and Swedish DST behavior across all four admitted products,
and complete a reproducible bounded observational cross-check against
**E-STREAMS v1.0** (`gauge_provider = SE_SMHI`). Completing the verification,
private evidence publication, contract enrollments, and controlled verification
described here completes `#1489`; publishing this vision alone does not.

Follow [Step 6 of the provider-port guide](../../docs/maintenance/provider-ports.md#6-verification),
[docs/maintenance/testing.md](../../docs/maintenance/testing.md), and
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md). In
`RivRetrieve/RivRetrieve`, target `port/se-smhi` as the base branch for all PRs
in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`, target
`main`. Keep `#870` unchecked (`- [ ] 🚧`) until Step 8 merges `port/se-smhi`
into `main`.

## Established context

Build on the completed [Step 1 access record (#1484)](2026-12-21-se-smhi-source-scope-and-access.md),
[Step 2 Format v4 station catalogue (#1485)](2026-12-21-se-smhi-station-catalogue-and-metadata.md),
[Step 3 series identity and physical meaning (#1486)](2026-12-21-se-smhi-series-identity-and-physical-meaning.md),
[Step 4 retrieval behavior (#1487)](2026-12-21-se-smhi-retrieval-behavior.md),
and [Step 5 provider integration (#1488)](2026-12-21-se-smhi-provider-integration.md)
at `port/se-smhi` revision `5aa6aa693b7851180d8c88d52d92a0fc2b0ec96f` and
`RivRetrieve/verification-evidence` `main` revision `7e29565` (which includes
`se_smhi` Step 4 merge `2463e53`). Continue the single private research record
`research/se-smhi-source-access.md` in `RivRetrieve/verification-evidence`.

`se_smhi` is now promoted to lazy `LiveStages` on `port/se-smhi` across all
four admitted river products (`discharge_daily` param `1`, `discharge_15min`
param `2`, `discharge_monthly` param `10`, `water_temperature` param `4`; `878`
stations, `2,012` station-product pairs, `se_smhi.quality` `G`/`Y`/`O`
annotations, and `se_smhi.hydroobs` sequential policy `1.0 s`, `max_in_flight=1`,
uniform `60.0 s` timeout).

## Shared contract, distribution, and benchmark verification (`RivRetrieve`)

1. **Close remaining shared verification enrollments:**
   - **`tests/test_packaging_carries_catalogues.py`:** Add `"se_smhi"` to
     `_PROVENANCE_PROVIDER_IDS` and run the wheel-installation contract to
     confirm `se_smhi`'s packaged Format v4 catalogue, provenance tables, and
     offline discovery work inside an installed distribution.
   - **`tests/test_station_metadata_areas.py`:** Enroll `"se_smhi"` across
     `SOURCE_FIELDS` (`station_id`, `{"catchmentSize": "km2"}`), the
     `@pytest.mark.derived(...)` selector, and `native_path`
     (`maintenance/catalogue/se_smhi/official/native.parquet`) so
     `test_projection_preserves_every_native_scalar` certifies drainage-area
     projection parity against the retained `native.parquet`.
2. **Execute and report existing shared verification contracts:**
   - `tests/test_catalogue_origin_certification.py` (selected for `se_smhi`,
     verifying all-provider catalogue rebuild, `verified_public_recording`
     `exact_text` parity, and `tests/source/test_station_metadata_sources.py`
     dynamic v4 station-metadata verification against
     `declarations/se_smhi/station_metadata.json`).
   - `tests/test_catalogue_descriptor.py` (selected for `se_smhi`),
     `tests/test_catalogue_lazy_pushdown.py`,
     `docs/scripts/metadata_fields.py --check`, and
     `scripts/generate_reference.py --check`.
   - Cold-process discovery latency/memory via
     `tests/benchmarks/catalogue_discovery.py` and `se_smhi` live CSV parser
     throughput measured directly on retained SMHI archives (including the
     2.09M-row `p2/364` capture; `tests/benchmarks/live_parsing.py` currently
     tracks a fixed 12-provider harness and does not require adding `se_smhi`).
3. **Add public recorded verification replay (`tests/test_se_smhi_verification_recorded.py`):**
   - Mark with `@pytest.mark.recorded("maintenance/observations/se_smhi/verification")`.
   - Replay retained Step 6 live SMHI HTTP captures end-to-end through
     `rr.find` → `rr.fetch` (verifying canonical units, timestamps, `se_smhi.quality`
     annotations, cache `"reuse"`/`"refresh"` behavior, Swedish spring/autumn
     DST transitions on `discharge_15min`, active 3-period rolling tail merge
     with deterministic clock pinning, and earliest-available 19th/20th-century
     historical reach across all four products).

## External observational cross-check (E-STREAMS v1.0 `SE_SMHI`)

Use the local user-provided **E-STREAMS v1.0** dataset (do Nascimento et al.,
2024, *Nature Scientific Data*, Zenodo DOI `10.5281/zenodo.13154470`, read from
the local directory outside both repositories via `$ESTREAMS_DIR` /
`<local-estreams-v1.0-dir>`; `streamflow_gauges/estreams_gauging_stations.csv`
lists `290` `SE_SMHI` gauges spanning `1900-01-01..2023-04-10`, with daily
discharge CSVs under `time_series_csv/`). Read E-STREAMS strictly outside both
repositories; **never commit or redistribute E-STREAMS data**.

1. **Exhaustive catalogue-to-E-STREAMS station matching:**
   - Match all `290` `SE_SMHI` gauges in E-STREAMS against `se_smhi`'s packaged
     `878`-station catalogue by `station_id` (`gauge_id`), `EPSG:4326`
     coordinates (`lon`/`lat`), and `drainage_area_km2` (`area_official`).
   - Record exact match counts, coordinate distances, and any unmatched or
     area-divergent gauges in the private comparison report.
2. **Reproducible seeded 10-gauge stratified sample & live `rr.fetch` comparison:**
   - Draw a reproducible seeded random sample of **10 matched SMHI gauges**
     stratified across Sweden's latitude range (southern Götaland, central
     Svealand, northern Norrland) without selecting for agreement.
   - Fetch each sampled gauge live through RivRetrieve's public API
     (`rr.find(provider="se_smhi", station=sid, frequency="P1D")` →
     `rr.fetch(..., start="2015-01-01", end="2019-12-31", cache="bypass")`)
     using polite serial pacing (`>= 1.0 s`, `max_in_flight=1`,
     `User-Agent: RivRetrieve`, `Accept-Encoding: gzip`), capturing exact raw
     HTTP response bytes and receipts via a thin recording wrapper around the
     shared transport for private retention.
   - Require `n > 0` overlapping non-null numeric daily discharge pairs (`m3/s`)
     for every gauge counted in the 10-gauge comparison. If any sampled gauge
     has `n == 0` overlapping non-null values in `2015–2019`, report it
     separately as unavailable/non-overlapping and draw a documented
     reproducible replacement so 10 compared gauges have `n > 0`.
   - Compare values directly without filtering, shifting, or fitting: report
     per-gauge `n`, MAE, RMSE, Pearson `r`, NSE, KGE, median relative
     difference, **`lag 0` vs `±1 day` correlation** (verifying Swedish-summer-time
     `+02:00` calendar-day alignment), and `se_smhi.quality` (`G`/`Y`/`O`)
     counts; investigate any meaningful discrepancy.
3. **Hydrograph figures and private comparison report:**
   - Plot overlaid hydrographs for all 10 compared gauges with explicit units
     (`m³/s`) and preserved gaps, plus a historical-reach hydrograph/summary
     figure where helpful, saved under `research/assets/se-smhi-estreams-*.png`
     in `RivRetrieve/verification-evidence`.
   - Write `research/se-smhi-estreams-comparison.md` recording the dataset
     version, random seed, stratification, station matches, comparison metrics,
     lag analysis, discrepancies, and limitations (noting that E-STREAMS
     originates from SMHI records, so agreement verifies extraction, units, and
     calendar-day alignment rather than independent field gauging).

## Live earliest-available historical reach, DST, and 4-product probes

Because a `2015–2019` benchmark window does not prove SMHI's full historical
reach, execute targeted genuine live `rr.fetch` probes across all four products
using SMHI's published `from`/`to` metadata from the retained parameter
listings (retrying once on any transient cold error before concluding absence):

1. **19th-century historical reach (`p1` `discharge_daily` & `p10` `discharge_monthly`):**
   - Identify an 1851-era station (the earliest published record in
     `parameter/1.json` / `parameter/10.json`) and fetch genuine observations
     at its earliest published window via `rr.fetch`, confirming real 19th-century
     values, units, and `se_smhi.quality` annotations.
2. **Long-running `p2` `discharge_15min` depth, DST transitions, and live rolling tail:**
   - Keep `p2` full-archive captures bounded to **1–2 stations** so the private
     archive stays compact (~10–15 MB compressed):
     - Probe an earliest-available non-empty `p2` station (toward `1951`–`1967`)
       verifying both its earliest published window and Swedish spring/autumn
       DST transition dates (`96` UTC 15-min slots/day, zero duplicates or
       missing steps).
     - Probe an active `p2` station over a recent window reaching today
       (`2026-12-22`) through public `rr.fetch`, verifying live 3-period
       (`corrected-archive` + `latest-day` + `latest-hour`) overlap
       deduplication, `se_smhi.quality` alignment, and provenance URL capture.
3. **Earliest historical `p4` `water_temperature`:**
   - Identify a 1946-era river water-temperature station from `parameter/4.json`
     and verify genuine live `rr.fetch` retrieval (`degC`, `+02:00`, `O`
     quality) at its earliest published window.
4. **Older lower-frequency / manual-product scope check:**
   - Check SMHI's HydroObs parameter catalogue (`version/1.0.json`) for any
     older manual/lower-frequency discharge or temperature product reaching
     earlier than our four products and record the finding as a scope note in
     `research/se-smhi-source-access.md` if present.

## Private evidence publication & controlled verification (`RivRetrieve/verification-evidence`)

1. **Publish collection `se_smhi-verification-2026-12-22-v1`:**
   - Retain all Step 6 live SMHI HTTP captures (the 10 E-STREAMS benchmark
     gauges + earliest-reach, DST, and active rolling probes) with exact raw
     bytes and HTTP receipts, publish to GitHub Releases, byte-verify via
     `archive fetch`, and register in `inventory/collections.json`.
   - Bind `se_smhi-verification-2026-12-22-v1` under
     `maintenance/observations/se_smhi/verification` in `archive/test_bindings.py`.
2. **Independent verification verifier & `verify.py` wiring:**
   - Add `tests/source/test_se_smhi_verification.py` (marked
     `@pytest.mark.governing("maintenance/observations/se_smhi/verification")`),
     independently certifying all Step 6 receipt digests/URLs/HTTP statuses,
     earliest historical timestamps across all four products, DST 96-step/day
     continuity, and live-driver replay parity.
   - Register a dedicated `"se_smhi_verification": ("se_smhi", ("test_se_smhi_verification.py",))`
     cohort in `PRIVATE_TESTS` in `verify.py` (following the `uk_nrfa_verification`
     pattern), trigger `private_cohorts.add("se_smhi_verification")` when
     `"maintenance/observations/se_smhi/verification" in public_requirements`,
     update `tests/test_verify.py`, and add `se_smhi-verification-2026-12-22-v1`
     to `tests/test_se_smhi_catalogue_evidence.py`.
   - Append the dated Step 6 verification summary to
     `research/se-smhi-source-access.md` linking
     `research/se-smhi-estreams-comparison.md` and `research/assets/se-smhi-estreams-*.png`.
3. **Controlled `verify.py` runs & scratch hygiene:**
   - Run controlled `verify.py` on the final reviewed commits covering:
     - `tests/test_catalogue_origin_certification.py` (for `se_smhi`, passing
       `--catalogue-inputs --reviewed-declaration-sha <CODE_SHA>` matching
       `--reviewed-code-sha`, triggering
       `tests/source/test_se_smhi_catalogue.py` AND
       `tests/source/test_station_metadata_sources.py`),
     - `tests/test_catalogue_descriptor.py` and `tests/test_station_metadata_areas.py` (for `se_smhi`),
     - `tests/test_se_smhi_verification_recorded.py` (triggering
       `tests/source/test_se_smhi_verification.py`),
     - `tests/test_se_smhi_recorded_public.py` and `tests/test_se_smhi_retrieval_recorded.py` (regression check).
   - **Immediately prune heavy ephemeral `verify.py` subdirectories** (`cache/`,
     `rivretrieve-environment/`, `archive-environment/`, `home/`, `evidence/`,
     `test-inputs/`) after each run so scratch disk usage stays under a few MB.

## Explicit exclusions & deferred steps

- Do **not** commit or redistribute any E-STREAMS raw files or time series in
  either repository.
- Do **not** rewrite the full user-facing guide `docs/providers/se_smhi.md` or
  regenerate `docs/assets/coverage-map.png` during Step 6 (both belong to
  [Step 7 (#1490)](https://github.com/RivRetrieve/RivRetrieve/issues/1490)).
- Do **not** align `port/se-smhi` with `main`, open the final PR into `main`,
  tick `#870`, or start Steps 7–8.

## Verification & acceptance criteria

1. `ruff check`, `ruff format --check`, `ty check`, `docs/scripts/metadata_fields.py --check`,
   and `scripts/generate_reference.py --check` pass in `RivRetrieve`.
2. Installed-wheel check (`tests/test_packaging_carries_catalogues.py`),
   `tests/test_catalogue_lazy_pushdown.py`, cold-process discovery benchmark
   (`tests/benchmarks/catalogue_discovery.py`), and `se_smhi` live CSV parser
   throughput benchmark pass and are reported.
3. `archive validate --catalogue inventory/collections.json` and
   `pytest --ignore=tests/source` pass in `RivRetrieve/verification-evidence`.
4. Controlled `verify.py` passes (`"status": "passed"`) across catalogue origin
   certification + `test_station_metadata_sources.py`, `test_catalogue_descriptor.py`,
   `test_station_metadata_areas.py`, `test_se_smhi_verification_recorded.py` +
   `test_se_smhi_verification.py`, and existing Step 4/5 recorded suites.
5. Independent read-only reviews of both PRs (`RivRetrieve/verification-evidence`
   targeting `main`; `RivRetrieve/RivRetrieve` targeting `port/se-smhi`) return
   `APPROVED`, CI passes, `closingIssuesReferences == []`, both PRs squash-merge
   cleanly, target branches verify, disposable worktrees are removed, and
   `#1489` is closed with a safe public summary while `#870` stays `- [ ] 🚧`.
