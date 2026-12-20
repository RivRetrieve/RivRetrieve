# Iceland IMO (`is_imo`) — Step 6: Verification

- **Effort issue:** [RivRetrieve/RivRetrieve#1393](https://github.com/RivRetrieve/RivRetrieve/issues/1393) (this vision completes `#1393` once all public and private verification work is merged and verified)
- **Program:** [RivRetrieve/RivRetrieve#1299](https://github.com/RivRetrieve/RivRetrieve/issues/1299) (`port/is-imo`, tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Target branches:**
  - Public repository (`RivRetrieve/RivRetrieve`): `port/is-imo` (**never `main`**)
  - Private evidence archive (`RivRetrieve/verification-evidence`): `main`
- **Guide reference:** [Step 6: Verification](../../docs/maintenance/provider-ports.md#6-verification)

---

## 1. Objective and Why It Matters

Steps 1–5 (`#1388`–`#1392`, merged on `port/is-imo` at `673fa1c9` and on `RivRetrieve/verification-evidence` `main` through `is_imo` baseline `5f3c412`, with `origin/main` currently at `8dc8ad9`+) established source scope and access, the 67-station packaged catalogue, physical facts and stream variants across all 11 admitted products, the Zarr v2 / Blosc1-LZ4 retrieval planner, and public `rr.fetch` integration via lazy `LiveStages`.

Step 6 produces independently verified, auditable evidence that the complete `is_imo` integration:
1. Retrieves accurate, unit-consistent, gap-preserving discharge observations matching an external published hydrological benchmark without forcing agreement;
2. Reaches the earliest published historical records across all four admitted product families (`Q_U_*`, `W_U_*`, `W_L_*` raw `cm -> m`, and `TWATER_L`), including pre-1970 negative Unix epochs (`1932-09-01`) and Iceland's `1968` timezone transition;
3. Retains genuine live Step 6 source captures and wires them into controlled `verify.py` certification (both `is_imo` and `is_imo_retrieval` private cohorts, executing all three private test modules);
4. Passes all shared repository contracts: catalogue-origin certification, station metadata and native scalar projection (`test_station_metadata_areas.py`), live numeric-value guards (`test_live_numeric_values.py`), representative public source-series replay (`test_public_representative_source_series.py`), lazy declaration imports, columnar lazy pushdown, cache reuse, cold-process discovery, and wheel packaging contents (`station_codes.json` + catalogue Parquets).

---

## 2. Settled Decisions and Scope

### 2.1 External Observational Benchmark — Local E-STREAMS Only

- **Dataset & access constraint:** Use the user-provided local **E-STREAMS** dataset at `/Users/nascimth/Documents/data/EStreams` (do Nascimento et al., 2024, `gauge_provider = IS_LAMAHICE`, covering `111` Iceland gauges with daily volumetric discharge `q_mean` in `m³/s`).
  - **Hard constraint:** Read E-STREAMS files strictly outside both repositories. **Never download external large datasets** (such as HydroShare LamaH-Ice ZIPs) over the network, and never commit E-STREAMS files to either repository.
- **Exhaustive station match (`40 / 42`):** Across `is_imo`'s `42` available discharge stations (`36` `Q_U_FULL_STATION` + `6` `Q_U_FULL_SITE`), **`40`** match an E-STREAMS `IS_LAMAHICE` gauge within `< 0.7 km` (most at `0.000 km` exact WGS84 match):
  - `34 / 36` `Q_U_FULL_STATION` gauges (`V224` and `V77` are absent from E-STREAMS, `> 7 km` from any E-STREAMS gauge);
  - `6 / 6` `Q_U_FULL_SITE` gauges (`vhm19`, `vhm60`, `vhm150`, `vhm162`, `vhm218`, `vhm235`).
- **Reproducible 10-gauge sample (`2015-01-01` to `2019-12-31`):**
  - Sort the `40` matched `is_imo` station IDs deterministically and draw `random.Random(42).sample(matched_40_sorted, 10)` (no selection for agreement):
    1. `V200` (`Q_U_FULL_STATION`, `IS000018`, `0.000 km`, `published_record_start_date=1976-01-01`, `1,295` E-STREAMS non-null days in window)
    2. `V102` (`Q_U_FULL_STATION`, `IS000045`, `0.000 km`, `1965-08-26`, `1,417` days)
    3. `V38` (`Q_U_FULL_STATION`, `IS000105`, `0.061 km`, `1967-01-01`, `1,673` days)
    4. `V324` (`Q_U_FULL_STATION`, `IS000083`, `0.000 km`, `1985-07-08`, `1,649` days)
    5. `V321` (`Q_U_FULL_STATION`, `IS000095`, `0.094 km`, `1961-09-11`, `273` days — E-STREAMS ends `2015-09-30`, providing a natural partial-window overlap without replacement)
    6. `V204` (`Q_U_FULL_STATION`, `IS000092`, `0.071 km`, `1977-01-01`, `1,570` days)
    7. `V198` (`Q_U_FULL_STATION`, `IS000034`, `0.065 km`, `1976-08-26`, `1,155` days)
    8. `V183` (`Q_U_FULL_STATION`, `IS000076`, `0.000 km`, `1972-07-23`, `1,634` days)
    9. `V517` (`Q_U_FULL_STATION`, `IS000041`, `0.000 km`, `2007-10-01`, `1,292` days)
    10. `vhm235` (`Q_U_FULL_SITE`, `IS000036`, `0.023 km`, `1985-10-01`, `1,445` days — naturally represents site-level discharge alongside the 9 station-level gauges)
  - Every gauge counted in the comparison must compare actual numeric observations on aligned dates (`n > 0` overlapping non-null pairs). If any gauge turns out unavailable or non-overlapping on IMO live retrieval, report it separately rather than silently dropping or replacing it to force agreement.
  - Record each sampled gauge's `published_record_start_date` (from `station_products.parquet`) in the comparison table in `research/is-imo-estreams-comparison.md` to satisfy `provider-ports.md`'s earliest-available-result metadata check across the sample.
- **Comparison methodology & caveats:**
  - Retrieve live discharge strictly through RivRetrieve's public API (`rr.find` → `rr.fetch(..., cache="bypass")`), respecting `is_imo.wiskiweb` `0.25 s` pacing, and capture the complete raw IMO HTTP/Zarr responses for private retention.
  - Because `is_imo` discharge streams have mixed native cadence (daily, irregular chart-breakpoint, hourly, or sub-hourly in UTC `+00:00`, with `frequency = not_established`) whereas E-STREAMS publishes daily `q_mean` (`m³/s`), compute per-calendar-day UTC means strictly inside the external verification analysis script (never inside RivRetrieve).
  - Verify `0`-day vs `±1`-day lag correlation to confirm UTC calendar-day alignment and volumetric `m³/s` unit fidelity.
  - Plot both hydrographs across all 10 sampled gauges with explicit units (`m³/s`) and preserved gaps (`research/assets/is-imo-estreams-comparison.png` in `RivRetrieve/verification-evidence`).
  - Investigate and explain any meaningful discrepancies (e.g., mixed sub-daily cadence vs daily means, post-LamaH-Ice rating-curve updates, quality-flag/gap differences) without filtering, shifting, or fitting values to force agreement.
  - Document explicitly that because E-STREAMS' Iceland records (`IS_LAMAHICE`) derive from IMO/Veðurstofa hydrometric records via LamaH-Ice, agreement verifies RivRetrieve's pipeline extraction, unit handling, and UTC alignment rather than independent field-gauging accuracy.

### 2.2 Earliest-Available Historical Reach and Multi-Product Live Probes

Verify genuine live retrieval via `rr.fetch` across all four admitted product families near their earliest catalogue-claimed record dates, plus the `1968` timezone boundary (retrying once if any cold query hits a transient network error before concluding unavailability; keep each probe window tight so each captures only 1–2 Zarr chunks):

1. **`V10` (*Svartá, Reykjafoss*) — `Q_U_FULL_STATION` and `W_U_FULL_STATION`:**
   - Near earliest record `1932-09-01` (verifying pre-1970 negative Unix epoch decoding and reach 18 years earlier than E-STREAMS' `1950-01-01` start);
   - Across Iceland's `1968` timezone transition (April 1968, confirming monotonic UTC `+00:00` epoch handling end-to-end through `rr.fetch`).
2. **`vhm19` (*Dynjandisá*) — `Q_U_FULL_SITE`:** near earliest site-level discharge `1956-08-12`.
3. **`V313` (*Brúará, Dynjandi*) — `W_L_SK`:** near earliest raw `cm -> m` sensor stage `1998-10-01` (verifying `source_unit="cm"`, `unit="m"`, `×0.01` conversion, and `is_imo.quality` annotations).
4. **`V289` (*Upptyppingar II*) — `TWATER_L`:** near earliest water temperature `1999-04-18` (verifying `°C -> degC`).

Also document explicitly in the Step 6 verification report that IMO's static WISKI Web X portal exposes only the three filter Parquets and Zarr v2 stores — no separate older manual spot-gauging endpoint exists on the portal.

### 2.3 Private Archive Retention and Controlled `verify.py` Certification (`RivRetrieve/verification-evidence`)

Base the private archive PR on `RivRetrieve/verification-evidence` `origin/main` (`8dc8ad9`+):
- Retain all genuine live Step 6 IMO HTTP/Zarr captures (the 10 E-STREAMS comparison gauges + the historical-reach / `1968`-boundary probes) with SHA-256 receipts in a new release collection (e.g., `is_imo-verification-2026-12-20-v1`), registered in **`inventory/collections.json`** and **`archive/test_bindings.py`** (binding `maintenance/observations/is_imo/retrieval` → `maintenance/observations/is_imo/retrieval/verification_web`, matching `de_rlp` and `is_imo`'s Step 4 `retrieval_web` layout).
- Retain the Step 6 comparison report (`research/is-imo-estreams-comparison.md`) and summary hydrograph figure (`research/assets/is-imo-estreams-comparison.png`), and **append a Step 6 summary section to the continuing research record `research/is-imo-source-access.md`** linking `research/is-imo-estreams-comparison.md`.
- Add `tests/source/test_is_imo_verification.py` (following `test_be_wal_verification.py` / `test_ee_est_verification.py`) verifying receipt integrity and replaying the retained Step 6 Zarr captures offline through RivRetrieve's driver/public API — asserting identities, timestamps, units, converted values, annotations, and `cache="reuse"` (`0` HTTP calls on second fetch).
- Wire the second `is_imo` private cohort (`is_imo_retrieval`) into `verify.py`:
  - `PRIVATE_TESTS["is_imo_retrieval"] = ("is_imo", ("test_is_imo_retrieval.py", "test_is_imo_verification.py"))`
  - `if "maintenance/observations/is_imo/retrieval" in public_requirements: private_cohorts.add("is_imo_retrieval")`
  so controlled `verify.py` executes both `is_imo` private cohorts (`is_imo` and `is_imo_retrieval`, covering all three private test modules: `test_is_imo_catalogue.py`, `test_is_imo_retrieval.py`, `test_is_imo_verification.py`).

### 2.4 Public Repository Verification and Shared-Suite Enrollments (`RivRetrieve` on `port/is-imo`)

Enroll `is_imo` in the shared public verification suites and verify every gate on `port/is-imo`:
1. **`tests/test_station_metadata_areas.py`:** Enroll `is_imo` in `SOURCE_FIELDS` (`{}` — matching `ar_ina`/`au_bom`/`it_arpae` since `drainage_area` and `elevation` are withheld in v1), `@pytest.mark.derived(...)` (`maintenance/catalogue/is_imo/official`), and the `native_path` conditional (`maintenance/catalogue/is_imo/official/native.parquet`) so `test_projection_preserves_every_native_scalar[is_imo]` passes under `verify.py`.
2. **`tests/test_live_numeric_values.py`:** Add an `is_imo` numeric-value guard test marked `@pytest.mark.recorded("maintenance/observations/is_imo/retrieval")` that respects `is_imo`'s binary IEEE-754 `<f8` Zarr contract:
   - Because `parse.parse(payload, config)` intentionally raises `FatalContractError` for unpaired payloads, test via `parse_zarr_chunk(...)` (or `IsImoRequestPlanner` replay on a retained Blosc1-LZ4 `data/{i}.0` chunk paired with its `time/{i}` chunk).
   - Verify finite values succeed, **IEEE `NaN` is preserved as a valid unmeasured slot** in `is_imo.quality` (`ObservationAnnotationTable.from_slot_rows`, zero `NaN` in `rows["value"]`), and **`+Infinity` / `-Infinity`** are rejected (`UnsupportedSourceStructureError` / `OutcomeStatus.FAILED` with `source.unsupported_structure`). Do **not** force textual-CSV `BAD` tokens onto binary `<f8` or break Step 3/4's `NaN` unmeasured-slot contract.
3. **`tests/test_public_representative_source_series.py`:** Enroll `is_imo` with `@pytest.mark.recorded("maintenance/observations/is_imo/retrieval")` replaying a **complete Step 6 `verification_web` capture** (not Step 4's partial `V414` chunk 14/28 captures, which omit intermediate binary-search probes) to certify `rr.fetch(..., receipts=True)`, `STORE_EXCERPT`, and bundle round-trips — and to automatically trigger the `is_imo_retrieval` cohort in `verify.py`.
4. **Packaging & discovery contracts:** Extend `tests/test_packaging_carries_catalogues.py` to assert `"station_codes.json"` is packaged for `is_imo`, run `tests/test_packaging_excludes_catalogue_build_inputs.py`, verify built-wheel distribution contents, and spot-check cold-process catalogue discovery (`tests/benchmarks/catalogue_discovery.py`).
5. **Full offline & controlled `verify.py` certification:**
   - Offline contracts (`pytest --logic-only`, `ruff check`, `ruff format --check`, `ty check`): `tests/test_is_imo_*`, `tests/test_provider_declaration.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_provider_service_policies.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_descriptor.py`, `tests/test_station_metadata.py` (run unfiltered — not parametrized with `-k is_imo`), `tests/test_reference_contracts.py`, `tests/test_coverage_map.py`, `tests/test_documentation.py`, `tests/test_packaging_carries_catalogues.py`, and `tests/test_packaging_excludes_catalogue_build_inputs.py`.
   - Controlled `verify.py --catalogue-inputs --reviewed-declaration-sha <reviewed-code-sha>` executing `tests/test_catalogue_origin_certification.py`, `tests/test_station_metadata_areas.py`, `tests/test_catalogue_descriptor.py`, `tests/test_live_numeric_values.py`, and `tests/test_public_representative_source_series.py` (filtered to `is_imo` where parametrized) so both `is_imo` and `is_imo_retrieval` private cohorts run cleanly with zero skipped tests and spotless checkouts.
   - If Step 6 uncovers any genuine production defect, fix it test-first in the same Step 6 PR; otherwise keep production and shared engine code untouched.

---

## 3. Scope Boundaries and Explicit Exclusions

- **No external dataset downloads:** Use `/Users/nascimth/Documents/data/EStreams` locally; never download LamaH-Ice or other multi-hundred-MB archives from HydroShare/Zenodo.
- **No E-STREAMS redistribution or private data leaks:** Never commit E-STREAMS CSVs/attributes or IMO `external_web_visible != true` rows into either repository or GitHub comments.
- **No Step 7 or Step 8 work:** Full English user documentation (`docs/providers/is_imo.md` guide, examples, and regenerating `docs/assets/coverage-map.png`) belongs to Step 7 (`#1394`). Final manual review and merge to `main` belong to Step 8 (`#1395`).
- **Tracker rule:** Keep `#870` unchecked (`- [ ] 🚧`) until Step 8 merges to `main`.
- **Target branch discipline:** Never open PRs against `main` in `RivRetrieve/RivRetrieve`; target `port/is-imo` exclusively.

---

## 4. Externally Observable Evidence of Success

1. `RivRetrieve/verification-evidence` `main` merges the Step 6 archive PR containing:
   - Released collection `is_imo-verification-2026-12-20-v1` (genuine live Step 6 IMO Zarr captures + receipts) registered in `inventory/collections.json` and `archive/test_bindings.py`;
   - `research/is-imo-estreams-comparison.md` (including per-gauge `published_record_start_date`, all 40 matched gauges, 10-gauge `2015–2019` comparison statistics with `n > 0` pairs and lag-0 vs lag-±1 check, discrepancies investigated, and the historical-reach probes) and `research/assets/is-imo-estreams-comparison.png`;
   - Updated `research/is-imo-source-access.md` appending the Step 6 summary and linking `research/is-imo-estreams-comparison.md`;
   - `tests/source/test_is_imo_verification.py` and `verify.py` cohort wiring (`is_imo_retrieval`).
2. Public Step 6 PR lands on `port/is-imo` (independently reviewed, zero unintended closing references) enrolling `is_imo` in `test_station_metadata_areas.py`, `test_live_numeric_values.py`, `test_public_representative_source_series.py`, and `test_packaging_carries_catalogues.py` (`station_codes.json`), plus any verified bug fixes if discovered.
3. Controlled `verify.py` passes cleanly against the reviewed `port/is-imo` commit SHA and merged `RivRetrieve/verification-evidence` `main` SHA, executing both `is_imo` private cohorts (`is_imo` and `is_imo_retrieval`, covering all three private test modules: `test_is_imo_catalogue.py`, `test_is_imo_retrieval.py`, `test_is_imo_verification.py`) and the selected public certification/recorded tests with zero skipped tests and spotless checkouts.
4. Wheel packaging and cold-process discovery checks pass cleanly.
5. Effort `#1393` is explicitly closed only after post-merge target verification, and `#870` is updated (still `- [ ] 🚧`, next: Step 7 `#1394`).

---

## 5. Open Implementation Details

Left to the implementing agent within the constraints above:
- Exact short bounded windows around each earliest-record probe (`1932-09`, `1956-08`, `1968-04`, `1998-10`, `1999-04`) to keep retained Zarr captures compact (1–2 chunks per probe) while confirming non-empty verified rows.
- Exact figure layout, summary statistics (e.g., Pearson `r`, Spearman `ρ`, NSE/KGE, median absolute/relative difference, lag-0 vs lag-±1 correlation), and discrepancy notes in `research/is-imo-estreams-comparison.md`.
- Exact Zarr capture/replay helper structure in `tests/source/test_is_imo_verification.py` and release packing via the existing `RivRetrieve/verification-evidence` tooling.
