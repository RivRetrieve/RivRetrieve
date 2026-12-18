# Israel Water Authority (`il_iwa`) — Step 3: Series Identity and Physical Meaning

- **Effort issue:** [RivRetrieve/RivRetrieve#1311](https://github.com/RivRetrieve/RivRetrieve/issues/1311) — **implementing and verifying this vision completes `#1311`**.
- **Parent Program:** [RivRetrieve/RivRetrieve#382](https://github.com/RivRetrieve/RivRetrieve/issues/382) (do **not** close `#382` or modify its assignee).
- **Target branches:** **`port/il-iwa`** (**never `main`**) for `RivRetrieve/RivRetrieve`, and `main` for `RivRetrieve/verification-evidence`.
- **Workflow reference:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning) (Step 3 of 8; Step 8 `#1316` remains the manual-review stop gate).

---

## 1. Desired Outcome and Why It Matters

Upgrade the Israel Water Authority (`il_iwa`) provider port on `port/il-iwa` from its Step 2 placeholder physical facts (`unknown` / `not_established`, `admission="unsupported"`) to verified, evidence-bound **series identities**, **physical facts**, **unit-code normalizations**, and **observation annotation schemas** across all five admitted products, backed by a bounded Step 3 empirical capture campaign in `RivRetrieve/verification-evidence` and recertified format-v3 packaged catalogue artifacts.

Completing Step 3 lets callers discover and filter `il_iwa` series offline with truthful physical semantics (for example, `rr.find(provider="il_iwa", quantity="discharge", frequency="P1D", statistic="mean")`), ensures unestablished source facts (`time_zone`, `day_definition`, `vertical_reference`, `vertical_datum`, irregular `frequency`, concurrent peak-stage `statistic`) remain explicitly `SOURCE_SILENT` rather than guessed, and establishes the exact `series.py` and `annotations.py` contracts that Step 4 (`#1312`) and Step 5 (`#1313`) will share between catalogue publication and live parsing.

---

## 2. Established Baseline from Steps 1 and 2

Steps 1 (`#1309`) and 2 (`#1310`) are merged on `port/il-iwa` (commit `b758c1c8`) and `RivRetrieve/verification-evidence` (`main`, commit `f585a8aa`):

- **Access route & pacing:** Anonymous HTTPS JSON via `https://data.gov.il/api/3/action/` (`package_show`, `datastore_search`), `User-Agent: RivRetrieve`, serial pacing `>= 1.15 s` (`il_iwa.data_gov_il` operating recommendation: `1.0 s`, `max_in_flight=1`). Direct CSV downloads on `e.data.gov.il` and portal HTML pages return CloudFront `HTTP 403`; `datastore_search_sql` returns HTML `404` on `FROM` queries.
- **Station catalogue (`hydro_station`, `a0522b41-00ad-4367-a00a-2d97b050ec1d`):** `459` canonical stations (`458` ITM `EPSG:2039` → `EPSG:4326`, station `17141` `crs="unknown"`), `2,295` `station_products` rows across 5 products (`248` union selectable stations; `37` `hidrograph`-only orphan IDs excluded).
- **Three in-scope observation CKAN packages and five products:**
  1. **`level_discharge`** (`https://data.gov.il/dataset/level_discharge`, 8 period resources, `1,902,190` rows, `180` available stations):
     - Product: `level_discharge_daily_discharge`.
     - Package note states daily volumes (`מ"ק`) and daily mean discharge (`מ"ק/שניה`) computed from stage measurements via rating curves.
     - Schema columns: `זיהוי תחנה הידרומטרית`, `שם תחנה הידרומטרית`, `שם תחנה באנגלית`, `תאריך` (`DD/MM/YYYY`), `נפח יומי (מ''ק)`, `ספיקה יומית ממוצעת (מ''ק/שניה)`, `שנה הידרולוגית` (`YYYY/YYYY`).
     - **Known header variation (verified across all 8 resources in Step 2):** Only resource `LD[1]` (`1960 עד 1980`, UUID `0cffea1d-3213-4345-9dcc-0bd97820f3b7`) uses `נפח יומי (מטר קוב)` and `ספיקה יומית ממוצעת (מטר קוב/שניה)`; the other 7 resources use `מ''ק` and `מ''ק/שניה`.
     - **Observed low-flow rounding:** In `LD[1]` (`2105`, `01/10/1966`), `נפח יומי = 12.96 m³` while `ספיקה יומית ממוצעת = 0` (`12.96 / 86400 = 0.00015 m³/s`, rounded to 2 decimal places).
  2. **`hidrograph`** (`https://data.gov.il/dataset/hidrograph`, 4 period resources, `3,203,924` rows):
     - Products: `hidrograph_event_discharge` (`195` available stations) and `hidrograph_event_stage` (`182` available stations).
     - Package note states instantaneous discharge (`ספיקה רגעית`, `מ"ק/שניה`) computed from height measurements via rating curves, noting that values may change when a station's rating curve is updated.
     - Schema columns (uniform across all 4 resources): `זיהוי תחנה`, `שם תחנה`, `שם תחנה באנגלית`, `שנה הידרולוגית`, `זמן מדידת ספיקה` (`DD/MM/YYYY HH:MM:SS`), `רום המים (מ')`, `ספיקה (מ''ק/שנייה)`, `סוג נתון`, `סוג זרימה`, `סוג רשומה`.
     - **Observed segment boundaries (`2105`, Step 1 witness):** Piecewise-linear breakpoint hydrograph split into segments (`התחלת קטע` start, `נקודה פנימית` interior, `סיום קטע` end). Adjacent segments emit two rows at the exact same timestamp (for example, `01/05/2024 00:00:00`: `סיום קטע` has `Q=0.0, H=2.78`, `התחלת קטע` has `Q=0.0, H=None`).
  3. **`maxdischarge_yearlyvolume`** (`https://data.gov.il/dataset/maxdischarge_yearlyvolume`, 1 resource `fe88ac88-8c30-4b33-9ea8-ea6a050e0951`, `7,564` rows, 0 duplicate `(station_id, שנה הידרולוגית)` pairs):
     - Products: `maxdischarge_annual_peak_discharge` (`247` available stations) and `maxdischarge_annual_peak_stage` (`220` available stations).
     - Package note states annual maximum discharge (`ספיקה רגעית מקסימלית שנתית`, `מ"ק/שניה`) and annual volume (`מלמ"ק`) classified by hydrological year (`שנה הידרולוגית`).
     - Schema columns: `זיהוי תחנה`, `שם תחנה בעברית`, `שם תחנה באנגלית`, `שנה הידרולוגית`, `נפח שנתי (מלמ''ק)`, `ספיקה מקסימלית (מ''ק/שניה)`, `תאריך המדידה` (`DD/MM/YYYY`), `שעת המדידה` (`HH:MM:SS`), `רום המים (מ')`, `הערות`.
     - **Full 7,564-row audit (verified from retained Step 1 capture):** All `5,738` non-zero peak discharge rows carry both `תאריך המדידה` and `שעת המדידה`; `365` dry-year `Q == 0` rows leave both date and time blank (while `189` other `Q == 0` rows carry a nominal date such as `01/09/YYYY 00:00:00`). Stage (`רום המים (מ')`) includes `13` negative values down to `-212.43 m` at Jordan–Deganya (`31198`) and `-232.8 m` at Tavor (`35150`), demonstrating that `רום המים (מ')` is not guaranteed to be local staff-gauge height above gauge zero.
- **Existing evidence & research record:** All Step 1 and Step 2 captures, findings, and caveats live in `RivRetrieve/verification-evidence` (`research/il-iwa-source-access.md`, `declarations/il_iwa/catalogue.json`, `verification/il_iwa/catalogue.py`). Continue updating that single research record rather than starting a second one.

---

## 3. Settled Step 3 Decisions

### 3.1 Series Identity, Physical Facts, Units, and Admission (`series.py`)

Create `src/rivretrieve/_internal/providers/il_iwa/series.py` (free of network, filesystem, and runtime configuration I/O, using `@lru_cache` on static constructors and `stable_id` following `bg_nimh/series.py` / `it_arpae/series.py`) defining `SourceIdentity`, `SourceUnitCodeDefinition`, `PhysicalFacts`, `SourceSeries`, and `SourceDescription` for all five products:

| Product ID | Quantity | Source unit code(s) → `normalized_unit` | `frequency` | `statistic` | `temporal_support` | `day_definition` | `timestamp_anchor` | `time_zone` | `vertical_reference` / `vertical_datum` | `clipping_axis` |
|---|---|---|---|---|---|---|---|---|---|---|
| `level_discharge_daily_discharge` | `discharge` (`KNOWN`) | `מ''ק/שניה` (and `LD[1]` `מטר קוב/שניה`) → `m3/s` | `P1D` (`KNOWN`) | `mean` (`KNOWN`) | `SOURCE_SILENT` | `SOURCE_SILENT` | `SOURCE_SILENT` | `SOURCE_SILENT` | `SOURCE_SILENT` / `SOURCE_SILENT` | `CALENDAR_DATE` |
| `hidrograph_event_discharge` | `discharge` (`KNOWN`) | `מ''ק/שנייה` → `m3/s` | `SOURCE_SILENT` | `instantaneous` (`KNOWN`) | `instantaneous` (`KNOWN`) | `SOURCE_SILENT` | `measurement_time` (`KNOWN`) | `SOURCE_SILENT` | `SOURCE_SILENT` / `SOURCE_SILENT` | `SOURCE_TIMESTAMP` |
| `hidrograph_event_stage` | `stage` (`KNOWN`) | `מ'` → `m` | `SOURCE_SILENT` | `instantaneous` (`KNOWN`) | `instantaneous` (`KNOWN`) | `SOURCE_SILENT` | `measurement_time` (`KNOWN`) | `SOURCE_SILENT` | `SOURCE_SILENT` / `SOURCE_SILENT` | `SOURCE_TIMESTAMP` |
| `maxdischarge_annual_peak_discharge` | `discharge` (`KNOWN`) | `מ''ק/שניה` → `m3/s` | `P1Y` (`KNOWN`) | `max` (`KNOWN`) | `SOURCE_SILENT` | `SOURCE_SILENT` | `start` (`KNOWN`) | `SOURCE_SILENT` | `SOURCE_SILENT` / `SOURCE_SILENT` | `SOURCE_TIMESTAMP` |
| `maxdischarge_annual_peak_stage` | `stage` (`KNOWN`) | `מ'` → `m` | `P1Y` (`KNOWN`) | `SOURCE_SILENT` | `SOURCE_SILENT` | `SOURCE_SILENT` | `start` (`KNOWN`) | `SOURCE_SILENT` | `SOURCE_SILENT` / `SOURCE_SILENT` | `SOURCE_TIMESTAMP` |

Key settled contracts:
- **Unit normalization:** Use explicit `SourceUnitCodeDefinition` objects mapping the exact Hebrew publisher unit strings (`מ''ק/שניה`, `מטר קוב/שניה`, `מ''ק/שנייה`, `מ'`) to `m3/s` and `m`, so all five products resolve to `Admission(status="supported", factor=1.0, offset=0.0)`. Keep each `SourceUnitCodeDefinition.namespace` identical to the owning `SourceIdentity.namespace`, and ensure every `catalogue:il_iwa:<fact>` evidence string referenced by `PhysicalFacts`, `SourceUnitCodeDefinition`, or `SourceIdentity` is declared in `provenance`. Because `PhysicalFacts` carries one `source_unit` per fact segment, the catalogue's `level_discharge_daily_discharge` segment should declare the primary package unit (`מ''ק/שניה` → `m3/s`, used by 7 of 8 resources and the package note) while `series.py` also exposes the `LD[1]` (`1960 עד 1980`) `SourceUnitCodeDefinition` (`מטר קוב/שניה` → `m3/s`) for Step 4/5 multi-resource parsing.
- **Explicit `SOURCE_SILENT` states:** Construct unestablished source facts explicitly as `EvidenceFact(state=EvidenceState.SOURCE_SILENT)` (following `bg_nimh/series.py`) rather than relying on the default `EvidenceFact()`, which emits `NOT_ESTABLISHED`.
- **Hydrological-year anchoring for `maxdischarge_yearlyvolume`:** Anchor each annual-peak observation row's `time` to the hydrological year start (`YYYY-10-01 00:00:00` derived from `שנה הידרולוגית`, `frequency="P1Y"`, `timestamp_anchor="start"`), and preserve exact `תאריך המדידה` and `שעת המדידה` verbatim in observation annotations. This preserves all `365` dry-year `Q == 0` rows that omit peak date/time without fabricating peak timestamps.
- **`maxdischarge_annual_peak_stage` statistic:** Keep `statistic=SOURCE_SILENT` because `רום המים (מ')` in `maxdischarge_yearlyvolume` is the stage concurrent with the annual peak discharge event and is not independently documented as the annual maximum stage.
- **Irregular `hidrograph` cadence and verbatim segment boundaries:** Keep `frequency=SOURCE_SILENT` (matching RivRetrieve's irregular-series precedent in `ar_ina` and `be_wal`). Preserve provider rows **verbatim** at segment boundaries (`סיום קטע` and `התחלת קטע` sharing the same timestamp) so segment-boundary qualifiers (`record_type`, `data_type`, `flow_type`) are never silently discarded. (Verify in Step 3 empirical probes whether consecutive CKAN period resources ever duplicate rows across hydrological-year boundaries.)
- **Unstated temporal & vertical facts stay `SOURCE_SILENT`:** Keep `time_zone`, `day_definition`, `vertical_reference`, and `vertical_datum` as `EvidenceState.SOURCE_SILENT` unless official retained publisher text explicitly establishes them. Do not infer `Asia/Jerusalem` or `00:00–24:00` from empirical timestamps alone; record empirical findings honestly in `research/il-iwa-source-access.md` for Step 7 documentation caveats.
- **No synthetic variants:** `SourceSeries.variant = None` for all five products. Do not split `hidrograph` by `סוג נתון` (`מדודים` / `משוחזרים`) or `סוג זרימה` (`תקין` / `גאות`); carry them as observation annotations.
- **Catalogue `products.parquet` parity:** Project `products.parquet` deterministically from `PhysicalFacts` via `product_row(provider_id, product_id, native_id, facts)` (`src/rivretrieve/_internal/catalogues/products.py`), without manual `period_type`/`period_anchor` overrides.

### 3.2 Observation `AnnotationSchema` Definitions (`annotations.py`)

Create `src/rivretrieve/_internal/providers/il_iwa/annotations.py` declaring three observation-scoped `AnnotationSchema` definitions (`AnnotationScope.OBSERVATION`) with plain Polars types, verified descriptions (no placeholders), and official `https://data.gov.il/...` `reference_url` links placed on each **`AnnotationField`** (not on `AnnotationSchema`, which forbids extra attributes), preserving all Hebrew text verbatim.

Because `AnnotationBundle._resolve_requested_fields` requires identical `AnnotationField` definitions (`name`, `dtype`, `description`, `reference_url`) whenever the same field name appears across multiple schemas in a multi-package fetch, define **one shared `HYDROLOGICAL_YEAR_FIELD`** (`name="hydrological_year"`, `dtype="String"`, shared `description`, shared `reference_url="https://data.gov.il/organization/water_authority"`, following `ca_eccc/annotations.py`'s shared `SYMBOL_FIELD` pattern) and reuse it in all three schemas:

1. **`il_iwa.level_discharge`**:
   - `daily_volume_m3` (`Float64`, `reference_url="https://data.gov.il/dataset/level_discharge"`): Daily total runoff volume in cubic metres from `נפח יומי (מ''ק)` (or `נפח יומי (מטר קוב)` in `1960 עד 1980`); explains low-flow days where positive daily volume rounds `ספיקה יומית ממוצעת` to `0`.
   - `HYDROLOGICAL_YEAR_FIELD` (`hydrological_year`, `String`, `reference_url="https://data.gov.il/organization/water_authority"`): Publisher hydrological year label (`שנה הידרולוגית`, e.g., `"2023/2024"`, Oct 1 – Sep 30).
2. **`il_iwa.hidrograph`**:
   - `data_type` (`String`, `reference_url="https://data.gov.il/dataset/hidrograph"`): Verbatim Hebrew `סוג נתון` qualifier (exact observed vocabulary established in Step 3 empirical probes, e.g., `"מדודים"`, `"משוחזרים"`).
   - `flow_type` (`String`, `reference_url="https://data.gov.il/dataset/hidrograph"`): Verbatim Hebrew `סוג זרימה` qualifier (exact observed vocabulary established in Step 3 empirical probes, e.g., `"תקין"`, `"גאות"`).
   - `record_type` (`String`, `reference_url="https://data.gov.il/dataset/hidrograph"`): Verbatim Hebrew `סוג רשומה` breakpoint role (exact observed vocabulary established in Step 3 empirical probes, e.g., `"התחלת קטע"`, `"נקודה פנימית"`, `"סיום קטע"`).
   - `HYDROLOGICAL_YEAR_FIELD` (`hydrological_year`, `String`, shared definition above).
3. **`il_iwa.maxdischarge_yearlyvolume`**:
   - `HYDROLOGICAL_YEAR_FIELD` (`hydrological_year`, `String`, shared definition above).
   - `peak_date` (`String`, `reference_url="https://data.gov.il/dataset/maxdischarge_yearlyvolume"`): Verbatim peak measurement date (`תאריך המדידה`, `DD/MM/YYYY`), or `null` on undated dry-year rows.
   - `peak_time` (`String`, `reference_url="https://data.gov.il/dataset/maxdischarge_yearlyvolume"`): Verbatim peak measurement clock time (`שעת המדידה`, `HH:MM:SS`), or `null` on undated dry-year rows.
   - `annual_volume_mcm` (`Float64`, `reference_url="https://data.gov.il/dataset/maxdischarge_yearlyvolume"`): Annual total runoff volume in million cubic metres (`נפח שנתי (מלמ''ק)`).
   - `notes` (`String`, `reference_url="https://data.gov.il/dataset/maxdischarge_yearlyvolume"`): Verbatim Hebrew remark/provenance text (`הערות`), or `null` when blank.

### 3.3 Bounded Step 3 Empirical Capture Campaign (`RivRetrieve/verification-evidence`)

Run a bounded, polite serial CKAN capture campaign (`>= 1.15 s` spacing, `User-Agent: RivRetrieve`, anonymous `datastore_search`), archive it through `archive intake` + `archive publish` as `il_iwa-series-meaning-2026-12-18-v1` (verified via independent `archive fetch`), register it in `inventory/collections.json` and `archive/test_bindings.py`, and bind it in `declarations/il_iwa/catalogue.json` (`status: "step3_series_identity_and_physical_meaning"`).

The bounded probes must cover multiple stations across distinct basins (e.g., northern perennial karst headwaters such as Banyas/Dan/Jordan-Deganya, coastal ephemeral streams such as Keziv `2105` / Ayalon / Soreq, and southern arid wadis) and multiple decades (`1960 עד 1980` through `2020 ואילך`) to verify and document:
1. **Qualifier vocabularies:** Distinct values of `סוג נתון`, `סוג זרימה`, and `סוג רשומה` observed across multiple `hidrograph` stations and resources (so `annotations.py` field descriptions state verified, exact vocabularies rather than guesses).
2. **`0` vs `null` and rounding behavior:** Distinguishing zero-flow dry periods from `null` unmeasured values in `level_discharge` and `hidrograph`, and quantifying the `level_discharge` low-flow rounding where `נפח יומי > 0` while `ספיקה יומית ממוצעת == 0`.
3. **Temporal & hydrological-year empirical checks:** Verify min/max `תאריך` per `שנה הידרולוגית` in `level_discharge` to empirically back the Oct 1 – Sep 30 hydrological-year boundary (`YYYY-10-01` start anchor); inspect `hidrograph` timestamps around Israel DST transitions (spring forward / autumn fall back); and compare `level_discharge` daily mean discharge against `hidrograph` piecewise-linear integration on a flood event (00:00–24:00 vs 08:00–08:00) across more than one station — documenting findings in `research/il-iwa-source-access.md` while keeping `time_zone` and `day_definition` `SOURCE_SILENT` in `PhysicalFacts` unless official publisher text states them.
4. **Segment boundaries & cross-resource overlaps:** Checking whether segment-boundary pairs (`סיום קטע` / `התחלת קטע`) ever differ in `Q` or `H` across sampled stations, and checking hydrological-year transitions across adjacent `level_discharge` and `hidrograph` period resources (e.g., `2019/2020` boundary) for duplicate or overlapping rows.
5. **Stage distribution check:** Confirming `רום המים (מ')` ranges across basins (including below-sea-level Jordan Valley stations) to back `vertical_reference=SOURCE_SILENT` / `vertical_datum=SOURCE_SILENT`.

### 3.4 Catalogue Recertification and Evidence Binding

- Update `src/rivretrieve/_internal/providers/il_iwa/generate_catalogue.py` and `origins.py` so `build_catalogue` builds `products.parquet` and `SourceDescriptions` directly from `series.py` (linking `PhysicalFacts` evidence strings to Step 1/2/3 catalogue source facts in `origins.py` and registering `series.py` / `annotations.py` symbols in `CATALOGUE_BUILD_DECLARATIONS`).
- Keep `src/rivretrieve/_internal/providers/il_iwa/declaration.py` as `CatalogueOnly()`.
- Recertify all 16 packaged format-v3 catalogue files in `src/rivretrieve/_internal/providers/il_iwa/catalogue/` via controlled `verify.py --catalogue-inputs` (never copying `native.parquet` into `RivRetrieve`), and update `RivRetrieve/verification-evidence`'s `verification/il_iwa/catalogue.py`, `tests/source/test_il_iwa_catalogue.py`, and `tests/test_il_iwa_catalogue_evidence.py` to independently assert the Step 3 physical facts, unit definitions, `AnnotationSchema` contracts, and bounded Step 3 captures.
- Update `docs/_generated/reference-tables.md`, `docs/request-policies.md`, `docs/station-metadata.md`, and `docs/providers/il_iwa.md` if generated tables change.

---

## 4. Scope Boundaries and Explicit Exclusions

- **In scope for `#1311`:** Bounded Step 3 empirical capture & archive registration, `series.py`, `annotations.py`, updated `generate_catalogue.py` / `origins.py`, recertified format-v3 catalogue artifacts, unit tests (`tests/test_il_iwa_catalogue.py` + `tests/test_il_iwa_series.py` or equivalent), private evidence verifier & tests, and Step 3 section in `research/il-iwa-source-access.md`.
- **Explicitly out of scope (deferred to later Efforts):**
  - **Step 4 (`#1312`):** Retrieval behavior, CKAN resource routing, pagination, date filtering, error/empty-response handling, and `fetch.py` / `parse.py`.
  - **Step 5 (`#1313`):** Wiring `LiveStages` in `declaration.py`, live observation parsing, and public `rr.fetch` integration.
  - **Steps 6–8 (`#1314`–`#1316`):** Live observation verification, final provider documentation/benchmarks, and manual maintainer review into `main`.
- **Hard invariants:**
  - Every `RivRetrieve/RivRetrieve` PR targets **`port/il-iwa`**, never `main`.
  - Never commit `native.parquet`, raw retained capture bodies or receipts, private correspondence, or local acquisition-machine paths into the public `RivRetrieve` repository, public PRs, or public issues.
  - Never include `Closes`/`Fixes`/`Resolves` keywords in PR titles, bodies, commit messages, or merge payloads; close `#1311` explicitly only after post-merge verification on target branches.

---

## 5. Externally Observable Evidence of Success

1. **Private archive & evidence (`RivRetrieve/verification-evidence`, merged to `main`):**
   - `il_iwa-series-meaning-2026-12-18-v1` published, registered in `inventory/collections.json` (`archive validate` passes), and independently verified byte-identical via `archive fetch`.
   - `declarations/il_iwa/catalogue.json`, `archive/test_bindings.py`, `verification/il_iwa/catalogue.py`, `tests/source/test_il_iwa_catalogue.py`, `tests/test_il_iwa_catalogue_evidence.py`, and `research/il-iwa-source-access.md` updated and passing evidence unit tests.
2. **Public implementation & recertified catalogue (`RivRetrieve/RivRetrieve`, merged to `port/il-iwa`):**
   - Controlled `verify.py --catalogue-inputs` passes end-to-end against final committed SHAs of both repositories (private cohort + `test_catalogue_origin_certification.py -k il_iwa` green).
   - Unit tests cover all five products' `PhysicalFacts`, `SourceUnitCodeDefinition` normalizations, `Admission(status="supported")`, `facts_id` stability, all three `AnnotationSchema` definitions, and `SourceDescriptions` catalogue integration.
   - Offline public API checks on `port/il-iwa` (inspecting `_Selection` rows via `rr.series(rr.find(...))`) confirm:
     - `rr.series(rr.find(provider="il_iwa", quantity="discharge", frequency="P1D", statistic="mean"))` returns `level_discharge_daily_discharge` with `admission="supported"` and `unit="m3/s"`.
     - `rr.series(rr.find(provider="il_iwa", quantity="discharge", frequency="P1Y", statistic="max"))` returns `maxdischarge_annual_peak_discharge` with `admission="supported"`.
     - `rr.series(rr.find(provider="il_iwa", statistic="instantaneous"))` returns `hidrograph_event_discharge` and `hidrograph_event_stage` with `frequency_state="source_silent"` and `admission="supported"`.
     - `maxdischarge_annual_peak_stage` carries `frequency="P1Y"`, `statistic_state="source_silent"`, `vertical_reference_state="source_silent"`, and `admission="supported"`.
     - All 5 products retain `time_zone_state="source_silent"` and `day_definition_state="source_silent"` (unless explicitly established by retained publisher text).
   - `pytest --logic-only` (all applicable tests), `ruff check`, `ruff format --check`, and `ty check src/rivretrieve/_internal/providers/il_iwa` pass cleanly.
3. **Review, tracking, and handoff:**
   - Independent review approves both PRs before merge; CI is green with `closingIssuesReferences: []`.
   - Tracking issue `#870` updated (`Step 3 #1311 complete; ready for Step 4 #1312`), safe public handoff posted on `#1311`, `#1311` closed as `COMPLETED`, disposable worktrees removed, and `port/il-iwa` handoff checkout fast-forwarded cleanly for `grill-me 1312`.

---

## 6. Material Uncertainties Carried into Step 3 Probes

- **Full `hidrograph` qualifier vocabulary:** Only `מדודים`, `תקין`, `גאות`, `התחלת קטע`, `נקודה פנימית`, and `סיום קטע` were observed in the single-station Step 1 witness; Step 3 multi-station/multi-decade probes will establish whether additional codes (such as `משוחזרים` or others) appear and document the exact observed set.
- **Cross-resource boundary overlap:** Whether adjacent `level_discharge` or `hidrograph` CKAN period resources ever duplicate rows across hydrological-year transitions (e.g., `30/09` / `01/10`) will be checked empirically in Step 3 so Step 4's multi-resource planner handles it cleanly.
- **Stage-only / undated row edge case in `maxdischarge_yearlyvolume`:** Step 1's full `7,564`-row capture contains `1` row with non-null `רום המים (מ')`, null `ספיקה מקסימלית`, and blank `תאריך המדידה`, plus `39` rows with non-null `רום המים (מ')`, null `ספיקה מקסימלית`, and a date; because `maxdischarge_yearlyvolume` rows anchor to `שנה הידרולוגית` (`YYYY-10-01 00:00:00`), all such rows have a valid water-year timestamp and should be verified during Step 3 inspection.
