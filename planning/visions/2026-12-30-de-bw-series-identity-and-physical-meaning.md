# Germany (Baden-Württemberg): LUBW UDO 4.0 (`de_bw`) — series identity and physical meaning

Establish Step 3 of the `de_bw` provider port: upgrade
`src/rivretrieve/_internal/providers/de_bw/series.py` with evidence-backed
`SourceIdentity`, `PhysicalFacts`, `SeriesMapping` (or shared product
definitions), and strict numeric/timestamp row-classification helpers for the
`4` stateless UDO 4.0 `EXPORTVIEWS` products; retain a bounded multi-station
Step 3 observation-witness collection, verifier, and extended research record in
`RivRetrieve/verification-evidence` (`main`); regenerate the approved Format v4
packaged catalogue and generated reference tables on `port/de-bw` (**zero
shared-engine edits**, keeping `observations=CatalogueOnly()` until Step 5);
and certify both public and private contracts through controlled `verify.py`.

Verified completion of the Step 3 work below completes
[#1687](https://github.com/RivRetrieve/RivRetrieve/issues/1687), Step 3 of
[Program #884](https://github.com/RivRetrieve/RivRetrieve/issues/884) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), the
completed [Step 1 vision](2026-12-30-de-bw-source-scope-and-access.md)
([#1685](https://github.com/RivRetrieve/RivRetrieve/issues/1685), PR `#1701`),
and the completed
[Step 2 vision](2026-12-30-de-bw-station-catalogue-and-metadata.md)
([#1686](https://github.com/RivRetrieve/RivRetrieve/issues/1686), PR `#1704`,
implementation PR `#1707` on `port/de-bw`, evidence PR
`RivRetrieve/verification-evidence#317` on `main`).

In `RivRetrieve/RivRetrieve`, target `port/de-bw` as the base branch for all
PRs in Steps 1–7 (**never `main`**), and keep all provider code strictly inside
`src/rivretrieve/_internal/providers/de_bw/`, tests, and generated reference
docs (`docs/_generated/reference-tables.md`) — **zero shared-engine edits on
`port/de-bw`**. In `RivRetrieve/verification-evidence`, target `main` and
follow `docs/intake.md`.

## Settled physical facts and series identities (`4` products)

Keep the `4` stateless UDO 4.0 `EXPORTVIEWS` products established in Steps 1–2
under namespace `de_bw.udo_exportviews.v1` (`origin="mapping"`), upgrading
their Step 2 placeholder `PhysicalFacts` to formally established Step 3 facts:

| `product_id` | `native_id` | `quantity` | `source_unit` | `normalized_unit` (target) | `frequency` | `statistic` | `clipping_axis` |
|---|---|---|---|---|---|---|---|
| `daily_discharge` | `landespegel-bw-tagesmittelwert:parameter-id=1` | `discharge` | `m³/s` | `m3/s` (`m3/s`) | `P1D` | `mean` | `CALENDAR_DATE` |
| `daily_stage` | `landespegel-bw-tagesmittelwert:parameter-id=2` | `stage` | `cm` | `cm` (`m`) | `P1D` | `mean` | `CALENDAR_DATE` |
| `15min_discharge` | `landespegel-bw-tagesaktuelle-werte:parameter-id=1` | `discharge` | `m³/s` | `m3/s` (`m3/s`) | `PT15M` | `mean` | `SOURCE_TIMESTAMP` |
| `15min_stage` | `landespegel-bw-tagesaktuelle-werte:parameter-id=2` | `stage` | `cm` | `cm` (`m`) | `PT15M` | `mean` | `SOURCE_TIMESTAMP` |

- **Evidence basis for `frequency` and `statistic`:**
  - `landespegel-bw-tagesmittelwert` is explicitly titled **`"BW Landespegel Tagesmittelwerte"`**
    in retained Step 1 `de-bw-udo-landespegel-workbook-html` and exhibits
    `100%` regular `86,400 s` (`00:00`) daily timestamps across all audited
    historical stations → `frequency="P1D"`, `statistic="mean"`,
    `clipping_axis=ClippingAxis.CALENDAR_DATE`.
  - `landespegel-bw-tagesaktuelle-werte` is explicitly documented in the
    workbook's *"Datenschnittstellen (API) für den maschinellen Abruf von
    Daten"* tab as **`"Tagesaktuelle 15 min Mittelwerte der letzten 5 Tage"`**
    and exhibits `100%` regular `900 s` cadence across all `241` Q / `252` W
    stations (`211,058` rows, zero duplicates, strictly monotonic) →
    `frequency="PT15M"`, `statistic="mean"`,
    `clipping_axis=ClippingAxis.SOURCE_TIMESTAMP`.
  - `products.parquet` will project `frequency` (`"P1D"` / `"PT15M"`) and
    `statistic` (`"mean"`) cleanly while `period_type` and `period_anchor`
    remain `"unknown"`.
- **Temporal metadata explicitly `SOURCE_SILENT` (all `4` products):**
  - `time_zone`, `temporal_support`, `day_definition`, and `timestamp_anchor`
    must all carry `EvidenceState.SOURCE_SILENT` (with `label_time = None`, and
    parsed `RowsSchema.time_zone = "unknown"`).
  - **Rationale:** `EXPORTVIEWS` JSON/CSV responses emit naive wall-clock
    strings (`DD.MM.YYYY 00:00` / `DD.MM.YYYY HH:MM`) and omit the backing
    RDBMS table's internal `Zeitbezug` column. UDO 4.0's embedded workbook DTO
    configures `"timeZoneId": "Europe/Berlin"`, whereas external HVZ hydrology
    documentation states `MEZ` (`UTC+01:00`, no DST), and December 30 cannot
    witness summer DST on a rolling 5-day feed. Neither UDO 4.0 nor
    RIPS-Metadaten defines daily aggregation boundaries or 15-min interval
    endpoint anchors. Never invent or hardcode `UTC+01:00` or `Europe/Berlin`.
- **Stage vertical metadata explicitly `SOURCE_SILENT`:**
  - On `daily_stage` and `15min_stage`, both `vertical_reference` and
    `vertical_datum` must carry `EvidenceState.SOURCE_SILENT` (zero reliance on
    excluded HVZ/NIZ portals, whose restrictive `Impressum` lacks UIS open-data
    linkage; UDO 4.0 and RIPS-Metadaten never mention *Pegelnullpunkt*, `NHN`,
    or `DHHN`). On `daily_discharge` and `15min_discharge`, `vertical_reference`
    and `vertical_datum` remain `EvidenceState.NOT_ESTABLISHED`.
  - `admission()` succeeds for all `4` products (`discharge` `m3/s` factor
    `1.0`, `stage` `cm -> m` factor `0.01`).
- **Zero `AnnotationSchema` in v1:**
  - UDO 4.0 `EXPORTVIEWS` exposes no per-row quality-flag column (`columns` are
    strictly `["messstellen_id", "messzeitpunkt", "messwert", "dimension"]` on
    `tagesmittelwert`, plus constant `"parameter"` on `tagesaktuelle-werte`),
    no per-row boundary between verified historical rows and recent
    *ungeprüfte Rohdaten* on `tagesmittelwert`, and no UDO 4.0 documentation or
    `reference_url` explaining `(Add.)` (which is already preserved verbatim in
    `station_name`).
  - Do not declare an `AnnotationSchema` in v1. Keep the product-level
    *ungeprüfte Rohdaten* note in `15min_*` `SourceIdentity.description` (and
    Step 7 provider docs).

## Strict numeric, `-999` sentinel, and timestamp parsing contract

Provide pure, reusable parsing and row-validation helpers in `series.py` (no
network/filesystem/runtime-config I/O) so both Step 3 private certification and
Step 4 `parse.py` share one deterministic contract:

1. **Direct publisher evidence for `-999` missing-value sentinel:**
   - UDO 4.0's embedded PostgreSQL (`wasser_landespegel` / `F Messwerte`)
     attribute metadata in retained `de-bw-udo-landespegel-workbook-html`
     literally declares **`"nullValueDisplayText": "-999"`** on both `Messwert`
     (`5lSuLe4NkbxVq_Imrl-I`) and `Messwert original` (`qstc0dgDkJKmt4fwJRDh`)
     across all `EXPORTVIEWS` active attributes.
   - Across `299,000+` audited rows (`105`, `3329`, `76191`, `76170`, `1137`,
     `76167`, and all `241` Q / `252` W stations in `tagesaktuelle-all`), SQL
     nulls render exclusively as `"-999"` (`7,959` rows; `0` JSON `null` or
     empty strings).
   - **Settled representation:** Map parsed numeric `-999.0` (covering `"-999"`
     and any `"-999,0"` decimal spelling) to `value = None` **while preserving
     the row timestamp** (published missing slot in `ObservationResult.data`,
     matching `de_rlp`).
2. **German decimal comma, whitespace quirks, and no thousands separator:**
   - Enforce a strict numeric pattern `^\s*(?:-\s*)?\d+(?:,\d+)?\s*$` on
     non-empty string `messwert` values:
     - Handles German decimal comma (`"7,30"`, `"12,2"`) and plain integers
       (`"109"`, `"1080"`, `"1270"`, `"1240"`).
     - Handles leading whitespace on positive values in `[0, 1)` (e.g.,
       `" 0,946"`, `" 0,042"`, `" 0,300"`).
     - Handles **whitespace after the minus sign** on negative values in
       `(-1, 0)` (empirically witnessed on both daily and 15-min `Q` and `W`,
       e.g., `"- 0,823"`, `"- 0,006"`, `"- 0,700"`, `"- 0,930"`).
     - **Rejects `.` (dot) characters** (empirical audit of `2,765` rows
       `>= 1,000` on Rhine stations `3329`/`76191` and stage `47540` confirmed
       zero thousands separators; dots must fail closed with
       `UnsupportedSourceStructureError` rather than silently misparsing).
     - Rejects non-string/boolean/null/empty/non-finite/malformed values with
       `UnsupportedSourceStructureError` (which Step 4 `parse.py` maps to
       `OutcomeStatus.FAILED` with issue code `source.unsupported_structure`).
3. **Preserve all finite negative values `!= -999` verbatim:**
   - Physically valid negative stage below *Pegelnullpunkt* (`1137` *Lontal /
     Lone*: `638` daily rows down to `"-3,79"` cm, `333` 15-min rows down to
     `"-13,6"` cm) and negative raw/backwater discharge (`76170`
     *Calmbach-Mitte / Große Enz*: `33` daily rows down to `"-171"` m³/s, `53`
     15-min rows down to `"-1,58"` m³/s) must be preserved verbatim as finite
     floats — never clipped to zero or treated as sentinels.
4. **Strict row schema, dimension, parameter, station, and timestamp checks:**
   - Validate exact JSON payload columns (`["messstellen_id", "messzeitpunkt",
     "messwert", "dimension"]` for `daily_*`; plus `"parameter"` for
     `15min_*`), exact `dimension` (`"m³/s"` for discharge, `"cm"` for stage),
     exact `parameter` (`"Abfluss Q"` / `"Wasserstand W"` on `15min_*`),
     matching integer `messstellen_id` against requested `station_id` (when
     scoped to a station), valid `DD.MM.YYYY HH:MM` timestamps (`00:00`
     required on `daily_*`, `:00`/`:15`/`:30`/`:45` or valid `HH:MM` on
     `15min_*` — validate exact `00:00` on daily and strict `DD.MM.YYYY HH:MM`
     calendar timestamps + duplicate-timestamp rejection), raising
     `UnsupportedSourceStructureError` on any violation.

## Step 3 scope boundary (what stays out of Step 3)

- Keep `observations=CatalogueOnly()` in `plugin.py` until Step 5 (`#1689`).
- **Do not** add premature `config.py`, `fetch.py`, `parse.py` (`Payload`
  handling), `service_policies`, `docs/providers/de_bw.md`, or `README.md`
  updates in Step 3; Step 4 (`#1688`) will settle retrieval planning,
  empty-response disambiguation (`HTTP 200` `values: []`), and caching rules
  around LUBW's **mutating intraday partial daily mean for today** (observed on
  `105` `30.12.2026 00:00`, which updated from `"7,30"` at `14:28Z` to `"7,27"`
  at `16:30Z`) and 2–4 h 15-min ingestion lag.
- **Zero shared-engine edits on `port/de-bw`**, and do not weaken
  `tests/test_documentation.py`, `tests/test_reference_contracts.py`, or
  `tests/test_coverage_map.py`.

## Step 3 deliverables and evidence of success

1. **Private Step 3 witness evidence, verifier, and research record
   (`RivRetrieve/verification-evidence`, PR targeting `main`, independently
   reviewed):**
   - Capture and publish a small, polite, serial (`>= 1.25 s` interval,
     anonymous, `User-Agent: RivRetrieve`) Step 3 multi-station witness
     collection (e.g., `de_bw-series-meaning-2026-12-30-v1` or dated
     equivalent) covering the edge cases established during grilling:
     - high-flow Rhine daily `Q` (`3329` *Konstanz* and/or `76191` *Hauenstein*,
       witnessing `>= 1,000` with zero thousands separators and `"-999"`),
     - negative stage including `"- 0,..."` space-after-minus (`1137` *Lontal*
       daily `W` and 15-min `W`),
     - negative discharge including `"- 0,..."` space-after-minus (`76170`
       *Calmbach-Mitte* daily `Q`),
     - CSV header parity witness (`105` daily `Q` / 15-min `Q` `dataType=csv`
       confirming no extra quality-flag or `Zeitbezug` columns).
     Package via `archive intake`, publish via `archive publish`, register in
     `inventory/collections.json`, verify `archive validate` and independent
     `archive fetch` SHA-256 byte parity, and immediately delete temporary
     local staging directories.
   - Update `declarations/de_bw/catalogue.json` (binding the Step 3 witness
     evidence handle `source.product.series_meaning_witnesses` or reusing Step
     1 + Step 3 witnesses cleanly so `PhysicalFacts` evidence handles resolve
     in `provenance.json`) and wire `archive/test_bindings.py`, `verify.py`
     (adding `test_de_bw_series_meaning.py` to `PRIVATE_TESTS["de_bw"]` or a
     dedicated cohort), `tests/test_de_bw_catalogue_evidence.py`, and
     `tests/test_verify.py` as needed.
   - Add an independent private verifier (`verification/de_bw/series_meaning.py`
     and `tests/source/test_de_bw_series_meaning.py`) that independently
     verifies all retained Step 1 + Step 3 observation originals (`nullValueDisplayText: "-999"`,
     `"BW Landespegel Tagesmittelwerte"`, `"Tagesaktuelle 15 min Mittelwerte"`,
     no thousands separators at `>= 1,000`, `"- 0,..."` space-after-minus,
     preserved negative stage/discharge `!= -999`, `100%` `P1D` / `PT15M`
     cadence, and zero quality-flag/`Zeitbezug` columns) against `de_bw.series`.
   - Extend `research/de-bw-source-access.md` with the Step 3 series-meaning
     audit (including the `"nullValueDisplayText": "-999"` schema finding,
     `"- 0,..."` formatting quirk, zero thousands separators, `Europe/Berlin`
     vs `MEZ` contradiction, intraday mutating today daily mean on `105`, and
     2–4 h 15-min lag handed forward to Step 4 `#1688`).
   - Pass `archive validate` and `pytest -q` in `RivRetrieve/verification-evidence`.
2. **Public `de_bw` series contract, regenerated Format v4 catalogue, and tests
   (`RivRetrieve/RivRetrieve`, PR targeting `port/de-bw`, independently
   reviewed):**
   - Upgrade `src/rivretrieve/_internal/providers/de_bw/series.py` with the
     established Step 3 `PhysicalFacts`, `SourceIdentity` / `SeriesMapping`,
     and pure numeric/timestamp/row classification helpers (plus matching
     evidence handle updates in `origins.py` / `generate_catalogue.py` if a
     Step 3 evidence fact handle is added).
   - Regenerate the approved Format v4 packaged catalogue under
     `src/rivretrieve/_internal/providers/de_bw/catalogue/` via controlled
     `verify.py --catalogue-inputs` and sync
     `docs/_generated/reference-tables.md` (`scripts/generate_reference.py`;
     verify `docs/scripts/metadata_fields.py --check`).
   - Add focused unit tests (`tests/test_de_bw_series.py` or extending
     `tests/test_de_bw_catalogue.py`) covering:
     - all `4` products' `PhysicalFacts`, `SourceIdentity`, `admission()`,
       `clipping_axis`, `SOURCE_SILENT` temporal/vertical states, and
       `products.parquet` `P1D`/`PT15M`/`mean` projection;
     - numeric parsing: German comma, integers `>= 1,000` without dots, leading
       whitespace on `[0, 1)`, space-after-minus on `(-1, 0)`, `"-999"` /
       `"-999,0"` → `None` preserving timestamp, negative stage/discharge
       `!= -999` preserved verbatim, and `UnsupportedSourceStructureError` on
       dots, nulls, empty strings, booleans, non-finite values, wrong
       dimension/parameter/station, invalid dates, non-`00:00` daily times, and
       duplicate timestamps.
   - Verify passing `tests/test_de_bw_catalogue.py`, `tests/test_de_bw_series.py`
     (if separate), `tests/test_catalogue_lazy_pushdown.py`,
     `tests/test_provider_architecture_contracts.py`, `tests/test_package.py`,
     `tests/test_station_metadata_areas.py`, `tests/test_catalogue_evidence.py`,
     `tests/test_frequency.py`, `tests/test_provider_service_policies.py`,
     `tests/test_documentation.py::test_generated_reference_is_current`,
     `docs/scripts/metadata_fields.py --check`, `ruff check`/`format`, and
     controlled `verify.py --catalogue-inputs` acceptance against clean
     reviewed commits of both repos covering
     `tests/test_catalogue_origin_certification.py`,
     `tests/test_station_metadata_areas.py`,
     `tests/source/test_station_metadata_sources.py`,
     `tests/source/test_de_bw_catalogue.py`, and
     `tests/source/test_de_bw_series_meaning.py` (immediately deleting the six
     heavy ephemeral `verify.py` subdirectories afterward). Exclude only the
     four pre-Step-5/7 doc-policy checks (`test_provider_pages_document_request_policy_consistently`,
     `test_service_policies_generator_surfaces_all_services_bounds_and_drift`,
     `test_request_policies_page_renders_all_services`, and
     `test_catalogue_counts_match_readme_and_observation_capabilities`) when
     running `--logic-only`.
3. **Public handoff:** Only after both PRs are merged and verified on
   `RivRetrieve/verification-evidence` `main` and `RivRetrieve/RivRetrieve`
   `port/de-bw`:
   - post a concise, safe public Step 3 handoff summary on
     [#1687](https://github.com/RivRetrieve/RivRetrieve/issues/1687) (keeping
     private originals and receipts out of public issues and this repository),
     close `#1687`, and confirm `#884` remains open and `#870` stays `- [ ] 🚧`.

## Material unknowns carried forward (out of Step 3 scope)

- **Step 4 (`#1688`):** Unwindowed `tagesmittelwert` vs rolling 5-day
  `tagesaktuelle-werte` request planning (`SourceRequestPlanner`),
  disambiguation of identical `HTTP 200` `values: []` responses on unmeasured
  series (`76167` `W`) vs unknown station IDs (`999999` `Q`), caching and
  coverage rules for LUBW's mutating intraday partial daily mean for today
  (`105` `30.12.2026 00:00`) and 2–4 h 15-min lag, and live pacing behavior.
- **Step 5 (`#1689`):** Wiring `observations=LiveStages(...)`, `service_policies`,
  end-to-end live retrieval verification, and upgrading `CatalogueOnly()`.

Step 3 is complete when the Step 3 witness evidence, verifier, declarations,
and extended `research/de-bw-source-access.md` are merged on
`RivRetrieve/verification-evidence` `main`, the upgraded `de_bw/series.py`,
regenerated Format v4 packaged catalogue, doc sync, and tests are merged and
verified (including controlled `verify.py`) on `port/de-bw`, and the safe
public handoff summary is posted and `#1687` is closed. Stop at the Step 3
handoff; do not begin Steps 4–7.
