# Sweden: SMHI Hydrological Observations (`se_smhi`) — series identity and physical meaning

Establish Step 3 of the `se_smhi` provider port: define and verify the
evidence-backed `SourceIdentity`, `PhysicalFacts`, admission rules, and declared
`AnnotationSchema` contracts for Sweden's four in-scope SMHI Hydrological
Observations river products (`1`, `2`, `10`, `4`), capture any supplemental
SMHI documentation and multi-station/edge-case witnesses needed to certify
those facts in `RivRetrieve/verification-evidence`, publish `series.py`,
`annotations.py`, and the refreshed **Format v4** packaged catalogue on
`port/se-smhi`, and verify every adopted fact through independent source
certification and controlled `verify.py --catalogue-inputs`.

Verified completion of the Step 3 work below completes
[#1486](https://github.com/RivRetrieve/RivRetrieve/issues/1486), Step 3 of
[Program #359](https://github.com/RivRetrieve/RivRetrieve/issues/359) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), the
completed [Step 1 vision](2026-12-21-se-smhi-source-scope-and-access.md)
([#1484](https://github.com/RivRetrieve/RivRetrieve/issues/1484)), and the
completed [Step 2 vision](2026-12-21-se-smhi-station-catalogue-and-metadata.md)
([#1485](https://github.com/RivRetrieve/RivRetrieve/issues/1485)).

In `RivRetrieve/RivRetrieve`, target `port/se-smhi` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
target `main` and follow its archive-intake and verification conventions. Keep
`#870` as `- [ ] 🚧` (do not tick until Step 8 merges into `main`).

## Scope boundaries and explicit exclusions

- **In scope (4 river products; stable Step 2 `product_id`s):**
  - `discharge_daily` — SMHI parameter `1` (`Vattenföring (Dygn)`)
  - `discharge_15min` — SMHI parameter `2` (`Vattenföring (15 min)`)
  - `discharge_monthly` — SMHI parameter `10` (`Vattenföring (Månad)`)
  - `water_temperature` — SMHI parameter `4` (`Vattendragstemperatur`, historical 1946–2003)
- **Keep `product_id`s stable from Step 2:** Do not rename `product_id`s based
  on `statistic` findings; RivRetrieve filters on `PhysicalFacts`, keeping
  product identifiers decoupled from aggregation semantics.
- **Explicit exclusions:**
  - Parameter `3` (*Vattenstånd*, 10 large Swedish lakes) and snow/ice
    parameters `5`–`9` remain excluded (settled in Steps 1–2). Consequently, no
    stage products are in scope and `vertical_reference` / `vertical_datum` do
    not apply (`None` / not established).
  - Request planning, period-overlap deduplication, live HTTP fetching, and
    runtime response parsing (`fetch.py`, `parse.py`, `config.py`, and
    `LiveStages` wiring) remain deferred to Steps 4–5 (`#1487`, `#1488`).
    `se_smhi` remains `CatalogueOnly` on `port/se-smhi` through Step 3.
  - Do not start Steps 4–7 or tick `#870`.

## Existing evidence and supplemental Step 3 capture

Build on verified Step 1 and Step 2 retained originals on
`RivRetrieve/verification-evidence` `main` (`d93bf58`, merged via
`RivRetrieve/verification-evidence#274` and `#279`), and capture only targeted
supplemental originals needed to settle remaining Step 3 questions:

1. **Already retained and verified (Steps 1–2):**
   - `se_smhi-access-2026-12-21-v1` (release `491162765`) & `v2` (release
     `491189111`): `version/1.0.json`, all four `parameter/{1,2,10,4}.json`
     listings, all four in-scope INSPIRE/ISO 19139 XML records
     (`se-smhi-iso-param{1,2,10,4}`), period descriptors, `corrected-archive`
     CSVs (`p1/2357`, `p2/2773`, `p10/2357`, `p4/80057`), and rolling
     `latest-day` / `latest-hour` CSV+JSON pairs (`p1/2357`, `p2/2773`).
   - `se_smhi-catalogue-2026-12-21-v1` (release `491389425`) &
     `se_smhi-catalogue-native-2026-12-21-v1` (release `491410843`):
     `explorehydroobs` JS bundle (`Bjy01PZ9.js`, containing verbatim Swedish
     and English `hydroobs` quality-code definitions for `G`/`Y`/`O`),
     `hydroobs_v1.xsd`, `portal.xsd`, Docusaurus `station` chunk, four edge-case
     CSVs (`p1/10434`, `p2/8`, `p1/90050`, `p2/90038`), and derived
     `native.parquet`.
   - Retained empirical facts already checked across the 7 non-empty CSVs
     (`518,813` rows spanning northern, central, and southern Sweden and both
     `CORE` and `ADDITIONAL` stations):
     - `0` blank value cells and `0` negative values (SMHI omits missing
       timestamps rather than emitting sentinel rows).
     - `100%` exact value and quality agreement on all overlapping timestamps
       across `corrected-archive`, `latest-day`, and `latest-hour` (`p1/2357`:
       1 row; `p2/2773`: `56` rows `ca∩ld`, `4` rows `ld∩lh`).
     - `p2/2773` has exactly `96` rows on both Swedish DST transition dates
       (`2025-03-30` and `2025-10-26`, `00:00:00`..`23:45:00` UTC).
     - Winter date `2026-12-20` on `p1/2357` emits `2026-12-20` under CSV header
       `Datum (svensk sommartid)` and `1797717600000` (`2026-12-19T22:00:00Z`)
       in `latest-day/data.json`, confirming fixed `UTC+02:00` year-round.
2. **Supplemental Step 3 capture (polite, bounded, zero mass downloads):**
   - Acquire politely (anonymous, `User-Agent: RivRetrieve`, serial `>= 1.25 s`
     minimum interval) into a private Step 3 collection (e.g.,
     `se_smhi-series-2026-12-21-v1`, validated via `archive validate` and
     independent `archive fetch`) covering:
     - SMHI's `opendata.smhi.se/hydroobs` Docusaurus documentation chunks for
       parameters, periods, data format, and quality codes (discovered from the
       Docusaurus SPA manifest/shell, matching Step 2's approach for the
       `station` chunk), plus any directly relevant plain-HTTPS SMHI
       knowledge-bank pages documenting hydrological discharge/water-temperature
       aggregation or temporal conventions;
     - a small targeted set of additional CSV witnesses across `CORE` and
       `ADDITIONAL` stations (2–3 additional `water_temperature` parameter `4`
       stations explicitly verifying consistent `Datum (svensk sommartid)`
       headers, `YYYY-MM-DD` date format, `°C` units, `G`/`Y`/`O` quality codes,
       and sub-zero values; plus 1–2 additional `discharge_daily` /
       `discharge_monthly` stations in another region/network verifying header,
       unit, date-format, and monthly period timestamp consistency across
       Sweden).
   - Bind these supplemental Step 3 CSV witnesses under `captures` (as
     series-meaning support facts in `declarations/se_smhi/catalogue.json`,
     extending `allowed_other_kinds` in `generate_catalogue.py`) rather than
     `observation_witnesses`, so Step 2's certified
     `se_smhi-catalogue-native-2026-12-21-v1` (`native.parquet`) and
     `available == 7` counts remain stable without republishing Step 2's native
     archive.
   - Keep all raw captures, receipts, and detailed investigation notes inside
     `RivRetrieve/verification-evidence` (extending the single continuing
     research record `research/se-smhi-source-access.md`).

## Settled series-identity, physical-meaning, and annotation contracts

### 1. Single series identity across SMHI periods (`variant=None`)
- `corrected-archive`, `latest-day`, and `latest-hour` are time-window slices
  ("periods") of **one single `SourceSeries` per `(station, parameter)`**
  (`variant=None`), not distinct processing-status streams or parallel variants.
- `corrected-archive` already contains mixed `G`/`Y`/`O` quality codes within
  a single file, and `latest-day` / `latest-hour` serve the same parameter
  stream's recent rows. Period-level overlap deduplication belongs to Step 4.
- Define one shared product/series contract in
  `src/rivretrieve/_internal/providers/se_smhi/series.py` under one SMHI
  HydroObs v1.0 namespace (`published_id` = native parameter ID `"1"`, `"2"`,
  `"10"`, `"4"`). Construct `SourceIdentity` (carrying verbatim SMHI parameter
  titles as `description`) and `PhysicalFacts` directly (following
  `dk_vanda/series.py` and `si_arso/series.py`) so `EvidenceState.SOURCE_SILENT`
  (with explicit silence evidence) and `SourceIdentity.description` are
  supported cleanly — note that `SeriesMapping` omits `description` and maps
  all unset fields strictly to `NOT_ESTABLISHED` (so `SeriesMapping` may be
  used only if neither `description` nor `SOURCE_SILENT` is required). Future
  Step 5 runtime parsing will reuse these `series.py` definitions alongside
  `reuse_known_series`.

### 2. Quantities, native units, and admission
All four products have established quantities and native units and admit with
no unit conversion (`factor=1.0`, `offset=0.0`):

| `product_id` | Param | SMHI title | `quantity` | `source_unit` | `normalized_unit` | Target unit |
|---|---|---|---|---|---|---|
| `discharge_daily` | `1` | `Vattenföring (Dygn)` | `discharge` | `m³/s` | `m3/s` | `m3/s` |
| `discharge_15min` | `2` | `Vattenföring (15 min)` | `discharge` | `m³/s` | `m3/s` | `m3/s` |
| `discharge_monthly` | `10` | `Vattenföring (Månad)` | `discharge` | `m³/s` | `m3/s` | `m3/s` |
| `water_temperature` | `4` | `Vattendragstemperatur` | `temperature` | `°C` | `degC` | `degC` |

### 3. Aggregation `statistic` (strict no-inference rule)
- None of the four retained ISO 19139 XMLs, API JSONs, CSV headers, or
  `explorehydroobs` JS state `"mean"` or `"instantaneous"` for `hydroobs`
  (unlike `metobs`, where SMHI explicitly uses `Mean`). Moreover, the ISO 19139
  lineage for discharge (`1`, `2`, `10`) explicitly documents 1800s–1950s manual
  staff-gauge readings (*pegelskala*) coexisting in the same series alongside
  later chart recorders and automated loggers.
- Inspect the captured SMHI HydroObs Docusaurus documentation and
  knowledge-bank pages during Step 3 implementation. Adopt a `KNOWN`
  `statistic` **only** if an official retained SMHI document explicitly
  establishes a uniform statistic across the entire historical series;
  otherwise keep `statistic` as `not_established` (or `source_silent` where
  SMHI's official parameter documentation explicitly covers the parameter
  without specifying a statistic). Never infer `"mean"` or `"instantaneous"`
  from cadence, field names, or arithmetic agreement between `p1` and `p10`.

### 4. Frequencies, timestamps, `time_zone`, and clipping axes
Represent canonical observation timestamps and `PhysicalFacts` as follows:

| `product_id` | `frequency` | `clipping_axis` | Canonical `time` / `time_zone` | `label_time` | `day_definition` | `timestamp_anchor` | `temporal_support` |
|---|---|---|---|---|---|---|---|
| `discharge_daily` (`1`) | `P1D` | `CALENDAR_DATE` | `YYYY-MM-DDT00:00:00`, `+02:00` | `"00:00"` | `"+02:00"` | `"start"` | `"calendar_day"` |
| `discharge_15min` (`2`) | `PT15M` | `SOURCE_TIMESTAMP` | `YYYY-MM-DDTHH:MM:00`, `+00:00` | `None` | `not_established` | `"start"` | `"interval"` if explicitly documented, else `not_established` |
| `discharge_monthly` (`10`) | `P1M` | `CALENDAR_MONTH` | `YYYY-MM-01T00:00:00`, `+00:00` *(gated on Step 3 timestamp check)* | `"00:00"` *(gated)* | `not_established` | `not_established` unless explicitly documented | `"calendar_month"` |
| `water_temperature` (`4`) | `P1D` | `CALENDAR_DATE` | `YYYY-MM-DDT00:00:00`, `+02:00` *(gated on multi-station `p4` check)* | `"00:00"` *(gated)* | `not_established` unless explicitly documented | `not_established` unless explicitly documented | `not_established` unless explicitly documented |

Key evidence basis and invariants:
- **`discharge_daily` (`1`):** ISO 19139 states *"Dygnsvärden anges i svensk
  sommartid, vilket betyder att det svenska dygnet startar kl 22 UTC dygnet
  innan. Tidstämpeln anger starttidpunkten på tidssteget i UTC."* Emitting
  `YYYY-MM-DDT00:00:00` with fixed `time_zone="+02:00"` preserves the exact
  physical instant (`D-1 22:00:00Z`) year-round without DST jumps while
  aligning `CALENDAR_DATE` clipping with SMHI's CSV calendar date.
- **`discharge_15min` (`2`):** CSV commentary states *"Tidstämpeln anger
  starttidpunkten på tidssteget i UTC."* and ISO 19139 states *"Tidstämpeln
  anges i UTC."* Verified `96` rows/day across both Swedish DST transitions.
- **`discharge_monthly` (`10`):** CSV publishes `Månad` (`YYYY-MM`, no clock
  time or timezone header) and ISO 19139 states *"Tidstämpeln anges i UTC."*
  During Step 3 capture, check SMHI's HydroObs docs and parameter `10` period
  metadata timestamps before locking `time_zone="+00:00"` and
  `label_time="00:00"` (confirming no contradiction with `22:00:00Z` Swedish
  summer time or month-end anchors); if unestablished or conflicting, leave
  `time_zone`/`label_time` as `not_established`/`None` (matching `cl_dga` and
  `uk_nrfa`), and keep `timestamp_anchor` as `not_established` unless
  explicitly documented.
- **`water_temperature` (`4`):** Retained station `p4/80057` emits CSV header
  `Datum (svensk sommartid)` (`YYYY-MM-DD`) and ISO 19139 specifies *"Daglig
  uppgift om vattendragstemperaturer i vattendrag i Sverige."* Before locking
  `time_zone="+02:00"` and `label_time="00:00"` provider-wide, verify
  consistent `Datum (svensk sommartid)` headers, `YYYY-MM-DD` date format, and
  `°C` units across the 2–3 additional `p4` stations captured in Step 3 (if any
  station diverges, leave `time_zone`/`label_time` unset). Because the ISO
  abstract omits the `kl 22 UTC` day-boundary statement, keep
  `day_definition`, `timestamp_anchor`, and `temporal_support` as
  `not_established` unless captured SMHI docs explicitly establish them for
  parameter `4`.

### 5. Declared `AnnotationSchema` (`se_smhi.quality`)
- Declare one observation-level schema `se_smhi.quality`
  (`AnnotationScope.OBSERVATION`) in
  `src/rivretrieve/_internal/providers/se_smhi/annotations.py` containing a
  single verbatim `String` field `quality`:
  - Preserves SMHI's published quality code (`"G"`, `"Y"`, `"O"`) verbatim
    without filtering or ranking.
  - Field `description` documents SMHI's verified definitions (CSV/portal JS:
    `G` = *Grön — Kontrollerade och godkända värden* / Verified and approved
    values; `Y` = *Gul — Grovt kontrollerade värden*, with ISO 19139 adding
    *misstänkta eller aggregerade värden*; `O` = *Orange — Okontrollerade
    värden* / Uncontrolled values) and links an official `https://` SMHI
    `reference_url`.
- Do **not** add a derived `quality_label` column and do **not** add a
  redundant `SERIES` annotation schema duplicating station-level
  `measuringStations` (`CORE`/`ADDITIONAL`) or `owner` (already exposed via
  Step 2 `rr.metadata(..., extra=True)`).

### 6. Missing values and fail-closed structural contract
- SMHI omits missing timestamps rather than emitting sentinel/null observation
  rows (verified `0` blanks across `518,813` retained rows).
- Specify the Step 3 parser contract cleanly for Step 5: structurally malformed
  payloads, unexpected headers/units, or blank/non-numeric value cells on
  timestamped rows raise `UnsupportedSourceStructureError` / emit
  `OutcomeStatus.FAILED` with `source.unsupported_structure`; reserve
  `OutcomeStatus.UNSUPPORTED` for validly parsed series failing physical
  admission.

## Deliverables and observable verification gates

### `RivRetrieve/verification-evidence` (PR targeting `main`)
1. Supplemental Step 3 collection (if new originals are captured) published and
   registered in `inventory/collections.json`, validated with
   `python -B -m archive validate` and byte-verified with independent
   `python -B -m archive fetch`.
2. Updated `declarations/se_smhi/catalogue.json` and `archive/test_bindings.py`
   binding any new Step 3 originals and evidence facts referenced by
   `series.py` / `origins.py`.
3. Extended `verification/se_smhi/catalogue.py` and
   `tests/source/test_se_smhi_catalogue.py` independently certifying all Step 3
   physical facts, temporal/unit/statistic evidence, and quality-code
   definitions against retained originals (updating the Step 2 assertions that
   previously expected `"unknown"` on `frequency`, `period_type`, and
   `period_anchor`).
4. Extended `research/se-smhi-source-access.md` with a dated Step 3 section
   recording all newly checked documentation, multi-station checks, settled
   facts, and any remaining unknowns.

### `RivRetrieve/RivRetrieve` (PR targeting `port/se-smhi`, never `main`)
1. `src/rivretrieve/_internal/providers/se_smhi/series.py` and
   `src/rivretrieve/_internal/providers/se_smhi/annotations.py` implementing the
   settled Step 3 series/physical-facts definitions and `se_smhi.quality`
   `AnnotationSchema`.
2. `src/rivretrieve/_internal/providers/se_smhi/origins.py` and
   `generate_catalogue.py` updated to publish the established Step 3
   `PhysicalFacts`, `SourceIdentity`, and `products.parquet` rows by passing
   explicit `source_descriptions` (either explicit `SourceDescriptions` built
   from `series.py` or `describe_mapped_products(...)` if using
   `SeriesMapping`) and projecting `products.parquet` via `product_row(...)`.
   Include the declared `series.py` symbol(s) in `origins.py`'s
   `CATALOGUE_BUILD_DECLARATIONS` so `provenance.json` pins `series.py` at the
   reviewed code revision.
3. Refreshed packaged **Format v4** catalogue under
   `src/rivretrieve/_internal/providers/se_smhi/catalogue/` built via
   controlled `verify.py --catalogue-inputs` against the committed code SHA so
   `build_inputs.build.revision` has zero subsequent diff on `origins.py`,
   `series.py`, `annotations.py`, or `generate_catalogue.py`, and all adopted
   Step 3 archive inputs are recorded in `provenance.json`.
4. Verify `docs/_generated/reference-tables.md` and `docs/station-metadata.md`
   stay current (`scripts/generate_reference.py --check` and
   `docs/scripts/metadata_fields.py --check`; re-sync if anything changed).
5. Unit and contract tests in `tests/test_se_smhi_catalogue.py` (or a dedicated
   `tests/test_se_smhi_series.py`) covering:
   - all four product definitions (`PhysicalFacts`, `SourceIdentity`,
     `admission`, `clipping_axis`, `label_time`, `variant=None`),
   - `se_smhi.quality` `AnnotationSchema` validation (valid `G`/`Y`/`O`
     construction, schema metadata, description/URL rules),
   - offline discovery filtering via `rr.find(provider="se_smhi", ...)` by
     `quantity` (`discharge`, `temperature`) and `frequency` (`P1D`, `PT15M`,
     `P1M`), plus `rr.series(rr.find(provider="se_smhi"))` returning
     `admission == "supported"` and the established Step 3 `PhysicalFacts`
     values/states, and `products.parquet` projecting the established
     non-`"unknown"` columns.
6. **Required checks passing before merge:**
   - Controlled `verify.py --catalogue-inputs` passing across both
     `tests/test_catalogue_origin_certification.py` and
     `tests/test_catalogue_descriptor.py` (`-k se_smhi`), plus all private
     source tests (`tests/source/test_se_smhi_catalogue.py` and
     `tests/source/test_station_metadata_sources.py`).
   - Public `uv run pytest --logic-only` (covering architecture contracts,
     catalogue lazy pushdown, discovery, frequency, documentation, reference
     contracts, and `se_smhi` unit/discovery tests), `ruff check`,
     `ruff format --check`, and `ty check` (`0` diagnostics).
   - Independent reviews on both PRs returning `APPROVED`.
7. **Safe public handoff on `#1486`:** After both PRs merge and targets are
   verified, post a safe public Step 3 completion summary on `#1486` (keeping
   private archive contents out of the public issue), close `#1486` as
   `COMPLETED`, keep `#870` as `- [ ] 🚧`, and stop before Step 4 (`#1487`).

## Open to implementation
- Exact internal namespace string (e.g., `"se_smhi.hydroobs.v1"` or
  `"smhi.hydroobs.parameter"`) and helper decomposition in `series.py` and
  `annotations.py`.
- Exact official `https://` SMHI `reference_url` selected for
  `se_smhi.quality` from verified retained SMHI pages/ISO records.
- Exact `EvidenceState` (`source_silent` vs `not_established`) for any
  unestablished fact (such as `statistic`, `discharge_15min` `temporal_support`,
  `discharge_monthly` `timestamp_anchor`, or `water_temperature`
  `day_definition`), determined directly from what the captured SMHI HydroObs
  documentation actually states.
