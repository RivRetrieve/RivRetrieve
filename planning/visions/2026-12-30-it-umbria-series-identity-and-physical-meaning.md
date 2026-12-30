# Italy (Umbria) `it_umbria` — Step 3: Series identity and physical meaning

- **Program:** `RivRetrieve/RivRetrieve#1602` (tracked in `#870`)
- **Effort issue:** `RivRetrieve/RivRetrieve#1670` (*Italy (Umbria) port: 3. Series identity and physical meaning*)
- **Completion scope:** Delivering and verifying this vision on `port/it-umbria` completes Effort `#1670` (closing `#1670` only). Program `#1602` remains open and `#870` remains `- [ ] 🚧` until Step 8 final review and merge to `main`.
- **Target branches:**
  - `RivRetrieve/RivRetrieve`: **`port/it-umbria`** (never `main`; zero shared-engine edits).
  - `RivRetrieve/verification-evidence`: **`main`** (merged before final public catalogue certification so `catalogue/*` provenance stamps the reviewed `verification-evidence` `main` SHA).
- **Prior completed Efforts:**
  - Step 1 (`#1668`, closed): `planning/visions/2026-12-30-it-umbria-source-scope-and-access.md`, `RivRetrieve/verification-evidence#314` (`it_umbria-access-2026-12-30-v1`, release `503997796`).
  - Step 2 (`#1669`, closed): `planning/visions/2026-12-30-it-umbria-station-catalogue-and-metadata.md`, `RivRetrieve/verification-evidence#316` (`0c9056e2`), `RivRetrieve/RivRetrieve#1705` (`4c1d06aa` on `port/it-umbria`).

---

## 1. Objective and Why It Matters

Step 2 packaged `it_umbria`'s `52` flowing-water stations and `285` station-product pairs as `CatalogueOnly()`, leaving `temporal_support`, `day_definition`, `timestamp_anchor`, `time_zone`, `vertical_reference`, and `vertical_datum` as `EvidenceState.NOT_ESTABLISHED` pending Step 3 audit.

A full empirical audit across all **1,208,121** kept observation rows of Regione Umbria's retained daily `storico` ZIP archives (`597,786` discharge rows + `610,335` kept river stage rows) uncovered a critical physical-meaning discrepancy that directly affects scientific correctness:

- Although `tracciatorecord.csv` labels `AVGDAY` as *"Media giornaliera della grandezza misurata"*, **`AVGDAY` equals `(MINDAY + MAXDAY) / 2` (daily midrange) on `99.93%` of non-flat discharge days and `97.01%` of non-flat stage days.**
- On right-skewed river flood hydrographs, daily midrange systematically overestimates true 24-hour mean discharge (often by `1.5×–2×` during storm peaks). Classifying `AVGDAY` as `statistic="mean"` would silently inject daily midranges into cross-provider daily-mean queries (`rr.find(quantity="discharge", frequency="P1D", statistic="mean")`).

This Step 3 vision settles the honest `SourceIdentity`, `PhysicalFacts`, product naming, annotation, duplicate-handling, raw-value preservation, and pure offline parsing contracts for `it_umbria`, and updates both the private independent certification suite and the packaged Format v4 catalogue on `port/it-umbria` so Steps 4–5 (`BulkStore` retrieval and activation) build on a verified, scientifically faithful series contract.

---

## 2. Empirical Evidence Audited (Zero New Live Captures Required)

Collection `it_umbria-access-2026-12-30-v1` (release `503997796`) already retains both complete daily `storico` ZIP archives, both byte-identical `tracciatorecord.csv` dictionaries, `elenco_sensori.csv`, and all CKAN `package_show` responses. No new live network requests or GitHub Release collections are needed for Step 3.

Verified facts across all `1,208,121` kept rows:

1. **`AVGDAY` midrange behavior:**
   - `portata_storico` (`43` stations, `1990-10-12..2026-12-12`, non-null through `2026-10-01`): `544,874` non-flat numeric rows (`MINDAY != MAXDAY`), of which **`544,488` (`99.93%`)** satisfy `|AVGDAY - (MINDAY + MAXDAY) / 2| <= 1e-6` and only `386` (`0.07%`) differ (sample non-midrange rows fall on the 1st of a month).
   - `livello_storico` (`52` kept stations excluding the `5` non-river sites `74200`, `75000`, `485300`, `151800`, `407200`; `1985-01-01..2026-12-12`, non-null through `2026-12-01`): `561,272` non-flat numeric rows, of which **`544,512` (`97.01%`)** satisfy `|AVGDAY - (MINDAY + MAXDAY) / 2| <= 1e-6` and `16,760` (`2.99%`) differ (e.g., when a telemetry spike hits `MAXDAY = 2621.44 m`, `AVGDAY = 1310.7 m`).
   - Ordering invariant `MINDAY <= AVGDAY <= MAXDAY` holds with **`0` violations** across all `1,208,121` kept rows.
2. **Units and instrument columns:**
   - `portata_storico`: `STRUMENTO="Idrometro"`, `TIPO_STRUMENTO="Portata"`, `UNITA_MISURA="mc/s"` across `597,786 / 597,786` rows.
   - `livello_storico`: `STRUMENTO="Idrometro"`, `TIPO_STRUMENTO="Idrometro"`, `UNITA_MISURA="m"` across `610,335 / 610,335` kept rows.
3. **Dates and temporal documentation:**
   - `ANNO` (4-digit), `MESE` (always 2-digit), and `GIORNO` (1- or 2-digit: `8,329` single-digit rows in `portata`, `13,132` in `livello`) produce **`0` invalid calendar dates**.
   - Neither `tracciatorecord.csv` nor CKAN `package_show` notes state a time zone (`Europe/Rome` vs `UTC`), day boundary (`00:00–24:00` vs `09:00–09:00`), or timestamp anchor.
4. **Stage vertical reference & datum:**
   - 2024 per-station median stage spans `-0.205 m .. 7.99 m` (`0` stations `> 10 m`; `4` stations have negative 2024 medians), suggesting local staff-gauge zero physically, but **no Regione Umbria CKAN resource states `"zero idrometrico"` or any vertical reference or vertical datum**.
5. **Sensor identity & duplicate rows:**
   - Every kept station has strictly **`1` `ID_SENSORE_DETTAGLIO`** in `portata_storico` (`43/43`; `0/43` match `elenco_sensori.ID_SENSORE`) and strictly **`1` `ID_SENSORE_DETTAGLIO`** in `livello_storico` (`52/52`; `51/52` match `elenco_sensori.ID_SENSORE`; `913200` is absent from the 2021 registry). Zero multi-sensor stations exist.
   - `portata_storico` has `149,321` duplicate `(station_id, date)` keys: `93,433` across `8` stations (`77000`, `77300`, `81300`, `151700`, `152100`, `168000`, `168200`, `354500`) differ *only* in `ID_TIPOLOGIA_SENSORE` (an upstream SQL join fan-out on the same `ID_SENSORE_DETTAGLIO`), and `55,888` are byte-identical duplicates. Across all `149,321` duplicate keys, there are **`0` numeric value conflicts** and **`0` `NA`-vs-value clashes**.
   - `livello_storico` has `52` duplicate `(station_id, date)` keys (all in `2026`), `0` `ID_TIPOLOGIA_SENSORE` differences, and **`0` value conflicts**.
   - `ID_TIPOLOGIA_SENSORE` (`30702`, `31202`, `31204` for discharge; `30101`, `30102`, `30104`, `30106`, `30601`, `30604` for stage) has no published agency code definitions.
6. **Missing values, qualifiers, and numeric extremes:**
   - Zero quality, approval, or status columns exist in either ZIP (`16` columns total).
   - Missing values use strictly literal `"NA"` (`33,501` discharge rows; `45,874` stage rows), `100%` all-or-nothing across `(AVGDAY, MINDAY, MAXDAY)` in the retained snapshots.
   - Finite numeric extremes include small negative discharge (`900` `AVGDAY` rows down to `-0.395 mc/s`, `MINDAY` down to `-0.51 mc/s`, `MAXDAY` down to `-0.28 mc/s` across `5` stations) and unvalidated telemetry-fault stage spikes (`-291.8 m` min, `+2621.44 m` max = `2^18 / 100`).

---

## 3. Settled Design Decisions & Contracts

### 3.1 Six Admitted Products & Honest `AVGDAY` Naming

Keep all `6` daily products (`285` station-product pairs: `43 × 3 + 52 × 3`), renaming the two `AVGDAY` products away from `*_mean` and withholding `statistic="mean"`:

| `product_id` | `native_id` | Column | `quantity` | `source_unit` → `normalized_unit` | `statistic` (`PhysicalFacts` / `products.parquet`) |
|---|---|---|---|---|---|
| `discharge_daily_avgday` | `portata_storico:AVGDAY` | `AVGDAY` | `discharge` | `mc/s` → `m3/s` (`SourceUnitCodeDefinition`) | `NOT_ESTABLISHED` (`"unknown"`) |
| `discharge_daily_min` | `portata_storico:MINDAY` | `MINDAY` | `discharge` | `mc/s` → `m3/s` (`SourceUnitCodeDefinition`) | `KNOWN("min")` (`"min"`) |
| `discharge_daily_max` | `portata_storico:MAXDAY` | `MAXDAY` | `discharge` | `mc/s` → `m3/s` (`SourceUnitCodeDefinition`) | `KNOWN("max")` (`"max"`) |
| `stage_daily_avgday` | `livello_storico:AVGDAY` | `AVGDAY` | `stage` | `m` → `m` (none) | `NOT_ESTABLISHED` (`"unknown"`) |
| `stage_daily_min` | `livello_storico:MINDAY` | `MINDAY` | `stage` | `m` → `m` (none) | `KNOWN("min")` (`"min"`) |
| `stage_daily_max` | `livello_storico:MAXDAY` | `MAXDAY` | `stage` | `m` → `m` (none) | `KNOWN("max")` (`"max"`) |

- Because `AVGDAY` carries `statistic=EvidenceState.NOT_ESTABLISHED` (`products.parquet` `statistic="unknown"`), `rr.find(quantity="discharge", frequency="P1D", statistic="mean")` will **not** silently return Umbria's daily midrange series, while explicit `it_umbria` queries retain full access to `AVGDAY`, `MINDAY`, and `MAXDAY`.
- Update `product_identity` descriptions so `AVGDAY` clearly describes Regione Umbria's published `AVGDAY` column (without claiming true arithmetic daily mean).

### 3.2 Complete `PhysicalFacts` Contract

For all `6` products (with content-addressed `facts_id = stable_id(facts.model_dump_json(exclude={"facts_id"}))`):

- `quantity`: `KNOWN("discharge")` or `KNOWN("stage")`, evidenced by `source.product.tracciatorecord` and `source.station_product.storico_daily`.
- `source_unit`: `KNOWN("mc/s")` (with `SourceUnitCodeDefinition(code="mc/s", unit="m3/s")`) or `KNOWN("m")`; `normalized_unit`: `"m3/s"` or `"m"`.
- `frequency`: `KNOWN("P1D")`.
- `statistic`: `KNOWN("min")` for `MINDAY`, `KNOWN("max")` for `MAXDAY`, and `NOT_ESTABLISHED` (`EvidenceFact()`) for `AVGDAY`.
- `temporal_support`: `KNOWN("calendar_day")` across all `6` products (`products.parquet` `period_type="calendar_day"`), evidenced by `source.product.tracciatorecord` and `source.station_product.storico_daily`.
- `day_definition`: `SOURCE_SILENT`, evidenced by `source.product.tracciatorecord` and `source.station_product.storico_daily`.
- `timestamp_anchor`: `SOURCE_SILENT` (`products.parquet` `period_anchor="unknown"`), evidenced by `source.product.tracciatorecord` and `source.station_product.storico_daily`.
- `time_zone`: `SOURCE_SILENT`, evidenced by `source.product.tracciatorecord` and `source.station_product.storico_daily`.
- `vertical_reference` & `vertical_datum`:
  - **Stage (`3` products):** both `SOURCE_SILENT`, evidenced by `source.product.tracciatorecord` and `source.station_product.storico_daily` (no CKAN resource states `"zero idrometrico"` or a vertical datum).
  - **Discharge (`3` products):** both `NOT_ESTABLISHED` (`EvidenceFact()`, not applicable).
- `clipping_axis`: `ClippingAxis.CALENDAR_DATE`; `label_time`: `None`.

### 3.3 Series Identity, Annotations, Deduplication & Pure Parsing Rules

- **1:1 `SourceIdentity`:** `namespace="it_umbria.ckan_storico.v1"`, `origin="mapping"`, `published_id=spec.native_id`, `variant=None`, `series_id=stable_id(PROVIDER_ID, station_id, namespace, published_id)`. Reuse `reuse_known_series` from `rivretrieve._internal.source_series` when resolving series during parsing.
- **Zero `AnnotationSchema`:** Declare no observation or series `AnnotationSchema`. Neither ZIP publishes quality/approval flags; `ID_TIPOLOGIA_SENSORE` is undocumented and non-unique per day on `8` discharge stations; `ID_SENSORE_DETTAGLIO` is a 1:1 internal numeric ID whose discharge values do not cross-reference `elenco_sensori.csv`; `"NA"` rows carry no qualifier.
- **Pure offline CSV/ZIP row parsing (in `it_umbria/series.py`, free of network/filesystem/runtime-config I/O):**
  - Validate required CSV columns (`ID_SENSORE_DETTAGLIO`, `ID_TIPOLOGIA_SENSORE`, `STRUMENTO`, `TIPO_STRUMENTO`, `UNITA_MISURA`, `ID_STAZIONE`, `ANNO`, `MESE`, `GIORNO`, `AVGDAY`, `MINDAY`, `MAXDAY`).
  - Filter strictly to the target `station_id` (or requested station set) and enforce expected `STRUMENTO == "Idrometro"`, expected `TIPO_STRUMENTO` (`"Portata"` for discharge, `"Idrometro"` for stage), and expected `UNITA_MISURA` (`"mc/s"` for discharge, `"m"` for stage). Fail closed with `UnsupportedSourceStructureError` on any mismatch.
  - Parse `ANNO`, `MESE`, `GIORNO` (accepting 1- or 2-digit `GIORNO`) into `datetime(year, month, day)` with `time_zone="unknown"`. Fail closed with `UnsupportedSourceStructureError` on any invalid calendar date.
  - Deduplicate `(station_id, date)` rows cleanly:
    - Collapse duplicate rows (whether byte-identical or differing on `ID_TIPOLOGIA_SENSORE` join fan-out) **only when the parsed `(AVGDAY, MINDAY, MAXDAY)` triple is identical** (same finite float values or all `None` from `"NA"`).
    - Fail closed with `UnsupportedSourceStructureError` if any duplicate `(station_id, date)` key carries conflicting numeric values or an `NA`-vs-value clash.
  - Missing values & verbatim numeric preservation:
    - Treat strictly literal `"NA"` (after whitespace strip) as an explicit **published null** (`value=None`, `value_state=ValueState.PUBLISHED_NULL`) retained as a null-valued row rather than dropped — preserving the distinction between a day where Regione Umbria published `"NA"` versus an absent calendar date, and aligning directly with `BulkStore` (`store/compiler.py` `ENGINE_INPUT_COLUMNS`) and `ObservationResult.data`.
    - Fail closed with `UnsupportedSourceStructureError` on any non-`"NA"` non-numeric or non-finite (`NaN`/`Inf`) token.
    - Preserve all finite numeric values verbatim (`value_state=ValueState.PUBLISHED_VALUE`) — do **not** filter or clip negative discharge values (`-0.395 mc/s`) or extreme stage spikes (`-291.8 m` to `+2621.44 m`).
  - Emit native rows aligned with the `BulkStore` / engine-input seam (`store/compiler.py` `ENGINE_INPUT_COLUMNS`: `product`, `station_id`, `time`, `time_zone="unknown"`, `value`, `value_state`, `series_id`, `facts_id`, `source_unit`), sorted chronologically (`time` ascending), leaving `mc/s` → `m3/s`, `unit`, and `quantity` projection strictly to the shared engine (`admission(facts)` and `conversion.py`).

---

## 4. Deliverables & Sequencing

### Phase A — `RivRetrieve/verification-evidence` (PR to `main`, independently reviewed & merged first)

1. **`verification/it_umbria/catalogue.py`:** Extend `verify_selection` (and its ground-truth dataclass) to independently certify Step 3 invariants directly from the already-retained `it_umbria-access-2026-12-30-v1` ZIPs, `tracciatorecord.csv`, and `elenco_sensori.csv`:
   - `AVGDAY` midrange ratio (`>= 99.9%` on `portata_storico`, `>= 97.0%` on `livello_storico`) and `0` `MINDAY <= AVGDAY <= MAXDAY` violations.
   - `100%` `"NA"` missing tokens and `100%` all-or-nothing `(AVGDAY, MINDAY, MAXDAY)` null patterns.
   - `0` invalid dates, `0` multi-`ID_SENSORE_DETTAGLIO` stations, `8` `portata` stations with multi-`ID_TIPOLOGIA_SENSORE` join fan-out and `0` numeric/NA conflicts across all `149,321` / `52` duplicate `(station, date)` keys.
   - Verbatim extreme witnesses (negative discharge min `< 0`, stage min `< -100 m` and max `> 2000 m`), plus absence of time zone / day boundary / `"zero idrometrico"` / datum declarations in `tracciatorecord.csv` and CKAN package JSONs.
2. **`tests/source/test_it_umbria_catalogue.py`:** Update expected product IDs (`discharge_daily_avgday`, `stage_daily_avgday`), `PhysicalFacts` states (`temporal_support="calendar_day"`, `day_definition`/`timestamp_anchor`/`time_zone` `SOURCE_SILENT`, stage `vertical_reference`/`vertical_datum` `SOURCE_SILENT`, `AVGDAY` `statistic=NOT_ESTABLISHED`), `products.parquet` projections (`statistic="unknown"` on `*_avgday`, `period_type="calendar_day"`, `period_anchor="unknown"`), and add pure-parser certification checks against real retained slices from both ZIPs (including an `8`-station `ID_TIPOLOGIA_SENSORE` fan-out witness such as `77000`, a negative-discharge witness such as `496000`, a stage-spike witness, and `"NA"` rows).
3. **`tests/test_it_umbria_catalogue_evidence.py`:** Extend research-record assertions for Step 3 findings (`discharge_daily_avgday`, `stage_daily_avgday`, `99.93%`, `97.01%`, `SOURCE_SILENT`, `UnsupportedSourceStructureError`).
4. **`research/it-umbria-source-access.md`:** Append **Section 8 (Step 3: Series identity, physical meaning, and empirical `AVGDAY` midrange audit)** documenting all empirical counts, `PhysicalFacts` decisions, duplicate fan-out analysis, and remaining Step 4 unknowns.
5. Pass `archive validate` and full `pytest -q`, obtain independent review, and merge into `main`.

### Phase B — `RivRetrieve/RivRetrieve` (PR to `port/it-umbria`, never `main`, independently reviewed)

1. **`src/rivretrieve/_internal/providers/it_umbria/series.py`:**
   - Update `SERIES_SPECS`, `product_identity`, `product_facts`, `source_series`, and `source_descriptions` to the settled Step 3 contract (`discharge_daily_avgday`, `stage_daily_avgday`, `temporal_support=KNOWN("calendar_day")`, temporal & stage-vertical `SOURCE_SILENT`, `AVGDAY` `statistic=NOT_ESTABLISHED`).
   - Implement pure, network-free CSV/row parsing helpers (reusing `reuse_known_series`) targeting the native `BulkStore` / engine-input row seam (`ENGINE_INPUT_COLUMNS`), covering single-station or multi-station parsing, duplicate collapsing vs conflict `UnsupportedSourceStructureError`, literal `"NA"` preservation as `ValueState.PUBLISHED_NULL` (`value=None`), 1-/2-digit `GIORNO`, verbatim finite numeric preservation (`ValueState.PUBLISHED_VALUE`), and strict header/unit/instrument/date validation.
2. **Packaged Format v4 catalogue & docs:**
   - Rebuild and certify `src/rivretrieve/_internal/providers/it_umbria/catalogue/*` via controlled `verify.py --catalogue-inputs` against the merged Phase A `verification-evidence` `main` SHA.
   - Sync `docs/_generated/reference-tables.md` (`scripts/generate_reference.py`) and verify `docs/station-metadata.md` (`docs/scripts/metadata_fields.py --check`).
3. **Tests:**
   - Update `tests/test_it_umbria_catalogue.py` for `discharge_daily_avgday` / `stage_daily_avgday` and add comprehensive offline unit/contract tests (either in `tests/test_it_umbria_series.py` or `tests/test_it_umbria_catalogue.py`) verifying:
     - All `6` products' `PhysicalFacts` and `products.parquet` projections (`rr.find(provider="it_umbria", statistic="mean")` returns `0` series; `rr.find(provider="it_umbria", statistic="min")` returns `95` series; `rr.find(provider="it_umbria")` returns `285` series).
     - `reuse_known_series` identity preservation.
     - Identical & `ID_TIPOLOGIA_SENSORE`-fan-out duplicate collapsing vs `UnsupportedSourceStructureError` on numeric or `NA`-vs-value duplicate conflict.
     - Literal `"NA"` retention as `ValueState.PUBLISHED_NULL` (`value=None`, distinct from absent dates), 1-digit `GIORNO`, verbatim negative discharge & extreme stage spikes (`ValueState.PUBLISHED_VALUE`), native `source_unit` preservation for shared `admission(facts)`/`conversion.py`, and fail-closed `UnsupportedSourceStructureError` on wrong header, wrong unit (`!= mc/s` / `m`), wrong instrument, invalid calendar date, or malformed numeric token.
4. **Verification:**
   - Pass `ruff format --check`, `ruff check`, `ty check src/rivretrieve/_internal/providers/it_umbria`, `docs/scripts/metadata_fields.py --check`, targeted contract/packaging tests (`tests/test_it_umbria_*.py`, `tests/test_package.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_evidence.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_frequency.py`, `tests/test_provider_service_policies.py`, `tests/test_documentation.py::test_generated_reference_is_current`), and controlled `verify.py --catalogue-inputs` against merged `verification-evidence` `main` and final `port/it-umbria` commits (immediately cleaning the 6 heavy ephemeral `verify.py` subdirectories afterward).

---

## 5. Scope Boundaries, Exclusions & Remaining Open Details

- **Explicit exclusions (deferred to Steps 4–8):**
  - No `BulkStore` download/compilation stages, `config.py`, `bulk.py`, or `plugin.py` upgrade (keeps `CatalogueOnly()` until Steps 4–5 `#1671`/`#1672`).
  - No shared-engine edits outside `src/rivretrieve/_internal/providers/it_umbria/`.
  - No `README.md`, coverage map, or provider documentation page changes (deferred to Step 7 `#1674`).
  - No new `verification-evidence` GitHub Release collections (all required bytes already live in `it_umbria-access-2026-12-30-v1`, `it_umbria-catalogue-2026-12-30-v1`, and `it_umbria-native-2026-12-30-v1`).
- **Open to implementation:**
  - Exact pure parser function names and signatures in `series.py` (designed so Step 4/5 `BulkStore` compilation can call them directly without duplicating parsing logic).
  - Whether Step 3 unit tests live in a dedicated `tests/test_it_umbria_series.py` or extend `tests/test_it_umbria_catalogue.py`.
