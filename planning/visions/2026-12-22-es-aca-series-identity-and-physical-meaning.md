# Spain (Catalonia): ACA Internal River Basins (`es_aca`) — series identity and physical meaning

Establish Step 3 of the `es_aca` provider port: capture bounded Step 3
multi-station observation, parallel-series, duplicate, DST, and outlier
witnesses in `RivRetrieve/verification-evidence`, formally define `es_aca`
series identities (`SourceIdentity` / `SourceSeries`), verified
`PhysicalFacts`, and declared observation
annotations (`ES_ACA_QUALITY_SCHEMA` for `nivell_qualitat`) in
`src/rivretrieve/_internal/providers/es_aca/` (`series.py`, `annotations.py`),
and regenerate the packaged Format v4 catalogue (`products.parquet`,
`source_series.parquet`, `physical_facts.parquet`, `provenance.json`,
the five `provenance_*.parquet` relation tables, `format.json`, and
`croissant.json`) via controlled `verify.py --catalogue-inputs` on `port/es-aca`.

Verified completion of the Step 3 work below completes
[#1553](https://github.com/RivRetrieve/RivRetrieve/issues/1553), Step 3 of
[Program #542](https://github.com/RivRetrieve/RivRetrieve/issues/542) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning),
[Step 1 vision](2026-12-22-es-aca-source-scope-and-access.md)
([#1551](https://github.com/RivRetrieve/RivRetrieve/issues/1551)), and
[Step 2 vision](2026-12-22-es-aca-station-catalogue-and-metadata.md)
([#1552](https://github.com/RivRetrieve/RivRetrieve/issues/1552)).

In `RivRetrieve/RivRetrieve`, target `port/es-aca` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
target `main` and follow its archive-intake and `verify.py` conventions.
Keep `es_aca` registered as **`CatalogueOnly`** through Step 3; request
planning, live retrieval, verification against observations, and full user
documentation remain deferred to Steps 4–7 (`#1554`–`#1557`).

## Scope boundaries (inherited from Steps 1–2)

- **Admitted routes & products (`4` unified catalogue products across `91`
  `EA*` river gauging stations):**
  1. `daily_discharge` (`hprm-xuw7`, `Cabal riu`, `2000–present`, `88` stations)
  2. `daily_stage` (`hprm-xuw7`, `Nivell riu`, `2000–present`, `89` stations)
  3. `5min_discharge` (`mmzz-keb8` `1996–2009` + `9evs-b5nk` `2010–2019`,
     `Cabal riu`, `67` stations)
  4. `5min_stage` (`mmzz-keb8` `1996–2009` + `9evs-b5nk` `2010–2019`,
     `Nivell riu`, `66` stations)
- **Explicit exclusions (settled in `#1551` and unchanged here):**
  - Socrata `3yr3-vq6y` (unresolved `1000×` unit-flip corruption; not
    admitted), deprecated `2bwe-vgpr`, ACA SDIM `.xlsx` portal (deferred),
    river water temperature (`0` published river series), and all `E<digits>`
    reservoir stations (`E01`–`E18`).

## Bounded Step 3 private evidence capture (`RivRetrieve/verification-evidence`)

Capture politely (anonymous, `User-Agent: RivRetrieve`, serial `>= 1.15 s`
honoring `analisi.transparenciacatalunya.cat/robots.txt` `Crawl-delay: 1`)
into a manifest-bound Step 3 collection (e.g., `es_aca-series-<date>-v1`,
registered in `inventory/collections.json`, validated with `archive validate`
and independent `archive fetch` byte-parity check outside source checkouts,
with paired raw bodies and HTTP receipts omitting `Set-Cookie`):

1. **Multi-station daily vs. 5-minute statistic corroboration witnesses:**
   - Paired `hprm-xuw7` daily and `9evs-b5nk` 5-minute rows across multiple
     basins (`EA089`, `EA004`, `EA052` on `2018-05-14..16`) corroborating
     `hprm-xuw7`'s official description (*"Els valors mitjans del nivell i del
     cabal corresponents al període mesurat"*) and confirming `288` 5-minute
     steps/day (`00:00..23:55`) and `m³/s` / `m` units.
2. **Parallel `codi_variable` and cross-view continuity witnesses:**
   - Full `hprm-xuw7` distinct `(codi_estacio, tipus_variable, codi_variable,
     descripcio_variable, unitat_mesura)` census on `EA*` (`182` tuples across
     `177` pairs, proving exactly `4` multi-`codi_variable` pairs: `EA012`
     `Nivell riu` river vs. fish ladder `escala peixos`, `EA066_C4066` &
     `EA078_C4078` `Cabal riu` river-only vs. `Cabal total Llobregat + CIB`,
     and `EA125` `Cabal riu` river vs. weir crest `llavi assut` & maintenance
     spillway `desguas dret manteniment`), plus concrete sample rows showing
     overlapping dates on at least one multi-stream station.
   - Paired `mmzz-keb8` (`2009-12-31`) and `9evs-b5nk` (`2010-01-01`) witnesses
     across multiple stations (`EA089`, `EA066_C4066`, `EA078_C4078`) proving
     exact `_BDX` `codi_variable` continuity across the `2009/2010` view split.
3. **Multi-station DST and early-period 5-minute cadence witnesses:**
   - Spring-forward and fall-back DST date summaries/slices across multiple
     stations and epochs (`mmzz-keb8` `2007`/`2008` and `9evs-b5nk`
     `2015`/`2018`/`2019` showing `288` distinct `hora` values `00:00..23:55`
     across transitions, with `EA052` `2007-03-25`'s `12` missing steps
     verified as an `08:55..09:50` outage rather than a DST skip, while ACA
     still declares no time zone), plus early `mmzz-keb8` (`1996`/`1998`) and
     1-month distinct `hora` witnesses proving strict 5-minute `:00..:55`
     cadence.
4. **Duplicate, conflicting-revision, null-value, outlier, and negative-stage
   witnesses:**
   - `hprm-xuw7` exact-duplicate witness (`EA060` `2020-04-01` and
     `EA085_C4085_EA120` `2019-12-31`) plus conflict-check witnesses confirming
     `0` conflicting `valor` and `0` conflicting `nivell_qualitat` rows across
     all `1,204` duplicate `(codi_estacio, tipus_variable, codi_variable, dia)`
     groups in `hprm-xuw7`.
   - `9evs-b5nk` routine repeated-timestamp witnesses proving ACA co-publishes
     multiple differing rows for the same `(codi_estacio, tipus_variable,
     codi_variable, dia, hora)`: both `NQ_REV0` + `NQ_REV1` revisions with
     differing `valor` (`EA026` `2018-10-28 10:45`: `1.810` vs. `0.181 m`;
     `EA122` `2018-10-28`: `380` rows across `288` timestamps) and same-quality
     conflicting values (`EA051` `2018-05-15 22:30`: two `NQ_REV1` rows at
     `0.444` and `0.456 m³/s`; `2018-10-28 22:30`: two `NQ_REV0` rows at
     `0.515` and `0.492 m³/s`).
   - Missing-value encoding witnesses confirming `0` `valor IS NULL` rows on
     `EA*` across all three views (`hprm-xuw7`, `mmzz-keb8`, `9evs-b5nk`),
     establishing that absent observations are omitted rows rather than
     published nulls.
   - Extreme outlier & negative validated stage witnesses (`hprm-xuw7`
     discharge `> 1500 m³/s` showing `EA098` `3,369,195 m³/s` on `NQ_REV0`/null;
     stage `> 15 m` showing `EA096` `3,040,445 m` on `NQ_MAN` and `EA132`
     `33.37–35.295 m` on `NQ_REV0`; negative `NQ_REV1` stage summary including
     `EA028_C4028` `-2.005 m` and `EA007` `-0.513 m`; `nivell_qualitat`
     distributions on `mmzz-keb8` and `9evs-b5nk`).
5. **Private declarations, verifier, tests, and research update:**
   - Register `es_aca-series-<date>-v1` in `inventory/collections.json` and
     `archive/test_bindings.py`, add its captures/acquisitions/bindings to
     `declarations/es_aca/catalogue.json` (`status:
     "step3_series_identity_and_physical_meaning"`), extend
     `verification/es_aca/catalogue.py`, `tests/source/test_es_aca_catalogue.py`,
     and `tests/test_es_aca_catalogue_evidence.py` to certify Step 3 `PhysicalFacts`,
     `SourceDescriptions`, `ES_ACA_QUALITY_SCHEMA`,
     and series-identity invariants, and append Step 3 findings to the single
     continuing private research record `research/es-aca-source-access.md`.

## Established physical facts and conservatism

All provenance handles on `PhysicalFacts` and `SourceIdentity` must resolve to
facts in `origins.py`'s provenance `fact_universe` (`catalogue:es_aca:...`):

- **Quantities and units:**
  - `Cabal riu`: `quantity = KNOWN("discharge")`,
    `source_unit = KNOWN("m³/s")`, `normalized_unit = "m3/s"`,
    `source_unit_definition = None` (`"m³/s"` is already a recognized spelling
    equivalence in `source_series.py`).
  - `Nivell riu`: `quantity = KNOWN("stage")`, `source_unit = KNOWN("m")`,
    `normalized_unit = "m"`, `source_unit_definition = None`.
- **Daily products (`daily_discharge`, `daily_stage` from `hprm-xuw7`):**
  - `frequency = KNOWN("P1D")`.
  - `statistic = KNOWN("mean")` (backed by `hprm-xuw7`'s verbatim Catalan
    description *"Els valors mitjans del nivell i del cabal corresponents al
    període mesurat"* in retained `es-aca-view-hprm-xuw7.json` and corroborated
    by multi-station daily-vs-5-minute comparisons).
  - `temporal_support = KNOWN("calendar_day")`,
    `clipping_axis = ClippingAxis.CALENDAR_DATE`, `label_time = None`.
  - `day_definition = SOURCE_SILENT`, `timestamp_anchor = SOURCE_SILENT`,
    `time_zone = SOURCE_SILENT`.
- **5-minute products (`5min_discharge`, `5min_stage` from `mmzz-keb8` +
  `9evs-b5nk`):**
  - `frequency = KNOWN("PT5M")`.
  - `statistic = SOURCE_SILENT` (view descriptions say *"dades en temps de
    registre"* and *"valors de nivell i cabal corresponents a cada registre de
    mesura"* without explicitly stating instantaneous vs. 5-minute average;
    do not infer `instantaneous` from cadence).
  - `temporal_support = SOURCE_SILENT`, `day_definition = SOURCE_SILENT`,
    `timestamp_anchor = SOURCE_SILENT`, `time_zone = SOURCE_SILENT`,
    `clipping_axis = ClippingAxis.SOURCE_TIMESTAMP`, `label_time = None` (ACA
    declares no time zone on the Socrata views or documentation).
- **Stage vertical reference (`daily_stage`, `5min_stage`):**
  - Both `vertical_reference = SOURCE_SILENT` and
    `vertical_datum = SOURCE_SILENT` (ACA publishes no explicit gauge-zero or
    vertical-datum documentation on the Socrata views or WFS; record the
    empirical local-stage range `-2.005` to `~3.1 m` in research and caveats
    without inventing an undocumented vertical reference).
  - On discharge products (`daily_discharge`, `5min_discharge`), keep
    `vertical_reference = NOT_ESTABLISHED` and
    `vertical_datum = NOT_ESTABLISHED`.
- **Content-addressed `facts_id` and row `time_zone`:**
  - Compute `facts_id = stable_id(facts.model_dump_json(exclude={"facts_id"}))`
    directly in `series.py` (because `es_aca/generate_catalogue.py` passes
    `source_descriptions` directly to `publish_catalogue_dir`), and emit
    literal `time_zone = "unknown"` on parsed `RowsSchema` rows matching
    `PhysicalFacts.time_zone = SOURCE_SILENT`.
- **Updated `products.parquet` projection:**
  - `daily_discharge` / `daily_stage`: `frequency="P1D"`, `statistic="mean"`,
    `period_type="calendar_day"`, `period_anchor="unknown"`.
  - `5min_discharge` / `5min_stage`: `frequency="PT5M"`, `statistic="unknown"`,
    `period_type="unknown"`, `period_anchor="unknown"`.

## Series identity, parallel `codi_variable` separation, and value fidelity

- **Catalogue-level `SourceDescriptions` (`source_series.parquet`,
  `physical_facts.parquet`):**
  - Emit `4` verified product-level `SourceDescription` entries
    (`station_id=None`, `station_ids=()`, `variant=None`, `origin="catalogue"`)
    mapping each catalogue product (`daily_discharge`, `daily_stage`,
    `5min_discharge`, `5min_stage`) to its Socrata route and verified
    `PhysicalFacts`, replacing Step 2's temporary `generic_source_descriptions`.
- **Response-level 1:N `SourceSeries` (`codi_variable` preservation):**
  - Preserve **every** published `codi_variable` as a distinct `SourceSeries`
    (reusing `reuse_known_series` in `source_series.py` across response-level
    series reuse, including across the `mmzz-keb8`/`9evs-b5nk` view split);
    never drop or collapse parallel streams such as `EA012` river Muga
    (`4140593`) vs. fish ladder (`4140594`), `EA066_C4066`/`EA078_C4078`
    river-only vs. `Llobregat + CIB` total discharge, or `EA125` river Muga
    (`4143482`) vs. weir crest (`4647134`) & maintenance spillway (`4647141`).
  - Key concrete response-level `SourceIdentity` on
    `published_id = codi_variable`, `description = descripcio_variable`,
    `origin = "response"`, and set `variant = codi_variable` so multi-stream
    stations remain explicitly distinguishable and selectable via
    `rr.pick(..., variant=...)`.
  - Use a shared 5-minute namespace across `mmzz-keb8` (`1996–2009`) and
    `9evs-b5nk` (`2010–2019`) so continuous `_BDX` `codi_variable` streams
    yield the same `series_id` across the `2009-12-31 → 2010-01-01` view
    boundary.
- **Value fidelity, verbatim row preservation, and fail-closed parsing:**
  - Preserve all finite numeric `valor` readings verbatim without inventing
    undocumented outlier filters or rescaling (observed `EA098` `3,369,195 m³/s`,
    `EA096` `3,040,445 m`, `EA132` `33–35 m`, and negative `NQ_REV1` stages
    remain untouched; users filter via `nivell_qualitat`).
  - **Preserve every published row verbatim in source order without
    deduplicating, dropping, or ranking `nivell_qualitat`** (matching `cl_dga`
    and `co_ideam`): both `hprm-xuw7`'s `1,204` exact duplicates and
    `9evs-b5nk`'s co-published `NQ_REV0`/`NQ_REV1` revisions and
    same-`nivell_qualitat` differing-`valor` rows remain distinct rows with
    row-aligned `nivell_qualitat` annotations. Document this duplicate-row
    caveat explicitly in research and `docs/providers/es_aca.md`.
  - Raise `UnsupportedSourceStructureError` on genuine structural or encoding
    defects: missing/null/blank or non-finite `valor` (since all three views
    have `0` `valor IS NULL` rows and represent missing observations by row
    absence), unexpected `unitat_mesura`, missing/blank `codi_variable`,
    invalid date/time or numeric encoding, or unexpected `tipus_variable`.

## Declared observation annotations (`annotations.py`)

- Declare `ES_ACA_QUALITY_SCHEMA` (`schema_id="es_aca.quality"`,
  `provider_id="es_aca"`, `scope=AnnotationScope.OBSERVATION`) carrying **only
  `nivell_qualitat`** (`dtype="String"`), keeping `codi_variable` and
  `descripcio_variable` on series identity rather than repeating them per row.
- Document all four official `NQ_ATOM` validation codes (`NQ_REV1` validated
  data, `NQ_CEDEX` manual hydrological yearbook data, `NQ_MAN` manual/direct
  measurement, `NQ_REV0` unreviewed automatic data) plus observed `null` values
  accurately without ranking or filtering, linked to the official Socrata
  metadata URL (`https://analisi.transparenciacatalunya.cat/api/views/hprm-xuw7.json`
  or the official dataset page URL).

## Public integration, verification, and handoff

1. **Public code and regenerated Format v4 catalogue on `port/es-aca`:**
   - Add `src/rivretrieve/_internal/providers/es_aca/annotations.py` and
     `src/rivretrieve/_internal/providers/es_aca/series.py` (runtime modules
     kept free of catalogue-builder imports per
     `tests/test_provider_architecture_contracts.py`, with pure offline
     row/series parsing helpers tested against synthetic fixtures covering
     daily & 5-minute rows with `time_zone="unknown"`, parallel
     `codi_variable` 1:N separation, 2009/2010 `_BDX` continuity, verbatim
     preservation of exact and differing/multi-revision duplicate rows in
     source order, null/missing `valor` and unexpected unit/schema rejection,
     verbatim outlier/negative preservation, and `nivell_qualitat` annotation
     decoding including `null`).
   - Wire `origins.py` (Step 3 provenance facts and `series.py` symbols used in
     catalogue generation in `CATALOGUE_BUILD_DECLARATIONS`) and
     `generate_catalogue.py` (`products.parquet` via `series.py`, verified
     `SourceDescriptions`, updated `allowed_support_kinds` for Step 3 captures),
     update public `tests/test_es_aca_catalogue.py` and enroll `es_aca` in
     `tests/test_catalogue_source_series.py::test_catalogue_fact_identity_includes_exact_facts_and_evidence`,
     keep `declaration.py` as `CatalogueOnly`, and update the brief
     quantity/frequency/caveat wording in `docs/providers/es_aca.md` plus any
     generated reference tables (`docs/scripts/metadata_fields.py --check`,
     `scripts/generate_reference.py --check`).
   - Regenerate packaged Format v4 catalogue artifacts in
     `src/rivretrieve/_internal/providers/es_aca/catalogue/` via controlled
     `verify.py --catalogue-inputs` against the merged `verification-evidence`
     `main` SHA.
2. **Verification gates (both repositories):**
   - Private (`RivRetrieve/verification-evidence` on `main`):
     - `archive validate`, independent `archive fetch` byte-parity for
       `es_aca-series-<date>-v1`, full `pytest -q`, and controlled
       `verify.py --catalogue-inputs` certifying `test_es_aca_catalogue.py`,
       `test_station_metadata_sources.py`,
       `test_catalogue_origin_certification.py -k es_aca`, and
       `test_station_metadata_areas.py -k es_aca`.
   - Public (`RivRetrieve/RivRetrieve` on `port/es-aca`):
     - `pytest --logic-only` (including new Step 3 `es_aca` series/annotation
       tests, `test_catalogue_source_series.py`, `test_frequency.py`,
       `test_catalogue_descriptor.py`, `test_catalogue_lazy_pushdown.py`, and
       packaging/documentation contracts), `ruff check`, `ruff format --check`,
       `ty check src`,
       `docs/scripts/metadata_fields.py --check`, and
       `scripts/generate_reference.py --check`.
3. **Public handoff:**
   - Merge the `RivRetrieve/verification-evidence` PR to `main` and the
     `RivRetrieve/RivRetrieve` PR to `port/es-aca` (**never `main`**) after
     independent review and passing checks.
   - Post a concise, safe public Step 3 handoff summary on
     [#1553](https://github.com/RivRetrieve/RivRetrieve/issues/1553), close
     `#1553`, and confirm `#542` remains open and `#870` remains `- [ ] 🚧`.

Step 3 is complete when the Step 3 evidence collection, private declarations
and tests, extended `research/es-aca-source-access.md`, `series.py`,
`annotations.py`, updated Format v4 catalogue artifacts, and public/private
verification are merged (`verification-evidence` `main` and `RivRetrieve`
`port/es-aca`), all gates pass, and `#1553` is closed. Stop at the Step 3
handoff; do not begin Steps 4–7.
