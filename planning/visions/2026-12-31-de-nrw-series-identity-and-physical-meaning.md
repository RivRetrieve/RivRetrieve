# Vision: Germany (North Rhine-Westphalia) LANUK OpenGeodata (`de_nrw`) — Series Identity and Physical Meaning

- **Associated Effort:** [RivRetrieve/RivRetrieve#1778](https://github.com/RivRetrieve/RivRetrieve/issues/1778) (Step 3 of Program [RivRetrieve/RivRetrieve#461](https://github.com/RivRetrieve/RivRetrieve/issues/461), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Target branch:** `port/de-nrw` in `RivRetrieve/RivRetrieve` (never `main`); private evidence/declarations target `main` in `RivRetrieve/verification-evidence`.
- **Prior completed visions on `port/de-nrw`:**
  - Step 1: `planning/visions/2026-12-31-de-nrw-source-scope-and-access.md` (PR `#1788`, `#1771` closed; evidence `de_nrw-access-2026-12-31-v1`, release `505210102`)
  - Step 2: `planning/visions/2026-12-31-de-nrw-station-catalogue-and-metadata.md` (PR `#1791` / `#1796`, `#1777` closed; evidence `de_nrw-catalogue-2026-12-31-v1` release `505245919` and `de_nrw-catalogue-native-2026-12-31-v1` release `505263215`, merged in `RivRetrieve/verification-evidence#344` at `af3439168515e7c6ad24ea95cd96f9ee4af891d1`)
- **Completion designation:** Implementing and verifying this vision completes Effort [#1778](https://github.com/RivRetrieve/RivRetrieve/issues/1778). Do not tick [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) to `[x]` (it remains `- [ ] 🚧` until Step 8 merges into `main`).

---

## 1. Objective and Why It Matters

Upgrade `de_nrw`'s provisional Step 2 series definitions (`src/rivretrieve/_internal/providers/de_nrw/series.py`) and certified Format v4 packaged catalogue (`src/rivretrieve/_internal/providers/de_nrw/catalogue/`) from Step 2 placeholders to independently evidenced Step 3 `SourceIdentity`, `PhysicalFacts`, `Admission`, and structural-validation contracts for LANUK NRW's two in-scope checked archives (`hydro/q` and `hydro/w`).

Step 2 established all 251 stations and the 5 disjoint native unit suffixes from ZIP Central Directory filenames while intentionally leaving temporal and vertical facts `source_silent`. Step 3 locks down the real CSV payload semantics — headers, units, time zone behavior across decades and seasons, legacy naive timestamps, stage vertical reference, missing-value encodings, and fail-closed structural rules — so Step 4's `BulkStore` compiler can reuse one verified contract without guessing or over-claiming.

---

## 2. Scope Boundaries and Explicit Exclusions

- **In scope:**
  - Checked (*geprüft*) `hydro/q/` (`discharge`) and `hydro/w/` (`stage`) CSV archives across all 251 catalogue stations (`489` available `(station, product)` pairs).
  - Retaining a compact private Step 3 witness collection (`de_nrw-series-meaning-2026-12-31-v1`) in `RivRetrieve/verification-evidence` (`main`) covering the multi-unit, multi-decade, summer/winter, naive-timestamp, and decade-boundary witnesses not already retained in `de_nrw-access-2026-12-31-v1`.
  - Updating `src/rivretrieve/_internal/providers/de_nrw/` (`series.py`, `origins.py`, `generate_catalogue.py`, `catalogue_build.py` as needed), rebuilding and certifying the Format v4 `catalogue/` via controlled `verify.py --catalogue-inputs`, and adding Step 3 unit/contract tests (`tests/test_de_nrw_series.py` or extending `tests/test_de_nrw_catalogue.py`).
- **Explicit exclusions:**
  - **`hygon/` (*Hydrologische Rohdaten*):** Excluded in Step 1 (`#1771`); no raw stage or water temperature series are admitted in v1.
  - **Zero shared-engine changes:** Do not modify files outside `src/rivretrieve/_internal/providers/de_nrw/` and `tests/` on `port/de-nrw` (and `docs/station-metadata.md` only if generated metadata changes, which is not expected in Step 3).
  - **Runtime observation retrieval:** Keep `observations=CatalogueOnly()` in `plugin.py`. Full `BulkStore` download/compilation, runtime retrieval integration, hydrological verification, and provider docs belong to Steps 4–7 (`#1779`, `#1781`, `#1782`, `#1783`).
  - **Source annotations:** Empirical inspection across `5,878,407` rows (`73` CSVs, `15` ZIPs) confirmed strictly 4 columns (`station_name;station_no;dateTime;value[<unit>]`) with zero quality-flag or approval-status columns. No `AnnotationSchema` is introduced.

---

## 3. Empirical Evidence Established During Discovery

A read-only probe across **15 live `hydro/q` and `hydro/w` ZIPs (`73` CSVs, `5,878,407` rows)** spanning `1900–2026`, `5` catchments (*Ahr*, *Diemel*, *Ems*, *Lippe*, *Sieg*), and all `5` native unit suffixes established:

1. **Exact CSV structure (`5,878,407 / 5,878,407` rows):**
   - Delimiter `;`, strictly `4` columns (`0` rows with column count `!= 4`), dot decimals only (`0` comma decimals), `NA` for missing values (`0` non-`NA` non-numeric tokens, `0` numeric missing-value sentinels such as `-999`).
   - Exact 1:1 correspondence between filename suffixes and CSV column 4 headers:
     - `Abfluss_m3s` → `station_name;station_no;dateTime;value[m³/s]` (`241` stations)
     - `Abfluss_ls` → `station_name;station_no;dateTime;value[l/s]` (`5` stations: `2721221000100`, `2721230000100`, `2721342000100`, `2721421000100`, `2766424000100`)
     - `Wasserstand_cm` → `station_name;station_no;dateTime;value[cm]` (`239` stations)
     - `Wasserstand_mm` → `station_name;station_no;dateTime;value[mm]` (`3` stations: `2721221000100`, `2721230000100`, `2766424000100`)
     - `Wasserstand_m` → `station_name;station_no;dateTime;value[m]` (`1` station: `2785710000100` *Hovestadt*, values `0.543–4.049 m`)
   - Negative stage readings are physically valid below gauge zero (e.g., `-5.9 cm` on `2718193000100` *Ahrhütte-Neuhof* `2020–2025`, `-4.0 cm` on `3448310000300` *Gravenhorst-Ostfeld* `1900–1910`); minimum discharge observed is `0.0` (`2721230000100` *Helgersdorf*).
2. **Time zone behavior:**
   - **`5,878,401 / 5,878,401` (`100%`)** of ISO-8601 rows across `1910–2026`, both `Q` and `W`, July (`500,551` rows) and January (`530,984` rows) carry explicit **`+01:00`** (fixed CET/MEZ year-round, zero `+02:00` DST shifts).
   - **Legacy naive-timestamp exception:** `3448310000300_Gravenhorst-Ostfeld_1900-1910_Wasserstand_cm.csv` (present identically in both `Emseinzugsgebiet-NRW-W_1900-1909` and `1910-1919`, `328 B`, `3` rows total, `1` numeric row `-4` at `1902-01-21 00:15:00`) uses space-separated naive timestamps (`YYYY-MM-DD HH:MM:SS`) without a timezone offset.
3. **Cadence, statistics, and decade boundaries:**
   - Single station streams mix once-daily `00:00:00+01:00` rows (`2785790000300` *Kesseler 3* `1910–1919` stage: `3,366` rows at `86,400 s`), irregular chart-breakpoint intervals (`1910s–1990s`), modern `5`-min (`300 s`) / `15`-min (`900 s`) logger grids, and off-grid sub-minute/daily-max breakpoints (`5 s`, `25 s`, `90 s`, `150 s`, timestamps such as `23:52:30`, `08:09:50`).
   - `open.nrw` (`de-nrw-opennrw-hydro-w-ckan`) documents 5–15 min acquisition with gap-filling and inserted off-grid daily maxima, but never explicitly distinguishes instantaneous vs. short-interval logger averaging or early-1910s daily-row semantics.
   - Across the `2010–2019` → `2020–2029` boundary at *Ahrhütte-Neuhof* (`2718193000100`, both `Q` and `W`), files end at `2019-12-31T23:52:30+01:00` and resume cleanly at `2020-01-01T00:00:00+01:00` with zero intra-file duplicates or non-monotonic timestamps. Note that `Emseinzugsgebiet-NRW-W_1900-1909` and `1910-1919` duplicate the identical 3-row CSV across adjacent decade ZIPs (a real edge case for Step 4 deduplication).

---

## 4. Settled Step 3 Contracts and Decisions

### 4.1 `SourceIdentity` and `products.parquet`
- Namespace: `de_nrw.opengeodata.hydro`.
- Products:
  - `discharge` (`native_id = "hydro/q"`, target unit `m3/s`)
  - `stage` (`native_id = "hydro/w"`, target unit `m`)
- `SourceIdentity`: `origin = "catalogue"`, `published_id = "hydro/q"` / `"hydro/w"`, `variant = None`, `series_id = stable_id("de_nrw", station_id, namespace, published_id)`.
- `products.parquet`: `frequency = "unknown"`, `statistic = "unknown"`, `period_type = "unknown"`, `period_anchor = "unknown"` for both products.

### 4.2 Quantities, Native Units, and `Admission`
- All `5` native units preserve the verbatim CSV header unit in `PhysicalFacts.source_unit` and source scale in `normalized_unit` (so `Admission` performs dimensional scaling to `m3/s` / `m` without mutating `normalized_unit`):
  - `discharge`: CSV header `value[m³/s]` → `source_unit = "m³/s"`, `normalized_unit = "m3/s"` (`factor = 1.0`); CSV header `value[l/s]` → `source_unit = "l/s"`, `normalized_unit = "l/s"` (`factor = 0.001`) → target `m3/s`.
  - `stage`: CSV header `value[cm]` → `source_unit = "cm"`, `normalized_unit = "cm"` (`factor = 0.01`); CSV header `value[mm]` → `source_unit = "mm"`, `normalized_unit = "mm"` (`factor = 0.001`); CSV header `value[m]` → `source_unit = "m"`, `normalized_unit = "m"` (`factor = 1.0`) → target `m`.
- Keep `_SUFFIX_TO_PRODUCT_UNIT` and Step 2's already-published `native.parquet` (`de_nrw-catalogue-native-2026-12-31-v1`, where `discharge_unit` stores ASCII `"m3/s"` / `"l/s"`) unchanged so `native.data.equals(reconstructed.data)` holds without republishing `native.parquet`; map `"m3/s"` → `source_unit="m³/s", normalized_unit="m3/s"` inside `series.py` (updating `tests/test_de_nrw_catalogue.py` accordingly).
- Reuse `reuse_known_series` in `rivretrieve._internal.source_series` when matching/constructing runtime series in Step 4.

### 4.3 Temporal Semantics (Settled: Conservative + Two-Segment `time_zone`)
- **`frequency`, `statistic`, `temporal_support`, `day_definition`, `timestamp_anchor`:** Remain **`EvidenceState.SOURCE_SILENT`** (with `label_time = None`, `clipping_axis = ClippingAxis.SOURCE_TIMESTAMP`), following the `is_imo` and `be_wal` (`05-*.Complet`) precedent for variable-cadence multi-decade streams where neither fixed ISO cadence nor uniform instantaneous/averaging semantics is stated by LANUK across all epochs.
- **`time_zone` (two-segment `PhysicalFacts` contract):**
  - **Primary segment (catalogue `source_series.parquet` and all explicit `+01:00` ISO-8601 rows):** `time_zone = EvidenceFact(value="+01:00", state=EvidenceState.KNOWN, evidence=...)`. All `489` catalogue associations carry this primary segment in Step 3 (`rr.find(provider="de_nrw", time_zone="+01:00")` returns `489`; Step 4's full 262-ZIP compilation will determine whether `3448310000300` also has `+01:00` rows in later decades or only naive rows).
  - **Secondary parse-time segment (space-separated naive `YYYY-MM-DD HH:MM:SS` rows without an offset, e.g., `1902-01-21 00:15:00` in *Gravenhorst-Ostfeld*):** `time_zone = EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=...)`, emitting `rows["time_zone"] = "unknown"` so the observation is preserved truthfully without fabricating an unstated offset and without failing `BulkStore` compilation.
  - Provide a clean helper in `de_nrw/series.py` (e.g., `physical_facts(product_id, source_unit, *, time_zone_known: bool = True)`) so catalogue publication uses the primary `+01:00` facts while Step 4 parsing can cleanly assign either the primary (`+01:00`) or naive (`SOURCE_SILENT`) `facts_id` per row.

### 4.4 Vertical Reference and Datum
- **`stage` (`hydro/w`):**
  - `vertical_reference = EvidenceFact(value="gauge_zero", state=EvidenceState.KNOWN, evidence=...)` (evidenced by `open.nrw` *Pegelnullpunkt* documentation, negative stages below zero, and *Hovestadt* `0.543–4.049 m`).
  - `vertical_datum = EvidenceFact(state=EvidenceState.SOURCE_SILENT, evidence=...)` (per-station `DHHN92` vs. `DHHN2016` unpublished).
- **`discharge` (`hydro/q`):** `vertical_reference = EvidenceFact()` (`NOT_ESTABLISHED`), `vertical_datum = EvidenceFact()` (`NOT_ESTABLISHED`).

### 4.5 Missing Values, Negative Values, and Fail-Closed Structural Contract
- Missing values: `NA` only (omitted from measured `Rows`); dot decimals only; negative stage values preserved verbatim; no numeric missing-value sentinels.
- Fail closed by raising `UnsupportedSourceStructureError` in the reusable Step 3 `series.py` validation helpers (mapped in Steps 4–5 to `OutcomeStatus.FAILED` with issue code `source.unsupported_structure`) on:
  - Unexpected CSV header or column count `!= 4`.
  - Unrecognized unit in header or filename-vs-header unit mismatch (e.g., `Abfluss_ls.csv` carrying `value[m³/s]`).
  - Unexpected explicit non-`+01:00` timezone offset (e.g., `+02:00`, `-05:00`, `Z`) or unparseable timestamp string.
  - Non-numeric, non-`NA`, or non-finite (`NaN`/`Inf`) value strings (including unexpected comma decimals).

---

## 5. Evidence, Certification, and Observable Success Criteria

### 5.1 Private Evidence (`RivRetrieve/verification-evidence` → `main`)
- Capture, intake, publish, verify SHA-256 parity via `archive fetch`, and register **`de_nrw-series-meaning-2026-12-31-v1`** containing compact retained witnesses complementing `de_nrw-access-2026-12-31-v1` (which already retains `Ahr` Q 2020s, `Lippe` Q/W 1910s, `Diemel` Q/W 1950s, `Ruhr` Q 1930s all-`NA`, `Lahn` W 2020s, and `Ems` W 1900s naive `-4 cm`):
  - `Abfluss_ls` witness (e.g., `Siegeinzugsgebiet-Oestl-NRW-Q_1950-1959_EPSG25832_CSV.zip`, ~`339 KB`, also includes `Abfluss_m3s`).
  - `Wasserstand_mm` witness (e.g., `Siegeinzugsgebiet-Oestl-NRW-W_1950-1959_EPSG25832_CSV.zip`, ~`175 KB`, also includes `Wasserstand_cm`).
  - `Wasserstand_m` witness: retain the genuine publisher archive `Lippeeinzugsgebiet-NRW-W_2020-2029_EPSG25832_CSV.zip` (~`29.6 MB`, well within GitHub Release limits), which preserves original bytes for `2785710000100_Hovestadt_2020-2025_Wasserstand_m.csv` alongside modern `Wasserstand_cm` members.
  - Decade-boundary & negative-stage witness (`Ahreinzugsgebiet-NRW-Q_2010-2019_EPSG25832_CSV.zip`, `Ahreinzugsgebiet-NRW-W_2010-2019_EPSG25832_CSV.zip`, `Ahreinzugsgebiet-NRW-W_2020-2029_EPSG25832_CSV.zip`, ~`1 MB` each).
  - Optional `Emseinzugsgebiet-NRW-W_1910-1919_EPSG25832_CSV.zip` (`328 B`) witnessing the cross-decade identical-file duplication of `Gravenhorst-Ostfeld`.
- Stage `de_nrw-series-meaning-2026-12-31-v1` under `maintenance/catalogue/de_nrw/official/series_meaning_web` in `archive/test_bindings.py` (covered by the existing `EvidenceScopes.certification_scopes` prefix `maintenance/catalogue/de_nrw/official` in `catalogue_build.py`, matching `de_rlp` / `de_bw` precedent).
- Update `declarations/de_nrw/catalogue.json` to include the Step 3 witness recordings in `captures` and bind `source.series.meaning_witnesses` in a dedicated `de-nrw-series-meaning-2026-12-31` acquisition; extend `tests/test_de_nrw_catalogue_evidence.py` and append the Step 3 section to `research/de-nrw-source-access.md`.
- Pass `archive validate`, `pytest -q`, `ruff check`, independent review, and `Check Lockfile`, and merge into `RivRetrieve/verification-evidence` `main`.

### 5.2 Public Implementation (`RivRetrieve/RivRetrieve` → `port/de-nrw`)
- Update `src/rivretrieve/_internal/providers/de_nrw/series.py`, `origins.py`, and `generate_catalogue.py` with the Step 3 `PhysicalFacts` (`source_unit="m³/s"` with `normalized_unit="m3/s"`, `time_zone="+01:00"` primary + `time_zone_known=False` naive fallback, `stage` `vertical_reference="gauge_zero"`, `source.series.meaning_witnesses` evidence bindings) and reusable Step 3 CSV header/timestamp/value validation helpers:
  - Add `"source.series.meaning_witnesses"` to `_CATALOGUE_SOURCE_FACTS["product"]` in `origins.py` (and update `carrier_transformation_name` from Step 2 placeholder wording), plus add it to the synthetic `FactBinding` in `tests/test_de_nrw_catalogue.py`.
  - `generate_catalogue.py` verifies all entries in `selection["captures"]` via `read_original_recording` automatically, ensuring every Step 3 witness ZIP is byte-verified during controlled certification.
- Rebuild and commit the certified Format v4 `src/rivretrieve/_internal/providers/de_nrw/catalogue/` via controlled `verify.py --catalogue-inputs` against the merged `verification-evidence` `main` SHA.
- Add focused unit and contract tests covering:
  - All `5` unit headers (`m³/s`, `l/s`, `cm`, `mm`, `m`), `Admission` target units and scaling factors (`1.0`, `0.001`, `0.01`, `0.001`, `1.0`), and `normalized_unit` preservation.
  - Primary `+01:00` facts vs. secondary naive (`SOURCE_SILENT` / `"unknown"`) facts, `stage` `vertical_reference="gauge_zero"` & `vertical_datum=SOURCE_SILENT`, and `SOURCE_SILENT` temporal cadence/statistic/support/anchor/day-definition.
  - Fail-closed `UnsupportedSourceStructureError` on bad header, column count `!= 4`, filename/header unit mismatch, non-`+01:00` explicit offsets (`+02:00`, `Z`), comma decimals, and non-numeric non-`NA` values.
  - Packaged catalogue verification (`physical_facts.parquet`, `source_series.parquet`, `rr.find(provider="de_nrw", time_zone="+01:00")`, `rr.find(provider="de_nrw", vertical_reference="gauge_zero")`).
- Controlled `verify.py --catalogue-inputs` passes (`test_catalogue_origin_certification.py` + `test_station_metadata_areas.py` `-k de_nrw` + `test_station_metadata_sources.py`), offline `--logic-only` tests pass, `ruff check` passes, independent review passes, PR merges into `port/de-nrw`, target branch is verified, and `#1778` is closed with a safe public handoff comment.

---

## 6. Material Remaining Uncertainty

- **Other legacy naive-timestamp files (`1920s–1940s`):** Only `1900–1919` Ems was observed with space-separated naive timestamps in our 15-ZIP probe; if any additional unprobed early-decade ZIPs contain naive timestamps, the settled two-segment `PhysicalFacts` rule (`time_zone = SOURCE_SILENT` / `"unknown"`) handles them cleanly without breaking Step 4 `BulkStore` compilation. Step 4's full 262-ZIP compilation will report exact counts across the entire archive.
