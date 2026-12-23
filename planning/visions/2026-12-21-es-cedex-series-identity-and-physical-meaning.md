# Spain: MITECO & CEDEX Anuario de Aforos (`es_cedex`) — series identity and physical meaning

Establish Step 3 of the `es_cedex` provider port: formal `SourceIdentity`,
`PhysicalFacts`, admission (`supported`), strict `afliq.csv` row classification
and empty-cell missing-value rules, and a `SERIES`-scope `AnnotationSchema`
(`es_cedex.series`) for Spain's MITECO & CEDEX *Anuario de Aforos* daily river
discharge (`caudal`) and daily river stage (`altura`) series. Upgrade the
packaged Format v4 `es_cedex` catalogue on `port/es-cedex` from Step 2
placeholder descriptions (`unsupported`) to certified Step 3 series
descriptions (`supported`), while keeping `CatalogueOnly()` until Steps 4–5
implement `BulkStore` download, compilation, and engine integration.

Verified completion of the Step 3 work below completes
[#1453](https://github.com/RivRetrieve/RivRetrieve/issues/1453), Step 3 of
[Program #341](https://github.com/RivRetrieve/RivRetrieve/issues/341) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), the
completed [Step 1 vision](2026-12-20-es-cedex-source-scope-and-access.md)
([#1451](https://github.com/RivRetrieve/RivRetrieve/issues/1451)), and the
completed [Step 2 vision](2026-12-20-es-cedex-station-catalogue-and-metadata.md)
([#1452](https://github.com/RivRetrieve/RivRetrieve/issues/1452)).

In `RivRetrieve/RivRetrieve`, target `port/es-cedex` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's `main` branch and archive-intake conventions.

## Verified empirical and documentary foundation

Step 1 (`es_cedex-access-2026-12-20-v1`) and Step 2
(`es_cedex-catalogue-2026-12-20-v1`, `es_cedex-afliq-2026-12-20-v1`,
`es_cedex-catalogue-native-2026-12-20-v1`) in `RivRetrieve/verification-evidence`
(merged on `main` at `ba62d7e9`) already retain complete documentary and
10-basin observation evidence across all `1,508` river gauging stations. **No
new network capture or `native.parquet` rebuild is required for Step 3.**

### Documentary witnesses (retained in `es_cedex-access-2026-12-20-v1`)
- **`Descripción_Tablas_Mto.pdf` (`es-cedex-descripcion-tablas-pdf`):**
  - Page 2 (`AFLIQ` — *Datos diarios de estaciones de aforo en río*): defines
    the exact 4 columns of `afliq.csv`:
    - `indroea`: *Identificador de la estación de aforo*
    - `fecha`: *Fecha (día/mes/año) en la que se toma el dato*
    - `altura`: *Altura media diaria (m)*
    - `caudal`: *Caudal medio diario (m3/s)*
  - Pages 3 & 6–8: confirm that `orig_dato_id` / `ORIG_DATOS` (*1 ANUARIO DE
    AFOROS*, *2 INTERANUALES*, *3 'AÑOS DE LA GUERRA'*, *4 CONF.
    HIDROGRAFICA*) exists **only** on monthly/annual summary tables
    (`MENSUAL_A`, `MENSUAL_C`, `MENSUAL_E`, `ANUAL_E`), not on daily `AFLIQ`.
  - Publishes no time zone, daily aggregation window, timestamp anchor, or
    vertical datum for `altura`.
- **`AnuarioMemoria_2021_2022.pdf` (`es-cedex-anuario-memoria-2021-2022-pdf`):**
  - Pages 27 & 31 confirm daily mean discharge (*caudal medio diario, en m3/s*)
    and Spanish hydrological-year publication (`1 October` – `30 September`,
    closing `2022-09-30` for edition `2021-2022`).
  - §5.1 (pp. 22–24) documents provisional-year status, rating-curve
    unreliability at high/low flows (including stage-only gauges and omitted
    high/low `Q` in Cantábrico, Guadiana, and Guadalquivir), and explicitly
    notes that station-specific caveats are recorded in `estaf.csv`
    `comentario` and `observ1`.
  - Publishes no provider-wide time zone, daily boundary clock hour, or
    vertical datum.

### Exhaustive 10-basin `afliq.csv` audit (`17,481,590` rows, audited 2026-12-21)
Auditing every row of all 10 retained `afliq.csv` files in
`es_cedex-afliq-2026-12-20-v1` established:
- **Structural uniformity:** `bad_dates = 0` (`100%` valid `DD/MM/YYYY`
  calendar dates), `bad_nums = 0`, `non_std = []` (`100%` plain dot-decimals
  matching `^-?\d+(\.\d+)?$`), `dup_keys = 0` (unique `(indroea, fecha)`),
  `non_mono = 0` (strictly increasing dates per station within every basin
  file), `0` orphan station IDs.
- **Temporal coverage:** `1912-01-01` (`1913-01-01` Guadiana, `1916-01-01`
  Galicia Costa) through `2022-09-30` across all 10 basins.
- **Missing-value encoding (`0` numeric sentinels):**
  - `14,591,401` rows with both `altura` and `caudal` present; `578,021`
    stage-only rows (`caudal == ""`); `2,170,097` discharge-only rows
    (`altura == ""`); `142,071` dual-empty rows (`;;`).
  - **`caudal`:** `min = 0.0`, `max = 10,500.0` (`guadiana:4019`, `1947-03-05`),
    `0` negative values, `722,760` exact zeros (genuine dry/ephemeral Spanish
    rivers), `0` `-999`/`-9999`/`9999`/`99999` sentinels (all 23 occurrences of
    `999` are real high-flow days, e.g., Ebro `9002` `1966-03-05..07`:
    `934 → 1063 → 999`).
  - **`altura`:** `min = -10.0` (`segura:7043`, `1962-10-07`), `max = 98.0`
    (`guadalquivir:5066`, `1981-07-10`, neighborhood `42 → 7 → 98`), `462,187`
    exact zeros, `48,881` negative values across all 10 basins, `0`
    `-999`/`-9999`/`-99` sentinels.
- **Station caveat prevalence (`estaf.csv`, `1,508` stations):**
  - `observ1` populated on `543/1,508` stations (`36%`; provisional years,
    modified historical records, rating-curve reliability limits / omitted `Q`).
  - `comentario` populated on `597/1,508` stations (`40%`), including **31
    stations** (`27` standalone plus `4` `INT YYYY.`-prefixed: `7029`, `7070`,
    `7102`, `7128`) explicitly declaring
    `OBTENCION DE DATOS DIARIOS SEGUN DIA HIDROLOGICO (8 A 8)` — proving
    empirically that daily aggregation windows are not uniform provider-wide.

## Settled series identity, physical facts, and admission

### 1. Product IDs, `SourceIdentity`, and `variant`
- Keep Step 2's native column product IDs **`caudal`** and **`altura`** (users
  discover via `rr.find(provider="es_cedex", quantity="discharge"|"stage", frequency="P1D", statistic="mean")`).
- Declare `SOURCE_NAMESPACE = "es_cedex.anuarioaforos.afliq"` in
  `src/rivretrieve/_internal/providers/es_cedex/series.py`.
- Published series identity for `(station_id, product_id)`:
  - `namespace = "es_cedex.anuarioaforos.afliq"`
  - `published_id = product_id` (`"caudal"` or `"altura"`)
  - `variant = None` (single daily river stream per product per station).

### 2. `PhysicalFacts` and admission (`supported`)
Construct `PhysicalFacts` directly in `series.py` (using shared `ProductSpec`,
`physical_facts`, `catalogue_product_rows`, and `describe_associations` helpers
following `bg_nimh/series.py`, `fi_syke/series.py`, `dk_vanda/series.py`, and
`ie_opw/series.py` precedent — **not** `SeriesMapping`, which unconditionally
maps omitted optional facts to `NOT_ESTABLISHED` and cannot emit
`EvidenceState.SOURCE_SILENT`) backed by the retained Step 1/2 source fact
tokens (`catalogue:es_cedex:source.product.afliq_daily_columns`,
`catalogue:es_cedex:source.station_product.afliq_membership`):

| Field | `caudal` | `altura` | Basis |
|---|---|---|---|
| `quantity` | `known("discharge")` | `known("stage")` | `Descripción_Tablas_Mto.pdf` p. 2 |
| `source_unit` | `known("m3/s")` | `known("m")` | `Descripción_Tablas_Mto.pdf` p. 2 |
| `normalized_unit` | `"m3/s"` | `"m"` | 1:1 identity (`status = "supported"`) |
| `frequency` | `known("P1D")` | `known("P1D")` | `Descripción_Tablas_Mto.pdf` p. 2 (*media diaria*) |
| `statistic` | `known("mean")` | `known("mean")` | `Descripción_Tablas_Mto.pdf` p. 2 (*media diaria*) |
| `clipping_axis` | `ClippingAxis.CALENDAR_DATE` | `ClippingAxis.CALENDAR_DATE` | Date-only `DD/MM/YYYY` daily rows |
| `temporal_support` | `SOURCE_SILENT` | `SOURCE_SILENT` | Not published in CEDEX PDFs |
| `day_definition` | `SOURCE_SILENT` | `SOURCE_SILENT` | Mixed across archive (31 `8 A 8` stations in `comentario`) |
| `timestamp_anchor` | `SOURCE_SILENT` | `SOURCE_SILENT` | Date-only `fecha`, no clock hour published |
| `time_zone` | `SOURCE_SILENT` | `SOURCE_SILENT` | No UTC vs `Europe/Madrid` (CET/CEST) documented |
| `label_time` | `None` | `None` | Date-only `fecha` |
| `vertical_reference` | unset (`EvidenceFact()`) | `SOURCE_SILENT` | Non-stage for `caudal`; unpublished for `altura` |
| `vertical_datum` | unset (`EvidenceFact()`) | `SOURCE_SILENT` | Non-stage for `caudal`; unpublished for `altura` |

### 3. `afliq.csv` row parsing, missing-value, and anomaly contract
Implement a pure, shared row validator/classifier (e.g. `classify_afliq_row` in
`src/rivretrieve/_internal/providers/es_cedex/series.py`) that Steps 4–5's
`BulkStore` compiler will reuse directly:
- **Fail closed (`UnsupportedSourceStructureError`)** on:
  - row length `!= 4`,
  - blank `indroea` or invalid `DD/MM/YYYY` calendar date,
  - non-numeric or non-finite (`NaN`/`Inf`) non-empty `altura` or `caudal` cell.
- **Empty cells (`""`):** classify as unmeasured (`measured = False`, `value = None`), omitted from `ObservationResult.data`.
- **Verbatim finite values:** preserve every finite parsed float verbatim with
  zero heuristic clamping or sentinel filtering — including `0.0` discharge,
  negative stage readings, and rare extreme stage values (e.g., `5066` `98.0 m`,
  `7043` `-10.0 m`).

### 4. Declared `SERIES`-scope `AnnotationSchema` (`es_cedex.series`)
- **No observation-level annotations:** daily `afliq.csv` publishes no per-row
  flag or `orig_dato_id` column.
- **Create `src/rivretrieve/_internal/providers/es_cedex/annotations.py`**
  declaring `ES_CEDEX_SERIES_SCHEMA` (`schema_id = "es_cedex.series"`,
  `provider_id = "es_cedex"`, `scope = AnnotationScope.SERIES`) plus a builder
  helper (`build_series_annotations`) for Steps 4–5 (`BulkStore` carries
  `series_annotations` via `store/compiler.py` and `store/reader.py` for
  `rr.series(result, annotations=...)`):
  1. `anuario_edition` (`String`, nullable): verbatim *Anuario de Aforos*
     edition identifier (e.g. `"2021-2022"`) of the compiled CEDEX CSV archive.
  2. `observ1` (`String`, nullable): verbatim CEDEX `estaf.csv` station
     observation note (`543/1,508` stations; provisional years, modified
     historical series, rating-curve reliability limits / omitted `Q`);
     preserved without ranking or reinterpretation.
  3. `comentario` (`String`, nullable): verbatim CEDEX `estaf.csv` station
     comment (`597/1,508` stations; operational interruptions and the 31
     stations [`27` standalone + `4` `INT YYYY.`-prefixed] declaring
     `OBTENCION DE DATOS DIARIOS SEGUN DIA HIDROLOGICO (8 A 8)`).
- Every `AnnotationField` must carry a verified description (no placeholders)
  and an official `https://ceh.cedex.es/...` `reference_url`
  (`https://ceh.cedex.es/anuarioaforos/AnuarioMemoria_2021_2022.pdf` or
  `https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf`).

### 5. `station_products.parquet` date bounds
Keep `published_record_start_date = null` and `published_record_end_date = null`
in `station_products.parquet` (matching `cl_dga` and all built-in providers
whose station registry does not publish explicit start/end dates; `estaf.csv`
publishes only year counts `naa`/`naam`/`naai`). Do not rebuild
`native.parquet`.

## Catalogue upgrade, evidence updates, and provenance discipline

1. **Private evidence updates (`RivRetrieve/verification-evidence` PR → `main` FIRST):**
   - Extend `declarations/es_cedex/catalogue.json` if adding an explicit Step 3
     series-meaning fact binding (or reuse `source.product.afliq_daily_columns`
     and `source.station_product.afliq_membership` cleanly; update `status` to
     `"step3_series_identity_and_physical_meaning"`).
   - Extend `verification/es_cedex/catalogue.py` to independently verify Step 3
     empirical invariants across all 10 retained `afliq.csv` files (`0` bad
     dates, `0` non-numeric/non-standard tokens, `0` duplicate `(indroea, fecha)`
     keys, `0` non-monotonic dates, `0` negative `caudal`, exact `17,481,590`
     row count, empty-cell breakdown, and `observ1`/`comentario` counts
     including the 31 `8 A 8` stations [`27` standalone + `4` `INT YYYY.`-prefixed])
     and `Descripción_Tablas_Mto.pdf` presence.
   - Extend `tests/source/test_es_cedex_catalogue.py` to certify Step 3
     `PhysicalFacts`, `Admission(status="supported")`, `classify_afliq_row`,
     and `ES_CEDEX_SERIES_SCHEMA` against the retained evidence, and update
     `tests/test_es_cedex_catalogue_evidence.py` and
     `research/es-cedex-source-access.md` with the complete Step 3 audit table
     and findings.
   - Merge the `RivRetrieve/verification-evidence` PR to `main` **before**
     regenerating `es_cedex/catalogue/` so `provenance.json` pins a permanently
     reachable merged `archive_revision` SHA.
2. **Public implementation & catalogue rebuild (`RivRetrieve/RivRetrieve` PR → `port/es-cedex`, never `main`):**
   - Add `src/rivretrieve/_internal/providers/es_cedex/series.py` and
     `src/rivretrieve/_internal/providers/es_cedex/annotations.py` (zero HTTP
     imports, `TID251`).
   - Update `origins.py` (`CATALOGUE_BUILD_DECLARATIONS` registering `series.py`
     and `annotations.py` symbols; update `carrier_transformation_name` to
     reflect Step 3 completion with unestablished temporal/vertical facts kept
     `source_silent`) and `generate_catalogue.py` (use `catalogue_product_rows()`
     and `describe_associations()` instead of Step 2's placeholder
     `generic_source_descriptions(artifact, None)`).
   - Keep `declaration.py` as `CatalogueOnly()`.
   - Follow the **two-commit build discipline** established in Step 2:
     - **Commit 1:** Clean, working Step 3 code (`series.py`, `annotations.py`,
       `origins.py`, `generate_catalogue.py`, and tests — including
       `tests/test_es_cedex_series.py` and updated `tests/test_es_cedex_catalogue.py`).
     - Run controlled `verify.py --catalogue-inputs` against Commit 1 and the
       merged `verification-evidence` `main` SHA, regenerate Format v4
       `catalogue/` outside source checkouts, inspect every changed artifact
       (`products.parquet`, `source_series.parquet`, `physical_facts.parquet`,
       `provenance.json`, `provenance_*.parquet`, `format.json`,
       `croissant.json`), and adopt into
       `src/rivretrieve/_internal/providers/es_cedex/catalogue/`.
     - **Commit 2:** Packaged Format v4 `catalogue/` artifacts (plus any
       affected generated docs if reference tables change).
     - Merge PR to `port/es-cedex` preserving Commit 1 as an ancestor (e.g.,
       `--merge`), so every `build_inputs` SHA in `provenance.json` stays
       permanently reachable.

## Acceptance criteria & completion boundary

- **Packaged catalogue assertions on `port/es-cedex`:**
  - `products.parquet`: `caudal` (`discharge`, `m3/s`, `P1D`, `mean`,
    `period_type="unknown"`, `period_anchor="unknown"`) and `altura` (`stage`,
    `m`, `P1D`, `mean`, `period_type="unknown"`, `period_anchor="unknown"`).
  - `rr.series(rr.find(provider="es_cedex"))`: `2,832` rows, all with
    `admission == "supported"`, `frequency == "P1D"`, `statistic == "mean"`,
    `time_zone_state == "source_silent"`,
    `day_definition_state == "source_silent"`,
    `temporal_support_state == "source_silent"`,
    `timestamp_anchor_state == "source_silent"` (with the corresponding value
    columns `null`), and `vertical_reference_state == "source_silent"` /
    `vertical_datum_state == "source_silent"` (with `vertical_reference` /
    `vertical_datum` `null`) for `altura`.
  - `rr.find(provider="es_cedex", quantity="discharge", frequency="P1D", statistic="mean")`
    and `quantity="stage"` return the expected admitted series; `CatalogueOnly`
    still refuses `rr.fetch(...)`.
  - `ES_CEDEX_SERIES_SCHEMA` validates cleanly against
    `source_annotations.py` contracts with plain Polars `String` fields and
    official `https://ceh.cedex.es/...` URLs.
- **Verification gates:**
  - `RivRetrieve-evidence`: `archive validate`, `ruff check`, and `pytest` pass.
  - `RivRetrieve`: `tests/test_es_cedex_series.py`,
    `tests/test_es_cedex_catalogue.py`, `tests/test_frequency.py`,
    `tests/test_discovery.py`, `tests/test_catalogue_descriptor.py`,
    `tests/test_catalogue_evidence.py`, `tests/test_station_metadata_packaging.py`,
    `tests/test_documentation.py`,
    `tests/test_provider_architecture_contracts.py`, and `ruff check` pass.
  - Controlled `verify.py --catalogue-inputs` against the final reviewed SHAs
    (covering `tests/test_catalogue_origin_certification.py`,
    `tests/test_station_metadata_areas.py`, `tests/test_catalogue_descriptor.py`
    `-k es_cedex` including the network-free rebuild proof, plus private
    `tests/source/test_es_cedex_catalogue.py`): passes with zero skips.
- **Completion & handoff:** Independent review (`APPROVE`) on both PRs,
  verified merges to `RivRetrieve/verification-evidence` `main` and
  `RivRetrieve/RivRetrieve` `port/es-cedex` (no auto-closing keywords in PRs or
  commits), safe public handoff comment and manual close on `#1453`, `#870`
  status note updated to Step 3 complete / next Step 4 `#1454` (keeping
  `- [ ] 🚧`), Program `#341` kept open, disposable worktrees cleaned up. Stop
  at Step 3 handoff; do not start Step 4 (`#1454`).
