# Vision: Israel Water Authority (`il_iwa`) — Step 7 User Documentation

- **Effort issue:** [RivRetrieve/RivRetrieve#1315](https://github.com/RivRetrieve/RivRetrieve/issues/1315) ("Israel port: 7. User documentation")
- **Program issue:** [RivRetrieve/RivRetrieve#382](https://github.com/RivRetrieve/RivRetrieve/issues/382) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Target branch:** `port/il-iwa` (**never `main`** until Step 8 [#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316) manual review approves the completed port)
- **Depends on:**
  - Step 1 ([#1309](https://github.com/RivRetrieve/RivRetrieve/issues/1309)): `planning/visions/2026-12-17-il-iwa-source-scope-and-access.md`
  - Step 2 ([#1310](https://github.com/RivRetrieve/RivRetrieve/issues/1310)): `planning/visions/2026-12-18-il-iwa-station-catalogue-and-metadata.md`
  - Step 3 ([#1311](https://github.com/RivRetrieve/RivRetrieve/issues/1311)): `planning/visions/2026-12-18-il-iwa-series-identity-and-physical-meaning.md`
  - Step 4 ([#1312](https://github.com/RivRetrieve/RivRetrieve/issues/1312)): `planning/visions/2026-12-18-il-iwa-retrieval-behavior.md`
  - Step 5 ([#1313](https://github.com/RivRetrieve/RivRetrieve/issues/1313)): `planning/visions/2026-12-18-il-iwa-provider-integration.md`
  - Step 6 ([#1314](https://github.com/RivRetrieve/RivRetrieve/issues/1314)): `planning/visions/2026-12-19-il-iwa-verification.md`

Implementing and verifying this vision completes Effort #1315 only. It does **not** complete Program #382 or Step 8 final review, `main` alignment, and merge into `main` ([#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316)).

---

## Goal and Context

Following [Step 7: User documentation](../../docs/maintenance/provider-ports.md#7-user-documentation) and [docs/AGENTS.md](../../docs/AGENTS.md), replace the temporary Step 3 stub in `docs/providers/il_iwa.md` with the complete, live-verified user documentation page for the Israel Water Authority (`il_iwa`) provider, wire `il_iwa` into site navigation (`mkdocs.yml` and `docs/README.md`), and remove the em dash from `README.md`'s Israel row so all user-facing `il_iwa` documentation matches delivered behavior and repository documentation conventions.

No `RivRetrieve/verification-evidence` PR is required for Step 7.

---

## Current Repository State (Baseline: `port/il-iwa` `28d6acf7`)

- **Already synced in Steps 2–6:**
  - `docs/station-metadata.md` (includes `il_iwa` row: Hebrew station name `שם עברית`, main drainage basin `תחום התנקזות של נחל ראשי`, catchment area `שטח היקוות (קמ''ר)` in `km2`; passes `docs/scripts/metadata_fields.py --check`).
  - `docs/request-policies.md` and `docs/_generated/reference-tables.md` (include `il_iwa` service policy and all 5 products; pass `scripts/generate_reference.py --check`).
  - `docs/scripts/coverage_map.py` (maps `"il_iwa": "ISR"`).
  - `README.md` (updated provider count to 30 providers / 29 countries, Israel row `459` stations, footnote noting `459` station identities / `248` with verified non-null observations; line 58 currently contains an em dash: `Israel Water Authority — Hydrological Service`).
- **Remaining documentation gaps to deliver in Step 7:**
  - `docs/providers/il_iwa.md` currently holds only a 23-line Step 3 "Port in progress" stub with no worked example, no `"What you can retrieve"` table, no annotation documentation, and no terms/citation/sources sections.
  - `mkdocs.yml` (`nav:` → `Providers:`) does not yet list `providers/il_iwa.md`.
  - `docs/README.md` (`## Providers`) does not yet list `providers/il_iwa.md`.

---

## Settled Scope and Design Decisions

### 1. Files to update (on `port/il-iwa` only)

1. **`docs/providers/il_iwa.md`**: Complete provider page replacing the Step 3 stub (removing the "Port in progress" admonition).
2. **`mkdocs.yml`**: Add `- Israel (Water Authority): providers/il_iwa.md` alphabetically between `Ireland (OPW)` and `Italy (Emilia-Romagna, ARPAE)` under `nav` → `Providers`.
3. **`docs/README.md`**: Add `- [Israel: Israel Water Authority](providers/il_iwa.md)` alphabetically between `Ireland: OPW` and `Italy (Emilia-Romagna): ARPAE-SIMC` under `## Providers`.
4. **`README.md`** (line 58): Replace the em dash in `Israel Water Authority — Hydrological Service (השירות ההידרולוגי)` with a comma or parentheses (e.g., `Israel Water Authority, Hydrological Service (השירות ההידרולוגי)`) to comply with `docs/AGENTS.md` without changing the station count or table structure.

### 2. Prose style and layout contracts

- **Follow `docs/AGENTS.md` strictly:**
  - Audience: educated hydrology reader with basic Python knowledge (explain practical user consequences rather than internal verification mechanics, receipt internals, or catalogue-counting procedures).
  - **No em dashes** anywhere in `docs/providers/il_iwa.md` (use sentence breaks, commas, parentheses, or explicit connecting words instead).
  - **No rhetorical contrastive negation** (`not merely X, but Y`). Keep factual negatives only for real limitations or likely misunderstandings.
  - Consistent terminology, concrete verbs, readable code blocks with exact API names, verified outputs, and blank lines separating logical steps.
- **Follow `docs/maintenance/provider-ports.md#7-user-documentation` and `tests/test_documentation.py`:**
  - Reuse the shared provider-page layout verbatim (compare `docs/providers/ba_fhmzbih.md` and `docs/providers/nl_rws.md`).
  - Place the `Request policy` row directly after `Credentials` in the opening summary table, stating the one-line publisher rate-limit fact (`No published numeric rate limit. Inspect with \`rr.policy("il_iwa")\`; see [Policies by provider](../request-policies.md#policies-by-provider)`).
  - Do **not** repeat RivRetrieve's operating-recommendation defaults (`minimum_interval_seconds`, `max_in_flight`, `batch_size`, `page_size`, or generic quota-wait mechanics) in provider prose; link to `../request-policies.md` and `rr.policy("il_iwa")`.
  - Use the exact verbatim header for the `"What you can retrieve"` table:
    `| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |`

### 3. Required sections and content for `docs/providers/il_iwa.md`

1. **Header and opening summary table:**
   - Title `# Israel: Israel Water Authority`, nav links `[Documentation index](../README.md) · [Usage](../usage.md)`.
   - Summary table rows: `Provider` (`il_iwa`), `Country` (Israel), `Published by` (Government Authority for Water and Sewage, Hydrological Service (`השירות ההידרולוגי`)), `Read from` (`data.gov.il` CKAN DataStore API, `data.gov.il/api/3/action/`), `Quantities` (Discharge and stage), `Stations in the catalogue` (`459` gauges from `hydro_station`, `248` with verified non-null observations; availability depends on quantity and period), `Station metadata` (Hebrew station name, main drainage basin, and catchment area in `km2`; link to `../station-metadata.md#fields-by-provider`), `Credentials` (None), `Request policy` (exact contract row above), `History available` (Multi-period archive from hydrological year `1943/1944` to `2023/2024`, plus annual-volume-only rows from `1921/1922`; updated periodically rather than real-time), `Terms` (Data.Gov.il Open Data License with mandatory attribution; link to `#terms-and-citation`), `Agency documentation` (`https://data.gov.il/organization/water_authority`).

2. **Live-verified opening practical example (settled with maintainer):**
   - Retrieve 1 week of daily mean discharge (`quantity="discharge"`, `frequency="P1D"`, `statistic="mean"`) at perennial northern gauge **`30120`** (Senir, Ma'yan Barukh) using `rr.find` and `rr.fetch(..., cache="bypass")` (for example, a wet winter week such as `2020-01-01` to `2020-01-07`).
   - Print a 3-row CSV preview (`time`, `time_zone`, `value`, `unit`), `result.data.height`, and `[(issue.severity, issue.code) for issue in result.issues]` (showing `[('info', 'provenance.license_not_established')]`).
   - Run the exact code block live against `data.gov.il` and include the exact verified output and the live check date.
   - Briefly explain: `time_zone="unknown"`, `cache="bypass"`, why `provenance.license_not_established` is emitted (custom government licence with no short SPDX identifier; `rr.describe("il_iwa")` and `result.provenance` record the verbatim Hebrew attribution clause in `citation` while leaving `license` unset, and `rr.provenance("il_iwa")` records the verified verbatim Hebrew `terms` statements), that an informational issue is not a retrieval failure, and link to `../usage.md`.

3. **Who measures, and who publishes:**
   - The Government Authority for Water and Sewage (Israel Water Authority) publishes hydrometric data collected by the Hydrological Service (`השירות ההידרולוגי`) on Israel's National Open Data Portal (`data.gov.il`).
   - Explain the catalogue and coordinate/metadata caveats clearly for users:
     - `459` stations from `hydro_station` (`248` have verified non-null observations across the five supported products; `211` have `unknown` availability and remain selectable without guaranteeing data).
     - Coordinates for `458` stations are converted from Israel's statutory national grid (Israeli Transverse Mercator, `EPSG:2039`, unstated in the CKAN table metadata) to `EPSG:4326`; station `17141` has missing source coordinates (`crs="unknown"`).
     - `drainage_area` preserves source values verbatim, including undocumented values (`99999` at karst headwater gauges `30110` Banyas and `30131` Dan, and `0` at `23103` Haro'a); `15` stations carry a shared-catchment flag (`שטח משותף`) in the source registry.
     - Explicit scope exclusions: springs (`spring_discharge`, `spring_monthly_volume`), spot water-quality and water-temperature records (`qual_per_hydro_station`, `jordan_hury_water_quality`), and lakes are outside the current scope; direct `e.data.gov.il` CSV file downloads are blocked to automated clients (`HTTP 403`), so RivRetrieve reads the CKAN DataStore JSON API (`package_show` and `datastore_search`).

4. **What you can retrieve (exact verbatim table header):**
   - Table covering all 5 admitted products (all with `variant=None`):
     - `discharge` | `level_discharge`: `ספיקה יומית ממוצעת` (`level_discharge_daily_discharge`) | Daily (`P1D`) | Mean | m³/s | m³/s
     - `discharge` | `hidrograph`: `ספיקה` (`hidrograph_event_discharge`) | Unknown | Instantaneous | m³/s | m³/s
     - `stage` | `hidrograph`: `רום המים` (`hidrograph_event_stage`) | Unknown | Instantaneous | m | m
     - `discharge` | `maxdischarge_yearlyvolume`: `ספיקה מקסימלית` (`maxdischarge_annual_peak_discharge`) | Yearly (`P1Y`) | Maximum | m³/s | m³/s
     - `stage` | `maxdischarge_yearlyvolume`: `רום המים` (`maxdischarge_annual_peak_stage`) | Yearly (`P1Y`) | Unknown | m | m
   - Note that no numeric unit rescaling is required (`m3/s` and `m`), including across the `1960`–`1980` `level_discharge` resource that uses alternate Hebrew unit spelling (`מטר קוב/שניה`), which produces a distinct `facts_id` under the same `series_id`.
   - Explain `hidrograph` irregular event breakpoints (including duplicate timestamps at segment boundaries where `סיום קטע` and `התחלת קטע` can differ in value and are preserved verbatim without deduplication).
   - Explain `maxdischarge_yearlyvolume`: rows are anchored to the hydrological-year start (`YYYY-10-01`) while exact peak dates and clock times are carried in annotations; `maxdischarge_annual_peak_stage` is the stage concurrent with the annual peak discharge rather than a guaranteed annual maximum stage, so its `statistic` remains unknown.

5. **Source annotations and missing values (with compact 4-line live-verified snippet, settled with maintainer):**
   - Document all three declared observation annotation schemas:
     - `il_iwa.level_discharge`: `daily_volume_m3` (`נפח יומי`, cubic metres; preserves non-zero low-flow signal on days where 2-decimal daily mean discharge rounds to `0.0`), `hydrological_year` (`שנה הידרולוגית`).
     - `il_iwa.hidrograph`: `data_type` (`סוג נתון`: `מדודים` measured or `משוחזרים` reconstructed), `flow_type` (`סוג זרימה`: e.g., `תקין` normal, `גאות` flood, `ביוב` sewage/wastewater, `אחר` other, `תקין+אחר`), `record_type` (`סוג רשומה`: `התחלת קטע` segment start, `נקודה פנימית` interior point, `סיום קטע` segment end), `hydrological_year`.
     - `il_iwa.maxdischarge_yearlyvolume`: `hydrological_year`, `peak_date` (`תאריך המדידה`), `peak_time` (`שעת המדידה`), `annual_volume_mcm` (`נפח שנתי (מלמ''ק)`, million cubic metres, including pre-1943 annual-volume-only rows), `notes` (`הערות`).
   - Include a compact (~4-line) live-verified Python snippet demonstrating `result.to_polars(annotations=True)` (and noting `rr.annotations(result)` for inspecting schemas and unmeasured null slots), linking to `../usage.md#source-annotations`.
   - Clearly distinguish dry zero-flow days (`value=0.0`, common in arid wadis), published null observations (preserved as unmeasured annotation slots rather than measured rows), absent periods (no rows), and failed requests (`result.issues`).

6. **How far back, how recent, time zone, and vertical reference:**
   - Hydrological years run from 1 October through 30 September (`YYYY/YYYY+1`).
   - Published archive span verified on 2026-12-19: `level_discharge` (`1943/1944` to `2023/2024` across 8 period resources), `hidrograph` (`1943/1944` to `2023/2024` across 4 period resources), `maxdischarge_yearlyvolume` (peak discharge from `1943/1944` to `2023/2024`, plus annual-volume-only rows starting `1921/1922` at Jordan, Deganya `31198` preserved in annotations). Records are a periodically updated archive rather than real-time telemetry; historical periods are shorter at many stations and can have gaps.
   - **Time zone and day definition:** Both `time_zone` and `day_definition` are unestablished in publisher metadata (`time_zone="unknown"`). `rr.to_utc(result)` refuses conversion rather than guessing an offset. Note empirically that cross-checking `hidrograph` against `level_discharge` aligns with `00:00` to `24:00` calendar days rather than `08:00` to `08:00`, while keeping `day_definition` unknown.
   - **Vertical reference and datum:** Neither `vertical_reference` nor `vertical_datum` is stated in the CKAN datasets. Jordan Valley stations such as Jordan, Deganya (`31198`) report negative stage values around `-212 m` (elevation below sea level), while coastal and arid wadi gauges report positive values. Do not compare stage magnitudes across gauges without local datum information.

7. **Terms and citation (settled with maintainer):**
   - State clearly that `hydro_station` declares Creative Commons Attribution (`cc-by`) and the three observation packages declare `other-open`, governed by the Data.Gov.il Open Data License (updated `30/08/2025`, `https://data.gov.il/he/terms-of-use`), which grants a worldwide, royalty-free, perpetual, non-exclusive licence for commercial and non-commercial reuse, distribution, and derivatives with mandatory source attribution.
   - Quote the publisher's **verbatim Hebrew attribution clause**:
     > בשימוש במידע, עליך לציין את מקור המידע.
   - Provide an `"In English, unofficially:"` explanation of the licence terms and attribution clause, and state explicitly that **the original Hebrew Data.Gov.il Open Data License is the only authoritative terms text users should follow**.
   - Explain `rr.describe("il_iwa")` / `result.provenance` / `rr.provenance("il_iwa")` behavior: `rr.describe("il_iwa")` and `result.provenance` carry the verbatim Hebrew attribution clause in `citation` and leave `license` unset (`None`, triggering informational `provenance.license_not_established` because the custom government licence has no short identifier), while `rr.provenance("il_iwa")` stores the verified verbatim Hebrew `terms` statements alongside `citation`.
   - Include a clearly labeled English **Suggested citation** block explicitly marked as a RivRetrieve suggestion (not publisher wording, and not a substitute for the original Hebrew Data.Gov.il licence terms above), naming the Israel Water Authority (Hydrological Service), Data.Gov.il, dataset name, and access date.

8. **Sources:**
   - Publisher pages and endpoints checked (dated):
     - [Israel National Open Data Portal (Water Authority)](https://data.gov.il/organization/water_authority)
     - Package pages / CKAN datasets: [`hydro_station`](https://data.gov.il/dataset/hydro_station), [`level_discharge`](https://data.gov.il/dataset/level_discharge), [`hidrograph`](https://data.gov.il/dataset/hidrograph), [`maxdischarge_yearlyvolume`](https://data.gov.il/dataset/maxdischarge_yearlyvolume)
     - [Data.Gov.il Terms of Use and Open Data License](https://data.gov.il/he/terms-of-use)
     - Brief factual note on the Step 6 cross-check against Caravan extension Israel Version 4 (Efrat Morin, Hebrew University of Jerusalem, DOI `10.5281/zenodo.7758516`: 10 randomly sampled matched gauges over `2019-10-01` to `2022-09-30`, `10,905` aligned daily pairs).
   - Closing sentence matching sibling pages: station counts describe the packaged catalogue, examples were retrieved live on the check date, and link to the [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme).

---

## Constraints and Explicit Exclusions

- **No runtime or catalogue code edits:** Do not modify `src/rivretrieve/_internal/providers/il_iwa/*` or packaged catalogue artifacts.
- **No semantic promotion:** Keep `time_zone`, `day_definition`, `vertical_reference`, `vertical_datum`, `license`, and `maxdischarge_annual_peak_stage` `statistic` clearly documented as unknown/unset.
- **No private data leaks:** Do not include private HTTP bodies, internal receipt paths, or local machine paths in public docs or GitHub comments.
- **Branch & issue discipline:** Target **`port/il-iwa`** (never `main`); leave Program `#382` untouched (`OPEN`, `CooperBigFoot`); close only `#1315` (`--reason completed`) after verified post-merge checks and advance tracker `#870` to `Step 7 #1315 complete; ready for Step 8 #1316`.
- **Out of scope:** Step 8 (`#1316` — aligning `port/il-iwa` with `main`, re-running affected verification, and manual-review handoff for merge to `main`).

---

## Evidence of Success

1. `docs/providers/il_iwa.md` replaces the Step 3 stub with the complete, live-verified user guide containing zero em dashes, zero rhetorical contrastive negations, exact `Request policy` row, exact verbatim `"What you can retrieve"` header, live-verified opening `30120` example + compact annotation snippet, all 3 annotation schemas, caveats, verbatim Hebrew attribution clause with explicit authoritative-original notice + labeled English Suggested citation, and Sources.
2. `mkdocs.yml`, `docs/README.md`, and `README.md:58` are updated cleanly.
3. Live verification confirms both Python snippets execute against `data.gov.il` and match the documented outputs verbatim.
4. `pytest --logic-only tests/test_documentation.py tests/test_reference_contracts.py tests/test_coverage_map.py`, `scripts/generate_reference.py --check`, `docs/scripts/metadata_fields.py --check`, `ruff check`, and `mkdocs build --strict` (when `mkdocs` is installed in the environment) all pass.
5. Independent PR review approves the PR targeting `port/il-iwa`, the PR merges cleanly, post-merge checks pass on `port/il-iwa`, `#870` advances to `Step 7 #1315 complete; ready for Step 8 #1316`, and `#1315` is closed as `COMPLETED`.

---

## Known Risks and Open Implementation Details

- **Anchor & link checking:** `tests/test_documentation.py::test_documentation_local_links_and_python_syntax` parses every `python` fenced block and verifies every local markdown link and `#anchor` (note its exact heading-to-anchor regex: lowercase, strip non-`[\w\- ]`, spaces to `-`). Any heading anchor such as `#terms-and-citation` must match the exact heading `## Terms and citation`.
- **Reversible choices left to implementation:** Exact 1-week window chosen for the live `30120` opening example (for example `2020-01-01` to `2020-01-07`), whether the 4-line annotation snippet reuses the `30120` daily result (`daily_volume_m3`, `hydrological_year`) or shows a short `hidrograph` fetch (`data_type`, `flow_type`, `record_type`), and exact subsection grouping within the settled sections.
