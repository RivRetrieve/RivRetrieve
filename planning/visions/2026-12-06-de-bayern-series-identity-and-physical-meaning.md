# Germany (Bavaria) LfU GKD Bayern (`de_bayern`): series identity and physical meaning

Establish Step 3 of the `de_bayern` provider port: source-evidenced
`SourceIdentity`, `PhysicalFacts`, and `AnnotationSchema` definitions for all
12 catalogued GKD Bayern products across the 593 river gauges, and republish
the updated format-v3 packaged catalogue on `port/de-bayern` so offline
discovery (`rr.find`, `rr.pick`, `rr.series`) reflects every established
physical fact without overclaiming unverified temporal or statistical semantics.

Verified completion of the Step 3 work below completes
[#1221](https://github.com/RivRetrieve/RivRetrieve/issues/1221) (*Germany
(Bavaria) port: 3. Series identity and physical meaning*), Step 3 of
[Program #876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not complete #1221. Follow
[Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

Builds directly on Step 1
([`2026-12-04-de-bayern-source-scope-and-access.md`](2026-12-04-de-bayern-source-scope-and-access.md),
#1219 / #1227) and Step 2
([`2026-12-05-de-bayern-station-catalogue-and-metadata.md`](2026-12-05-de-bayern-station-catalogue-and-metadata.md),
#1220 / #1229 / #1230, merged on `port/de-bayern` at `92790b0d`, paired with
`RivRetrieve/verification-evidence` `main` at `3ff046e` /
`verification-evidence#214`). Earlier exploratory leads in #876 and superseded
single-PR artifacts (#1212, #1217) remain unverified leads only, never adopted
authority.

## Target branch and merge discipline

- **Public target branch:** All `RivRetrieve/RivRetrieve` PRs in Steps 1–7
  target **`port/de-bayern` (never `main`)**. Step 3 keeps `de_bayern`
  registered as `CatalogueOnly`; observation retrieval (`LiveStages`) belongs
  to Steps 4–5 (#1222–#1223).
- **Merge commit required on `port/de-bayern`:** Merge the Step 3 catalogue PR
  with a **merge commit (`--merge`, never squash)** so commit SHAs pinned in
  packaged `provenance.json` and `native_table.revision` remain reachable in
  git history.
- **Archive-first ordering:** Merge any Step 3 `RivRetrieve/verification-evidence`
  updates into `main` **before** exporting the final Step 3 packaged catalogue,
  so packaged `provenance.json` pins the permanent `verification-evidence`
  `main` SHA.

## Verified baseline from Step 1/2 retained HTML witnesses

Direct inspection of all 48 retained captures in `de_bayern-access-2026-12-04-v1`
(including 10 daily `/jahreswerte/tabelle` tables, 14 sub-daily
`/messwerte/tabelle` tables across 7 regional spring-DST witnesses, 8 `/download`
info pages, and 5 *Stammdaten* pages) plus Step 2 *Stammdaten* captures
establishes these baseline facts:

- **No `Prüfstatus` column on HTML tables:** All 24 inspected HTML observation
  tables expose only `Datum` and value columns (4 columns on daily tables, 2 on
  sub-daily tables). `Prüfstatus` (`Geprüft`/`Rohdaten`) is mentioned only in
  `/download` sidebar text describing `robots.txt`-disallowed Downloadcenter
  CSV exports, not on the HTML `/tabelle` routes RivRetrieve uses.
- **Confirmed units and missing-value encodings:**
  - Daily headers: `Datum | Mittelwert [m³/s] | Maximum [m³/s] | Minimum [m³/s]`
    (Q), `Datum | Mittelwert [cm] | Maximum [cm] | Minimum [cm]` (W), and
    `Datum | Wassertemperatur [°C] | Maximum [°C] | Minimum [°C]` (WT—note the
    mean column is labeled `Wassertemperatur [°C]`, while sidebar
    *Erläuterungen* defines it as *Tagesmittelwerte*).
  - Sub-daily headers: `Datum | Abfluss [m³/s]` (Q), `Datum | Wasserstand [cm]`
    (W), `Datum | Wassertemperatur [°C]` (WT).
  - Missing cells use `--` (German decimal comma `,` for numbers). `0.0` and
    negative stage readings (verified `-53 cm` at `10039802` *Donauwörth*) are
    valid physical readings, never missing-value sentinels.
- **Variable sub-daily cadence:** `/download` Q says *"in der Regel in
  15-Minutenwerten"* and `18356055` (*Albaching*) carries an inline notice
  *"Datenübertragung 1x täglich, bei Hochwasser viertelstündlich."* `/download`
  WT says *"in der Regel als Stundenmittelwerte ... Bei vereinzelten
  Messstellen sind auch kürzere Mittelungszeiträume möglich"*, and retained
  `subdaily-wt-10091008-recent.body` (*Passau-Donau*) switches mid-table from
  `PT1H` (`28.11.2026–02.12.2026`) to `PT15M` (`03.12.2026–04.12.2026`).
- **Quirky sub-daily DST rendering and no published timezone label:** No
  retained HTML page states `MEZ`, `MESZ`, `CET`, `CEST`, or `Europe/Berlin`.
  Empirically, `/messwerte/tabelle` renders naive `DD.MM.YYYY HH:MM Uhr`
  timestamps that shift `+1h` in summer (`01.05.2024 01:00` → `03.05.2024
  00:45`), jump **2 hours** on spring-forward across all 7 non-empty regional
  witnesses (`31.03.2024 01:45` → `04:00`, dropping `03:00–03:45` as well), and
  emit **`02:00–02:45` only once** on autumn fallback (`27.10.2024` at
  `11944004`, un-disambiguated).
- **Stage gauge-zero reference and per-station datums:** Stage pages explicitly
  state: *"Der Wasserstand entspricht nicht der Wassertiefe! Er bezieht sich
  auf den Pegelnullpunkt, der unterhalb der Gewässersohle liegt."* Across the
  550 stage-available gauges in Step 2's `station_metadata.parquet`, `430`
  publish `m NHN (DHHN2016)`, `110` `m NN (DHHN12)`, `9` `m NN (Alt_System)`,
  and **1 stage-only gauge (`24118355` *Großrehmühle*) has
  `Pegelnullpunktshöhe = "--"`** (`source_null`).

## Physical-meaning and identity contract

Implement `src/rivretrieve/_internal/providers/de_bayern/series.py` (evolving
or replacing Step 2's placeholder `catalogue_series.py`, and updating
`origins.py` / `generate_catalogue.py` accordingly) using a bespoke
per-station/product builder pattern (matching `de_pegelonline/series.py` and
`at_ehyd/series.py`) because stage `vertical_datum` genuinely varies per
station. Preserve Step 2's 12 `product_id`s and `native_coordinate` /
`products.parquet.native_id` coordinates, and replace Step 2's placeholder
`SourceIdentity.description` with verified GKD Bayern descriptions (using
`SourceIdentity`'s exact fields: `namespace`, `published_id`, `description`,
`origin`, `evidence`, separate from `SourceSeries.provider_id`).

Scope `SourceDescription(station_ids=...)` to the `4,940` `available`
(`*_eligible`) station-product pairs (`529 × 4` discharge + `550 × 4` stage +
`156 × 4` water temperature), matching `de_pegelonline` and `at_ehyd`, while
keeping `station_products.parquet` at the full `593 × 12 = 7,116` matrix
(`4,940` `available` + `2,176` `unknown`, `0` `unavailable`). This moves
`rr.find(provider="de_bayern")` from Step 2's placeholder `7,116` product-wide
rows to `4,940` series (`tests/test_de_bayern_catalogue.py` will be updated
accordingly).

### 1. Quantities and units

| Theme | Catalogue `observed_property` | `PhysicalFacts.quantity` | `source_unit` | `normalized_unit` | Canonical `unit` |
| --- | --- | --- | --- | --- | --- |
| `abfluss` | `discharge` | `discharge` | `m3/s` | `m3/s` | `m3/s` |
| `wasserstand` | `stage` | `stage` | `cm` | `cm` | `m` (`÷100` via `admission()`) |
| `wassertemperatur` | `water_temperature` | `temperature` | `degC` | `degC` | `degC` |

Never pass `"water_temperature"` into `PhysicalFacts.quantity` (dimensional
admission requires `"temperature"`), and never set `normalized_unit = "m"` on
`cm` stage readings (`admission()` supplies the `÷100` conversion from
`normalized_unit = "cm"` to canonical `"m"`).

### 2. Daily products (`jahreswerte/tabelle`, 9 products)

Applies to `{discharge,stage,temperature}_daily_{mean,max,min}`:

- `frequency`: `known("P1D", ...)` (supported by calendar-year daily table
  descriptions and `DD.MM.YYYY` rows).
- `clipping_axis`: `ClippingAxis.CALENDAR_DATE`.
- `statistic`: `known("mean", ...)`, `known("max", ...)`, or `known("min", ...)`
  matching each product's published column (*Tagesmittelwerte*, *Tagesmaxima*,
  *Tagesminima*).
- `temporal_support`:
  - `*_daily_mean`: `known("interval", ...)` (*"Tagesmittelwerte aus allen über
    einen Tag ermittelten Abflüssen"* / *"Mittelwert aus allen über einen Tag
    erfassten Messwerten"*, matching RivRetrieve's shared vocabulary for daily
    means without an established calendar-day boundary), or
    `known("calendar_day", ...)` **only if** Step 3 captures an explicit
    official LfU/GKD statement establishing a calendar-day boundary. Never use
    an ISO duration such as `"P1D"` in `temporal_support`.
  - `*_daily_max` and `*_daily_min`: keep `not_established` unless Step 3
    captures an explicit official LfU/GKD statement clarifying whether daily
    extremes are instantaneous peaks or maxima/minima of fixed-interval
    sub-daily slots (note also historical WT `1980` at `10091008` repeats the
    same value across all three columns).
- `day_definition`, `timestamp_anchor`, `time_zone`, and `label_time`: keep
  `not_established` / `None` unless Step 3 captures an explicit official
  LfU/GKD definition of the daily aggregation boundary and label convention. Do
  not infer `00:00–24:00 MEZ` or set `label_time = "00:00"` without explicit
  published text (setting `label_time` activates strict runtime row validation
  in `conversion.py`).
- `products.parquet`: `product_row()` updates `frequency` to `"P1D"`,
  `statistic` to `"mean"`/`"max"`/`"min"`, and `period_type` directly from
  `facts.temporal_support` (`"interval"` or `"calendar_day"` on
  `*_daily_mean`; `"unknown"` on `*_daily_max` and `*_daily_min` while their
  `temporal_support` remains `not_established`). Keep `period_anchor` as
  `"unknown"` unless directly established by captured source text.

### 3. Sub-daily products (`messwerte/tabelle`, 3 products)

Applies to `{discharge,stage,temperature}_subdaily`:

- `frequency`: `not_established` across all three themes (cadence varies by
  station and even within one response; `products.parquet` keeps
  `frequency = "unknown"`).
- `clipping_axis`: `ClippingAxis.SOURCE_TIMESTAMP`; `temporal_support`,
  `day_definition`, `timestamp_anchor` remain `not_established`;
  `label_time = None`.
- `statistic` (settled per verbatim GKD text):
  - `temperature_subdaily`: `known("mean", ...)` directly from retained
    `download-info-wt-ezw-10091008.body` (*"Stundenmittelwerte ... kürzere
    Mittelungszeiträume"*).
  - `stage_subdaily`: `known("mean", ...)` **only if** direct inspection of
    retained `de_bayern-access-2026-12-04-v2` `.body` bytes confirms verbatim
    *"15-Minutenmittelwerte"* (or equivalent mean wording) and the `v2`
    recording is bound into `catalogue.json` / `archive/test_bindings.py` as
    supporting provenance; otherwise keep `not_established`.
  - `discharge_subdaily`: `EvidenceState.SOURCE_SILENT` backed by the retained
    `download-info-q-ezw-11944004.body` evidence (stating *"15-Minutenwerten"*
    without specifying instantaneous vs. interval mean) unless Step 3's
    glossary check finds an explicit statement.
- `time_zone` (settled conservative rule): keep `not_established` (`"unknown"`)
  unless Step 3 captures **both** an explicit official LfU/GKD timezone
  declaration for `/messwerte/tabelle` **and** verified transition-day offset
  evidence across regions and themes. Because `rr.to_utc()` refuses
  `"unknown"` cleanly while `"Europe/Berlin"` silently assumes
  `ambiguous="earliest"` (`+02:00`) on autumn `02:00–02:45`, keeping
  `time_zone = not_established` is required whenever the HTML renderer's
  transition-day behavior remains unverified or contradictory.

### 4. Stage vertical reference and per-station vertical datum

Applies to all 4 `stage_*` products (`stage_daily_{mean,max,min}`,
`stage_subdaily`):

- `vertical_reference`: `known("gauge_zero", ...)` backed by GKD's explicit
  *Pegelnullpunkt* statement on stage pages.
- `vertical_datum`: populated per station verbatim from `gauge_zero_unit` in
  `native.parquet` across the `550` stage-available stations (`430`
  `m NHN (DHHN2016)`, `110` `m NN (DHHN12)`, `9` `m NN (Alt_System)`), and
  `EvidenceState.SOURCE_SILENT` on the single stage-available gauge whose
  `Pegelnullpunktshöhe` is `"--"` (`24118355` *Großrehmühle*), matching
  `de_pegelonline/series.py`. (The 43 stage-`unknown` stations—including the
  11 Q-only `source_null` gauges and 25 WT-only `no_metadata` gauges—are not
  stage-available and emit no stage `SourceDescription` rows.)
- Before finalizing `24118355`'s stage `PhysicalFacts`, verify `24118355`'s
  actual stage HTML table in Step 3 to confirm it reports `cm` above local
  gauge zero rather than absolute elevation. If it contradicts `cm` above gauge
  zero, record the finding and handle it explicitly rather than mislabeling it.
- Non-stage products (`discharge_*`, `temperature_*`) carry no vertical
  reference or vertical datum (`not_established` / unset per shared contract).

### 5. Source annotations (`de_bayern.series` `AnnotationSchema`)

Declare `src/rivretrieve/_internal/providers/de_bayern/annotations.py` with one
`SERIES`-scope schema and **no `OBSERVATION`-scope schema**:

- `schema_id = "de_bayern.series"`, `provider_id = "de_bayern"`,
  `scope = AnnotationScope.SERIES`.
- Fields (with verified, non-placeholder descriptions and official
  `https://www.gkd.bayern.de/...` `reference_url` links):
  - `is_virtual_gauge` (`Boolean`): `True` for the 9 `(virtuell)`
    composite-summation discharge stations (where GKD displays *"Virtueller
    Pegel zur Abflusssummation!"*), `False` for all other gauges.
  - `operator` (`String`): station operator (*Betreiber*) verbatim from GKD
    Bayern *Stammdaten* (e.g., *Wasserwirtschaftsamt München*, *WSV*,
    hydropower operators).
- Provide a pure builder helper producing validated `SeriesAnnotationTable`
  rows from station/series metadata (with focused unit tests in Step 3; Step 5
  will wire it into `ParsedSeries` during `LiveStages` integration).
- Do **not** invent an observation-scope `Prüfstatus` schema: HTML tables carry
  no per-row status column.

## Targeted Step 3 evidence verification (`RivRetrieve/verification-evidence`)

Before finalizing `series.py` and re-exporting the packaged catalogue, complete
these bounded evidence checks (strictly respecting `robots.txt` and `1.0 s`
serial pacing via policy-bound transport; never overwrite or delete prior
archive collections):

1. **Direct inspection of retained `de_bayern-access-2026-12-04-v2`:** Fetch
   and inspect the 3 retained `wasserstand` `/download` `.body` files directly
   to verify verbatim wording for `stage_subdaily` (`"15-Minutenmittelwerte"`).
   If `stage_subdaily` cites `v2` as provenance for `statistic = "mean"`, bind
   the specific `v2` recording(s) into `archive/test_bindings.py` and
   `declarations/de_bayern/catalogue.json`.
2. **Official GKD Bayern glossary / methodology check:** Check whether GKD
   Bayern publishes a public glossary, FAQ, or methodology page defining
   timezone (`MEZ`/`MESZ`), day boundary, daily extreme support, or
   `Einzelwerte` semantics. Retain any relevant page discovered (or explicitly
   record its verified absence).
3. **Small Step 3 supplemental capture collection (if any live fetches are
   needed, e.g., `de_bayern-series-meaning-2026-12-06-v1`):**
   - `24118355` (*Großrehmühle*) daily and sub-daily stage tables (verify `cm`
     above local gauge zero despite `Pegelnullpunktshöhe = "--"`).
   - `24569000` (*Bischbrunn*) stage table for audit completeness (record what
     GKD returns; keep Step 2's strict `v == "W"` → `unknown` availability
     unchanged unless evidence reveals an error).
   - Stratified autumn-DST (`2024-10-27`) witnesses across 2–3 additional
     regions, a non-empty `isar` spring-DST (`2024-03-31`) witness, and W/WT
     DST-transition witnesses so Step 3's timezone decision is backed by
     multi-region, multi-product evidence per the provider-port guide.
4. **Reconcile private research record and verifier:**
   - Append **Section 7 (Step 3)** to `research/de-bayern-source-access.md`
     documenting all verified Step 3 physical facts, evidence bindings, and
     explicit unknowns (zero em-dashes `\u2014` and zero spaced double-hyphens
     ` -- `).
   - Update `declarations/de_bayern/catalogue.json`,
     `verification/de_bayern/catalogue.py`, and
     `tests/source/test_de_bayern_catalogue.py` to match the Step 3 physical
     facts, `products.parquet`, `physical_facts.parquet`, and any new
     supporting provenance recordings.
   - Merge the `verification-evidence` PR into `main` before final catalogue
     export.

## Public deliverables, tests, and completion criteria

1. **Code and packaged catalogue on `port/de-bayern`:**
   - Implement `series.py` and `annotations.py` under
     `src/rivretrieve/_internal/providers/de_bayern/`, update `origins.py` and
     `generate_catalogue.py` (including updating `CATALOGUE_BUILD_DECLARATIONS`,
     `origins.py::_CATALOGUE_SOURCE_FACTS`, `build_acquisition_provenance()`,
     and the allowed capture `kind` set in
     `generate_catalogue.py::_read_selection_and_originals()` so every
     `catalogue:de_bayern:<fact>` reference validates against
     `provenance_facts.parquet`; updating `provider.json`'s `bulk_observations`
     note from Step 2 to Step 3 catalogue-only wording; and fixing the minor
     Step 2 docstring note in `station_metadata.py` from
     `{"wasserstand", "abfluss"}` to `{"w", "q"}` for hydrometric gauges).
   - Re-export and package all 16 format-v3 artifacts in
     `src/rivretrieve/_internal/providers/de_bayern/catalogue/` pinned to the
     merged `verification-evidence` `main` SHA.
   - Update `docs/providers/de_bayern.md` (reflecting established Step 3
     frequencies, statistics, stage vertical reference/datums, sub-daily
     cadence/timezone unknowns, and `de_bayern.series` annotations while
     keeping `CatalogueOnly` status) and run
     `uv run python scripts/generate_reference.py` if reference tables change.
2. **Tests and verification:**
   - Add dedicated Step 3 unit tests (`tests/test_de_bayern_series.py`) and
     update `tests/test_de_bayern_catalogue.py` and any shared contract tests
     (`tests/test_frequency.py`, `tests/test_catalogue_source_series.py`, etc.)
     verifying:
     - offline `rr.find(provider="de_bayern", frequency="P1D", statistic="mean")`
       (and `max`/`min`) returns the exact expected daily series;
     - sub-daily series report `frequency = None`, `time_zone = None` (unless
       strictly established under the sub-daily `time_zone` rule above), and
       the exact per-theme `statistic` values;
     - stage series expose `vertical_reference = "gauge_zero"` and exact
       per-station `vertical_datum` (`m NHN (DHHN2016)`, `m NN (DHHN12)`,
       `m NN (Alt_System)`, or `None`/`source_silent` on `24118355`);
     - `de_bayern.series` `AnnotationSchema` validates cleanly with official
       `reference_url`s and accurately flags the 9 `(virtuell)` gauges and
       operators.
   - All checks pass: `pytest --logic-only`, `scripts/generate_reference.py --check`,
     `ruff check`, `ruff format --check`, `ty check src`, and controlled
     `verify.py --catalogue-inputs` against the merged `verification-evidence`
     `main` SHA and reviewed `RivRetrieve` PR head.
3. **Review, merge, tracker, and handoff:**
   - Independent reviews (`APPROVE`) on both PRs; merge `RivRetrieve` PR into
     `port/de-bayern` via `--merge` (never squash).
   - Verify delivered target checkouts, update tracker #870 (`de_bayern` line
     updated to `*(in progress on port/de-bayern, #1221)*`), post a concise
     safe public completion summary on #1221, close #1221 (`COMPLETED`), leave
     #876 `OPEN`, and stop before Step 4 (#1222).

## Explicitly out of scope (deferred to Steps 4–8)

- **Step 4 (#1222):** Window planning, daily 4-column table request sharing,
  sub-daily request-boundary and summer `+1h` shift handling, HTML table
  parsing, `--` null / negative-stage parsing, empty vs. `404`/`406` handling,
  and transition-day DST handling.
- **Step 5 (#1223):** `LiveStages` declaration, `config.py`/`fetch.py`/`parse.py`,
  attaching `de_bayern.series` annotations to `ParsedSeries`, and runtime
  `rr.fetch`.
- **Step 6 (#1224):** End-to-end verification (`CAMELS-DE` comparison,
  historical depth, full origin certification).
- **Step 7 (#1225):** Full user guide, examples, and coverage-map enrollment.
- **Step 8 (#1226):** Manual-review stop gate before merging `port/de-bayern`
  into `main`.
