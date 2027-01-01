# Germany (Berlin) Wasserportal Berlin (`de_berlin`) — Step 6: Verification

- **Program:** `RivRetrieve/RivRetrieve#338` (tracked in `#870`)
- **Effort issue:** `RivRetrieve/RivRetrieve#1831` — *Germany (Berlin) port: 6. Verification*. Implementing and verifying this vision completes `#1831` and authorizes closing `#1831` on verified delivery on `port/de-berlin` and `RivRetrieve/verification-evidence` `main`.
- **Target branches:** `port/de-berlin` in `RivRetrieve/RivRetrieve` (**never `main`**; zero shared-engine `src/` modifications) and `main` in `RivRetrieve/verification-evidence`.
- **Prior steps:** Step 1 (`#1834`, closed), Step 2 (`#1830`, closed), Step 3 (`#1828`, closed), Step 4 (`#1832`, closed), Step 5 (`#1829`, closed; `port/de-berlin` at `755e02b3`).
- **Guide:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#6-verification).

## Desired outcome

Produce complete, reproducible, independently verified evidence that `de_berlin`'s packaged catalogue, runtime routing, columnar CSV/WaterML XML parsing, observation annotations, cache reuse, historical reach, and hydrological values are accurate end-to-end through RivRetrieve's public API (`rr.find`, `rr.pick`, `rr.metadata`, `rr.series`, `rr.fetch`, `result.to_polars(annotations=True)`), certified by controlled `verify.py` and an independent E-STREAMS hydrological cross-check.

## Verification scope and deliverables

1. **Genuine live Step 6 verification capture collection (`de_berlin-verification-2026-12-31-v1`):**
   - Capture live, unmodified Wasserportal Berlin `station.php` responses at polite `>= 1.0 s` spacing, archived with `archive intake` → `archive publish` to private GitHub Releases and verified byte-for-byte via `archive fetch` SHA-256 parity (deleting temporary local staging directories immediately after verification):
     - **Full E-STREAMS matched cohort (`12 / 12` active `DE_BE` gauges):** `5803200` (*Tiefwerder*), `5826701` (*Neue Fahlenbergbrücke*), `5827101` (*Fähre Rahnsdorf*), `5827700` (*Sophienwerder*), `5861200` (*Wiesengrund*), `5862811` (*Schmöckwitz US*), `5864800` (*Wuhletal*), `5864801` (*Am Kienberg*), `5866301` (*Zoo*), `5867401` (*Bürgerpark*), `5867900` (*Eisenbahnbrücke*), `5870100` (*Lichterfelde*) — full daily `odf` `tw` archives covering both the `2017-01-01..2022-12-31` E-STREAMS overlap and earliest-available historical depth (including `1960-11-01` on `5827700` and `1986-11-01` on `5803200`).
     - **Explicit historical-depth check:** Verify earliest-available retrieval near `1960-11-01` on `5827700` (with retry if cold-query transient occurs), confirming Wasserportal Berlin's historical depth is genuinely retrievable through `rr.fetch` (not only the modern comparison window).
     - **All 3 operators and all 3 parameter families × 3 granularities:**
       - Land Berlin: `5827700` stage XML `tw` & `mw` and CSV `ew`, `5870100` discharge CSV `mw` & `ew`, `141` (*MS Mühlendammschleuse*) water temperature CSV `tw`, `mw`, `ew` (verifying `occurrence_timestamp` annotations via `result.to_polars(annotations=True)` and single-request multi-column coalescing).
       - WSV: `580430` (*Ketzin*) stage XML `tw`, discharge CSV `tw` & genuine 15-min `ew`; `582720` (*Berlin-Mühlendamm OP*) daily-only `wdf` `ew` (`OutcomeStatus.UNSUPPORTED`).
       - Land Mecklenburg-Vorpommern: `5811000` (*Bolt OP*) stage XML `tw` & `mw` (including `PNP - 7.77 = 52.23` missing-sentinel check), discharge CSV `tw` & genuine 15-min `ew`.

2. **Independent E-STREAMS hydrological cross-check (local dataset `/Users/nascimth/Documents/data/EStreams`):**
   - Reconcile all `13` `DE_BE` gauges in `estreams_gauging_stations.csv` against `de_berlin`'s `29` `discharge_daily_mean` gauges: `12 / 13` match with exact `station_id == gauge_id` and `0.0000–0.1109 km` separation (`DEBE0156` / `5815911` *Tegelort* ended `2021-05-25` and is absent from `messwerte.php?thema=odf`).
   - Compare **all `12 / 12` matched `DE_BE` gauges** (full census, zero selection bias) over `2017-01-01..2022-12-31` (`2,191` calendar days per gauge) retrieved through RivRetrieve's public `rr.fetch` API without shifting, filtering, or fitting values (unit parity: `m3/s` vs `m3/s`, factor `1.0`).
   - Compute per-gauge metrics (`n`, gap parity, exact match `0.000`, `<= 0.01`, bias, MAE, RMSE, max `|dQ|`, NSE, KGE, lag `-1 / 0 / +1` day Pearson `r`), audit any non-trivial discrepancies, and generate multi-panel comparison hydrograph plots (`research/assets/de-berlin-estreams-comparison.png`) and report (`research/de-berlin-estreams-comparison.md`) in `RivRetrieve/verification-evidence`.

3. **Private verification replay suite (`RivRetrieve/verification-evidence`):**
   - Bind `de_berlin-verification-2026-12-31-v1` in `archive/test_bindings.py` and register it in `inventory/collections.json`.
   - Add `tests/source/test_de_berlin_verification.py` verifying SHA-256 receipts for all retained Step 6 captures, replaying genuine retained responses end-to-end through `de_berlin`'s live stages and public `rr.fetch` (checking series identities, timestamps, numeric values against independently parsed raw expectations, `PNP - 7.77` and `-777` masking, summer-DST deduplication, `occurrence_timestamp` annotations, WSV `wdf` `ew` `UNSUPPORTED`, `cache="reuse"` with 0 outbound HTTP calls, and earliest-depth historical reach).

4. **Controlled `verify.py` and distribution verification:**
   - Run `python -B verify.py` from a clean detached `RivRetrieve-evidence` worktree against `port/de-berlin` certifying `de_berlin` catalogue origin rebuild (`tests/test_catalogue_origin_certification.py`), provider descriptor, station metadata sources (`tests/source/test_station_metadata_sources.py`), and `tests/source/test_de_berlin_verification.py`. Immediately delete the 6 heavy ephemeral `verify.py` subdirectories (`cache`, `rivretrieve-environment`, `archive-environment`, `home`, `evidence`, `test-inputs`) after inspecting logs.
   - Verify offline `tests/test_catalogue_lazy_pushdown.py`, `docs/scripts/metadata_fields.py --check`, and Python sdist/wheel packaging (confirming `de_berlin` packaged `catalogue/*` and `parse.py`/`fetch.py`/`config.py`/`plugin.py` are bundled cleanly).

## Explicit boundaries

- **Zero shared-engine `src/` changes** on `port/de-berlin`.
- Do not modify `de_berlin` production code unless Step 6 uncovers a confirmed defect (if a defect is found, fix with a regression test in a targeted PR on `port/de-berlin` before re-running `verify.py`).
- All PRs in `RivRetrieve/RivRetrieve` target `port/de-berlin` (never `main`).
